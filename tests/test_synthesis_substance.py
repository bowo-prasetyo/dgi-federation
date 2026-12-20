"""ADR 0006: the registry recomputes every synthesis record from the contents its nodes signed.

A submitted record must follow from those contents: answers, agreement, the effective review verdict,
the third solver's answer and agreement, the status and the acceptance decision. Only the objective
check outcomes are taken as recorded; reproduce_checks runs them again where the tasks are known.
"""

import copy
import json
from dataclasses import replace
from pathlib import Path

import pytest

from dgi import selection
from dgi.config import build_federation, load_config
from dgi.providers import ModelProvider
from dgi.registry import RegistryError
from dgi.tasks import load_tasks
from dgi.verification import CheckResult
from dgi.workflow import (
    build_synthesis,
    input_contents,
    reproduce_checks,
    synthesis_from_contents,
)

ROOT = Path(__file__).resolve().parent.parent


class Fixed(ModelProvider):
    def __init__(self, model_id, table, verdict="accept"):
        self.model_id, self.table, self.verdict = model_id, table, verdict

    def solve(self, task, *, sample=0):
        return {"answer": self.table[task.task_id], "rationale": "r"}

    def review(self, task, hypothesis):
        return {"verdict": self.verdict, "concerns": [], "own_answer": ""}


class Held(Exception):
    pass


def _held_back(policy, tasks, dissenter_answers=True):
    """A federation whose synthesis submissions are captured, not recorded. One node always gives a
    wrong answer, so where it is the third solver it disagrees."""
    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    cfg = replace(cfg, selection=replace(cfg.selection, acceptance=policy))
    dissenter = cfg.nodes[-1].spec.node_id
    providers = {c.spec.node_id: Fixed(c.spec.model.model_id, {
        t.task_id: (t.mock["distractors"][0] if c.spec.node_id == dissenter and dissenter_answers
                    else t.reference["accepted_answers"][0]) for t in tasks}) for c in cfg.nodes}
    fed = build_federation(cfg, tasks, providers=providers)
    held = []
    real = fed.registry.submit_synthesis

    def capture(payload):
        held.append(payload)
        raise Held
    fed.registry.submit_synthesis = capture
    return fed, held, real, dissenter


@pytest.fixture(scope="module")
def nocheck():
    return load_tasks(ROOT / "benchmarks" / "nocheck-confirm.jsonl")[:40]


def _resign(payload):
    """The forged record with its hash recomputed, as a forger would."""
    from dgi.canonical import hash_value

    return {**payload, "record_hash": hash_value(payload["record"])}


def _first_held(fed, held, tasks, want):
    for t in tasks:
        try:
            fed.workflow.run(t)
        except Held:
            if want(fed, held[-1]):
                return held[-1]
    pytest.fail("no workflow of the wanted kind in these tasks")


def test_a_forged_third_solver_agreement_is_refused(nocheck):
    """The reported hole: the third solver signed a wrong answer; the record claims it agreed."""
    fed, held, real, dissenter = _held_back("high_stakes", nocheck)

    def disagreeing_third(fed, p):
        wf = fed.registry.workflow(p["workflow_id"])
        holder = wf.holder(selection.CORROBORATION)
        return holder is not None and holder["node_id"] == dissenter and p["record"]["status"] == "agreed"
    honest = _first_held(fed, held, nocheck, disagreeing_third)
    assert honest["record"]["corroboration"]["agrees"] is False and honest["record"]["accepted_answer"] is None
    forged = copy.deepcopy(honest)
    rec, acc = forged["record"], forged["record"]["acceptance"]
    rec["corroboration"] = {"answer": acc["candidate_answer"], "agrees": True}
    acc.update(accepted=True, reason="agreed, rule third_agrees: a third independent solver agreed")
    rec["accepted_answer"], rec["accepted_from"] = acc["candidate_answer"], acc["candidate_from"]
    rec["limitations"] = [x for x in rec["limitations"] if "not accepted" not in x]
    with pytest.raises(RegistryError, match="does not follow from the signed contents.*corroboration"):
        real(_resign(forged))
    real(honest)  # the honest record is accepted
    fed.registry.verify_log()


@pytest.mark.parametrize("forgery", ["hypothesis_answer", "review_verdict", "content", "no_contents"])
def test_other_forgeries_are_refused(nocheck, forgery):
    fed, held, real, _ = _held_back("default", nocheck, dissenter_answers=False)
    honest = _first_held(fed, held, nocheck, lambda f, p: p["record"]["status"] == "agreed")
    forged = copy.deepcopy(honest)
    if forgery == "hypothesis_answer":  # claim the nodes agreed on a different answer
        for k in ("accepted_answer",):
            forged["record"][k] = "a different answer"
        forged["record"]["acceptance"]["candidate_answer"] = "a different answer"
        match = "does not follow from the signed contents"
    elif forgery == "review_verdict":
        forged["record"]["review"]["verdict"] = "unclear"
        forged["record"]["review"]["model_verdict"] = "unclear"
        match = "does not follow from the signed contents.*review"
    elif forgery == "content":  # swap in content the node did not sign
        body = json.loads(forged["contents"]["hypothesis"])
        body["answer"] = "a different answer"
        forged["contents"]["hypothesis"] = json.dumps(body)
        match = "hypothesis content is not the one its node signed"
    else:
        del forged["contents"]
        match = "malformed synthesis record"
    with pytest.raises(RegistryError, match=match):
        real(_resign(forged))
    real(honest)


def test_a_forged_check_outcome_is_refused_and_the_honest_record_reproduces():
    """ADR 0006 §3 left one gap: check outcomes were taken as recorded. With commit and reveal the
    outcomes settle in the state machine (ADR 0007 §7.3, §7.4), so a record built on a forged outcome
    is refused; the honest record is accepted, and running the checks again agrees with it."""
    math = load_tasks(ROOT / "benchmarks" / "math-120.jsonl")[:6]
    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    fed = build_federation(cfg, math)
    real = fed.registry.submit_synthesis
    held = []

    def capture(payload):
        held.append(payload)
        raise Held
    fed.registry.submit_synthesis = capture
    try:
        fed.workflow.run(math[0])
    except Held:
        pass
    honest = held[0]
    wf = fed.registry.workflow(honest["workflow_id"])
    rec = honest["record"]
    flip = {"passed": "failed", "failed": "passed"}
    checks = {c["subject"]: CheckResult(outcome=flip.get(c["outcome"], c["outcome"]), method=c["method"],
                                        detail="forged", complete=c["complete"]) for c in rec["objective_checks"]}
    content = {r: json.loads(t) for r, t in honest["contents"].items()}
    forged_record = synthesis_from_contents(fed.registry, wf, math[0], content, checks["hypothesis"],
                                            checks["derivation"])
    assert forged_record != rec
    with pytest.raises(RegistryError, match="does not follow from the signed contents"):
        real(build_synthesis(fed.registry.network_id, wf.workflow_id, honest["inputs"], forged_record,
                             honest["checker_environment"], input_contents(fed.store, honest["inputs"])))
    real(honest)
    result = reproduce_checks(fed.registry, {t.task_id: t for t in math}, allow_code_execution=False)
    assert result["workflows"] == 1 and not result["mismatches"]


def test_registrations_carry_how_answers_are_compared(nocheck):
    fed = build_federation(load_config(ROOT / "configs" / "pool-mock.toml"), nocheck[:1])
    r = fed.workflow.run(nocheck[0])
    body = fed.registry.workflow(r.workflow_id).body
    assert body["comparison"] == {"type": "none", "answer_type": "year"}
    assert "accepted_answers" not in json.dumps(body)  # never the reference answer


# -- ADR 0006 §7: a third solver only for established agreement ----------------------------------

def _held_with(policy, tasks, answer_of):
    """Like _held_back, with every node's answer given by ``answer_of(node_index, task)``."""
    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    cfg = replace(cfg, selection=replace(cfg.selection, acceptance=policy))
    providers = {c.spec.node_id: Fixed(c.spec.model.model_id, {t.task_id: answer_of(i, t) for t in tasks})
                 for i, c in enumerate(cfg.nodes)}
    fed = build_federation(cfg, tasks, providers=providers)
    held = []

    def capture(payload):
        held.append(payload)
        raise Held
    fed.registry.submit_synthesis = capture
    return fed, held


def _contents(fed, payload):
    return {r: payload["contents"][r] for r in ("hypothesis", "derivation", "review")}


def test_a_forced_draw_without_agreement_is_refused(nocheck):
    """The gap the owner found: anyone could ask for a third solver on a workflow that is not agreed,
    then record a missed deadline against the node drawn, a liveness event it never earned."""
    fed, held = _held_with("high_stakes", nocheck, lambda i, t: str(1000 + i))  # every node differs
    honest = _first_held(fed, held, nocheck, lambda f, p: True)
    assert honest["record"]["status"] != "agreed"
    wid = honest["workflow_id"]
    with pytest.raises(RegistryError, match="do not establish agreement"):
        fed.registry.assign_corroboration(fed.registry.prepare_corroboration(wid, _contents(fed, honest)))
    assert fed.registry.workflow(wid).corroboration is None
    assert not any(e.get("assigned") for n, e in fed.registry.state.records.get("liveness", {}).items()
                   if n not in {a["node_id"] for a in fed.registry.workflow(wid).current})


@pytest.mark.parametrize("bad", ["tampered", "missing", "has_a_check"])
def test_a_draw_must_carry_the_signed_contents_of_a_task_without_a_check(nocheck, bad):
    if bad == "has_a_check":
        tasks = load_tasks(ROOT / "benchmarks" / "math-120.jsonl")[:4]
        fed, held = _held_with("high_stakes", tasks, lambda i, t: t.reference["answer"])
        honest = _first_held(fed, held, tasks, lambda f, p: True)
        with pytest.raises(RegistryError, match="has an objective check"):
            fed.registry.assign_corroboration(fed.registry.prepare_corroboration(honest["workflow_id"],
                                                                                 _contents(fed, honest)))
        return
    fed, _ = _held_with("high_stakes", nocheck, lambda i, t: t.reference["accepted_answers"][0])
    real, draws = fed.registry.assign_corroboration, []

    def capture(payload):  # hold the honest draw back, to try forged ones first
        draws.append(payload)
        raise Held
    fed.registry.assign_corroboration = capture
    with pytest.raises(Held):
        fed.workflow.run(nocheck[0])
    honest = draws[0]
    forged = copy.deepcopy(honest)
    if bad == "tampered":
        body = json.loads(forged["contents"]["derivation"])
        body["answer"] = "something else"
        forged["contents"]["derivation"] = json.dumps(body)
        match = "derivation content is not the one its node signed"
    else:
        del forged["contents"]["review"]
        match = "carries the hypothesis, derivation and review contents"
    with pytest.raises(RegistryError, match=match):
        real(forged)
    real(honest)  # the honest draw is accepted
    assert fed.registry.workflow(honest["workflow_id"]).corroboration is not None


def test_a_forged_check_outcome_on_a_task_without_a_check_is_refused(nocheck):
    """ADR 0006 §7: without an objective check the outcomes follow from the answers, so the registry
    works them out itself. A record built on a forged outcome no longer passes."""
    fed, held, real, _ = _held_back("default", nocheck, dissenter_answers=False)
    honest = _first_held(fed, held, nocheck, lambda f, p: p["record"]["status"] == "agreed")
    wf = fed.registry.workflow(honest["workflow_id"])
    content = {r: json.loads(t) for r, t in honest["contents"].items()}
    forged_checks = {s: CheckResult(outcome="failed", method="none", detail="forged", complete=True)
                     for s in ("hypothesis", "derivation")}
    forged = synthesis_from_contents(fed.registry, wf, nocheck[0], content, forged_checks["hypothesis"],
                                     forged_checks["derivation"])
    assert forged["status"] != "agreed"
    with pytest.raises(RegistryError, match="does not follow from the signed contents.*objective_checks"):
        real(build_synthesis(fed.registry.network_id, wf.workflow_id, honest["inputs"], forged,
                             honest["checker_environment"], honest["contents"]))
    real(honest)

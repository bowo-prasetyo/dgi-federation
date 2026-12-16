"""Status is evidence, acceptance is policy (ADR 0003)."""

import itertools
from pathlib import Path

import pytest

from dgi import acceptance
from dgi.acceptance import DEFAULT, RULES, decide
from dgi.config import build_federation, load_config
from dgi.eval import run_eval
from dgi.registry import RegistryError, _check_requirements
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "configs" / "pool-mock.toml"
STRICT = acceptance.named("strict")


def _checks(outcome="passed", complete=True, der_outcome="not_applicable", der_complete=False):
    return {"hypothesis": {"outcome": outcome, "complete": complete},
            "derivation": {"outcome": der_outcome, "complete": der_complete}}


def test_a_complete_check_is_accepted_under_every_policy():
    for rules in itertools.product(RULES, repeat=2):
        policy = dict(zip(acceptance.POLICY_KEYS, rules))
        d = decide(policy, status="supported", candidate_from="hypothesis", checks=_checks(), verdict="reject")
        assert d == {**d, "route": "complete_check", "accepted": True}
        d = decide(policy, status="refuted", candidate_from="derivation",
                   checks=_checks("failed", True, "passed", True), verdict="accept")
        assert d["route"] == "complete_check" and d["accepted"]


# "none": no review was given. Silence is never read as "no rejection" (ADR 0004).
@pytest.mark.parametrize(("verdict", "default", "strict"), [
    ("accept", True, True), ("unclear", True, False), ("none", False, False)])
def test_agreed_is_accepted_by_the_default_and_only_with_an_accept_verdict_under_strict(verdict, default, strict):
    args = {"status": "agreed", "candidate_from": "hypothesis", "checks": _checks("not_applicable", False),
            "verdict": verdict}
    assert decide(DEFAULT, **args)["accepted"] is default
    assert decide(STRICT, **args)["accepted"] is strict


def test_a_partial_check_follows_its_rule_and_an_unreviewed_derivation_needs_always():
    hyp = {"status": "supported", "candidate_from": "hypothesis", "checks": _checks(complete=False)}
    assert decide(DEFAULT, **hyp, verdict="reject")["accepted"]  # the Phase 1 behaviour
    assert not decide(STRICT, **hyp, verdict="accept")["accepted"]
    no_rej = {"partial_check": "no_rejection", "agreed": "no_rejection"}
    assert decide(no_rej, **hyp, verdict="unclear")["accepted"]
    assert not decide(no_rej, **hyp, verdict="reject")["accepted"]
    der = {"status": "refuted", "candidate_from": "derivation", "checks": _checks("failed", False, "passed", False)}
    assert decide(DEFAULT, **der, verdict="accept")["accepted"]
    assert not decide(no_rej, **der, verdict="accept")["accepted"]  # the review was of the hypothesis


def test_no_policy_accepts_more_than_the_default():
    """The floor: whatever the rules, a policy only takes away from what the default accepts."""
    cases = []
    for status, cand, checks in (
            ("supported", "hypothesis", _checks()), ("supported", "hypothesis", _checks(complete=False)),
            ("reproduced", "hypothesis", _checks(der_outcome="passed", der_complete=True)),
            ("refuted", "derivation", _checks("failed", False, "passed", False)),
            ("agreed", "hypothesis", _checks("not_applicable", False)),
            ("disputed", None, _checks("not_applicable", False)), ("inconclusive", None, _checks("error", False)),
            ("refuted", None, _checks("failed", True))):
        for verdict in ("accept", "reject", "unclear", "none"):
            cases.append({"status": status, "candidate_from": cand, "checks": checks, "verdict": verdict})
    for rules in itertools.product(RULES, repeat=2):
        policy = dict(zip(acceptance.POLICY_KEYS, rules))
        for case in cases:
            if decide(policy, **case)["accepted"]:
                assert decide(DEFAULT, **case)["accepted"], (policy, case)
            if case["candidate_from"] is None:
                assert not decide(policy, **case)["accepted"]


def test_the_registry_rechecks_the_decision():
    record = {"status": "agreed", "accepted_answer": "1215", "accepted_from": "hypothesis",
              "review": {"verdict": "unclear"},
              "objective_checks": [{"subject": "hypothesis", "outcome": "not_applicable", "complete": False},
                                   {"subject": "derivation", "outcome": "not_applicable", "complete": False}]}
    checks = {c["subject"]: c for c in record["objective_checks"]}
    record["acceptance"] = acceptance.entry(DEFAULT, status="agreed", candidate="1215", candidate_from="hypothesis",
                                            checks=checks, verdict="unclear")
    assert acceptance.recheck(record, DEFAULT) is None
    assert "not the one the workflow registered" in acceptance.recheck(record, STRICT)
    forged = {**record, "acceptance": {**record["acceptance"], "policy": STRICT}}
    assert "does not follow the policy" in acceptance.recheck(forged, STRICT)
    legacy = {k: v for k, v in record.items() if k != "acceptance"}  # written before ADR 0003
    assert acceptance.recheck(legacy, DEFAULT) is None
    assert "has none" in acceptance.recheck(legacy, STRICT)


def test_requirements_carry_a_policy_only_when_it_is_not_the_default():
    base = {"mode": "random", "independence": "default", "insufficient_policy": "run_weaker", "task_kind": "math"}
    _check_requirements({**base, "acceptance": STRICT})
    with pytest.raises(RegistryError, match="leave it out"):
        _check_requirements({**base, "acceptance": dict(DEFAULT)})
    with pytest.raises(RegistryError, match="acceptance"):
        _check_requirements({**base, "acceptance": {"agreed": "sometimes", "partial_check": "always"}})


def _mixed_tasks():
    # No check (agreed) and partial checks (supported, reproduced, refuted): the mock reviewer only accepts or
    # rejects, so strict turns answers down on the partial checks.
    return (load_tasks(ROOT / "benchmarks" / "nocheck-confirm.jsonl")[:20]
            + load_tasks(ROOT / "benchmarks" / "partial-easier.jsonl")[:20])


def test_a_strict_run_keeps_the_statuses_and_accepts_only_what_the_default_accepts():
    tasks = _mixed_tasks()
    cfg = load_config(CONFIG)
    default = build_federation(cfg, tasks)
    import dataclasses
    strict_cfg = dataclasses.replace(cfg, selection=dataclasses.replace(cfg.selection, acceptance="strict"))
    strict = build_federation(strict_cfg, tasks)
    d_runs = [default.workflow.run(t) for t in tasks]
    s_runs = [strict.workflow.run(t) for t in tasks]
    refused = 0
    for d, s in zip(d_runs, s_runs):
        assert d.status == s.status  # the same evidence: same draw, same status
        assert d.record["acceptance"]["candidate_answer"] == s.record["acceptance"]["candidate_answer"]
        if s.accepted_answer is not None:
            assert d.accepted_answer == s.accepted_answer
        refused += d.accepted_answer is not None and s.accepted_answer is None
        assert "acceptance" not in default.registry.workflow(d.workflow_id).requirements
        assert strict.registry.workflow(s.workflow_id).requirements["acceptance"] == STRICT
    assert refused, "strict should turn down the answers that passed only a partial check"
    default.registry.verify_log()
    strict.registry.verify_log()


def test_the_report_compares_the_policies_on_the_same_records():
    tasks = _mixed_tasks()
    import dataclasses
    cfg = load_config(CONFIG)
    cfg = dataclasses.replace(cfg, selection=dataclasses.replace(cfg.selection, acceptance="strict"))
    report = run_eval(build_federation(cfg, tasks), tasks)
    acc = report["acceptance"]
    assert acc["policy_name"] == "strict" and acc["above_default"] == 0
    assert acc["by_policy"]["strict"]["accepted"] <= acc["by_policy"]["default"]["accepted"]
    accepted = sum(c["accepted"] for c in report["federation_accepted_by_status"].values())
    assert accepted == acc["by_policy"]["strict"]["accepted"]  # what the ledger accepted is the strict row
    not_accepted = sum(c["not_accepted"] for c in acc["not_accepted_by_status"].values())
    assert not_accepted == acc["by_policy"]["default"]["accepted"] - acc["by_policy"]["strict"]["accepted"] > 0

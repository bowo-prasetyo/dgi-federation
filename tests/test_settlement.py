"""Commit and reveal, part 2: settlement (ADR 0007 §7.3, §7.4, §11.5.2 items 2 to 5, Amendment 8).

The rest of §9 item 5, and §11.7 items 7 to 9 that run in the state machine: checks recomputed at
the end of the reveal's block, attested checks settled by checkers of different operators,
records updating at settlement, the synthesis held to the settled outcomes, and
``missedSynthesis``. The bounded comparison and the identity test as code are tested in
``tests/test_bounded.py``.

Each workflow runs on the single-validator orderer in clock mode, one operation per block. The
tasks are built here, with mock fixtures that make every node give the answer a test needs.
"""

from __future__ import annotations

import json
import time
from dataclasses import replace
from pathlib import Path

import pytest

from dgi import acceptance, selection
from dgi.config import build_federation, load_config
from dgi.consensus import ConsensusParams
from dgi.keys import KeyPair
from dgi.orderer import encode_operation
from dgi.registry import (
    RegistryError,
    build_attestation,
    build_checker_registration,
    build_missed_synthesis,
    build_publish_answer,
    build_reveal,
    build_workflow_registration,
    check_result_dict,
    checks_commitment,
    checks_of,
    expiring_workflow_id,
    latest_register_by,
    settlement_report,
)
from dgi.tasks import Task
from dgi.verification import check
from dgi.workflow import (
    build_synthesis,
    compute_synthesis,
    input_contents,
    reproduce_checks,
    synthesis_from_contents,
)

ROOT = Path(__file__).resolve().parent.parent
SALT = "a5" * 16
# An answer built to run to the comparison's step limit (as in tests/test_bounded.py).
LONG = "((9999999999999999999999999999999999999999)**64)**64*" + "*".join(["(123456789**64)"] * 12)


@pytest.fixture(scope="module")
def cfg():
    return load_config(ROOT / "configs" / "pool-mock.toml")


def number_task(task_id="num-1", *, answer="5", reference="5"):
    """A comparison check without variables: the state machine settles it ``exact``."""
    return Task(task_id=task_id, kind="math", prompt="2 + 3", answer_format="a number",
                verifier={"type": "sympy_equivalent", "expression": reference},
                mock={"correct": answer, "distractors": []})


def expression_task(task_id="expr-1", *, answer="x**2 + 2*x + 1"):
    """A comparison check with variables: no identity test under the stand-in beacon (§11.5.1 item
    9), so it is attested."""
    return Task(task_id=task_id, kind="math", prompt="expand", answer_format="an expression",
                verifier={"type": "sympy_equivalent", "expression": "(x + 1)**2"},
                mock={"correct": answer, "distractors": []})


def condition_task(task_id="cond-1", *, answer="12"):
    """A partial check (minimality is not checked), settled ``exact``."""
    return Task(task_id=task_id, kind="math", prompt="smallest n > 10 divisible by 4", answer_format="an integer",
                verifier={"type": "integer_condition", "conditions": ["n**2 - 16*n + 48"], "variable": "n"},
                mock={"correct": answer, "distractors": []})


def code_task(task_id="code-x"):
    """An executed check: attested (with code execution off its outcome is ``skipped``)."""
    return Task(task_id=task_id, kind="code", prompt="def f(): return 1", answer_format="code",
                verifier={"type": "pytest", "tests": "def test_v():\n    pass\n", "module": "solution",
                          "hidden_tests": "from solution import f\n\ndef test_f():\n    assert f() == 1\n"},
                mock={"correct": "def f():\n    return 1\n", "distractors": []})


# The open mode of the genesis (Amendment 10): any operator may register checkers, as under
# Amendment 8 alone. The tests that register checkers of new operators run in it.
OPEN = ()


class Flow:
    """One workflow with a real check, driven step by step. The runner's own checkers attest
    unless ``attest=False``. By default the genesis lists the config's checker operators, as every
    config does (Amendment 10); ``checker_operators=OPEN`` runs in the open mode."""

    def __init__(self, cfg, task, *, attest=True, policy=None, fed=None, checker_operators=None, **requirements):
        self.task = task
        self.fed = fed or build_federation(cfg, [task], clock=True, checker_operators=checker_operators)
        self.reg = self.fed.registry
        self.net = self.reg.network_id
        self.checkers = list(self.fed.workflow.checkers)
        if not attest:
            self.fed.workflow.checkers = []
        req = self.fed.workflow.selection.requirements(task.kind)
        if policy is not None:
            req["acceptance"] = acceptance.named(policy)
        self.req = {**req, **requirements}
        self.wid = expiring_workflow_id(f"wf-{task.task_id}", latest_register_by(self.reg))
        self.reg.register_workflow(build_workflow_registration(
            self.net, workflow_id=self.wid, workflow_type="x", task_id=task.task_id,
            task_hash="sha256:" + "0" * 64, requirements=self.req,
            comparison={k: v for k, v in task.verifier.items() if k in ("type", "variable", "answer_type", "choices")},
            seed_delay=1, requester_id=self.fed.requester.requester_id, requester_key=self.fed.requester.key,
            checks_commitment=checks_commitment(self.net, self.wid, task.task_id, checks_of(task),
                                                self.fed.workflow._salt(self.wid))))
        while self.reg.seed_for(self.wid) is None:
            self.reg.append_beacon(self.net)
        self.reg.record_role_assignment(self.reg.prepare_role_assignment(self.wid))
        self.arts = {}

    @property
    def wf(self):
        return self.reg.workflow(self.wid)

    @property
    def cr(self):
        return self.wf.checks

    def contribute(self):
        w = self.fed.workflow
        for role, art_type in (("hypothesis", "hypothesis"), ("derivation", "independent_derivation")):
            self.arts[role] = w._contribute(self.wid, role, "solve", {
                "task_id": self.task.task_id, "sequence": selection.ROLES.index(role) + 1, "artifact_type": art_type})
        hyp = self.arts["hypothesis"]
        self.arts["review"] = w._contribute(self.wid, "review", "review", {
            "task_id": self.task.task_id, "sequence": 3, "artifact": hyp[0].to_dict(), "parent": hyp[1]})
        return self

    def publish(self):
        """Publish each answer, one operation per block."""
        for role, answer in sorted(self.cr["answer_roles"].items()):
            self.reg.publish_answer(build_publish_answer(self.net, workflow_id=self.wid, role=role,
                                                         text=self.fed.store.get(answer["content_hash"]).decode()))
        return self

    def reveal_operation(self):
        """The reveal, as an operation to submit into a block of the test's making."""
        return encode_operation(self.net, "revealChecks", build_reveal(
            self.net, workflow_id=self.wid, checks=checks_of(self.task), salt=self.fed.workflow._salt(self.wid),
            answers={}))

    def reveal(self):
        """Publish the answers, reveal, and (with ``attest``) attest as the runner's checkers."""
        self.fed.workflow._reveal(self.task, self.wid)
        return self

    @property
    def inputs(self):
        return {role: {"checkpoint_id": cp, "content_hash": art.content_hash} for role, (art, cp) in self.arts.items()}

    def record(self):
        return compute_synthesis(self.reg, self.fed.store, self.task, self.wid, self.inputs, allow_code_execution=False)

    def submit(self, record=None):
        record = self.record() if record is None else record
        return self.reg.submit_synthesis(build_synthesis(self.net, self.wid, self.inputs, record,
                                                         self.fed.workflow.checker_environment,
                                                         input_contents(self.fed.store, self.inputs)))

    def outcomes(self):
        """What today's check gives each answer, as an attestation carries it."""
        return {role: check_result_dict(check(self.task, json.loads(self.cr["answers"][role]["text"])["answer"],
                                              allow_code_execution=False))
                for role in self.cr["attest_roles"]}

    def attest(self, checker_id, key, outcomes=None):
        return self.reg.attest_checks(build_attestation(self.net, workflow_id=self.wid, checker_id=checker_id,
                                                        checker_key=key, outcomes=outcomes or self.outcomes()))

    def add_checker(self, checker_id, operator_id, operator_key=None):
        key = KeyPair.generate()
        operator_key = operator_key or KeyPair.generate()
        self.reg.register_checker(build_checker_registration(
            self.net, checker_id=checker_id, checker_key=key, operator_id=operator_id, operator_key=operator_key,
            environment=self.fed.workflow.checker_environment))
        return key

    def contribution(self, role):
        node = self.cr["answer_roles"][role]["node_id"]
        return self.reg.state.records["contribution"][node][role][self.task.kind]

    def until(self, height):
        if self.reg.height + 1 < height:
            self.reg.advance(height - 1 - self.reg.height)
        assert self.reg.height + 1 == height


# -- recomputed outcomes ------------------------------------------------------------------

def test_a_recomputed_check_settles_at_the_end_of_the_reveal_block_and_records_update_there(cfg):
    flow = Flow(cfg, number_task()).contribute()
    flow.reveal()
    h_rev = flow.cr["revealed"]["height"]
    assert flow.reg.height == h_rev  # nothing to attest: no further block
    assert flow.cr["attest_roles"] == []
    assert flow.cr["outcomes_settled_at"] == h_rev
    for role in ("hypothesis", "derivation"):
        out = flow.cr["outcomes"][role]
        assert out["settled_by"] == "recomputed" and out["method"] == "exact" and out["settled_at"] == h_rev
        assert out["result"] == check_result_dict(check(flow.task, "5", allow_code_execution=False))
        assert flow.contribution(role)["passed_complete_check"] == 1  # before any synthesis
    assert not flow.wf.syntheses
    reviewer = flow.wf.holder("review")["node_id"]
    assert reviewer not in flow.reg.state.records.get("review", {})  # the review counts at the synthesis
    flow.submit()
    record = flow.wf.syntheses[0]["record"]
    assert record["outcomes"]["hypothesis"] == {"settled_by": "recomputed", "method": "exact", "settled_at": h_rev,
                                                "revealed_at": h_rev}
    assert flow.reg.state.records["review"][reviewer]["math"]["reviews"] == 1
    assert flow.contribution("hypothesis")["contributions"] == 1  # not counted twice


def test_a_synthesis_built_on_a_forged_outcome_is_refused(cfg):
    """§9 item 5: the record is recomputed from the settled outcomes, so a forged one is refused,
    even when every other field is consistent with it. Before ADR 0007 the registry took the
    outcomes from the record (ADR 0006 §3) and accepted it."""
    flow = Flow(cfg, number_task(answer="4")).contribute().reveal()  # a wrong answer: failed, exact
    assert flow.cr["outcomes"]["hypothesis"]["result"]["outcome"] == "failed"
    content = {role: json.loads(t) for role, t in input_contents(flow.fed.store, flow.inputs).items()}
    forged = check(flow.task, "5", allow_code_execution=False)  # a pass, as if the answer were right
    record = synthesis_from_contents(flow.reg, flow.wf, flow.task, content, forged, forged)
    assert record["status"] == "reproduced"
    with pytest.raises(RegistryError, match="does not follow"):
        flow.submit(record)
    flow.submit()  # the honest record, from the settled outcomes
    assert flow.wf.syntheses[0]["record"]["status"] == "refuted"


def test_a_synthesis_before_settlement_is_refused(cfg):
    flow = Flow(cfg, expression_task(), attest=False).contribute().reveal()
    assert flow.cr["attest_roles"] == ["derivation", "hypothesis"]
    content = {role: json.loads(t) for role, t in input_contents(flow.fed.store, flow.inputs).items()}
    found = check(flow.task, content["hypothesis"]["answer"], allow_code_execution=False)
    record = synthesis_from_contents(flow.reg, flow.wf, flow.task, content, found, found)
    with pytest.raises(RegistryError, match="not settled"):
        flow.submit(record)


# -- attested outcomes (§7.4, §11.6 item 8, §11.7 item 9) ----------------------------------

def test_an_attested_check_settles_with_two_operators_and_not_one_or_one_operator_twice(cfg):
    """§9 item 5: an executed check with one attestation, or with two from the same operator, is
    not settled, and its synthesis is refused."""
    flow = Flow(cfg, code_task(), attest=False, checker_operators=OPEN).contribute().reveal()
    assert flow.cr["attest_roles"] == ["derivation", "hypothesis"]
    (c1, k1), (c2, k2) = flow.checkers
    operator_1 = flow.reg.state.checkers[c1]["operator_id"]
    expected = flow.outcomes()
    with pytest.raises(RegistryError, match="not registered"):
        flow.attest("checker-unknown", KeyPair.generate())
    flow.attest(c1, k1)
    assert flow.cr["outcomes_settled_at"] is None
    with pytest.raises(RegistryError, match="already attested"):
        flow.attest(c1, k1)  # the same attestation in a later block: its key is used up (Amendment 13)
    with pytest.raises(RegistryError, match="already attested"):
        flow.attest(c1, k1, {role: {**o, "detail": "changed"} for role, o in expected.items()})
    # A second checker of the same operator: still one operator.
    from dgi.config import _key
    same_op = flow.add_checker("checker-1b", operator_1, _key(cfg, None, f"operator-{operator_1}"))
    flow.attest("checker-1b", same_op)
    assert flow.cr["outcomes_settled_at"] is None
    content = {role: json.loads(t) for role, t in input_contents(flow.fed.store, flow.inputs).items()}
    found = check(flow.task, content["hypothesis"]["answer"], allow_code_execution=False)
    with pytest.raises(RegistryError, match="not settled"):
        flow.submit(synthesis_from_contents(flow.reg, flow.wf, flow.task, content, found, found))
    flow.attest(c2, k2)  # a second operator: settled in this block
    assert flow.cr["outcomes_settled_at"] == flow.reg.height
    assert flow.cr["outcomes"]["hypothesis"] == {"result": expected["hypothesis"], "settled_by": "attested",
                                                 "settled_at": flow.reg.height, "attestations": 2, "differing": 0}
    assert flow.contribution("hypothesis")["contributions"] == 1  # records update at settlement
    late = flow.add_checker("checker-late", "checker-operator-late")
    with pytest.raises(RegistryError, match="already settled"):
        flow.attest("checker-late", late)
    flow.submit()
    assert flow.wf.syntheses[0]["record"]["outcomes"]["hypothesis"]["settled_by"] == "attested"


def test_checkers_who_disagree(cfg):
    """§11.7 item 9: two agreeing attestations from different operators and one differing settle
    the outcome, and the record keeps the differing one; ``high_stakes`` does not accept it. One
    attestation against one is not settled."""
    for policy in (None, "high_stakes"):
        flow = Flow(cfg, expression_task(), attest=False, policy=policy, checker_operators=OPEN).contribute().reveal()
        (c1, k1), (c2, k2) = flow.checkers
        k3 = flow.add_checker("checker-3", "checker-operator-3")
        right = flow.outcomes()
        wrong = {role: {**o, "outcome": "failed", "detail": "a checker that disagrees"} for role, o in right.items()}
        flow.attest("checker-3", k3, wrong)
        flow.attest(c1, k1, right)
        assert flow.cr["outcomes_settled_at"] is None  # one against one
        flow.attest(c2, k2, right)
        assert flow.cr["outcomes_settled_at"] == flow.reg.height
        hyp = flow.cr["outcomes"]["hypothesis"]
        assert (hyp["result"], hyp["attestations"], hyp["differing"]) == (right["hypothesis"], 2, 1)
        assert len(flow.cr["attestations"]) == 3  # the differing one is kept
        record = flow.record()
        assert record["outcomes"]["hypothesis"]["differing"] == 1
        assert record["status"] in ("reproduced", "supported")
        if policy == "high_stakes":
            assert not record["acceptance"]["accepted"]
            assert "attested differently" in record["acceptance"]["reason"]
        else:
            assert record["acceptance"]["accepted"]
        flow.submit(record)


def test_a_checker_of_an_operator_holding_a_solving_role_may_not_attest(cfg):
    flow = Flow(cfg, expression_task(), attest=False, checker_operators=OPEN).contribute().reveal()
    node = flow.reg.state.nodes[flow.cr["answer_roles"]["hypothesis"]["node_id"]]
    from dgi.config import _key
    key = flow.add_checker("checker-solver", node.operator_id, _key(cfg, None, f"operator-{node.operator_id}"))
    with pytest.raises(RegistryError, match="holds a solving role"):
        flow.attest("checker-solver", key)


def test_an_attestation_gives_exactly_the_roles_left_to_attestation(cfg):
    flow = Flow(cfg, expression_task(), attest=False).contribute().reveal()
    (c1, k1), _ = flow.checkers
    outcomes = flow.outcomes()
    with pytest.raises(RegistryError, match="exactly"):
        flow.attest(c1, k1, {"hypothesis": outcomes["hypothesis"]})
    with pytest.raises(RegistryError, match="check result"):
        flow.attest(c1, k1, {**outcomes, "hypothesis": {**outcomes["hypothesis"], "outcome": "maybe"}})
    with pytest.raises(RegistryError, match="checker signature"):
        flow.reg.attest_checks({**build_attestation(flow.net, workflow_id=flow.wid, checker_id=c1,
                                                    checker_key=KeyPair.generate(), outcomes=outcomes)})


def test_a_checker_registration_binds_a_new_operator_and_refuses_a_wrong_key(cfg):
    flow = Flow(cfg, number_task(), checker_operators=OPEN)
    assert flow.reg.state.checkers["checker-1"]["operator_id"] == "checker-operator-1"
    assert "checker-operator-1" in flow.reg.state.operators
    with pytest.raises(RegistryError, match="bound to a different key"):
        flow.add_checker("checker-x", "checker-operator-1", KeyPair.generate())
    with pytest.raises(RegistryError, match="new identifier"):
        flow.add_checker("checker-1", "checker-operator-9")
    payload = build_checker_registration(flow.net, checker_id="checker-y", checker_key=KeyPair.generate(),
                                         operator_id="checker-operator-y", operator_key=KeyPair.generate(),
                                         environment={"software_hash": "x"})
    with pytest.raises(RegistryError, match="environment"):
        flow.reg.register_checker(payload)


# -- the synthesis deadline and missedSynthesis (§11.5.2 item 4) --------------------------

def test_missed_synthesis_before_the_deadline_is_refused_and_after_it_gives_the_status_without_review(cfg):
    for policy, accepted in (("reviewed", False), (None, True)):
        flow = Flow(cfg, condition_task(), policy=policy, synthesis_deadline=4).contribute().reveal()
        deadline = flow.cr["synthesis_deadline"]
        assert deadline == flow.cr["outcomes_settled_at"] + 4
        flow.until(deadline - 1)
        with pytest.raises(RegistryError, match="has not passed"):
            flow.reg.record_missed_synthesis(build_missed_synthesis(flow.net, workflow_id=flow.wid))
        flow.until(deadline)
        record = flow.record()
        with pytest.raises(RegistryError, match="synthesis deadline"):
            flow.submit(record)  # at the deadline: too late
        reviewer = flow.wf.holder("review")["node_id"]
        flow.reg.record_missed_synthesis(build_missed_synthesis(flow.net, workflow_id=flow.wid))
        missed = flow.cr["missed_synthesis"]
        assert missed["status"] in ("supported", "reproduced") and missed["route"] == "partial_check"
        assert (missed["accepted_from"] == "hypothesis") is accepted  # partial check: "reviewed" needs a review
        operator = flow.reg.state.requester_operators[flow.fed.requester.requester_id]
        assert flow.reg.state.missed_syntheses[operator] == 1
        assert reviewer not in flow.reg.state.records.get("review", {})  # no calibration recorded
        assert flow.contribution("hypothesis")["passed_partial_check"] == 1  # the solvers were counted
        with pytest.raises(RegistryError, match="missed its synthesis"):
            flow.submit(record)


def test_selective_synthesis_leaves_the_solvers_records_as_they_are(cfg):
    """§11.7 item 7: a requester that submits a synthesis only when the settled outcome suits it
    leaves the solvers' records exactly as when it submits every one. Under the rule before
    Revision 4 records updated only from a synthesis, and this would fail."""
    tasks = [number_task("sel-1", answer="5"), number_task("sel-2", answer="4"), condition_task("sel-3"),
             condition_task("sel-4", answer="13"), number_task("sel-5", answer="7", reference="7")]

    def solver_records(selective):
        fed = build_federation(cfg, tasks, clock=True)
        for task in tasks:
            fed.workflow.run(task) if not selective else _run_without_synthesis_when_failed(fed, task)
        r = fed.registry.state.records
        return {k: r.get(k) for k in ("contribution", "pairing", "co_failure")}

    assert solver_records(True) == solver_records(False)


def _run_without_synthesis_when_failed(fed, task):
    """The runner's steps, but the synthesis is submitted only if the hypothesis passed."""
    w = fed.workflow
    original = fed.registry.submit_synthesis

    def selective(payload):
        if payload["record"]["objective_checks"][0]["outcome"] == "passed":
            return original(payload)
        return None

    fed.registry.submit_synthesis = selective
    try:
        w.run(task)
    finally:
        fed.registry.submit_synthesis = original


# -- reports count by reveal (§11.5.2 item 5) ----------------------------------------------

def test_a_report_counts_every_revealed_workflow(cfg):
    tasks = [number_task("rep-1"), expression_task("rep-2"), number_task("rep-3", answer="4")]
    fed = build_federation(cfg, tasks, clock=True)
    for task in tasks:
        fed.workflow.run(task)
    wf = next(w for w in fed.registry.state.workflows.values() if w.body["task_id"] == "rep-3")
    report = settlement_report(fed.registry.state)
    assert report["revealed"] == 3 and report["synthesized"] == 3
    assert report["outcomes"] == {"recomputed_exact": 4, "recomputed_identity_test": 0, "attested": 2}
    assert report["outcomes_by_comparison"] == {"sympy_equivalent": report["outcomes"]}
    assert report["identity_tests"] == 0 and report["sum_epsilon_log2"] is None
    assert report["missed_reveals"] == 0 and report["missed_syntheses"] == 0
    assert wf.checks["outcomes"]["hypothesis"]["result"]["outcome"] == "failed"


def test_checks_run_again_are_compared_with_the_settled_outcomes_too(cfg):
    """§9 item 7: checks run again differ in 0 outcomes, the record's and the state's. A settled
    outcome that differs from the rerun is reported, even where the record agrees with it."""
    tasks = [number_task("again-1"), expression_task("again-2")]
    fed = build_federation(cfg, tasks, clock=True)
    for task in tasks:
        fed.workflow.run(task)
    by_id = {t.task_id: t for t in tasks}
    assert reproduce_checks(fed.registry, by_id, allow_code_execution=False) == {"workflows": 2, "mismatches": []}
    wf = next(w for w in fed.registry.state.workflows.values() if w.body["task_id"] == "again-1")
    result = wf.checks["outcomes"]["hypothesis"]["result"]
    result["outcome"] = {"passed": "failed", "failed": "passed"}[result["outcome"]]
    mismatches = reproduce_checks(fed.registry, by_id, allow_code_execution=False)["mismatches"]
    assert [(m["workflow_id"], m["role"], m["source"]) for m in mismatches] == [(wf.workflow_id, "hypothesis",
                                                                                 "settled")]


def test_agreeing_operators_must_outnumber_those_behind_another_outcome(cfg):
    """§7.4 item 2: two operators against two is not settled; a third operator on one side settles it."""
    flow = Flow(cfg, expression_task(), attest=False, checker_operators=OPEN).contribute().reveal()
    (c1, k1), (c2, k2) = flow.checkers
    right = flow.outcomes()
    wrong = {role: {**o, "outcome": "failed"} for role, o in right.items()}
    k3, k4 = (flow.add_checker(f"checker-{i}", f"checker-operator-{i}") for i in (3, 4))
    # All four in one block (the single-validator orderer may hold several operations in one block
    # for these tests, §11.7): one at a time, the first side to reach two would settle.
    orderer = flow.reg.orderer
    for checker_id, key, outcomes in ((c1, k1, right), ("checker-3", k3, wrong), (c2, k2, right),
                                      ("checker-4", k4, wrong)):
        payload = build_attestation(flow.net, workflow_id=flow.wid, checker_id=checker_id, checker_key=key,
                                    outcomes=outcomes)
        assert orderer.submit(encode_operation(flow.net, "attestChecks", payload)).applied
    _, results = orderer.make_block()
    assert len(results) == 4 and all(r.applied for r in results)
    assert len(flow.cr["attestations"]) == 4
    assert flow.cr["outcomes_settled_at"] is None  # two against two
    flow.attest("checker-5", flow.add_checker("checker-5", "checker-operator-5"), right)
    assert flow.cr["outcomes_settled_at"] == flow.reg.height
    assert flow.cr["outcomes"]["hypothesis"]["attestations"] == 3
    assert flow.cr["outcomes"]["hypothesis"]["differing"] == 2


def test_a_settled_outcome_is_in_the_app_hash(cfg):
    """§11.5.2 item 2, §11.7 item 8: a settled outcome is state, in the app hash whether or not a
    synthesis is ever submitted. Two copies that differ only in it hash differently."""
    from dgi.orderer import StateHasher
    from dgi.registry import GENESIS_HASH

    flow = Flow(cfg, number_task()).contribute().reveal()
    machine = flow.reg.machine
    before = StateHasher.full(machine, GENESIS_HASH)
    flow.cr["outcomes"]["hypothesis"]["result"]["outcome"] = "failed"
    assert StateHasher.full(machine, GENESIS_HASH) != before


# ---------------------------------------------------------------------------
# Amendment 9: the settlement queue and the cap on comparisons per block
# ---------------------------------------------------------------------------

def cap(flow, k):
    """Set ``max_comparisons_per_block`` on the flow's state machine (a genesis parameter)."""
    machine = flow.reg.machine
    machine.params = replace(machine.params, max_comparisons_per_block=k)


def flows(cfg, tasks, **kwargs):
    """Workflows of one federation, each contributed and its answers published, none revealed."""
    fed = build_federation(cfg, tasks, clock=True)
    return [Flow(cfg, task, fed=fed, **kwargs).contribute().publish() for task in tasks]


def reveal_in_one_block(flows_in_order):
    orderer = flows_in_order[0].reg.orderer
    for flow in flows_in_order:
        assert orderer.submit(flow.reveal_operation()).applied
    _, results = orderer.make_block()
    assert len(results) == len(flows_in_order) and all(r.applied for r in results)
    return flows_in_order[0].reg.height


def test_more_comparisons_than_the_cap_run_in_queue_order_and_the_rest_settle_later(cfg, monkeypatch):
    """Amendment 9: with K = 3 and two workflows of two answers each revealed in one block, exactly
    three comparisons run at its end, in the order of the reveals in the block (not of workflow
    id); the fourth runs at the end of the next block, where that workflow settles and its
    synthesis deadline starts."""
    from dgi.verification import bounded
    a, b = flows(cfg, [number_task("num-a"), number_task("num-b")])
    cap(a, 3)
    calls = []
    real = bounded.recompute
    monkeypatch.setattr(bounded, "recompute", lambda *x, **k: calls.append(1) or real(*x, **k))
    h = reveal_in_one_block([b, a])  # b first: the queue follows the block, not the ids
    assert len(calls) == 3
    assert b.cr["outcomes_settled_at"] == h and sorted(b.cr["outcomes"]) == ["derivation", "hypothesis"]
    assert sorted(a.cr["outcomes"]) == ["derivation"] and a.cr["outcomes_settled_at"] is None
    assert a.reg.machine.state.queued() == [a.wid]
    assert a.reg.comparison_pending(a.wf)
    a.reg.advance(1)
    assert len(calls) == 4
    assert a.cr["outcomes"]["hypothesis"]["settled_at"] == h + 1 and a.cr["outcomes_settled_at"] == h + 1
    assert a.cr["synthesis_deadline"] == h + 1 + a.reg.machine._window(a.wf, "synthesis_deadline")
    assert a.reg.machine.state.queued() == []
    assert not a.reg.comparison_pending(a.wf)
    # A queued workflow settles to what it would have settled to at once.
    assert {r: o["result"] for r, o in a.cr["outcomes"].items()} == \
        {r: o["result"] for r, o in b.cr["outcomes"].items()}


def test_with_room_every_reveal_of_a_block_settles_in_it(cfg):
    """Amendment 9: under the cap the queue empties in the reveal's block, as before it."""
    a, b = flows(cfg, [number_task("num-a"), number_task("num-b")])
    cap(a, 4)
    h = reveal_in_one_block([a, b])
    assert a.cr["outcomes_settled_at"] == b.cr["outcomes_settled_at"] == h
    assert a.reg.machine.state.queued() == []


def test_an_attestation_is_refused_until_the_comparison_has_run(cfg):
    """Amendment 9: the roles left to attestation are fixed only when every comparison of the
    workflow has run. While it waits in the queue an attestation is refused; once it has run,
    checkers attest and it settles. The runner waits for the comparison before it attests."""
    (flow,) = flows(cfg, [expression_task()], attest=False)
    cap(flow, 1)
    h = reveal_in_one_block([flow])
    assert flow.cr["attest_roles"] == ["derivation"] and flow.reg.comparison_pending(flow.wf)
    (c1, k1), (c2, k2) = flow.checkers
    outcomes = {"derivation": flow.outcomes()["derivation"]}
    with pytest.raises(RegistryError, match="no compared checks to attest yet"):
        flow.attest(c1, k1, outcomes)
    flow.reg.advance(1)
    assert flow.cr["attest_roles"] == ["derivation", "hypothesis"]
    flow.attest(c1, k1)
    flow.attest(c2, k2)
    assert flow.cr["outcomes_settled_at"] > h + 1

    runner = Flow(cfg, expression_task("expr-2")).contribute()
    cap(runner, 1)
    runner.reveal()  # the runner's checkers attest once the queue has reached the workflow
    assert runner.cr["outcomes_settled_at"] is not None
    assert runner.cr["outcomes"]["hypothesis"]["settled_by"] == "attested"


def test_the_settlement_queue_is_in_the_app_hash(cfg):
    """Amendment 9: the queue is state, so the app hash covers it and a backlog is public."""
    from dgi.orderer import StateHasher
    from dgi.registry import GENESIS_HASH
    a, b = flows(cfg, [number_task("num-a"), number_task("num-b")])
    cap(a, 1)
    reveal_in_one_block([a, b])
    machine = a.reg.machine
    assert machine.state.queued() == [a.wid, b.wid]
    before = StateHasher.full(machine, GENESIS_HASH)
    q, front = machine.state.settlement_queue, machine.state.settlement_head
    q[front], q[front + 1] = q[front + 1], q[front]
    assert StateHasher.full(machine, GENESIS_HASH) != before


# The worst time per comparison measured in §24.3, in milliseconds.
WORST_COMPARISON_MS = 0.38


def fastest(block, limit_ms: float) -> float:
    """The time of the fastest of up to three blocks, each built anew; no more once one is within the limit. A pause of the
    machine makes one block slow (255 ms on a CI runner, where 40 is usual), and slower code makes all of them slow."""
    best = block()
    for _ in range(2):
        if best < limit_ms:
            break
        best = min(best, block())
    return best


def test_the_worst_block_under_the_cap_stays_within_its_budget(cfg):
    """Amendment 9: K comparisons at the worst measured time take at most a tenth of the block
    interval. Measured: a block whose queue holds more than K comparisons built to run to the step
    limit runs exactly K of them, well within the block interval."""
    import copy

    params = ConsensusParams()
    k, interval = params.max_comparisons_per_block, params.block_interval_ms
    assert k * WORST_COMPARISON_MS <= interval / 10

    def block() -> float:
        (flow,) = flows(cfg, [number_task()])
        machine = flow.reg.machine
        assert (machine.params.max_comparisons_per_block, machine.params.block_interval_ms) == (k, interval)
        reveal_in_one_block([flow])
        # Workflows that wait in the queue, two answers each, built to run to the step limit (the
        # crafted case of tests/test_bounded.py): ten more than one block's worth.
        long = json.dumps({"answer": LONG})
        queued = []
        for i in range(k // 2 + 10):
            wf = copy.deepcopy(flow.wf)
            wf.checkpoint_ids = []  # a copy owns none of the original's checkpoints (ADR 0007 §32.3 item 4)
            wf.workflow_id = f"{flow.wid}-q{i}"
            cr = wf.checks
            cr.update(outcomes={}, attest_roles=[], outcomes_settled_at=None, synthesis_deadline=None)
            for answer in cr["answers"].values():
                answer["text"] = long
            machine.state.workflows[wf.workflow_id] = wf
            machine.state.workflows_by_task[wf.body["task_hash"]].append(wf.workflow_id)
            machine.state.enqueue(wf.workflow_id)
            queued.append(wf)
        start = time.perf_counter()
        flow.reg.advance(1)
        elapsed_ms = (time.perf_counter() - start) * 1000
        compared = sum(len(wf.checks["attest_roles"]) + len(wf.checks["outcomes"]) for wf in queued)
        assert compared == k
        assert len(machine.state.queued()) == 10
        assert all(r is None for r in (wf.checks["outcomes_settled_at"] for wf in queued))
        # A quarter of the interval, not a tenth: the measured time leaves room for slower machines.
        return elapsed_ms

    elapsed_ms = fastest(block, interval / 4)
    assert elapsed_ms < interval / 4, f"{k} comparisons took {elapsed_ms:.0f} ms"


# ---------------------------------------------------------------------------
# Amendment 9, Revision 1: a workflow with no answer to compare counts as one comparison
# ---------------------------------------------------------------------------

def silent_flows(cfg, tasks, published=()):
    """Workflows of one federation, contributed, with a short answer deadline. The answers of the
    tasks in ``published`` are published; every other answer is recorded missed at its deadline,
    so those workflows are revealed with nothing to compare (§11.5.2 item 1)."""
    fed = build_federation(cfg, tasks, clock=True)
    out = []
    for task in tasks:
        flow = Flow(cfg, task, fed=fed, answer_deadline=3).contribute()
        if task.task_id in published:
            flow.publish()  # before its own deadline, which the later workflows' set-up passes
        out.append(flow)
    last = max(flow.cr["answer_deadline"] for flow in out)
    if out[0].reg.height < last:
        out[0].reg.advance(last - out[0].reg.height)
    for flow in out:
        expect = [] if flow.task.task_id in published else ["derivation", "hypothesis"]
        assert sorted(flow.cr["missed"]) == expect
    return out


def settled_at(flows_):
    return [flow.cr["outcomes_settled_at"] for flow in flows_]


def test_a_workflow_with_no_answer_to_compare_counts_as_one_comparison(cfg):
    """Revision 1: with K = 3 and five workflows revealed in one block with every answer missed,
    three settle at its end and two in the next, in reveal order. Before the revision all five
    settled at once, with no comparison counted."""
    flows_ = silent_flows(cfg, [number_task(f"num-{i}") for i in range(5)])
    cap(flows_[0], 3)
    h = reveal_in_one_block(flows_)
    assert settled_at(flows_) == [h, h, h, None, None]
    assert all(flow.cr["outcomes"] == {} for flow in flows_)
    flows_[0].reg.advance(1)
    assert settled_at(flows_) == [h, h, h, h + 1, h + 1]
    assert flows_[0].reg.machine.state.queued() == []


def test_a_backlog_of_workflows_with_nothing_to_compare_drains_at_most_k_a_block(cfg):
    """Revision 1: workflows with nothing to compare queued behind one that uses the whole budget
    are not all settled when it leaves the queue: each block settles at most K workflows,
    whatever they compare, in queue order."""
    tasks = [number_task("num-a")] + [number_task(f"num-z{i}") for i in range(6)]
    flows_ = silent_flows(cfg, tasks, published={"num-a"})
    cap(flows_[0], 2)
    h = reveal_in_one_block(flows_)
    assert settled_at(flows_) == [h] + [None] * 6  # num-a's two comparisons use the budget
    for _ in range(3):
        flows_[0].reg.advance(1)
    assert settled_at(flows_) == [h, h + 1, h + 1, h + 2, h + 2, h + 3, h + 3]
    per_block = {}
    for at in settled_at(flows_):
        per_block[at] = per_block.get(at, 0) + 1
    assert max(per_block.values()) <= 2


def test_k_workflows_with_nothing_to_compare_settle_within_the_budget(cfg):
    """Revision 1: a block whose queue holds more than K workflows with nothing to compare settles
    exactly K of them, within the time allowed for a block: a quarter of the interval, as in the test
    above (§26.2 item 5's budget of a tenth bounds K at the worst measured comparison)."""
    import copy

    params = ConsensusParams()
    k, interval = params.max_comparisons_per_block, params.block_interval_ms

    def block() -> float:
        (flow,) = silent_flows(cfg, [number_task()])
        machine = flow.reg.machine
        assert (machine.params.max_comparisons_per_block, machine.params.block_interval_ms) == (k, interval)
        reveal_in_one_block([flow])
        queued = []
        for i in range(k + 10):
            wf = copy.deepcopy(flow.wf)
            wf.checkpoint_ids = []  # a copy owns none of the original's checkpoints (ADR 0007 §32.3 item 4)
            wf.workflow_id = f"{flow.wid}-z{i}"
            wf.checks.update(outcomes_settled_at=None, synthesis_deadline=None)
            machine.state.workflows[wf.workflow_id] = wf
            machine.state.workflows_by_task[wf.body["task_hash"]].append(wf.workflow_id)
            machine.state.enqueue(wf.workflow_id)
            queued.append(wf)
        start = time.perf_counter()
        flow.reg.advance(1)
        elapsed_ms = (time.perf_counter() - start) * 1000
        assert sum(wf.checks["outcomes_settled_at"] is not None for wf in queued) == k
        assert len(machine.state.queued()) == 10
        # A quarter of the interval, not a tenth, as in the test above: the timed block also runs the
        # checks the tests turn on (DGI_CHECK_APP_HASH: the full hash and check_indexes), about half of
        # its time, and a tenth failed once on a CI runner (116 ms).
        return elapsed_ms

    elapsed_ms = fastest(block, interval / 4)
    assert elapsed_ms < interval / 4, f"{k} settlements took {elapsed_ms:.0f} ms"

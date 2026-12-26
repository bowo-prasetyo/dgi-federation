"""Commit and reveal, part 1 (ADR 0007 §7, §11.3, §11.4, §11.5.2): the commitment, the
answers, the reveal and the missed reveal. §9 item 5's first two checks, §11.7 items 5 and 6,
and §11.7 item 7's checks of answer publication. Settlement comes in part 2.

Each test runs one workflow for a task with a real check, on the single-validator orderer in
clock mode, where every operation is a block and empty blocks pass time exactly.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dgi import records, selection
from dgi.config import build_federation, load_config
from dgi.keys import KeyPair
from dgi.registry import (
    CODE_REJECTED,
    BlockContext,
    Context,
    RegistryError,
    build_missed_reveal,
    build_publish_answer,
    build_requester_registration,
    build_reveal,
    build_withdrawal_request,
    build_workflow_registration,
    checks_commitment,
    checks_of,
)
from dgi.tasks import load_tasks
from dgi.verification import check
from dgi.workflow import build_synthesis, input_contents, synthesis_from_contents

ROOT = Path(__file__).resolve().parent.parent
SALT = "5a" * 16  # 128 bits


@pytest.fixture(scope="module")
def cfg():
    return load_config(ROOT / "configs" / "pool-mock.toml")


@pytest.fixture(scope="module")
def tasks():
    return load_tasks(ROOT / "benchmarks" / "phase1-smoke.jsonl")


class Run:
    """One workflow with a real check, driven role by role."""

    def __init__(self, cfg, tasks, *, answer_deadline=6, reveal_deadline=6, register=True):
        self.fed = build_federation(cfg, tasks, clock=True)
        self.reg = self.fed.registry
        self.net = self.reg.network_id
        self.task = next(t for t in tasks if t.verifier["type"] == "sympy_equivalent")
        self.req = {**self.fed.workflow.selection.requirements(self.task.kind),
                    "answer_deadline": answer_deadline, "reveal_deadline": reveal_deadline}
        self.arts: dict[str, tuple] = {}
        self.wid = "wf-cr-1.r1000"
        if register:
            self.register()

    def registration(self, wid=None, *, task=None, salt=SALT, requester=None, commit=True):
        task = task or self.task
        requester = requester or self.fed.requester
        commitment = checks_commitment(self.net, wid or self.wid, task.task_id, checks_of(task), salt) \
            if commit else None
        return build_workflow_registration(
            self.net, workflow_id=wid or self.wid, workflow_type="x", task_id=task.task_id,
            task_hash="sha256:" + "0" * 64, requirements={**self.req, **({} if task is self.task else
                                                                       {"task_kind": task.kind})},
            comparison={k: v for k, v in task.verifier.items() if k in ("type", "variable", "answer_type",
                                                                         "choices")},
            seed_delay=1, requester_id=requester.requester_id, requester_key=requester.key,
            checks_commitment=commitment)

    def register(self):
        self.reg.register_workflow(self.registration())
        while self.reg.seed_for(self.wid) is None:
            self.reg.append_beacon(self.reg.network_id)
        self.reg.record_role_assignment(self.reg.prepare_role_assignment(self.wid))

    @property
    def wf(self):
        return self.reg.workflow(self.wid)

    @property
    def cr(self):
        return self.wf.checks

    def holder(self, role):
        return self.wf.holder(role)["node_id"]

    def solve(self, role):
        art = self.fed.workflow._contribute(self.wid, role, "solve", {
            "task_id": self.task.task_id, "sequence": selection.ROLES.index(role) + 1,
            "artifact_type": "hypothesis" if role == "hypothesis" else "independent_derivation"})
        self.arts[role] = art

    def review(self):
        hyp = self.arts["hypothesis"]
        self.arts["review"] = self.fed.workflow._contribute(self.wid, "review", "review", {
            "task_id": self.task.task_id, "sequence": 3, "artifact": hyp[0].to_dict(), "parent": hyp[1]})

    def contribute_all(self):
        self.solve("hypothesis")
        self.solve("derivation")
        self.review()

    def withdraw(self, role):
        """The holder replies without an answer: a liveness event; the next node takes the role."""
        node = self.holder(role)
        request = build_withdrawal_request(self.net, workflow_id=self.wid, role=role, node_id=node,
                                           reason="no_answer", signer_kind="node", signer_id=node,
                                           key=self.fed.nodes[node].key)
        self.reg.record_withdrawal(self.reg.prepare_withdrawal(request))

    def text(self, role):
        return self.fed.store.get(self.arts[role][0].content_hash).decode("utf-8")

    def publish(self, role, text=None):
        return self.reg.publish_answer(build_publish_answer(self.net, workflow_id=self.wid, role=role,
                                                            text=self.text(role) if text is None else text))

    def reveal(self, answers=(), *, checks=None, salt=SALT):
        return self.reg.reveal_checks(build_reveal(
            self.net, workflow_id=self.wid, checks=checks_of(self.task) if checks is None else checks, salt=salt,
            answers={role: self.text(role) for role in answers}))

    def missed_reveal(self):
        return self.reg.record_missed_reveal(build_missed_reveal(self.net, workflow_id=self.wid))

    def until(self, height):
        """Empty blocks until the next block is at ``height``."""
        if self.reg.height + 1 < height:
            self.reg.advance(height - 1 - self.reg.height)
        assert self.reg.height + 1 == height

    def withheld(self, role):
        node = self.cr["answer_roles"][role]["node_id"]
        return self.reg.state.records["liveness"][node].get(records.WITHHELD_ANSWER, 0)


# -- §9 item 5 and §11.7 item 5: the reveal waits ---------------------------------------------

def test_the_reveal_waits_for_a_replacement_solver(cfg, tasks):
    run = Run(cfg, tasks)
    run.solve("hypothesis")
    run.withdraw("derivation")  # its replacement now holds an open solving role
    run.review()
    with pytest.raises(RegistryError, match="still open"):
        run.reveal(["hypothesis"])
    run.solve("derivation")  # the replacement contributes
    run.reveal(["hypothesis", "derivation"])
    assert run.cr["revealed"]["height"] == run.reg.height


def test_the_reveal_waits_for_the_review_and_a_replacement_reviewer(cfg, tasks):
    run = Run(cfg, tasks)
    run.solve("hypothesis")
    run.solve("derivation")
    with pytest.raises(RegistryError, match="the review included"):
        run.reveal(["hypothesis", "derivation"])
    run.withdraw("review")  # a replacement reviewer now holds the review
    with pytest.raises(RegistryError, match="the review included"):
        run.reveal(["hypothesis", "derivation"])
    run.review()
    run.reveal(["hypothesis", "derivation"])


def test_answers_are_published_only_once_no_role_is_open(cfg, tasks):
    run = Run(cfg, tasks)
    run.solve("hypothesis")
    run.solve("derivation")
    with pytest.raises(RegistryError, match="still open"):
        run.publish("hypothesis")
    run.review()
    run.publish("hypothesis")


# -- §9 item 5: a reveal that does not match the commitment ----------------------------------

def test_a_reveal_that_does_not_match_the_commitment_is_refused(cfg, tasks):
    run = Run(cfg, tasks)
    run.contribute_all()
    wrong = {**checks_of(run.task), "expression": "0"}
    with pytest.raises(RegistryError, match="do not match"):
        run.reveal(["hypothesis", "derivation"], checks=wrong)
    with pytest.raises(RegistryError, match="do not match"):
        run.reveal(["hypothesis", "derivation"], salt="6b" * 16)
    run.reveal(["hypothesis", "derivation"])
    with pytest.raises(RegistryError, match="already revealed"):
        run.reveal()


def test_a_salt_shorter_than_128_bits_is_refused(cfg, tasks):
    """A check on mistakes, not on entropy (§11.5.1 item 6): the commitment is right, the salt short."""
    run = Run(cfg, tasks, register=False)
    short = "5a" * 15
    run.reg.register_workflow(run.registration(salt=short))
    run.reg.append_beacon(run.net)
    run.reg.record_role_assignment(run.reg.prepare_role_assignment(run.wid))
    run.contribute_all()
    with pytest.raises(RegistryError, match="at least 128 bits"):
        run.reveal(["hypothesis", "derivation"], salt=short)


def test_a_registration_for_a_task_with_a_real_check_carries_a_commitment_and_only_then(cfg, tasks):
    run = Run(cfg, tasks, register=False)
    with pytest.raises(RegistryError, match="checks_commitment"):
        run.reg.register_workflow(run.registration(commit=False))
    general = next(t for t in tasks if t.verifier["type"] == "none")
    payload = run.registration("wf-cr-none.r1000", task=general, commit=False)
    payload["body"]["checks_commitment"] = "sha256:" + "0" * 64
    payload["requester_signature"] = run.fed.requester.key.sign(run.net, "registerWorkflow", payload["body"])
    with pytest.raises(RegistryError, match="commits to no checks"):
        run.reg.register_workflow(payload)
    run.reg.register_workflow(run.registration("wf-cr-none.r1000", task=general, commit=False))
    assert run.reg.workflow("wf-cr-none.r1000").checks is None


# -- §11.7 item 6: requesters and missed reveals ---------------------------------------------

def test_a_requester_no_operator_registered_may_register_only_work_without_a_check(cfg, tasks):
    from dgi.workflow import Requester

    run = Run(cfg, tasks, register=False)
    stranger = Requester("requester-stranger", KeyPair.from_seed(b"stranger".ljust(32, b"\0")), run.fed.bus, run.net,
                         lambda: 0)
    with pytest.raises(RegistryError, match="not registered by an operator"):
        run.reg.register_workflow(run.registration(requester=stranger))
    general = next(t for t in tasks if t.verifier["type"] == "none")
    run.reg.register_workflow(run.registration("wf-cr-none.r1000", task=general, requester=stranger, commit=False))
    operator = cfg.nodes[1].spec.operator_id
    op_key = KeyPair.from_seed(b"wrong".ljust(32, b"\0"))
    with pytest.raises(RegistryError, match="invalid operator signature"):
        run.reg.register_requester(build_requester_registration(
            run.net, requester_id=stranger.requester_id, requester_key=stranger.key, operator_id=operator,
            operator_key=op_key))


def unsettled_record(run, inputs):
    """The record the runner would compute running the checks itself: with no reveal nothing is
    settled, so ``compute_synthesis`` has no outcomes to use."""
    content = {role: json.loads(text) for role, text in input_contents(run.fed.store, inputs).items()}
    found = {role: check(run.task, content[role]["answer"], allow_code_execution=False)
             for role in ("hypothesis", "derivation")}
    return synthesis_from_contents(run.reg, run.wf, run.task, content, found["hypothesis"], found["derivation"])


def test_missed_reveal_before_the_deadline_is_refused_and_after_it_ends_the_workflow(cfg, tasks):
    run = Run(cfg, tasks)
    run.contribute_all()
    run.publish("hypothesis")
    run.publish("derivation")  # every answer published below the deadline: settled here
    assert run.cr["settled_at"] == run.reg.height
    deadline = run.cr["reveal_deadline"]
    assert deadline == run.cr["settled_at"] + 6
    operator = run.reg.state.requester_operators[run.fed.requester.requester_id]
    run.until(deadline - 1)
    with pytest.raises(RegistryError, match="has not passed"):
        run.missed_reveal()  # in the block below the deadline
    if run.reg.height + 1 < deadline:
        run.until(deadline)
    assert run.reg.state.reveal_records.get(operator, {}).get("due", 0) == 0
    run.missed_reveal()  # at the deadline: applied
    assert run.cr["missed_reveal"]
    assert run.reg.state.reveal_records[operator] == {"due": 1, "missed": 1}
    with pytest.raises(RegistryError, match="missed its reveal"):
        run.reveal()
    inputs = {role: {"checkpoint_id": cp, "content_hash": art.content_hash} for role, (art, cp) in run.arts.items()}
    record = unsettled_record(run, inputs)
    with pytest.raises(RegistryError, match="missed its reveal"):
        run.reg.submit_synthesis(build_synthesis(run.net, run.wid, inputs, record, {"software_hash": "x",
                                                                                     "dependencies": {}},
                                                 input_contents(run.fed.store, inputs)))


def test_an_operator_over_the_missed_reveal_gate_registers_checked_work_one_at_a_time(cfg, tasks):
    run = Run(cfg, tasks, register=False)
    operator = run.reg.state.requester_operators[run.fed.requester.requester_id]
    records_ = run.reg.machine.state.reveal_records
    records_[operator] = {"due": 20, "missed": 3}  # 15%: over the gate
    run.reg.register_workflow(run.registration("wf-cr-0.r1000"))
    with pytest.raises(RegistryError, match="3 of 20 reveals missed.*one such workflow at a time"):
        run.reg.register_workflow(run.registration())
    general = next(t for t in tasks if t.verifier["type"] == "none")
    run.reg.register_workflow(run.registration("wf-cr-none.r1000", task=general, commit=False))  # unchecked: allowed
    records_[operator] = {"due": 20, "missed": 2}  # 10%: at the gate, not over it
    run.reg.register_workflow(run.registration())
    records_[operator] = {"due": 19, "missed": 19}  # below 20 workflows past their deadline: no gate
    run.reg.register_workflow(run.registration("wf-cr-2.r1000"))


@pytest.mark.parametrize("checked_before", [True, False])
def test_the_gate_reads_what_the_block_counted_first(cfg, tasks, checked_before):
    """The start of a block counts the reveal deadlines that pass in it, which can close the gate. A
    validator that validated a registration before that block kept the result, and one that had not made
    another: two states for one block (ADR 0005 §7.3). Now both put it on probation (§44)."""
    run = Run(cfg, tasks)
    run.contribute_all()
    run.publish("hypothesis")
    run.publish("derivation")
    deadline = run.cr["reveal_deadline"]
    run.reveal()
    run.until(deadline)
    machine = run.reg.machine
    assert machine.state.height == deadline - 1 and str(deadline) in machine.state.schedule
    operator = run.reg.state.requester_operators[run.fed.requester.requester_id]
    machine.state.reveal_records[operator] = {"due": 19, "missed": 3}  # one more due, and the gate closes
    payload = run.registration("wf-cr-2.r1000")
    if checked_before:
        assert machine.check("registerWorkflow", payload).applied
    block = BlockContext(deadline, machine.network_id, "sha256:" + "0" * 64, 0)
    machine.begin_block(block)
    result = machine.apply("registerWorkflow", payload, Context(block, 0))
    assert result.applied
    assert machine.state.reveal_records[operator] == {"due": 20, "missed": 3, "probation": "wf-cr-2.r1000"}


def test_an_operator_shut_out_by_the_missed_reveal_gate_earns_its_way_back(cfg, tasks):
    """ADR 0007 §44, with real workflows only: 17 revealed and 3 missed close the gate, and with nothing
    outstanding the operator still reaches a tenth again, one workflow at a time."""
    run = Run(cfg, tasks, register=False)
    operator = run.reg.state.requester_operators[run.fed.requester.requester_id]
    n = 0

    def one(reveal):
        nonlocal n
        n += 1
        run.wid, run.arts = f"wf-cr-{n}.r1000", {}
        run.register()
        run.contribute_all()
        run.publish("hypothesis")
        run.publish("derivation")
        if reveal:
            run.reveal()
        while run.reg.height < run.cr["reveal_deadline"]:
            run.reg.advance()

    def refused():
        with pytest.raises(RegistryError, match="one such workflow at a time"):
            run.reg.register_workflow(run.registration("wf-cr-second.r1000"))

    def tally():
        rec = run.reg.state.reveal_records[operator]
        return rec["due"], rec["missed"]
    for i in range(20):
        one(reveal=i >= 3)
        if i < 3:
            run.missed_reveal()
    assert tally() == (20, 3)
    one(reveal=False)  # on probation, and it misses again: it holds the place until that is recorded
    assert tally() == (21, 3)
    refused()
    run.missed_reveal()
    assert tally() == (21, 4)
    while tally()[0] < 40:
        run.wid, run.arts, n = f"wf-cr-{n + 1}.r1000", {}, n + 1
        run.register()
        refused()  # in the state from its registration to its reveal
        run.contribute_all()
        refused()
        run.publish("hypothesis")
        run.publish("derivation")
        refused()
        run.reveal()
        while run.reg.height < run.cr["reveal_deadline"]:
            run.reg.advance()
    assert tally() == (40, 4)  # a tenth: the gate is open, for several at once
    for wid in ("wf-cr-a.r1000", "wf-cr-b.r1000"):
        run.reg.register_workflow(run.registration(wid))
    run.reg.verify_log()


# -- §11.7 item 7: answer publication ---------------------------------------------------------

def test_the_state_machine_records_a_missed_answer_at_the_deadline_with_no_operation(cfg, tasks):
    run = Run(cfg, tasks)
    run.contribute_all()
    assert run.cr["closed_at"] == run.reg.height
    deadline = run.cr["answer_deadline"]
    run.publish("hypothesis")
    run.until(deadline)
    with pytest.raises(RegistryError, match="too late"):
        run.publish("derivation")  # for the block at the deadline: refused by CheckTx
    assert run.cr["missed"] == []  # no block at the deadline yet
    run.reg.advance(1)  # the block at the deadline, empty
    assert run.reg.height == deadline and run.cr["missed"] == ["derivation"]
    with pytest.raises(RegistryError, match="no answer pending"):
        run.publish("derivation")
    assert run.withheld("derivation") == 1 and run.withheld("hypothesis") == 0
    assert run.cr["settled_at"] == deadline  # not every answer was published: the deadline itself
    entry = run.reg.state.records["liveness"][run.cr["answer_roles"]["derivation"]["node_id"]]
    assert selection.liveness_rate({"liveness_records": entry})[0] >= 1  # the liveness gate counts it


def test_a_missed_answer_is_recorded_even_if_no_block_is_made_at_the_deadline(cfg, tasks):
    """Empty blocks record it too: whether an answer was missed depends only on the height."""
    run = Run(cfg, tasks)
    run.contribute_all()
    deadline = run.cr["answer_deadline"]
    run.reg.advance(deadline + 2 - run.reg.height)
    assert run.cr["missed"] == ["derivation", "hypothesis"]
    run.reg.verify_log()


def test_a_reveal_after_the_deadline_cannot_carry_an_answer_and_one_before_it_publishes(cfg, tasks):
    late = Run(cfg, tasks)
    late.contribute_all()
    late.publish("hypothesis")
    late.until(late.cr["answer_deadline"])
    with pytest.raises(RegistryError, match="answer deadline of workflow wf-cr-1.r1000 was"):
        late.reveal(["derivation"])  # for the block at the deadline: refused by CheckTx
    late.reg.advance(1)
    with pytest.raises(RegistryError, match="recorded missed"):
        late.reveal(["derivation"])
    assert late.withheld("derivation") == 1
    late.reveal()  # with the missed answer, and no text for it: accepted (§7.1 item 2)
    assert late.cr["missed"] == ["derivation"]

    early = Run(cfg, tasks)
    early.contribute_all()
    early.publish("hypothesis")
    early.reveal(["derivation"])  # below the deadline: carrying it is publishing it
    assert early.cr["answers"]["derivation"]["height"] == early.reg.height
    early.reg.advance(early.cr["answer_deadline"] + 1 - early.reg.height)
    assert early.cr["missed"] == [] and early.withheld("derivation") == 0  # not charged


def test_the_requester_is_not_charged_while_answers_are_pending(cfg, tasks):
    """The reveal deadline counts from the settlement height: with every answer missed and nobody
    acting, it starts at the answer deadline, and missedReveal applies on schedule."""
    run = Run(cfg, tasks)
    run.contribute_all()
    answer_deadline = run.cr["answer_deadline"]
    with pytest.raises(RegistryError, match="has not passed"):
        run.missed_reveal()
    run.reg.advance(answer_deadline - run.reg.height)
    assert run.cr["settled_at"] == answer_deadline
    assert run.cr["reveal_deadline"] == answer_deadline + 6
    with pytest.raises(RegistryError, match="has not passed"):
        run.missed_reveal()
    run.until(answer_deadline + 6)
    run.missed_reveal()


def test_a_node_whose_answer_the_requester_leaves_out_publishes_it_itself(cfg, tasks):
    run = Run(cfg, tasks)
    run.contribute_all()
    run.publish("derivation")
    with pytest.raises(RegistryError, match="lacks the answers of \\['hypothesis'\\]"):
        run.reveal()
    run.publish("hypothesis")  # anyone holding the text may: the payload names no submitter
    run.reveal()
    run.reg.advance(run.cr["answer_deadline"] + 1 - run.reg.height)
    assert run.cr["missed"] == [] and run.withheld("hypothesis") == 0


def test_a_publication_that_does_not_match_its_checkpoint_is_refused_and_a_copy_is_one_operation(cfg, tasks):
    run = Run(cfg, tasks)
    run.contribute_all()
    with pytest.raises(RegistryError, match="not the one its node signed"):
        run.publish("hypothesis", text=json.dumps({"answer": "something else"}))
    payload = build_publish_answer(run.net, workflow_id=run.wid, role="hypothesis", text=run.text("hypothesis"))
    assert run.reg.submit("publishAnswer", payload).applied
    # A copy in a later block is refused by the pending answer it used up (Amendment 13); a copy in
    # the same block is a duplicate (tests/test_replay_protection.py).
    again = run.reg.submit("publishAnswer", payload)
    assert again.code == CODE_REJECTED and "no answer pending" in again.log


def test_answers_owed_count_toward_the_cap_from_their_contribution_and_the_count_never_rises(cfg, tasks):
    run = Run(cfg, tasks)
    machine = run.reg.machine
    counts = [machine.open_role_count()]
    run.solve("hypothesis")
    counts.append(machine.open_role_count())
    run.solve("derivation")
    counts.append(machine.open_role_count())
    run.review()  # the review closes; the two answers turn answer-pending
    counts.append(machine.open_role_count())
    run.publish("hypothesis")
    counts.append(machine.open_role_count())
    run.publish("derivation")
    counts.append(machine.open_role_count())
    assert counts == [3, 3, 3, 2, 1, 0]
    # The answer-pending roles have deadlines, under their own keys, until published.
    other = Run(cfg, tasks)
    other.contribute_all()
    roles = other.reg.machine.roles_with_deadline(other.reg.height + 1)
    assert sorted(roles.values()) == [other.cr["answer_deadline"] - 1] * 2

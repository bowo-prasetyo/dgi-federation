"""A third solver that cannot read the answers before it gives its own (ADR 0005 Amendment 1, §6.6).

The requester claims, signed, that the answers agree; the synthesis, sent once the third solver's role
has ended, proves it. Check 9 is in the build record (§7), and check 10 in ``test_cometbft_workflow``.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from dgi import selection
from dgi.canonical import canonical_bytes, content_hash
from dgi.config import build_federation, load_config
from dgi.keys import KeyPair
from dgi.orderer import Application, Block, BlockStore, encode_operation
from dgi.providers import ModelProvider
from dgi.registry import (
    CODE_APPLIED,
    CODE_REJECTED,
    BlockContext,
    Context,
    RegistryError,
    build_agreement_claim,
    build_missed_deadline,
)
from dgi.snapshot import make_snapshot
from dgi.tasks import load_tasks
from dgi.workflow import build_synthesis, compute_synthesis, input_contents

ROOT = Path(__file__).resolve().parent.parent
THIRD = selection.CORROBORATION


class Stop(Exception):
    pass


class Table(ModelProvider):
    """Answers from a table; its review gives its own answer, as the real prompt asks."""

    def __init__(self, model_id, answers, verdict="accept"):
        self.model_id, self.answers, self.verdict, self.shown = model_id, answers, verdict, []

    def solve(self, task, *, sample=0):
        return {"answer": self.answers[task.task_id], "rationale": "r"}

    def review(self, task, hypothesis):
        self.shown.append(hypothesis)
        return {"verdict": self.verdict, "concerns": [], "own_answer": ""}


@pytest.fixture(scope="module")
def nocheck():
    return load_tasks(ROOT / "benchmarks" / "nocheck-confirm.jsonl")[:30]


def federation(tasks, answer_of=None, *, verdict="accept", **sel):
    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    cfg = replace(cfg, selection=replace(cfg.selection, **{"acceptance": "high_stakes", "deadline": 5, **sel}))
    providers = None if answer_of is None else {
        c.spec.node_id: Table(c.spec.model.model_id, {t.task_id: answer_of(i, t) for t in tasks}, verdict)
        for i, c in enumerate(cfg.nodes)}
    return build_federation(cfg, tasks, providers=providers)


def right(_, task):
    return task.reference["accepted_answers"][0]


def different(i, _):
    return str(1000 + i)


class Flow:
    """One workflow whose three roles have contributed, driven by hand from there."""

    def __init__(self, fed, task):
        self.fed, self.task, self.reg = fed, task, fed.registry

        def stop(*_):
            raise Stop
        self.reg.assign_corroboration = self.reg.submit_synthesis = stop
        try:
            fed.workflow.run(task)
        except Stop:
            pass
        finally:
            del self.reg.assign_corroboration, self.reg.submit_synthesis
        self.wid = next(reversed(self.reg.state.workflows))
        self.key = fed.requester.key

    @property
    def wf(self):
        return self.reg.workflow(self.wid)

    @property
    def tally(self):
        return self.reg.state.claim_records.get(self.reg.state.requester_operators[self.fed.requester.requester_id])

    def claim(self, key=None, wid=None):
        return build_agreement_claim(self.reg.network_id, workflow_id=wid or self.wid, requester_key=key or self.key)

    def draw(self):
        self.reg.assign_corroboration(self.reg.prepare_corroboration(self.wid, self.claim()["signature"]))
        return self.wf.holder(THIRD)["node_id"]

    def third(self, answer="x"):
        """The third solver's checkpoint, signed and not recorded."""
        node = self.fed.nodes[self.wf.holder(THIRD)["node_id"]]
        gid = self.reg.active_grant(self.wf, THIRD, node.node_id)
        content = {"task_id": self.task.task_id, "answer": answer, "rationale": "", "error": None,
                   "served_model": node.spec.model.model_id}
        return node.produce(workflow_id=self.wid, artifact_type="corroboration", content=content, sequence=4,
                            parents=[], role=THIRD, grant_id=gid)

    def synthesis(self, third=None):
        inputs = {}
        for cp_id in self.wf.checkpoint_ids:
            cp = self.reg.state.checkpoints[cp_id]
            inputs[cp["participants"][0]["role"]] = {"checkpoint_id": cp_id,
                                                     "content_hash": cp["artifact"]["content_hash"]}
        if third is not None:
            inputs[THIRD] = {"checkpoint_id": third.checkpoint["checkpoint_id"],
                             "content_hash": third.artifact.content_hash}
        store = self.fed.store
        record = compute_synthesis(self.reg, store, self.task, self.wid, inputs, allow_code_execution=False)
        return build_synthesis(self.reg.network_id, self.wid, inputs, record,
                               self.fed.workflow.checker_environment, input_contents(store, inputs))

    def until(self, height):
        while self.reg.height < height:
            self.reg.append_beacon(self.reg.network_id)

    def give_up(self):
        """Every third solver drawn is silent: the role moves on until no node is left."""
        silent = []
        while (holder := self.wf.holder(THIRD)) is not None:
            node_id = holder["node_id"]
            silent.append(node_id)
            self.until(self.reg.role_deadline(self.wf, THIRD, node_id))
            self.reg.record_withdrawal(self.reg.prepare_withdrawal(build_missed_deadline(
                self.reg.network_id, workflow_id=self.wid, role=THIRD, node_id=node_id)))
        return silent

    def missed(self, node_ids):
        events = self.reg.state.records.get("liveness", {})
        return [events.get(n, {}).get("missed_deadline", 0) for n in node_ids]


# -- 1 and 2: the answers are hidden ----------------------------------------------------------

@pytest.fixture(scope="module")
def real_run(nocheck):
    """The mock pool under ``high_stakes``, its reviews shaped as the real prompt's: with an own answer."""
    from dgi.providers.mock import MockProvider

    real = MockProvider.review

    def review(self, task, hypothesis):
        return {**real(self, task, hypothesis), "own_answer": self.solve(task)["answer"] or ""}
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(MockProvider, "review", review)
        fed = federation(nocheck)
        results = [(t, fed.workflow.run(t)) for t in nocheck]
    return fed, results


def _by_role(fed, wid):
    return {cp["participants"][0]["role"]: cp for cp in fed.registry.state.checkpoints.values()
            if cp["workflow"]["workflow_id"] == wid}


def test_no_content_is_on_the_ledger_before_the_third_solver_answers(real_run):
    fed, _ = real_run
    published, open_, answered = "", {}, 0
    for record in fed.registry.orderer.engine.records():
        for tx in record["txs"]:
            op = json.loads(tx)
            p = op["payload"]
            if op["operation"] == "assignCorroboration":
                assert set(p) >= {"network_id", "workflow_id", "signature"} and "contents" not in p
                open_[p["workflow_id"]] = None
            if op["operation"] == "recordCheckpoint" and p["participants"][0]["role"] == THIRD:
                wid = p["workflow"]["workflow_id"]
                del open_[wid]
                answered += 1
                for role in selection.ROLES:
                    text = fed.store.get(_by_role(fed, wid)[role]["artifact"]["content_hash"]).decode()
                    # As itself, or inside another JSON text; and its blind, which would reveal it.
                    assert text not in published and json.dumps(text)[1:-1] not in published
                    assert json.loads(text)["blind"] not in published
            published += tx
    assert answered >= 5 and not open_


@pytest.mark.parametrize("knows_the_blind", [False, True])
def test_guessing_recovers_nothing_without_the_blind(real_run, knows_the_blind):
    """The attack of §6.1: hash every likely content and compare with the ledger. The attacker is given
    every field but the answers and the blind. With the blind it works, so the attack itself is sound."""
    fed, results = real_run
    tried = recovered = 0
    for _, r in results:
        if fed.registry.workflow(r.workflow_id).corroboration is None:
            continue
        for role in selection.ROLES:
            want = _by_role(fed, r.workflow_id)[role]["artifact"]["content_hash"]
            content = json.loads(fed.store.get(want))
            assert len(content["blind"]) == 64 and int(content["blind"], 16) >= 0
            field = "own_answer" if role == "review" else "answer"
            if not knows_the_blind:
                del content["blind"]
            tried += 1
            recovered += any(content_hash(canonical_bytes({**content, field: str(y)})) == want
                             for y in [content[field], *range(1000, 2101)])
    assert tried >= 15
    assert recovered == (tried if knows_the_blind else 0)


def test_blinds_differ_and_a_run_gives_the_same_ones_again(nocheck):
    def blinds():
        fed = federation(nocheck[:2], right)
        for t in nocheck[:2]:
            fed.workflow.run(t)
        return [json.loads(fed.store.get(cp["artifact"]["content_hash"]))["blind"]
                for cp in fed.registry.state.checkpoints.values()]
    first = blinds()
    assert len(set(first)) == len(first) == 8 and blinds() == first


def test_no_prompt_carries_the_blind(nocheck):
    fed = federation(nocheck[:1], right)
    fed.workflow.run(nocheck[0])
    shown = [h for n in fed.nodes.values() for h in n.provider.shown]
    assert len(shown) == 1 and "answer" in shown[0] and "blind" not in shown[0]


# -- 3: only the requester can ask ------------------------------------------------------------

def test_only_the_requester_can_ask_and_once(nocheck):
    f = Flow(federation(nocheck[:2], right), nocheck[0])
    other = Flow(f.fed, nocheck[1])
    node_key = next(iter(f.fed.nodes.values())).key
    for signature in ("", f.claim(KeyPair.generate())["signature"], f.claim(node_key)["signature"],
                      f.claim(wid=other.wid)["signature"]):
        with pytest.raises(RegistryError, match="invalid signature"):
            f.reg.assign_corroboration({**f.claim(), "signature": signature})
    assert f.tally is None
    f.draw()
    with pytest.raises(RegistryError, match="already"):
        f.reg.assign_corroboration(f.claim())
    assert f.tally == {"made": 1, "bad": 0}


def test_a_draw_where_the_solvers_are_not_independent_is_refused(nocheck, monkeypatch):
    """What the registry can see, it checks at the draw (§7): the claim is then only about the contents."""
    f = Flow(federation(nocheck[:1], right), nocheck[0])
    monkeypatch.setitem(f.wf.independence["solvers"], "established", False)  # as it was when the last role closed
    with pytest.raises(RegistryError, match="not established as independent"):
        f.reg.assign_corroboration(f.claim())
    monkeypatch.undo()
    f.wf.weakened = ["x"]
    with pytest.raises(RegistryError, match="not established as independent"):
        f.reg.assign_corroboration(f.claim())


@pytest.mark.parametrize("before", [True, False])
def test_a_true_claim_stays_true_when_a_solver_changes_its_lineage(nocheck, monkeypatch, before):
    """A solver's operator cannot make the requester's claim false by updating its node after the draw. Once the
    third solver has answered, the update changes the status no more either (ADR 0014 §3.1 item 4)."""
    from dgi import diversity

    f = Flow(federation(nocheck[:1], right), nocheck[0])
    f.draw()
    third = f.third(right(0, nocheck[0]))

    def update():
        monkeypatch.setattr(diversity, "independence",
                            lambda pair: {"established": False, "a": "a", "b": "b", "reasons": ["same model family"]})
    if before:
        update()
    f.reg.record_checkpoint(third.checkpoint)
    if not before:
        update()
    payload = f.synthesis(third)
    assert payload["record"]["status"] == ("inconclusive" if before else "agreed")
    f.reg.submit_synthesis(payload)
    assert f.wf.claim["outcome"] == "proved" and f.tally == {"made": 1, "bad": 0}
    assert (f.wf.syntheses[0]["record"]["accepted_answer"] is None) == before


# -- 4: a forced draw charges no node ---------------------------------------------------------

def test_a_false_claim_charges_the_requester_and_no_node(nocheck):
    f = Flow(federation(nocheck[:1], different), nocheck[0])
    f.draw()  # the registry cannot see that they differ; and the requester never asks the node
    silent = f.give_up()
    assert silent and f.missed(silent) == [0] * len(silent) and f.tally == {"made": 1, "bad": 0}
    f.reg.submit_synthesis(f.synthesis())
    assert f.wf.claim["outcome"] == "false" and f.missed(silent) == [0] * len(silent)
    assert f.tally == {"made": 1, "bad": 1}
    f.reg.verify_log()


@pytest.mark.parametrize("answer", [5, None, ["x"]])
def test_a_third_solver_that_signs_no_answer_disproves_nothing(nocheck, answer):
    """Its answer is not text, or missing: it did not agree. The synthesis can still be recorded, so the claim is proved
    (ADR 0007 §47). Before, every synthesis was refused, and the requester was charged with a claim it could not prove."""
    flow = Flow(federation(nocheck[:1], right), nocheck[0])
    flow.draw()
    third = flow.third(answer)
    flow.reg.record_checkpoint(third.checkpoint)
    flow.reg.submit_synthesis(flow.synthesis(third))
    record = flow.wf.syntheses[0]["record"]
    assert record["corroboration"] == {"answer": None, "agrees": False} and record["accepted_answer"] is None
    assert flow.wf.claim["outcome"] == "proved" and flow.tally == {"made": 1, "bad": 0}


def test_a_claim_never_proved_charges_the_requester_and_no_node(nocheck):
    f = Flow(federation(nocheck[:1], right), nocheck[0])
    f.draw()
    silent = f.give_up()
    f.until(f.wf.claim["deadline"])
    assert f.wf.claim["outcome"] == "unproved" and f.missed(silent) == [0] * len(silent)
    assert f.tally == {"made": 1, "bad": 1}
    f.reg.verify_log()


def test_a_proved_claim_charges_each_silent_node_once(nocheck):
    f = Flow(federation(nocheck[:1], right), nocheck[0])
    f.draw()
    silent = f.give_up()
    assert f.missed(silent) == [0] * len(silent)
    f.reg.submit_synthesis(f.synthesis())
    assert f.wf.claim["outcome"] == "proved" and f.missed(silent) == [1] * len(silent)
    assert f.tally == {"made": 1, "bad": 0}


def test_a_rejected_answer_makes_the_claim_false(nocheck):
    f = Flow(federation(nocheck[:1], right, verdict="reject"), nocheck[0])
    f.draw()
    third = f.third(right(0, nocheck[0]))
    f.reg.record_checkpoint(third.checkpoint)
    payload = f.synthesis(third)
    f.reg.submit_synthesis(payload)
    assert payload["record"]["status"] == "disputed" and f.wf.claim["outcome"] == "false"


# -- 5: no synthesis while the role is open ---------------------------------------------------

def _replica(fed):
    net = fed.registry.network_id
    app = Application(net, BlockStore(None, net, "application"), None)
    for record in fed.registry.orderer.engine.records():
        app.finalize_block(Block.from_dict(record))
        app.commit()
    assert app.info() == fed.registry.orderer.app.info()
    return app


def _block(app, txs):
    height, app_hash = app.info()
    block = Block(chain_id=app.network_id, height=height + 1, last_block_hash=app.last_block_hash,
                  last_app_hash=app_hash, last_commit_round=0, txs=tuple(txs))
    assert app.process_proposal(block)
    results, _ = app.finalize_block(block)
    app.commit()
    return results


def test_a_synthesis_waits_for_the_third_solver_in_the_same_block_too(nocheck):
    f = Flow(federation(nocheck[:1], right), nocheck[0])
    f.draw()
    third = f.third(right(0, nocheck[0]))
    early, late = f.synthesis(), f.synthesis(third)
    with pytest.raises(RegistryError, match="may still answer"):
        f.reg.submit_synthesis(early)
    checkpoint, early, late = (encode_operation(f.reg.network_id, op, p) for op, p in (
        ("recordCheckpoint", third.checkpoint), ("recordSynthesis", early), ("recordSynthesis", late)))
    app = _replica(f.fed)
    assert [r.code for r in _block(app, [early, checkpoint, late])] == [CODE_REJECTED, CODE_APPLIED, CODE_APPLIED]
    wf = app.machine.state.workflows[f.wid]
    assert wf.syntheses[0]["record"]["accepted_answer"] == right(0, nocheck[0]) and wf.claim["outcome"] == "proved"


# -- 6: the deadline ends the workflow --------------------------------------------------------

@pytest.mark.parametrize("window", [None, 4])
@pytest.mark.parametrize("how", ["answered", "silent", "nobody_closes_it"])
def test_the_deadline_ends_the_workflow_with_no_operation(nocheck, how, window):
    f = Flow(federation(nocheck[:1], right), nocheck[0])
    if window is not None:  # the workflow's own window, in place of its role deadline (ADR 0007 §11.5.2)
        f.wf.body["requirements"]["synthesis_deadline"] = window
    node = f.draw()
    if how == "answered":
        third = f.third()
        f.reg.record_checkpoint(third.checkpoint)
        ended, payload = f.reg.height, f.synthesis(third)
    elif how == "silent":
        f.give_up()
        ended, payload = f.reg.height, f.synthesis()
    else:
        ended, payload = f.reg.role_deadline(f.wf, THIRD, node), None
    deadline = f.wf.claim["deadline"]
    assert deadline == ended + (window or 5)
    f.until(deadline - 1)
    assert f.wf.claim["outcome"] is None and f.wf.ended_at is None
    if payload is not None:  # for the block at the deadline: refused by CheckTx already
        refused = f.reg.machine.check("recordSynthesis", payload)
        assert refused.code == CODE_REJECTED and "not proved by height" in refused.log
    f.until(deadline)
    assert f.wf.claim["outcome"] == "unproved" and f.wf.ended_at == deadline and f.tally["bad"] == 1
    assert not f.wf.syntheses and "active" not in f.wf.grant_status.values()
    if payload is not None:
        with pytest.raises(RegistryError, match="ended with no status"):
            f.reg.submit_synthesis(payload)
    if window is None:
        _replica(f.fed)  # the same app hash from the blocks alone
        f.reg.verify_log()
    machine = f.reg.machine
    machine.params = replace(machine.params, workflow_retention=0)
    f.until(max(deadline, f.wf.body["register_by"]) + 1)
    assert f.wid not in machine.state.workflows and f.wid in machine.archive


def test_a_proved_claim_is_not_counted_again_at_its_deadline(nocheck):
    f = Flow(federation(nocheck[:1], right), nocheck[0])
    f.draw()
    f.give_up()
    f.reg.submit_synthesis(f.synthesis())
    f.until(f.wf.claim["deadline"] + 1)
    assert f.wf.claim["outcome"] == "proved" and f.tally == {"made": 1, "bad": 0}


# -- 7: the gate ------------------------------------------------------------------------------

def _settled(fed, task, good=True):
    """A whole workflow whose claim is proved, or false because the reviewer rejected the answer."""
    for n in fed.nodes.values():
        n.provider.verdict = "accept" if good else "reject"
    f = Flow(fed, task)
    f.draw()
    third = f.third(right(0, task))
    f.reg.record_checkpoint(third.checkpoint)
    f.reg.submit_synthesis(f.synthesis(third))
    assert f.wf.claim["outcome"] == ("proved" if good else "false")
    return f


def _tally(f):
    return f.tally["made"], f.tally["bad"]


def test_an_operator_shut_out_by_false_claims_earns_its_way_back():
    """ADR 0007 §44, with real workflows only: 3 false claims of 20 close the gate, and with nothing
    outstanding the operator still reaches a tenth again, one workflow at a time."""
    tasks = load_tasks(ROOT / "benchmarks" / "nocheck-confirm.jsonl")[:34]
    fed, todo = federation(tasks, right), iter(tasks)
    for i in range(20):
        last = _settled(fed, next(todo), good=i >= 3)
    assert _tally(last) == (20, 3) and all(w.ended_at for w in fed.registry.state.workflows.values())
    spare = tasks[-1]
    for made in range(21, 31):
        f = Flow(fed, next(todo))  # on probation
        with pytest.raises(RegistryError, match="one such workflow at a time"):
            Flow(fed, spare)
        f.draw()
        assert _tally(f) == (made, 3)
        with pytest.raises(RegistryError, match="one such workflow at a time"):
            Flow(fed, spare)  # the last claim brings the share to a tenth, but it is not proved yet
        third = f.third("x")
        f.reg.record_checkpoint(third.checkpoint)
        f.reg.submit_synthesis(f.synthesis(third))
    assert _tally(f) == (30, 3)
    Flow(fed, next(todo))  # open again, for several at once
    Flow(fed, next(todo))
    fed.registry.verify_log()


def test_a_false_claim_on_probation_leaves_the_operator_further_behind(nocheck):
    fed = federation(nocheck[:4], right)
    operator = fed.registry.state.requester_operators[fed.requester.requester_id]
    fed.registry.state.claim_records[operator] = {"made": 29, "bad": 3}
    f = _settled(fed, nocheck[0], good=False)
    assert _tally(f) == (30, 4)
    Flow(fed, nocheck[1])  # still one at a time
    with pytest.raises(RegistryError, match="4 of 30 claims"):
        Flow(fed, nocheck[2])


def test_only_policies_that_ask_for_a_third_solver_are_gated(nocheck):
    fed = federation(nocheck[:6], right)
    operator = fed.registry.state.requester_operators[fed.requester.requester_id]
    kept = fed.registry.state.claim_records
    for open_ in ({"made": 20, "bad": 2}, {"made": 19, "bad": 19}):  # a tenth; and fewer than 20
        kept[operator] = open_
        Flow(fed, nocheck[0])
        Flow(fed, nocheck[1])
        assert "probation" not in kept[operator]
    kept[operator] = {"made": 20, "bad": 3}
    Flow(fed, nocheck[2])
    with pytest.raises(RegistryError, match="3 of 20 claims"):
        Flow(fed, nocheck[3])
    fed.workflow.selection = replace(fed.workflow.selection, acceptance="default")
    Flow(fed, nocheck[3])


def test_a_workflow_that_cannot_end_does_not_hold_the_place_for_ever(nocheck, monkeypatch):
    """A node that never hands over what it signed leaves the requester no synthesis to send."""
    from dgi.rules import commit_reveal

    monkeypatch.setattr(commit_reveal, "GRANT_TTL", 60)
    fed = federation(nocheck[:4], right)
    operator = fed.registry.state.requester_operators[fed.requester.requester_id]
    fed.registry.state.claim_records[operator] = {"made": 20, "bad": 3}
    stuck = Flow(fed, nocheck[0])
    stuck.until(stuck.wf.height + 58)
    with pytest.raises(RegistryError, match="one such workflow at a time"):
        Flow(fed, nocheck[1])
    stuck.until(stuck.wf.height + 59)
    f = Flow(fed, nocheck[1])
    f.draw()  # with a claim it holds the place until the claim is settled, which has its own deadline
    f.wf.claim["deadline"] += 200
    fed.registry.machine.touched["workflows"].add(f.wid)
    f.until(f.wf.height + 61)
    with pytest.raises(RegistryError, match="one such workflow at a time"):
        Flow(fed, nocheck[2])


def test_such_a_policy_needs_a_requester_an_operator_registered(nocheck):
    fed = federation(nocheck[:1], right)
    del fed.registry.state.requester_operators[fed.requester.requester_id]
    with pytest.raises(RegistryError, match="not registered by an operator"):
        Flow(fed, nocheck[0])
    fed.workflow.selection = replace(fed.workflow.selection, acceptance="default")
    Flow(fed, nocheck[0])


def test_a_validation_kept_before_a_scheduled_change_is_not_used_after_it(nocheck):
    """A claim turns unproved at the start of a block and closes the gate. A validator that had checked a
    registration before that block must put it on probation, as one that had not does: else their states
    differ (ADR 0005 §7.3, ADR 0007 §44)."""
    kept = []
    for checked_before in (True, False):
        fed = federation(nocheck[:2], right)
        f = Flow(fed, nocheck[0])
        f.draw()
        machine, sent = fed.registry.machine, []
        operator = fed.registry.state.requester_operators[fed.requester.requester_id]
        fed.registry.state.claim_records[operator] = {"made": 20, "bad": 2}
        f.until(f.wf.claim["deadline"] - 1)

        def hold(payload, sent=sent):
            sent.append(payload)
            raise Stop
        fed.registry.register_workflow = hold
        with pytest.raises(Stop):
            fed.workflow.run(nocheck[1])
        if checked_before:
            assert machine.check("registerWorkflow", sent[0]).code == CODE_APPLIED
        block = BlockContext(machine.state.height + 1, machine.network_id, "sha256:" + "0" * 64, 0)
        machine.begin_block(block)
        assert machine.apply("registerWorkflow", sent[0], Context(block, 0)).applied
        kept.append(dict(machine.state.claim_records[operator]))
    assert kept == [{"made": 20, "bad": 3, "probation": sent[0]["body"]["workflow_id"]}] * 2


# -- 8: a false claim gains nothing -----------------------------------------------------------

@pytest.mark.parametrize("answers", ["differ", "rejected"])
@pytest.mark.parametrize("third_says", ["hypothesis", "derivation", "other", None])
def test_no_false_claim_makes_an_answer_accepted(nocheck, answers, third_says):
    fed = federation(nocheck[:1], different) if answers == "differ" else federation(nocheck[:1], right, verdict="reject")
    f = Flow(fed, nocheck[0])
    f.draw()
    third = None
    if third_says is None:
        f.give_up()
    else:
        by_role = _by_role(fed, f.wid)
        given = {r: json.loads(fed.store.get(by_role[r]["artifact"]["content_hash"]))["answer"]
                 for r in ("hypothesis", "derivation")}
        third = f.third(given.get(third_says, "other"))
        f.reg.record_checkpoint(third.checkpoint)
    f.reg.submit_synthesis(f.synthesis(third))
    record = f.wf.syntheses[0]["record"]
    assert record["accepted_answer"] is None and not record["acceptance"]["accepted"]
    assert f.wf.claim["outcome"] == "false"


def test_a_content_without_a_blind_is_still_accepted(nocheck, monkeypatch):
    """§6.4 item 5: a node's fault is not charged to the requester."""
    from dgi.node import FederationNode

    monkeypatch.setattr(FederationNode, "_blind", lambda *a: "short")
    fed = federation(nocheck[:1], right)
    assert fed.workflow.run(nocheck[0]).accepted_answer == right(0, nocheck[0])


def test_a_snapshot_holds_the_claim(nocheck):
    from dgi.snapshot import Restorer, restore_state

    f = Flow(federation(nocheck[:1], right), nocheck[0])
    f.draw()
    f.reg.record_withdrawal(f.reg.prepare_withdrawal(f.fed.nodes[f.wf.holder(THIRD)["node_id"]]._withdrawal(f.wid, THIRD)))
    state = f.reg.state
    meta, chunks = make_snapshot(state, chain_id="c", genesis_hash="g", height=state.height, block_hash="sha256:" + "0" * 64)
    r = Restorer(meta)
    for i, c in enumerate(chunks):
        r.apply(i, c)
    back = restore_state(r.leaves, meta["scalars"])
    assert back.workflows[f.wid].claim == f.wf.claim and f.wf.claim["held"][0][1] == "no_answer"
    assert back.claim_records == state.claim_records

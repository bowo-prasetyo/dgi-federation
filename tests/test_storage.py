"""Storage receipts, and what counts when a gateway is lost (ADR 0013 §3.1, §6 checks 1 to 6)."""

from __future__ import annotations

import copy
from dataclasses import replace

import pytest
import test_gateway
import test_gateway_network
import test_ledger_gateways
from test_containment import _tally, contain, stop
from test_gateway import Follower
from test_gateway_network import Net
from test_incident_faults import _by, _events, _hold, _lift, _pass
from test_ledger_gateways import Rules, entry, keys_of
from test_state_sync import assert_same_state
from test_third_solver_blind import ROOT, Table, right

from dgi import selection
from dgi.artifacts import ArtifactStore, IntegrityError
from dgi.canonical import content_hash
from dgi.gateway import WRITE_ARTIFACT, Decision, Gateway, GatewayRefused
from dgi.gateway.client import connect
from dgi.gateways import (
    LIMITED_ACTIONS,
    STORE_PURPOSE,
    copies_needed,
    current_policy,
    storage_receipt,
)
from dgi.nodes import build_revoke
from dgi.operations import checkpoint_signing_body
from dgi.registry import (
    GENESIS_HASH,
    RegistryError,
    build_missed_deadline,
    build_withdrawal_request,
    deadline_sensitive,
)
from dgi.snapshot import Restorer, make_snapshot, restore_state
from dgi.tasks import load_tasks

THIRD = selection.CORROBORATION
EIGHT = dict.fromkeys(LIMITED_ACTIONS, 8)
SEQUENCE = {"hypothesis": 1, "derivation": 2, "review": 3, THIRD: 4}


@pytest.fixture
def make(monkeypatch):
    made = []

    def build(n: int = 3, copies: int | None = 2, **kw) -> Net:
        w = Net(monkeypatch, n, **{"limits": EIGHT, **({} if copies is None else {"copies": copies}), **kw})
        made.append(w)
        return w

    yield build
    for w in made:
        w.close()


def signed(w: Net, role: str = "hypothesis", **kw) -> dict:
    """The role's checkpoint, its artifact written through the network; not recorded."""
    node, grant = w.role(role)
    n = w.fed.nodes[node]
    n.gateway, n.store = w.network(**kw), None
    return n.produce(workflow_id=w.wid, artifact_type=role, content={"answer": role}, parents=[], role=role,
                     sequence=SEQUENCE[role], grant_id=grant).checkpoint


def again(w: Net, cp: dict, **storage) -> dict:
    """The checkpoint with another ``storage``, signed again by its node."""
    out = copy.deepcopy(cp)
    out.pop("storage", None)
    if storage:
        out["storage"] = {**cp.get("storage", {}), **storage}
    node = cp["participants"][0]["node_id"]
    out["signatures"] = [{"signer": node, "signature": w.fed.nodes[node].key.sign(
        w.net, "recordCheckpoint", checkpoint_signing_body(out))}]
    return out


def receipt(w: Net, cp: dict, gid: str, *, signer=None, net: str | None = None, **over) -> str:
    body = {**storage_receipt(net or w.net, gateway_id=gid, workflow_id=w.wid,
                              grant_id=cp["authorization"]["capability_grant_id"],
                              content_hash=cp["artifact"]["content_hash"], size=cp["storage"]["size"]), **over}
    return (signer or keys_of(gid)[1]).sign(net or w.net, STORE_PURPOSE, body)


def refused(w: Net, cp: dict, why: str) -> None:
    result = w.registry.machine.check("recordCheckpoint", cp, keep=False)
    assert not result.applied and why in result.log, result.log


def say(w: Net, role: str, reason: str = "unavailable", wid: str | None = None) -> str:
    """The role's holder gives it up; its id."""
    node, _ = w.role(role, wid)
    w.registry.record_withdrawal(w.registry.prepare_withdrawal(
        w.fed.nodes[node]._withdrawal(wid or w.wid, role, reason)))
    return node


# -- check 1: the policy ----------------------------------------------------------------------------------------------

def _shared(gid: str, operator: str) -> dict:
    return entry(gid, operator_id=f"operator-of-{operator}", operator_public_key=keys_of(operator)[0].public)


@pytest.mark.parametrize("copies", [0, -1, 3, 17, True, "2", None, [2]])
def test_copies_is_a_whole_number_from_one_to_the_number_of_operators(copies):
    c = Rules()
    three = [entry("g1"), entry("g2"), _shared("g3", "g1")]  # three gateways of two operators
    p = c.policy(1, gateways=three, new=("g1", "g2"), copies=1)
    p["body"]["copies"] = copies
    p = {**p, "operator_signature": c.okeys[0].sign(p["body"]["network_id"], "proposeGatewayPolicy", p["body"])}
    c.refused("proposeGatewayPolicy", p, "copies is from 1")


def test_a_policy_keeps_its_copies_and_one_without_says_nothing_of_them():
    c = Rules()
    assert c.pass_policy(c.policy(1, "g1", "g2", new=("g1", "g2"), copies=2))
    assert current_policy(c.m.state)["copies"] == 2
    assert c.pass_policy(c.policy(2, "g1", "g2"))
    assert "copies" not in current_policy(c.m.state)


def test_without_copies_nothing_changes(make):
    w = make(copies=None)
    cp = signed(w)
    assert "storage" not in cp and [len(s._mem) for s in w.stores].count(1) == 1
    grant = w.registry.workflow(w.wid).grants[w.role("hypothesis")[1]]
    assert copies_needed(w.registry.state, grant) == 0
    refused(w, again(w, {**cp, "storage": {"size": 1}}, receipts={"gw-0": "A" * 86}), "asks for no copies")
    with pytest.raises(RegistryError, match="asks for no copies"):
        say(w, "hypothesis")
    w.registry.record_checkpoint(cp)
    for i in range(3):
        w.down(i)
    node, grant_id = w.role("derivation")
    n = w.fed.nodes[node]
    n.gateway, n.store = w.network(), None
    assert _refusal(w, node, grant_id, "derivation") == "no_answer"


# -- check 2: the receipts ---------------------------------------------------------------------------------------------

def test_a_contribution_is_written_to_as_many_gateways_as_the_policy_asks_and_carries_their_receipts(make):
    w = make()
    cp = signed(w)
    receipts = cp["storage"]["receipts"]
    digest = cp["artifact"]["content_hash"]
    held = {f"gw-{i}" for i, s in enumerate(w.stores) if s.has(digest)}
    assert set(receipts) == held and len(held) == 2
    data = w.stores[int(min(held)[-1])].get(digest)
    assert cp["storage"]["size"] == len(data)
    assert receipts == {g: receipt(w, cp, g) for g in held}
    assert cp["artifact"]["content_location"] in {f"gateway:{g}:{digest}" for g in held}
    w.registry.record_checkpoint(cp)
    w.ask("derivation", gw=int(({"gw-0", "gw-1", "gw-2"} - held).pop()[-1]))  # so that its log is not empty
    w.settled()


def test_a_contribution_without_enough_good_receipts_is_refused(make):
    w = make()
    cp = signed(w)
    a, b = sorted(cp["storage"]["receipts"])
    c = ({"gw-0", "gw-1", "gw-2"} - {a, b}).pop()
    good = cp["storage"]["receipts"]

    def bad(gid: str = b, why: str = "invalid storage receipt", **kw) -> None:
        refused(w, again(w, cp, receipts={a: good[a], gid: receipt(w, cp, gid, **kw)}), why)

    refused(w, again(w, cp), "carries 0 storage receipts")
    refused(w, again(w, cp, receipts={a: good[a]}), "carries 1 storage receipts, and its policy asks for 2")
    refused(w, again(w, cp, receipts={}), "receipts")
    refused(w, again(w, cp, receipts={a: good[a], b: good[a]}), "invalid storage receipt")
    refused(w, again(w, cp, size=cp["storage"]["size"] + 1), "invalid storage receipt")
    refused(w, again(w, cp, size=-1), "size")
    refused(w, again(w, cp, receipts={**good, "gw-9": receipt(w, cp, "gw-9")}), "gw-9 is not in the grant's policy")
    bad(content_hash=content_hash(b"other"))
    bad(size=cp["storage"]["size"] + 1)
    bad(grant_id=w.role("derivation")[1])
    bad(workflow_id=w.before)
    bad(gateway_id=a)
    bad(net="another-network")
    bad(signer=keys_of(b)[2])  # its TLS key
    bad(signer=keys_of(a)[1])
    unsigned = {**cp, "storage": {**cp["storage"], "receipts": {**good, c: receipt(w, cp, c)}}}
    refused(w, unsigned, "invalid signature")  # the node signs what it carries
    more = again(w, cp, receipts={**good, c: receipt(w, cp, c)})
    assert w.registry.machine.check("recordCheckpoint", more, keep=False).applied
    w.registry.record_checkpoint(cp)


def test_a_gateway_the_policy_does_not_list_can_give_no_receipt_though_the_ledger_knows_it(make):
    w = make()
    w.set_policy(2, gateways=w.listed[:2], limits=EIGHT, copies=2)
    w.wid = w.assign(2)
    w.blocks()
    cp = signed(w)
    assert set(cp["storage"]["receipts"]) == {"gw-0", "gw-1"}
    refused(w, again(w, cp, receipts={"gw-0": receipt(w, cp, "gw-0"), "gw-2": receipt(w, cp, "gw-2")}),
            "gw-2 is not in the grant's policy")
    w.registry.record_checkpoint(cp)


def test_two_gateways_of_one_operator_are_one_copy(make, monkeypatch):
    keys, listed = keys_of, entry
    shared = {"gw-1": "gw-0"}
    monkeypatch.setattr(test_ledger_gateways, "keys_of",
                        lambda g: (keys(shared.get(g, g))[0], *keys(g)[1:]))
    monkeypatch.setattr(test_gateway_network, "entry",
                        lambda g, **kw: listed(g, operator_id=f"operator-of-{shared.get(g, g)}", **kw))
    w = make()
    cp = signed(w)
    assert "gw-2" in cp["storage"]["receipts"] and len(cp["storage"]["receipts"]) == 2
    both = {g: receipt(w, cp, g) for g in ("gw-0", "gw-1")}
    refused(w, again(w, cp, receipts=both), "gateways of one operator")
    refused(w, again(w, cp, receipts={**both, "gw-2": receipt(w, cp, "gw-2")}), "gateways of one operator")
    # Wherever the writing starts, the operator's second gateway is passed over.
    starts = set()
    for wid in (w.wid, w.assign(2)):
        for role in selection.ROLES:
            node, grant = w.role(role, wid)
            starts.add(int(content_hash(grant.encode())[-8:], 16) % 3)
            access = w.network().access(node, w.fed.nodes[node].key, wid, grant, registry=w.registry)
            w.blocks()
            receipts = access.storage(access.put(b"{}"))["receipts"]
            assert "gw-2" in receipts and len(receipts) == 2
    assert starts == {0, 1, 2}
    # One of the operator's gateways is silent: the other stands in for it.
    first = next(g for g in cp["storage"]["receipts"] if g != "gw-2")
    w.down(int(first[-1]))
    other = signed(w, "derivation")
    assert set(other["storage"]["receipts"]) == {"gw-0", "gw-1", "gw-2"} - {first}
    w.stop("gw-2")  # one operator is left, with two gateways: one receipt is enough
    assert copies_needed(w.registry.state, w.registry.workflow(w.wid).grants[w.role("derivation")[1]]) == 1


def test_stopped_gateways_lower_what_is_asked_for_and_their_receipts_are_refused(make):
    w = make(copies=3)
    cp = signed(w)
    assert len(cp["storage"]["receipts"]) == 3
    grant = w.registry.workflow(w.wid).grants[w.role("hypothesis")[1]]
    w.stop("gw-0")
    assert copies_needed(w.registry.state, grant) == 2
    refused(w, cp, "gw-0 has been stopped")
    left = {g: s for g, s in cp["storage"]["receipts"].items() if g != "gw-0"}
    assert w.registry.machine.check("recordCheckpoint", again(w, cp, receipts=left), keep=False).applied
    refused(w, again(w, cp, receipts={"gw-1": left["gw-1"]}), "asks for 2")
    w.stop("gw-1")
    w.blocks()
    assert set(signed(w)["storage"]["receipts"]) == {"gw-2"}
    w.stop("gw-2")
    assert copies_needed(w.registry.state, grant) == 1  # never none
    refused(w, again(w, cp, receipts={"gw-2": left["gw-2"]}), "gw-2 has been stopped")
    with pytest.raises(GatewayRefused) as e:
        signed(w)
    assert e.value.unavailable


def test_a_gateway_that_signs_nothing_or_something_else_is_passed_over(make, monkeypatch):
    w = make()
    use = Gateway.use
    first = min(signed(w)["storage"]["receipts"])
    for role, stored in (("derivation", None), ("review", receipt(w, signed(w), "gw-9"))):
        def lies(self, request, data=None, stored=stored):
            decision, out = use(self, request, data)
            return (replace(decision, stored=stored) if self.gateway_id == first and decision.stored else decision), out
        monkeypatch.setattr(Gateway, "use", lies)
        assert set(signed(w, role)["storage"]["receipts"]) == {"gw-0", "gw-1", "gw-2"} - {first}


def test_a_write_asked_for_again_gets_the_same_receipt_and_a_refused_one_none(make):
    w = make()
    data = b"{}"
    request = w.request(action=WRITE_ARTIFACT, resource=content_hash(data))
    one, two = w.remote().use(request, data)[0], w.remote().use(request, data)[0]
    assert one.stored is not None and one == two and w.counted() == 1
    assert w.remote().use(w.request("derivation", WRITE_ARTIFACT, "sha256:" + "0" * 64), data)[0].stored is None
    assert w.remote().use(w.request("derivation"))[0].stored is None  # a model call


def test_a_store_that_is_given_a_damaged_artifact_again_mends_it(tmp_path):
    for store in (ArtifactStore(), ArtifactStore(tmp_path)):
        digest = store.put(b"content")
        store.corrupt_for_test(digest, b"c")
        with pytest.raises(IntegrityError):
            store.get(digest)
        assert store.put(b"content") == digest and store.get(digest) == b"content"
    assert [p.name for p in tmp_path.rglob("*") if p.is_file()] == [digest.split(":")[1]]


def test_a_node_without_gateways_cannot_contribute_where_copies_are_asked_for(make):
    w = make()
    with pytest.raises(GatewayRefused, match="the node has none") as e:
        w.contribute("hypothesis")
    assert not e.value.unavailable


# -- check 3: an answer that was stored was not withheld ------------------------------------------------------------------

@pytest.mark.parametrize("copies", [2, None])
def test_an_answer_nobody_published_is_charged_only_to_an_author_without_receipts(make, monkeypatch, copies):
    w = make(copies=copies)
    connect(w.fed, w.network())
    task = w.tasks[2]
    monkeypatch.setattr(w.fed.workflow, "_reveal", lambda task, wid: (_ for _ in ()).throw(KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        w.fed.workflow.run(task)
    wid = next(reversed(w.registry.state.workflows))
    wf = w.registry.workflow(wid)
    authors = [wf.holder(r)["node_id"] for r in selection.ROLES[:2]]
    w.registry.advance(wf.checks["answer_deadline"] - w.registry.height + 1)
    assert sorted(wf.checks["missed"]) == ["derivation", "hypothesis"]
    liveness = w.registry.state.records["liveness"]
    assert [liveness[a].get("withheld_answer", 0) for a in authors] == ([0, 0] if copies else [1, 1])
    assert (_tally(w)["liveness"] == {}) == bool(copies)


# -- check 4: ``unavailable`` ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("role", selection.ROLES)
def test_unavailable_counts_once_another_node_has_done_the_role(make, role):
    w = make()
    others = [r for r in selection.ROLES if r != role]
    if role == "review":
        for r in others:
            w.contribute_through(r)
    # The pool has two operators to spare: two say it of this role, or one of it and one of another.
    elsewhere = say(w, others[0]) if role != "review" else None
    said = [say(w, role)] if elsewhere else [say(w, role), say(w, role)]
    wf = w.registry.workflow(w.wid)
    assert wf.unavailable == ([[others[0], elsewhere]] if elsewhere else []) + [[role, n] for n in said]
    assert _tally(w)["liveness"] == {}
    w.contribute_through(role)
    height = w.registry.height - 1
    assert all(_events(w, n) == {"no_answer": 1} for n in said)
    assert all(w.registry.state.records["liveness"][n]["last_event"] == height for n in said)
    if elsewhere:
        assert wf.unavailable == [[others[0], elsewhere]] and _events(w, elsewhere) == {}
    assert set(_tally(w)["liveness"]) == set(said)


def test_unavailable_counts_for_nobody_if_nobody_does_the_role(make):
    w = make()
    wf = w.registry.workflow(w.wid)
    gone = []
    while wf.outcome != "insufficient":
        gone.append(say(w, "derivation"))
    assert len(gone) > 1 and wf.ended_at is not None
    w.registry.advance(100)
    assert _tally(w)["liveness"] == {}


def test_a_stopped_workflow_counts_no_unavailable(make):
    w = make()
    say(w, "hypothesis")
    cp = signed(w)
    _pass(w, "stopWorkflow", stop(w, w.wid))
    refused(w, cp, "was stopped")
    w.registry.advance(100)
    assert _tally(w)["liveness"] == {}


def test_other_silence_counts_at_once_as_before(make):
    w = make()
    node = say(w, "hypothesis", "no_answer")
    assert _events(w, node) == {"no_answer": 1} and w.registry.workflow(w.wid).unavailable == []


def test_only_the_node_itself_says_unavailable_and_only_of_its_open_role(make):
    w = make()
    node, _ = w.role("hypothesis")
    other, _ = w.role("derivation")
    key = w.fed.nodes[node].key
    op, okey = w.okey(node)

    def ask(**kw) -> None:
        fields = {"node_id": node, "role": "hypothesis", "signer_kind": "node", "signer_id": node, "key": key, **kw}
        with pytest.raises(RegistryError):
            w.registry.record_withdrawal(w.registry.prepare_withdrawal(build_withdrawal_request(
                w.net, workflow_id=w.wid, reason="unavailable", **fields)))
    ask(signer_kind="operator", signer_id=op, key=okey)
    ask(signer_kind="ledger", signer_id="", key=None)
    ask(key=w.fed.nodes[other].key)
    ask(role="derivation")
    assert deadline_sensitive("recordWithdrawal", w.fed.nodes[node]._withdrawal(w.wid, "hypothesis", "unavailable"))
    _hold(w, "suspendNode", node)
    ask()
    w.contribute_through("derivation")
    ask(node_id=other, role="derivation", signer_id=other, key=w.fed.nodes[other].key)


def _agreeing(monkeypatch, make) -> Net:
    """A world whose nodes all answer rightly, on tasks without a check: a third solver is asked for."""
    tasks = load_tasks(ROOT / "benchmarks" / "nocheck-confirm.jsonl")[:3]
    build = test_gateway.build_federation
    monkeypatch.setattr(test_gateway, "load_tasks", lambda path: tasks)
    monkeypatch.setattr(test_gateway, "build_federation", lambda cfg, ts, **kw: build(cfg, ts, providers={
        c.spec.node_id: Table(c.spec.model.model_id, {t.task_id: right(0, t) for t in ts}) for c in cfg.nodes}, **kw))
    w = make()
    connect(w.fed, w.network())
    w.fed.workflow.selection = replace(w.fed.workflow.selection, acceptance="high_stakes")
    return w


@pytest.mark.parametrize("case", ["proved", "false", "unproved", "nobody"])
def test_a_third_solvers_unavailable_waits_for_the_role_and_for_the_claim(monkeypatch, make, case):
    monkeypatch.setattr(selection, "independent", lambda a, b: {"established": True})  # so that one can stand in for another
    w = _agreeing(monkeypatch, make)
    reg, gone = w.registry, []
    draw, submit = reg.assign_corroboration, reg.submit_synthesis

    def drawn(payload):
        draw(payload)
        wid = payload["workflow_id"]
        while reg.workflow(wid).holder(THIRD) and (case == "nobody" or not gone):
            gone.append(say(w, THIRD, wid=wid))
        assert _tally(w)["liveness"] == {} and reg.workflow(wid).claim["held"] == []

    def submitted(payload):
        wf = reg.workflow(payload["workflow_id"])
        assert wf.claim["held"] == ([] if case == "nobody" else [[n, "no_answer"] for n in gone])
        assert _tally(w)["liveness"] == {}
        if case == "unproved":
            raise KeyboardInterrupt
        if case == "false":
            reg.machine._settle_claim(wf, "false")
            raise KeyboardInterrupt
        return submit(payload)
    monkeypatch.setattr(reg, "assign_corroboration", drawn)
    monkeypatch.setattr(reg, "submit_synthesis", submitted)
    if case in ("false", "unproved"):
        with pytest.raises(KeyboardInterrupt):
            w.fed.workflow.run(w.tasks[1])
        wf = reg.workflow(next(reversed(reg.state.workflows)))
        if case == "unproved":
            reg.advance(wf.claim["deadline"] - reg.height + 1)
    else:
        wf = reg.workflow(w.fed.workflow.run(w.tasks[1]).workflow_id)
    assert wf.claim["outcome"] == ("proved" if case == "nobody" else case) and len(gone) == (2 if case == "nobody" else 1)
    assert _tally(w)["liveness"].keys() == (set(gone) if case == "proved" else set())


# -- check 5: what excuses silence excuses this too -------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["suspended", "contained", "revoked"])
def test_unavailable_said_when_the_validators_had_stopped_the_node_never_counts(make, kind):
    w = make()
    node, grant = w.role("hypothesis")
    if kind == "suspended":
        _pass(w, "suspendNode", _by(w, 0, node, 200, 30))
        _lift(w, node)
    elif kind == "contained":
        _pass(w, "containNodes", contain(w, [node], ["hypothesis"], open_work=True))
    else:
        _pass(w, "revokeCapability", build_revoke(
            w.net, grant_id=grant, workflow_id=w.wid, reason_hash=content_hash(b"why"), operator_id="val-op-0",
            operator_key=test_gateway.OKEYS[0], valid_until=w.registry.height + 30))
    assert say(w, "hypothesis") == node
    assert w.registry.workflow(w.wid).unavailable == []
    w.contribute_through("hypothesis")
    assert _tally(w)["liveness"] == {}


def test_a_missed_deadline_is_counted_as_before_beside_an_unavailable(make):
    w = make()
    first = say(w, "hypothesis")
    node, _ = w.role("hypothesis")
    w.registry.advance(w.registry.role_deadline(w.registry.workflow(w.wid), "hypothesis", node) - w.registry.height)
    w.registry.record_withdrawal(w.registry.prepare_withdrawal(build_missed_deadline(
        w.net, workflow_id=w.wid, role="hypothesis", node_id=node)))
    assert _events(w, node) == {"missed_deadline": 1} and _events(w, first) == {}


# -- check 6: the same state for everyone --------------------------------------------------------------------------------------

@pytest.mark.parametrize("after", ["held", "counted"])
def test_replay_and_a_snapshot_give_the_same_state(make, after):
    w = make()
    say(w, "hypothesis")
    if after == "counted":
        w.contribute_through("hypothesis")
    state = w.registry.state
    assert len(w.registry.workflow(w.wid).unavailable) == (after == "held")
    other = Follower(w.chain, w.genesis)
    other.follow()
    assert_same_state(other.app.machine.state, state)
    meta, chunks = make_snapshot(state, chain_id=w.net, genesis_hash="g", height=w.registry.height, block_hash=GENESIS_HASH)
    r = Restorer(meta)
    for i, chunk in enumerate(chunks):
        r.apply(i, chunk)
    assert_same_state(restore_state(r.leaves, meta["scalars"]), state)


# -- what a node says, and a run with losses -------------------------------------------------------------------------------------

def _refusal(w: Net, node: str, grant: str, role: str) -> str:
    """The reason the node signs when it is asked for the role."""
    task = w.tasks[1]
    n = w.fed.nodes[node]
    out = n.handle({"sender": w.fed.requester.requester_id, "kind": "solve", "payload": {
        "task_id": task.task_id, "task": task.public_view(), "workflow_id": w.wid, "sequence": SEQUENCE[role],
        "artifact_type": role, "role": role, "grant_id": grant}})
    return out["body"]["payload"]["no_answer"]["body"]["reason"]


def test_a_node_says_unavailable_when_the_gateways_fail_and_no_answer_when_it_is_refused(make, monkeypatch):
    w = make()
    node, grant = w.role("hypothesis")
    n = w.fed.nodes[node]
    n.gateway, n.store = w.network(), None
    with monkeypatch.context() as mp:
        mp.setattr(Gateway, "use", lambda self, request, data=None: (Decision("refused", "wrong_resource"), None))
        assert _refusal(w, node, grant, "hypothesis") == "no_answer"
        mp.setattr(Gateway, "use", lambda self, request, data=None: (Decision("pending", "view_too_old"), None))
        assert _refusal(w, node, grant, "hypothesis") == "unavailable"
    w.down(0)
    w.down(1)  # one gateway is left, and two copies are asked for
    assert _refusal(w, node, grant, "hypothesis") == "unavailable"


CASES = [(what, after) for what in ("down", "disk", "damaged") for after in ("hypothesis", "review")]


@pytest.mark.parametrize(("what", "after"), CASES)
def test_a_run_survives_the_loss_of_a_copy_and_nobody_is_blamed(make, monkeypatch, what, after):
    w = make()
    connect(w.fed, w.network())
    reg, record = w.registry, w.registry.record_checkpoint
    held: list = []

    def hooked(cp):
        record(cp)
        role = cp["participants"][0]["role"]
        if role == "hypothesis":
            held.append(cp["artifact"])
        if role == after:
            digest, i = held[0]["content_hash"], int(held[0]["content_location"].split(":")[1][-1])
            if what == "down":
                w.down(i)
            elif what == "disk":
                w.stores[i]._mem.clear()
            else:
                w.stores[i].corrupt_for_test(digest, b"x")
    monkeypatch.setattr(reg, "record_checkpoint", hooked)
    result = w.fed.workflow.run(w.tasks[2])
    assert result.ran and result.status == "reproduced" and reg.workflow(result.workflow_id).withdrawals == []
    reg.advance(100)
    assert _tally(w)["liveness"] == {}
    if what != "down":
        w.settled()


def test_with_every_copy_lost_no_reviewer_is_blamed(make, monkeypatch):
    w = make()
    connect(w.fed, w.network())
    record = w.registry.record_checkpoint

    def hooked(cp):
        record(cp)
        if cp["participants"][0]["role"] == "hypothesis":
            for s in w.stores:
                s._mem.pop(cp["artifact"]["content_hash"], None)
    monkeypatch.setattr(w.registry, "record_checkpoint", hooked)
    result = w.fed.workflow.run(w.tasks[2])
    gone = w.registry.workflow(result.workflow_id).withdrawals
    assert not result.ran and {(x["role"], x["reason"]) for x in gone} == {("review", "unavailable")}
    assert _tally(w)["liveness"] == {}

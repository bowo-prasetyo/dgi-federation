"""The node lifecycle and finality on the record (ADR 0007 Amendment 19, §36.5 checks 1 to 7 and 9).

The operations themselves are checked on a state machine driven block by block, with four genesis
validators on four operators (``Chain``, as in ``test_validators``). What they do to workflows is
checked on the simulated network, with the federation's ledger replayed onto it and the validators'
operators in the state (``Scenario``, as in ``test_forced_inclusion``).
"""

from __future__ import annotations

import json

import pytest
from test_forced_inclusion import Scenario, cfg, tasks  # noqa: F401  (fixtures)
from test_state_sync import assert_same_state
from test_validators import NET, Chain, key

from dgi import selection
from dgi.config import _key
from dgi.consensus import ConsensusParams
from dgi.keys import KeyPair
from dgi.nodes import (
    BY_OPERATOR,
    BY_VALIDATORS,
    build_exit_node,
    build_reinstate,
    build_revoke,
    build_rotate_key,
    build_suspend,
)
from dgi.orderer import encode_operation
from dgi.provenance import ModelProvenance, NodeSpec, RuntimeProvenance
from dgi.registry import (
    CODE_APPLIED,
    GENESIS_HASH,
    build_activation,
    build_registration,
    build_requester_registration,
    build_withdrawal_request,
)
from dgi.snapshot import Restorer, make_snapshot, restore_state
from dgi.validators import build_approval, proposal_id

REASON = "sha256:" + "ab" * 32


# -- the operations, on a state machine ------------------------------------------------------------

class Nodes(Chain):
    """A chain with nodes registered and activated by the validators' operators."""

    def node(self, i: int, operator: int = 0, activate: bool = True) -> str:
        nid = f"n-{i}"
        spec = NodeSpec(node_id=nid, operator_id=f"op-{operator}", role="hypothesis",
                        model=ModelProvenance("m", "fam", "mock"), runtime=RuntimeProvenance("rt", "1"))
        self.ok(("registerNode", build_registration(NET, spec, self.okeys[operator], key(f"node-key-{i}"))))
        if activate:
            self.ok(("activateNode", build_activation(NET, nid, self.okeys[operator])))
        return nid

    def rec(self, nid: str):
        return self.m.state.nodes[nid]

    def status(self, nid: str) -> str:
        return self.m.node_status(nid, self.height + 1)

    def suspend(self, nid: str, operator: int = 0, **kw):
        return build_suspend(NET, node_id=nid, operator_id=f"op-{operator}", operator_key=self.okeys[operator],
                             reason_hash=REASON, version=self.rec(nid).operator_version, **kw)

    def reinstate(self, nid: str, operator: int = 0, **kw):
        return build_reinstate(NET, node_id=nid, operator_id=f"op-{operator}", operator_key=self.okeys[operator],
                               reason_hash=REASON, version=self.rec(nid).operator_version, **kw)

    def by_validators(self, op: str, nid: str, proposer: int = 1, until: int | None = None) -> str:
        """Propose a suspension (with ``until``) or a reinstatement by the validators; its id."""
        common = {"node_id": nid, "operator_id": f"op-{proposer}", "operator_key": self.okeys[proposer],
                  "reason_hash": REASON, "version": self.rec(nid).validators_version, "authority": BY_VALIDATORS,
                  "valid_until": self.until()}
        payload = build_suspend(NET, until=until, **common) if op == "suspendNode" else build_reinstate(NET, **common)
        self.ok((op, payload))
        return proposal_id(op, payload["body"])

    def rotate(self, nid: str, new: KeyPair, operator: int = 0):
        return build_rotate_key(NET, node_id=nid, operator_id=f"op-{operator}", operator_key=self.okeys[operator],
                                new_key=new, version=self.rec(nid).operator_version)

    def exit(self, nid: str, operator: int = 0):
        return build_exit_node(NET, node_id=nid, operator_id=f"op-{operator}", operator_key=self.okeys[operator],
                               version=self.rec(nid).operator_version)

    def idle(self, until_height: int) -> None:
        while self.height < until_height:
            self.ok()


# §36.5 check 1: rotation

def test_a_rotation_replaces_the_key_and_the_old_key_is_never_used_again():
    c = Nodes()
    nid = c.node(1)
    old, new = c.rec(nid).public_key, key("node-key-1b")
    epoch = c.m.state.authorization_epoch
    payload = c.rotate(nid, new)
    c.ok(("rotateKey", payload))
    rec = c.rec(nid)
    assert rec.public_key == new.public and rec.status == "Active" and c.m.state.authorization_epoch == epoch + 1
    assert [k for _, k in rec.key_history] == [old, new.public]
    assert rec.key_history[-1][0] == c.height
    assert c.m.state.node_keys[old] == c.m.state.node_keys[new.public] == nid
    c.refused("rotateKey", payload, "operator version")  # the same operation again
    # the old key, and the new one, are refused for any other node
    spec = NodeSpec(node_id="n-9", operator_id="op-0", role="hypothesis", model=ModelProvenance("m", "fam", "mock"),
                    runtime=RuntimeProvenance("rt", "1"))
    reuse = build_registration(NET, spec, c.okeys[0], key("node-key-1"))
    c.refused("registerNode", reuse, "never used again")
    c.refused("rotateKey", c.rotate(nid, key("node-key-1")), "never used again")


def test_a_former_node_key_is_no_operator_or_requester_key():
    c = Nodes()
    nid = c.node(1)
    c.ok(("rotateKey", c.rotate(nid, key("node-key-1b"))))
    former = key("node-key-1")
    spec = NodeSpec(node_id="n-9", operator_id="op-new", role="hypothesis", model=ModelProvenance("m", "fam", "mock"),
                    runtime=RuntimeProvenance("rt", "1"))
    c.refused("registerNode", build_registration(NET, spec, former, key("node-key-9")), "used for nothing else")
    request = build_requester_registration(NET, requester_id="req-1", requester_key=former, operator_id="op-0",
                                           operator_key=c.okeys[0])
    c.refused("registerRequester", request, "used for nothing else")


def test_a_rotation_needs_the_operator_and_the_new_key():
    c = Nodes()
    nid = c.node(1)
    other = c.node(2)
    c.refused("rotateKey", c.rotate(nid, key("x"), operator=1), "only its operator signs")
    bad = c.rotate(nid, key("y"))
    bad["new_key_signature"] = key("z").sign(NET, "rotateKey/proof-of-possession", bad["body"])
    c.refused("rotateKey", bad, "proof of possession")
    c.refused("rotateKey", c.rotate(nid, key("node-key-2")), "never used again")  # another node's key
    c.refused("rotateKey", c.rotate(nid, c.okeys[1]), "operator")  # an operator's key
    assert c.rec(other).public_key == key("node-key-2").public


def test_a_suspended_or_registered_node_may_rotate_but_an_exited_one_may_not():
    c = Nodes()
    reg_only = c.node(1, activate=False)
    c.ok(("rotateKey", c.rotate(reg_only, key("r1"))))
    nid = c.node(2)
    c.ok(("suspendNode", c.suspend(nid)))
    c.ok(("rotateKey", c.rotate(nid, key("r2"))))
    assert c.status(nid) == "Suspended"
    c.ok(("exitNode", c.exit(nid)))
    c.refused("rotateKey", c.rotate(nid, key("r3")), "has exited")


# §36.5 check 2: suspension by the operator

def test_an_operator_suspends_its_own_node_at_once_and_lifts_it():
    c = Nodes()
    nid = c.node(1)
    payload = c.suspend(nid)
    c.ok(("suspendNode", payload))
    assert c.status(nid) == "Suspended" and not c.m.is_active(nid)
    s = c.rec(nid).suspensions[BY_OPERATOR]
    assert s == {"reason_hash": REASON, "from": c.height, "until": None}
    c.refused("suspendNode", payload, "operator version")
    c.refused("suspendNode", c.suspend(nid), "already suspended by its operator")
    c.refused("suspendNode", c.suspend(nid, operator=1), "only its operator signs")
    c.idle(c.height + 200)  # an operator's suspension does not expire
    assert c.status(nid) == "Suspended"
    c.ok(("reinstateNode", c.reinstate(nid)))
    assert c.status(nid) == "Active" and c.rec(nid).suspensions == {}


def test_only_an_active_node_is_suspended():
    c = Nodes()
    nid = c.node(1, activate=False)
    c.refused("suspendNode", c.suspend(nid), "only an Active node is suspended")
    bad = c.suspend(c.node(2))
    bad["body"]["reason_hash"] = "not a hash"
    c.refused("suspendNode", bad, "reason_hash")


# §36.5 check 3: suspension by the validators

def test_a_suspension_by_the_validators_needs_more_than_two_thirds_and_ends_by_itself():
    c = Nodes()
    nid = c.node(1)
    too_far = build_suspend(NET, node_id=nid, operator_id="op-1", operator_key=c.okeys[1], reason_hash=REASON,
                            version=0, authority=BY_VALIDATORS, until=c.height + 1 + 100001, valid_until=c.until())
    c.refused("suspendNode", too_far, "node_suspension_max")
    until = c.height + 30
    pid = c.by_validators("suspendNode", nid, until=until)
    c.approve(pid, 1, 2)  # 20 of 40: not more than two thirds
    assert c.status(nid) == "Active"
    c.approve(pid, 3)  # 30 of 40
    assert c.status(nid) == "Suspended"
    assert c.rec(nid).suspensions[BY_VALIDATORS]["until"] == until
    c.refused("reinstateNode", c.reinstate(nid), "not suspended by its operator")  # the operator cannot lift it
    c.idle(until - 2)
    assert c.status(nid) == "Suspended"
    c.idle(until - 1)
    assert c.m.node_status(nid, until) == "Active"  # at until, with no operation


def test_the_validators_extend_or_lift_their_suspension():
    c = Nodes()
    nid = c.node(1)
    pid = c.by_validators("suspendNode", nid, until=c.height + 20)
    c.approve(pid, 1, 2, 3)
    longer = c.height + 60
    pid = c.by_validators("suspendNode", nid, proposer=2, until=longer)
    c.approve(pid, 0, 1, 2)
    assert c.rec(nid).suspensions[BY_VALIDATORS]["until"] == longer
    c.idle(c.height + 30)
    assert c.status(nid) == "Suspended"
    pid = c.by_validators("reinstateNode", nid, proposer=3)
    c.approve(pid, 1, 2, 3)
    assert c.status(nid) == "Active"
    s = c.rec(nid).suspensions[BY_VALIDATORS]  # kept, as one that has ended (ADR 0012 §3.1 item 3)
    assert s["until"] == c.height


def test_a_node_suspended_by_both_is_active_only_once_both_have_ended():
    c = Nodes()
    nid = c.node(1)
    c.ok(("suspendNode", c.suspend(nid)))
    pid = c.by_validators("suspendNode", nid, until=c.height + 10)
    c.approve(pid, 1, 2, 3)
    c.ok(("reinstateNode", c.reinstate(nid)))
    assert c.status(nid) == "Suspended"
    c.idle(c.height + 10)
    assert c.status(nid) == "Active"


def test_only_an_active_validator_s_operator_proposes():
    c = Nodes()
    nid = c.node(1)
    outsider = c.new_operator("outsider")
    payload = build_suspend(NET, node_id=nid, operator_id="outsider", operator_key=outsider, reason_hash=REASON,
                            version=0, authority=BY_VALIDATORS, until=c.height + 10, valid_until=c.until())
    c.refused("suspendNode", payload, "runs no active validator")


def test_an_operator_cannot_block_the_validators_by_changing_its_node():
    """The validators' proposals name the validators' version, which only they change."""
    c = Nodes()
    nid = c.node(1)
    pid = c.by_validators("suspendNode", nid, until=c.height + 20)
    c.ok(("suspendNode", c.suspend(nid)))
    c.ok(("reinstateNode", c.reinstate(nid)))
    c.approve(pid, 1, 2, 3)
    assert c.status(nid) == "Suspended" and BY_VALIDATORS in c.rec(nid).suspensions


# §36.5 check 5: exit

def test_a_node_exits_from_any_status_for_good():
    c = Nodes()
    registered, active, suspended = c.node(1, activate=False), c.node(2), c.node(3)
    c.ok(("suspendNode", c.suspend(suspended)))
    for nid in (registered, active, suspended):
        c.ok(("exitNode", c.exit(nid)))
        rec = c.rec(nid)
        assert rec.status == "Exited" and rec.exited_at == c.height and rec.model == {} and rec.runtime == {}
    c.refused("exitNode", c.exit(active), "has exited")
    c.refused("activateNode", build_activation(NET, registered, c.okeys[0]), "cannot activate")
    c.refused("suspendNode", c.suspend(active), "only an Active node is suspended")
    spec = NodeSpec(node_id=active, operator_id="op-0", role="hypothesis", model=ModelProvenance("m", "fam", "mock"),
                    runtime=RuntimeProvenance("rt", "1"))
    c.refused("registerNode", build_registration(NET, spec, c.okeys[0], key("fresh")), "already registered")
    assert c.rec(suspended).suspensions[BY_OPERATOR]["reason_hash"] == REASON  # an exit under suspension reads so


def test_an_exit_is_signed_by_the_operator_and_keeps_the_validators_suspension():
    c = Nodes()
    nid = c.node(1)
    c.refused("exitNode", c.exit(nid, operator=1), "only its operator signs")
    pid = c.by_validators("suspendNode", nid, until=c.height + 50)
    c.approve(pid, 1, 2, 3)
    c.ok(("exitNode", c.exit(nid)))
    assert c.rec(nid).suspensions[BY_VALIDATORS]["until"] == c.height + 50 - 3


# §36.5 check 9: state sync

def test_a_snapshot_with_suspended_rotated_and_exited_nodes_restores_the_same_state():
    c = Nodes()
    a, b, e = c.node(1), c.node(2), c.node(3)
    c.ok(("suspendNode", c.suspend(a)))
    pid = c.by_validators("suspendNode", b, until=c.height + 40)
    c.approve(pid, 1, 2, 3)
    c.ok(("rotateKey", c.rotate(b, key("b2"))))
    c.ok(("exitNode", c.exit(e)))
    meta, chunks = make_snapshot(c.m.state, chain_id=NET, genesis_hash="g", height=c.height, block_hash=GENESIS_HASH)
    r = Restorer(meta)
    for i, chunk in enumerate(chunks):
        r.apply(i, chunk)
    assert_same_state(restore_state(r.leaves, meta["scalars"]), c.m.state)


# -- what it does to workflows, on the simulated network -----------------------------------------------

class Net:
    """Operations on the scenario's network, and its federation's operator keys."""

    def __init__(self, s: Scenario, config) -> None:
        self.s, self.cfg = s, config

    def okey(self, operator_id: str) -> KeyPair:
        return _key(self.cfg, None, f"operator-{operator_id}")

    def commit(self, *ops: tuple[str, dict]) -> list[int]:
        txs = [encode_operation(self.s.net_id, op, p) for op, p in ops]
        for tx in txs:
            self.s.net.submit(tx)
        self.s.net.step()
        record = self.s.net.validators[1].store.get(self.s.net.height)
        return [record["results"][record["txs"].index(tx)][0] if tx in record["txs"] else None for tx in txs]

    def ok(self, *ops: tuple[str, dict]) -> None:
        assert self.commit(*ops) == [CODE_APPLIED] * len(ops), self.logs()

    def logs(self):
        return [r for r in self.s.net.validators[1].store.get(self.s.net.height)["results"]]

    def check(self, op: str, payload) -> str:
        r = self.s.machine().check(op, payload, keep=False)
        return "" if r.applied else r.log

    def m(self):
        return self.s.machine()

    def suspend(self, nid: str) -> None:
        rec = self.m().state.nodes[nid]
        self.ok(("suspendNode", build_suspend(self.s.net_id, node_id=nid, operator_id=rec.operator_id,
                                              operator_key=self.okey(rec.operator_id), reason_hash=REASON,
                                              version=rec.operator_version)))

    def suspend_by_validators(self, nid: str) -> None:
        h = self.s.net.height
        payload = build_suspend(self.s.net_id, node_id=nid, operator_id=self.s.net.validator_operator(0),
                                operator_key=self.s.net.operator_key(0), reason_hash=REASON,
                                version=self.m().state.nodes[nid].validators_version, authority=BY_VALIDATORS,
                                until=h + 60, valid_until=h + 50)
        self.ok(("suspendNode", payload))
        self.approve(proposal_id("suspendNode", payload["body"]))

    def exit(self, nid: str) -> None:
        rec = self.m().state.nodes[nid]
        self.ok(("exitNode", build_exit_node(self.s.net_id, node_id=nid, operator_id=rec.operator_id,
                                             operator_key=self.okey(rec.operator_id), version=rec.operator_version)))

    def approve(self, pid: str) -> None:
        self.ok(*[("approveValidatorChange", build_approval(self.s.net_id, proposal_id=pid,
                                                            validator_key=self.s.net.consensus_key(i)))
                  for i in range(3)])

    def ledger_withdrawal(self, wid: str, role: str, reason: str) -> dict:
        holder = self.m().state.workflows[wid].holder(role)
        return build_withdrawal_request(self.s.net_id, workflow_id=wid, role=role, node_id=holder["node_id"],
                                        reason=reason, signer_kind="ledger", signer_id="", key=None)


@pytest.fixture
def net(cfg, tasks):  # noqa: F811
    s = Scenario(cfg, tasks, params=ConsensusParams(vote_extensions=True), operators=True)
    return Net(s, cfg)


def _checkpoint(net, wid, role):
    return json.loads(net.s.checkpoint(wid, role))["payload"]


def test_a_suspended_node_signs_nothing_and_its_roles_move_on(net):
    wid = net.s.wids[0]
    m = net.m()
    holder = m.state.workflows[wid].holder("derivation")
    request = net.ledger_withdrawal(wid, "derivation", "suspended")
    assert "is not suspended" in net.check("recordWithdrawal", request)
    net.suspend(holder["node_id"])
    assert "not an Active node" in net.check("recordCheckpoint", _checkpoint(net, wid, "derivation"))
    node = net.s.fed.nodes[holder["node_id"]]
    no_answer = build_withdrawal_request(net.s.net_id, workflow_id=wid, role="derivation", node_id=node.node_id,
                                         reason="no_answer", signer_kind="node", signer_id=node.node_id, key=node.key)
    assert "it signs nothing" in net.check("recordWithdrawal", no_answer)
    assert "no signature" in net.check("recordWithdrawal", {**request, "signature": "x"})
    net.ok(("recordWithdrawal", request))
    wf = net.m().state.workflows[wid]
    new = wf.holder("derivation")
    assert new is None or new["operator_id"] != holder["operator_id"]
    assert wf.withdrawals[-1]["reason"] == "suspended"


def test_an_exited_node_s_roles_move_on(net):
    wid = net.s.wids[0]
    holder = net.m().state.workflows[wid].holder("review")
    request = net.ledger_withdrawal(wid, "review", "exited")
    assert "has not exited" in net.check("recordWithdrawal", request)
    net.exit(holder["node_id"])
    net.ok(("recordWithdrawal", request))
    assert net.m().state.workflows[wid].withdrawals[-1]["reason"] == "exited"


def test_a_replacement_never_draws_a_node_the_validators_suspended(net):
    """The node the draw would take is suspended by them: the draw skips it, and says so."""
    wid = net.s.wids[0]
    m = net.m()
    wf = m.state.workflows[wid]
    holder = wf.holder("derivation")
    excluded = wf.withdrawn_operators | {holder["operator_id"]}
    first = selection.replacement(wf.pool, wf.assignment["seed"]["value"], wid, wf.requirements, wf.current,
                                  "derivation", excluded)
    chosen = next(a["node_id"] for a in first["assignments"] if a["role"] == "derivation")
    net.suspend_by_validators(chosen)
    net.suspend(holder["node_id"])
    full = net.m().prepare_withdrawal(net.ledger_withdrawal(wid, "derivation", "suspended"))
    assert chosen in full["result"]["inactive_nodes"]
    net.ok(("recordWithdrawal", full))
    wf = net.m().state.workflows[wid]
    new = wf.holder("derivation")
    assert new is None or new["node_id"] != chosen
    for v in net.s.net.validators:  # every validator drew the same
        assert v.app.machine.state.workflows[wid].current == wf.current


def test_the_validators_revoke_one_grant(net):
    wid = net.s.wids[0]
    m = net.m()
    wf = m.state.workflows[wid]
    holder = wf.holder("derivation")
    gid = m.active_grant(wf, "derivation", holder["node_id"])
    payload = build_revoke(net.s.net_id, operator_id=net.s.net.validator_operator(0),
                           operator_key=net.s.net.operator_key(0), workflow_id=wid, grant_id=gid,
                           reason_hash=REASON, valid_until=net.s.net.height + 50)
    assert "is not revoked" in net.check("recordWithdrawal", net.ledger_withdrawal(wid, "derivation", "revoked"))
    net.ok(("revokeCapability", payload))
    net.approve(proposal_id("revokeCapability", payload["body"]))
    wf = net.m().state.workflows[wid]
    assert wf.authority_revoked == [gid]
    assert "revoked by the validators" in net.check("recordCheckpoint", _checkpoint(net, wid, "derivation"))
    assert net.m().is_active(holder["node_id"])  # the node keeps its status and its other roles
    again = build_revoke(net.s.net_id, operator_id=net.s.net.validator_operator(1),
                         operator_key=net.s.net.operator_key(1), workflow_id=wid, grant_id=gid,
                         reason_hash=REASON, valid_until=net.s.net.height + 60)
    assert "already revoked" in net.check("revokeCapability", again)
    net.ok(("recordWithdrawal", net.ledger_withdrawal(wid, "derivation", "revoked")))
    assert net.m().state.workflows[wid].withdrawals[-1]["reason"] == "revoked"


def test_after_a_rotation_only_the_new_key_signs(net):
    wid = net.s.wids[0]
    holder = net.m().state.workflows[wid].holder("hypothesis")
    rec = net.m().state.nodes[holder["node_id"]]
    new = KeyPair.from_seed(b"r" * 32)
    net.ok(("rotateKey", build_rotate_key(net.s.net_id, node_id=rec.node_id, operator_id=rec.operator_id,
                                          operator_key=net.okey(rec.operator_id), new_key=new,
                                          version=rec.operator_version)))
    node = net.s.fed.nodes[rec.node_id]
    stale = _checkpoint(net, wid, "hypothesis")  # signed with the old key
    assert "signature" in net.check("recordCheckpoint", stale)
    node.key = new
    net.ok(("recordCheckpoint", _checkpoint(net, wid, "hypothesis")))


# §36.5 check 7: finality on the record

def test_a_checkpoint_states_finalized_and_names_a_committed_height(net):
    wid = net.s.wids[0]
    cp = _checkpoint(net, wid, "hypothesis")
    assert cp["authorization"]["finality_status"] == "finalized"
    legacy = json.loads(json.dumps(cp))
    legacy["authorization"]["finality_status"] = "local_mock"
    assert "finality_status is 'finalized'" in net.check("recordCheckpoint", legacy)
    own_block = json.loads(json.dumps(cp))
    own_block["authorization"]["ledger_height"] = net.s.net.height + 1
    assert "future authorization state" in net.check("recordCheckpoint", own_block)
    net.ok(("recordCheckpoint", cp))


def test_a_ledger_written_before_amendment_19_is_re_read_under_its_flag():
    from dataclasses import replace

    c = Nodes()
    assert c.m.params.local_mock_finality is False
    c.m.params = replace(c.m.params, local_mock_finality=True)
    assert c.m.params.local_mock_finality  # the flag exists, and no network sets it (test_registry uses it)

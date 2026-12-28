"""The four faults of ADR 0012 §2 items 1 to 4, and what §3.1 puts in their place (§6 checks 1 to 4).

No test edits the state to get a node or a proposal out of a limit: each way out is taken by operations.
"""

from __future__ import annotations

import itertools
from dataclasses import replace

import pytest
from test_gateway import OKEYS, REASON, VKEYS, World
from test_node_lifecycle import Nodes
from test_validators import NET

from dgi import selection
from dgi.gateway import ALLOWED, REFUSED
from dgi.nodes import (
    BY_VALIDATORS,
    build_exit_node,
    build_reinstate,
    build_revoke,
    build_suspend,
)
from dgi.registry import (
    RegistryError,
    build_agreement_claim,
    build_missed_deadline,
    build_withdrawal_request,
)
from dgi.validators import (
    build_affiliation_proposal,
    build_approval,
    build_power_proposal,
    build_removal_proposal,
    proposal_id,
)

THIRD = selection.CORROBORATION
DEADLINE = 60


# -- check 1: an open proposal keeps nobody from another ---------------------------------------------------

def _pairs(c: Nodes, kind: str) -> tuple[tuple[str, dict], tuple[str, dict]]:
    """Two proposals for one subject, by op-3 and op-0."""
    h = c.height
    who = [{"operator_id": f"op-{i}", "operator_key": c.okeys[i], "valid_until": h + 60} for i in (3, 0)]
    if kind in ("suspend", "lift"):
        nid = c.node(1)
        if kind == "lift":
            c.approve(c.by_validators("suspendNode", nid, proposer=1, until=c.height + 90), 0, 1, 2, 3)
        common = {"node_id": nid, "reason_hash": REASON, "version": c.rec(nid).validators_version,
                  "authority": BY_VALIDATORS}
        if kind == "suspend":
            return tuple(("suspendNode", build_suspend(NET, until=h + u, **common, **w)) for w, u in zip(who, (40, 50)))
        return (("suspendNode", build_suspend(NET, until=h + 40, **common, **who[0])),
                ("reinstateNode", build_reinstate(NET, **common, **who[1])))
    if kind == "affiliation":
        return tuple(("proposeAffiliation", build_affiliation_proposal(NET, subject="op-4", group=g, version=1,
                                                                         evidence_hash=REASON, **w))
                     for w, g in zip(who, ("a", "b")))
    target, last = c.vkeys[4].public, c.m.state.validators[c.vkeys[4].public]["last_change"]
    power = [("proposeValidatorPower", build_power_proposal(NET, validator_key=target, power=p, last_change=last, **w))
             for w, p in zip(who, (11, 12))]
    if kind == "power":
        return tuple(power)
    return power[0], ("proposeValidatorRemoval", build_removal_proposal(
        NET, validator_key=target, action="remove", last_change=last, reason_code="other", evidence_hash=REASON,
        **who[1]))


def _view(c: Nodes) -> tuple:
    s = c.m.state
    return ({n: (r.validators_version, r.suspensions) for n, r in s.nodes.items()},
            {k: (v["status"], v["powers"][-1][1]) for k, v in s.validators.items()},
            {k: v["group"] for k, v in s.validator_affiliations.items()})


# An admission is signed by the new validator's own key: nobody else can hold its place.
KINDS = ("suspend", "lift", "affiliation", "power", "remove")


@pytest.mark.parametrize(("kind", "first", "together"), list(itertools.product(KINDS, (0, 1), (False, True))))
def test_of_two_proposals_for_a_subject_the_first_to_pass_applies_and_the_other_is_dropped(kind, first, together):
    def run(both: bool) -> Nodes:
        c = Nodes(5)
        pair = _pairs(c, kind)
        if both:
            c.ok(*pair)  # both are taken, the first made by the operator with something to hide
        else:
            c.ok(pair[order[0]])
        votes = [[("approveValidatorChange", build_approval(NET, proposal_id=proposal_id(pair[i][0], pair[i][1]["body"]),
                                                            validator_key=c.vkeys[v])) for v in range(4)]
                 for i in (order if both else order[:1])]
        if together:
            c.ok(*[v for vs in votes for v in vs])
        else:
            for vs in votes:
                c.ok(*vs)
        assert c.m.state.validator_proposals == {}
        return c

    order = (first, 1 - first)
    alone = [_view(run(False))]
    if together:  # which of two passing in one block is first is their ids' order
        order = (1 - first, first)
        alone.append(_view(run(False)))
    assert _view(run(True)) in alone


def test_a_proposer_has_one_proposal_open_at_a_time():
    c = Nodes()
    a, b = c.node(1), c.node(2)
    c.by_validators("suspendNode", a, until=c.height + 30)
    with pytest.raises(AssertionError, match="one at a time"):
        c.by_validators("suspendNode", b, until=c.height + 30)


def _by(w: World, i: int, node: str, until: int, valid: int) -> dict:
    h = w.registry.height
    return build_suspend(w.net, node_id=node, operator_id=f"val-op-{i}", operator_key=OKEYS[i], reason_hash=REASON,
                         version=w.registry.node(node).validators_version, authority=BY_VALIDATORS, until=h + until,
                         valid_until=h + valid)


def _pass(w: World, operation: str, payload: dict) -> None:
    w.registry._append(operation, payload)
    for a in w.approvals(operation, payload, 0, 1, 2):
        w.registry._append("approveValidatorChange", a)


@pytest.fixture
def world(monkeypatch):
    return World(monkeypatch)


def test_a_useless_proposal_shields_a_node_neither_on_the_ledger_nor_at_a_gateway(world):
    w = world
    node, _ = w.role("hypothesis")
    w.registry._append("suspendNode", _by(w, 3, node, 2, 9_000))
    w.blocks()
    real = _by(w, 0, node, 40, 30)
    w.gw.accept_notice("suspendNode", real, w.approvals("suspendNode", real, 0, 1, 2))
    assert w.ask() == (REFUSED, "restricted_by_notice")
    for _ in range(3):
        w.gw.relay()
        w.blocks()
    assert w.registry.machine.node_status(node) == "Suspended" and w.gw.notices == {}


def test_a_useless_proposal_does_not_shield_a_grant(world):
    w = world
    _, grant = w.role("hypothesis")

    def revoke(i: int, valid: int) -> dict:
        return build_revoke(w.net, operator_id=f"val-op-{i}", operator_key=OKEYS[i], workflow_id=w.wid, grant_id=grant,
                            reason_hash=REASON, valid_until=w.registry.height + valid)
    useless = revoke(3, 9_000)
    w.registry._append("revokeCapability", useless)
    _pass(w, "revokeCapability", revoke(0, 30))
    wf = w.registry.workflow(w.wid)
    assert wf.authority_revoked == [grant]
    for a in w.approvals("revokeCapability", useless, 0, 1, 2):  # it passes too, later, and does nothing
        w.registry._append("approveValidatorChange", a)
    assert wf.authority_revoked == [grant] and not w.registry.machine.state.validator_proposals


# -- check 2: an operator's own act changes no draw of a frozen pool ---------------------------------------

def _hold(w: World, act: str, node: str) -> None:
    """The node's operator acts on it."""
    op, okey = w.okey(node)
    rec = w.registry.node(node)
    if act == "exitNode":
        payload = build_exit_node(w.net, node_id=node, operator_id=op, operator_key=okey, version=rec.operator_version)
    elif act == "reinstateNode":
        payload = build_reinstate(w.net, node_id=node, operator_id=op, operator_key=okey, reason_hash=REASON,
                                  version=rec.operator_version)
    else:
        payload = w.suspend(node)
    w.registry._append(act, payload)


def _registered(w: World, task: int, monkeypatch) -> str:
    """A workflow registered, its randomness on the ledger, and its draw not recorded yet."""
    wid = w.fed.workflow._workflow_id(w.tasks[task])
    with monkeypatch.context() as mp:
        mp.setattr(w.registry, "record_role_assignment", lambda payload: None)
        w.fed.workflow._assign(w.tasks[task], wid)
    return wid


def _events(w: World, node: str) -> dict:
    rec = w.registry.machine.state.records.get("liveness", {}).get(node, {})
    return {k: rec[k] for k in ("withdrawn", "no_answer", "missed_deadline") if rec.get(k)}


def _ledger_withdrawal(w: World, wid: str, role: str, node: str, reason: str) -> None:
    w.registry.record_withdrawal(w.registry.prepare_withdrawal(build_withdrawal_request(
        w.net, workflow_id=wid, role=role, node_id=node, reason=reason, signer_kind="ledger", signer_id="", key=None)))


@pytest.mark.parametrize(("act", "reason"), [("suspendNode", "suspended"), ("exitNode", "exited")])
def test_an_operator_that_stops_its_node_after_the_randomness_gets_the_same_draw(world, monkeypatch, act, reason):
    w = world
    wid = _registered(w, 1, monkeypatch)
    before = w.registry.prepare_role_assignment(wid)
    node = before["assignments"][0]["node_id"]
    _hold(w, act, node)
    after = w.registry.prepare_role_assignment(wid)
    assert after["assignments"] == before["assignments"] and "inactive_nodes" not in after
    w.registry.record_role_assignment(after)
    if act == "suspendNode":  # lifting it changes nothing either, and the role is still the node's
        _hold(w, "reinstateNode", node)
        assert w.registry.workflow(wid).holder("hypothesis")["node_id"] == node
        _hold(w, act, node)
    _ledger_withdrawal(w, wid, "hypothesis", node, reason)
    wf = w.registry.workflow(wid)
    operator = w.registry.node(node).operator_id
    assert operator in wf.withdrawn_operators and operator not in {a["operator_id"] for a in wf.current}
    assert _events(w, node) == {"withdrawn": 1}


@pytest.mark.parametrize("act", ["suspendNode", "exitNode"])
def test_a_replacement_and_the_third_solvers_draw_ignore_an_operators_act(monkeypatch, act):
    w = World(monkeypatch)
    reg = w.registry
    wf = reg.workflow(w.wid)
    node, _ = w.role("derivation")
    request = build_withdrawal_request(w.net, workflow_id=w.wid, role="derivation", node_id=node, reason="withdrawn",
                                       signer_kind="operator", signer_id=w.okey(node)[0], key=w.okey(node)[1])
    drawn = [reg.prepare_withdrawal(request)["result"], selection.corroborator(
        wf.pool, wf.assignment["seed"]["value"], w.wid, wf.requirements, wf.current, set())]
    claim = build_agreement_claim(w.net, workflow_id=w.wid, requester_key=w.fed.requester.key)["signature"]
    for result in drawn:
        chosen = result["assignments"]
        assert chosen
        for a in chosen:
            if reg.node(a["node_id"]).status == "Active" and not reg.node(a["node_id"]).suspensions:
                _hold(w, act, a["node_id"])
    assert reg.prepare_withdrawal(request)["result"] == drawn[0]
    assert reg.prepare_corroboration(w.wid, claim)["result"] == drawn[1]


def test_the_validators_suspension_still_acts_on_a_frozen_pool(world, monkeypatch):
    w = world
    wid = _registered(w, 1, monkeypatch)
    node = w.registry.prepare_role_assignment(wid)["assignments"][0]["node_id"]
    payload = _by(w, 0, node, 40, 30)
    _pass(w, "suspendNode", payload)
    during = w.registry.prepare_role_assignment(wid)
    assert during["inactive_nodes"] == [node] and node not in {a["node_id"] for a in during["assignments"]}
    w.registry.advance(payload["body"]["until"] - w.registry.height)
    assert "inactive_nodes" not in w.registry.prepare_role_assignment(wid)  # it has ended by itself


def test_a_node_stopped_when_the_pool_is_frozen_is_not_in_it_and_does_not_come_back(world, monkeypatch):
    w = world
    node, _ = w.role("hypothesis")
    _hold(w, "suspendNode", node)
    wid = _registered(w, 1, monkeypatch)
    before = w.registry.prepare_role_assignment(wid)["assignments"]
    _hold(w, "reinstateNode", node)
    assert node not in {e["node_id"] for e in w.registry.workflow(wid).pool}
    assert w.registry.prepare_role_assignment(wid)["assignments"] == before


def test_a_run_moves_on_at_once_from_a_drawn_node_that_its_operator_stopped(world, monkeypatch):
    """The workflow code does not wait for the deadline of a node that can record nothing."""
    w = world
    orig = w.registry.record_role_assignment
    stopped = []

    def record(payload):
        stopped.append(payload["assignments"][0]["node_id"])
        _hold(w, "suspendNode", stopped[0])
        return orig(w.registry.prepare_role_assignment(payload["workflow_id"]))
    monkeypatch.setattr(w.registry, "record_role_assignment", record)
    result = w.fed.workflow.run(w.tasks[1])
    moved = w.registry.workflow(result.workflow_id).withdrawals
    assert result.ran and [(x["node_id"], x["reason"]) for x in moved] == [(stopped[0], "suspended")]


# -- check 3: no silence is counted against a node the validators had stopped --------------------------------

def _miss(w: World, node: str, role: str = "hypothesis") -> dict:
    last = w.registry.role_deadline(w.registry.workflow(w.wid), role, node)
    if w.registry.height < last:
        w.registry.advance(last - w.registry.height)
    w.registry.record_withdrawal(w.registry.prepare_withdrawal(build_missed_deadline(
        w.net, workflow_id=w.wid, role=role, node_id=node)))
    return _events(w, node)


def _lift(w: World, node: str) -> None:
    h = w.registry.height
    _pass(w, "reinstateNode", build_reinstate(
        w.net, node_id=node, operator_id="val-op-0", operator_key=OKEYS[0], reason_hash=REASON,
        version=w.registry.node(node).validators_version, authority=BY_VALIDATORS, valid_until=h + 30))


@pytest.mark.parametrize("case", ["to the end", "ended by itself", "lifted", "lifted after the deadline", "renewed",
                                  "then exited", "lifted, then exited"])
def test_a_deadline_missed_under_the_validators_suspension_is_not_counted(world, case):
    w = world
    node, _ = w.role("hypothesis")
    _pass(w, "suspendNode", _by(w, 0, node, 20 if case == "ended by itself" else 200, 30))
    if case == "lifted after the deadline":
        w.registry.advance(DEADLINE)
    if case.startswith("lifted"):
        _lift(w, node)
        assert w.registry.machine.node_status(node) == "Active"
    if case == "renewed":  # after the deadline: the suspension that it renews held before
        w.registry.advance(DEADLINE)
        _pass(w, "suspendNode", _by(w, 1, node, 300, 30))
    if case.endswith("then exited"):
        _hold(w, "exitNode", node)
    operator = w.registry.node(node).operator_id
    assert _miss(w, node) == {}
    assert operator in w.registry.workflow(w.wid).withdrawn_operators  # the role moved on all the same


def test_a_deadline_missed_after_or_before_a_suspension_is_counted(world):
    w = world
    node, _ = w.role("hypothesis")
    w.registry.advance(DEADLINE + 1)
    _pass(w, "suspendNode", _by(w, 0, node, 200, 30))  # too late to be why
    assert _miss(w, node) == {"missed_deadline": 1}
    other = w.role("derivation")[0]
    assert _miss(w, other, "derivation") == {"missed_deadline": 1}


def test_a_suspension_that_ended_before_the_turn_excuses_nothing(monkeypatch):
    w = World(monkeypatch)
    node, _ = w.role("review")
    payload = _by(w, 0, node, 6, 5)
    _pass(w, "suspendNode", payload)
    w.registry.advance(payload["body"]["until"] - w.registry.height + 1)
    w.contribute("hypothesis")
    w.contribute("derivation")  # the review's turn begins here
    assert _miss(w, node, "review") == {"missed_deadline": 1}


def test_a_deadline_missed_under_a_revoked_grant_is_not_counted(world):
    w = world
    node, grant = w.role("hypothesis")
    _pass(w, "revokeCapability", build_revoke(
        w.net, operator_id="val-op-0", operator_key=OKEYS[0], workflow_id=w.wid, grant_id=grant, reason_hash=REASON,
        valid_until=w.registry.height + 30))
    assert _miss(w, node) == {}


def test_a_node_whose_turn_was_cut_short_may_say_it_has_no_answer(world):
    w = world
    other, _ = w.role("derivation")
    _pass(w, "suspendNode", _by(w, 0, other, 200, 30))
    _lift(w, other)
    late = w.registry.role_deadline(w.registry.workflow(w.wid), "derivation", other)
    assert w.registry.height <= late
    w.registry.record_withdrawal(w.registry.prepare_withdrawal(
        w.fed.nodes[other]._withdrawal(w.wid, "derivation")))  # its turn was cut short: it says so
    assert _events(w, other) == {}


# -- check 4: a node over the liveness gate earns its way back ------------------------------------------------

REST = 40


class Gate:
    """A pool of six nodes, five operators, where one node becomes silent often enough to be over the gate:
    ``missed`` times in ``assigned`` grants, every one of them real."""

    def __init__(self, monkeypatch, assigned: int = 4, permille: int = 250) -> None:
        monkeypatch.setattr(selection, "LIVENESS_REST", REST)
        self.w = w = World(monkeypatch)
        sel = replace(w.fed.workflow.selection, liveness_min_assigned=assigned, liveness_max_missed_permille=permille)
        w.fed.workflow.selection = sel
        self.reg, self.n = w.registry, 0
        self.node = "node-e"
        for role in ("hypothesis", "derivation", "review"):  # the first workflow: no role of it stays open
            w.contribute(role)

    @property
    def record(self) -> tuple[int, int]:
        rec = self.reg.machine.state.records["liveness"].get(self.node, {})
        return selection.liveness_rate({"liveness_records": rec})

    @property
    def over(self) -> bool:
        missed, assigned = self.record
        return assigned >= 4 and missed * 1000 > 250 * assigned

    def register(self, monkeypatch) -> str:
        """The next workflow, its draw ready and not recorded."""
        self.n += 1
        wid = f"wf-gate-{self.n}.r{self.reg.height + 900}"
        with monkeypatch.context() as mp:
            mp.setattr(self.reg, "record_role_assignment", lambda payload: None)
            self.w.fed.workflow._assign(self.w.tasks[self.n % 3], wid)
        return wid

    def record_draw(self, wid: str) -> str | None:
        """Record it; the role the node got, if any."""
        self.reg.record_role_assignment(self.reg.prepare_role_assignment(wid))
        return next((a["role"] for a in self.reg.workflow(wid).current if a["node_id"] == self.node), None)

    def answer(self, wid: str, role: str) -> None:
        """The node does its work: for a review, once the others have done theirs."""
        for r in ("hypothesis", "derivation", "review")[:("hypothesis", "derivation", "review").index(role) + 1]:
            if r not in self.reg.workflow(wid).contributed:
                self.w.contribute(r, wid)

    def miss(self, wid: str, role: str) -> None:
        if role == "review":  # its turn begins once the others have answered
            self.w.contribute("hypothesis", wid)
            self.w.contribute("derivation", wid)
        self.w.wid = wid
        _miss(self.w, self.node, role)

    def fall(self, monkeypatch) -> None:
        """Silent in every role it gets, until it is over the gate."""
        while not self.over:
            wid = self.register(monkeypatch)
            role = self.record_draw(wid)
            if role is not None:
                self.miss(wid, role)

    def rest(self) -> None:
        self.reg.advance(REST)


def test_a_node_over_the_gate_is_tried_one_role_at_a_time_and_comes_back(monkeypatch):
    g = Gate(monkeypatch)
    g.fall(monkeypatch)
    missed, assigned = g.record
    assert missed == assigned == 4
    # It rests first: until then it is in no draw.
    wid = g.register(monkeypatch)
    drawn = g.reg.prepare_role_assignment(wid)
    assert drawn["liveness_excluded"] == [g.node] and drawn["liveness_readmitted"] == []
    g.rest()
    trials = 0
    while g.over:
        a, b = g.register(monkeypatch), g.register(monkeypatch)  # both pools frozen while it is free
        draws = [g.reg.prepare_role_assignment(x) for x in (a, b)]
        assert all(d["liveness_readmitted"] == [g.node] and d["liveness_excluded"] == [] for d in draws)
        role = g.record_draw(a)
        if role is None:
            continue
        trials += 1
        assert g.reg.prepare_role_assignment(b)["liveness_excluded"] == [g.node]  # one at a time
        frozen = [b]
        if g.over:
            frozen.append(g.register(monkeypatch))  # nor in a pool frozen while it is busy
        g.answer(a, role)
        for x in frozen:  # done early, it is not put back in a draw whose randomness is out
            assert g.reg.prepare_role_assignment(x)["liveness_excluded"] == [g.node]
    assert g.record == (4, 16) and trials == 12  # 4 of 16 is 25%, at the threshold
    assert "liveness_readmitted" not in g.reg.prepare_role_assignment(g.register(monkeypatch))


def test_a_node_silent_on_trial_rests_again(monkeypatch):
    g = Gate(monkeypatch)
    g.fall(monkeypatch)
    g.rest()
    while (role := g.record_draw(wid := g.register(monkeypatch))) is None:
        pass
    before = g.record[0]
    g.miss(wid, role)
    assert g.record[0] == before + 1
    assert g.reg.prepare_role_assignment(g.register(monkeypatch))["liveness_excluded"] == [g.node]
    last = g.reg.machine.state.records["liveness"][g.node]["last_event"]
    g.reg.advance(last + REST - 2 - g.reg.height)
    early = g.register(monkeypatch)  # registered one height before it has rested
    assert g.reg.workflow(early).height == last + REST - 1
    g.rest()
    assert g.reg.prepare_role_assignment(early)["liveness_excluded"] == [g.node]  # frozen before it had rested
    assert g.reg.prepare_role_assignment(g.register(monkeypatch))["liveness_readmitted"] == [g.node]


def test_the_height_of_the_last_event_is_not_in_a_pool(monkeypatch):
    g = Gate(monkeypatch)
    g.fall(monkeypatch)
    entry = next(e for e in g.reg.workflow(g.register(monkeypatch)).pool if e["node_id"] == g.node)
    assert "last_event" not in entry["liveness_records"] and "on_trial" not in entry


def test_the_rules_are_the_same_through_a_gateway(world):
    """A drawn node that its operator suspended is refused there as anywhere."""
    w = world
    node, _ = w.role("hypothesis")
    assert w.ask()[0] == ALLOWED
    _hold(w, "suspendNode", node)
    w.blocks()
    assert w.ask() == (REFUSED, "node_inactive")
    with pytest.raises(RegistryError, match="not an Active node"):
        w.contribute("hypothesis")
    assert len(VKEYS) == 4

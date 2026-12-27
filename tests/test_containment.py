"""Incident containment on the ledger (ADR 0012 §3.2, §6 checks 5 to 9 and 12).

As in ``test_incident_faults``, no test edits the state to reach a limit's way out: operations and blocks do.
What gateways do is in ``test_containment_gateway``, and the report in ``test_incident_report``.
"""

from __future__ import annotations

import copy
import itertools
from dataclasses import replace
from pathlib import Path

import pytest
import test_gateway
import test_sealed_answers as sealed
from test_beacon import DrandFlow, expression_task
from test_gateway import OKEYS, World
from test_incident_faults import (
    DEADLINE,
    _events,
    _hold,
    _ledger_withdrawal,
    _miss,
    _pass,
    _registered,
)
from test_node_lifecycle import Nodes
from test_state_sync import assert_same_state
from test_third_solver_blind import Table, right
from test_validators import NET

from dgi import schemas, selection
from dgi.config import build_federation, load_config
from dgi.consensus import ConsensusParams
from dgi.incidents import (
    CONTAINABLE,
    MAX_CONTAINED,
    STOPPED,
    build_contain,
    build_release,
    build_stop,
    incident_record,
    record_hash,
)
from dgi.nodes import BY_OPERATOR, BY_VALIDATORS
from dgi.registry import (
    GENESIS_HASH,
    RegistryError,
    build_agreement_claim,
    build_withdrawal_request,
    expiring_workflow_id,
    latest_register_by,
)
from dgi.snapshot import Restorer, make_snapshot, restore_state
from dgi.statetree import canonical
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent
THIRD = selection.CORROBORATION
INCIDENT = "inc-1"
RECORD = incident_record("net", incident_id=INCIDENT, reason_code="manipulation",
                         observed=[{"at": "2026-01-02T03:04:05Z", "what": "it copied the hypothesis"}],
                         evidence=["sha256:" + "0" * 64])
WHY = {"incident_id": INCIDENT, "reason_code": "manipulation", "reason_hash": record_hash(RECORD)}


def contain(w: World, nodes: list[str], roles, *, open_work: bool = False, until: int = 40, valid: int = 30,
            proposer: int = 0, **why) -> dict:
    h = w.registry.height
    return build_contain(w.net, operator_id=f"val-op-{proposer}", operator_key=OKEYS[proposer], roles=roles,
                         nodes={n: w.registry.node(n).validators_version for n in nodes}, authority=BY_VALIDATORS,
                         open_work=open_work, until=h + until, valid_until=h + valid, **{**WHY, **why})


def release(w: World, nodes: list[str], **why) -> dict:
    return build_release(w.net, operator_id="val-op-0", operator_key=OKEYS[0], authority=BY_VALIDATORS,
                         nodes={n: w.registry.node(n).validators_version for n in nodes},
                         valid_until=w.registry.height + 30, **{**WHY, "reason_code": "unfounded", **why})


def by_operator(w: World, node: str, roles) -> dict:
    op, okey = w.okey(node)
    return build_contain(w.net, operator_id=op, operator_key=okey, roles=roles,
                         nodes={node: w.registry.node(node).operator_version}, **WHY)


def freed(w: World, node: str) -> dict:
    op, okey = w.okey(node)
    return build_release(w.net, operator_id=op, operator_key=okey, nodes={node: w.registry.node(node).operator_version},
                         **{**WHY, "reason_code": "resolved"})


def stop(w: World, wid: str | None = None, **why) -> dict:
    return build_stop(w.net, operator_id="val-op-0", operator_key=OKEYS[0], workflow_id=wid or w.wid,
                      valid_until=w.registry.height + 30, **{**WHY, **why})


@pytest.fixture
def world(monkeypatch):
    return World(monkeypatch)


SUBSETS = [(r,) for r in selection.ROLES] + [("hypothesis", "derivation"), selection.ROLES, CONTAINABLE]


# -- check 5: each role, alone and together ------------------------------------------------------------------

@pytest.mark.parametrize("roles", SUBSETS, ids="+".join)
def test_a_contained_node_is_drawn_for_no_barred_role_and_for_any_other(world, monkeypatch, roles):
    w = world
    wid = _registered(w, 1, monkeypatch)
    free = {a["role"]: a["node_id"] for a in w.registry.prepare_role_assignment(wid)["assignments"]}
    for role, node in free.items():  # each node the draw takes, contained in turn
        _pass(w, "containNodes", contain(w, [node], roles, until=12))
        drawn = w.registry.prepare_role_assignment(wid)
        got = {a["role"]: a["node_id"] for a in drawn["assignments"]}
        barred = sorted(set(roles) & set(selection.ROLES))
        assert drawn["barred_roles"] == {node: barred}
        assert not any(got[r] == node for r in barred)
        if role not in roles:
            assert got[role] == node
        assert "inactive_nodes" not in drawn
        w.registry.advance(12)  # it ends by itself
        assert {a["role"]: a["node_id"] for a in w.registry.prepare_role_assignment(wid)["assignments"]} == free
    _pass(w, "containNodes", contain(w, [free["hypothesis"]], roles))
    w.registry.record_role_assignment(w.registry.prepare_role_assignment(wid))


@pytest.mark.parametrize("open_work", [False, True])
@pytest.mark.parametrize("roles", SUBSETS, ids="+".join)
def test_open_work_goes_on_unless_the_containment_stops_it(world, roles, open_work):
    w = world
    node, _ = w.role("hypothesis")
    operator = w.registry.node(node).operator_id
    _pass(w, "containNodes", contain(w, [node], roles, open_work=open_work, until=200))
    if "hypothesis" not in roles or not open_work:
        with pytest.raises(RegistryError, match="do not stop"):
            _ledger_withdrawal(w, w.wid, "hypothesis", node, "contained")
        w.contribute("hypothesis")
        assert w.registry.workflow(w.wid).contributed["hypothesis"]
        return
    with pytest.raises(RegistryError, match="is contained"):
        w.contribute("hypothesis")
    with pytest.raises(RegistryError, match="no signature"):
        w.registry._append("recordWithdrawal", {**build_withdrawal_request(
            w.net, workflow_id=w.wid, role="hypothesis", node_id=node, reason="contained", signer_kind="ledger",
            signer_id="", key=None), "signature": "x"})
    _ledger_withdrawal(w, w.wid, "hypothesis", node, "contained")
    wf = w.registry.workflow(w.wid)
    assert wf.withdrawals[-1]["reason"] == "contained" and _events(w, node) == {}
    assert operator in wf.withdrawn_operators and operator not in {a["operator_id"] for a in wf.current}
    w.contribute("hypothesis")  # the node the role moved to


def test_a_replacement_and_the_third_solver_are_drawn_around_a_contained_node(world):
    w = world
    reg, wf = w.registry, w.registry.workflow(w.wid)
    node, _ = w.role("derivation")
    request = build_withdrawal_request(w.net, workflow_id=w.wid, role="derivation", node_id=node, reason="withdrawn",
                                       signer_kind="operator", signer_id=w.okey(node)[0], key=w.okey(node)[1])
    claim = build_agreement_claim(w.net, workflow_id=w.wid, requester_key=w.fed.requester.key)["signature"]
    third = selection.corroborator(wf.pool, wf.assignment["seed"]["value"], w.wid, wf.requirements, wf.current, set())
    second = reg.prepare_withdrawal(request)["result"]
    a = next(x["node_id"] for x in second["assignments"] if x["role"] == "derivation")
    b = third["assignments"][0]["node_id"]
    _pass(w, "containNodes", contain(w, [a], ["derivation"]))
    during = reg.prepare_withdrawal(request)["result"]
    assert during["barred_roles"] == {a: ["derivation"]}
    assert a not in {x["node_id"] for x in during["assignments"] if x["role"] == "derivation"}
    assert "barred_roles" not in reg.prepare_corroboration(w.wid, claim)["result"]
    _pass(w, "containNodes", contain(w, [b], [THIRD]))
    result = reg.prepare_corroboration(w.wid, claim)["result"]
    assert result["barred_roles"] == {b: [THIRD]} and b not in {x["node_id"] for x in result["assignments"]}


def test_a_fixed_assignment_does_not_pass_a_containment_by(world, monkeypatch):
    w = world
    nodes = {r: w.role(r)[0] for r in selection.ROLES}
    w.fed.workflow.selection = replace(w.fed.workflow.selection, mode="fixed", fixed_roles=nodes)
    wid = _registered(w, 1, monkeypatch)
    _pass(w, "containNodes", contain(w, [nodes["review"]], ["review"]))
    drawn = w.registry.prepare_role_assignment(wid)
    assert drawn["outcome"] == "insufficient" and drawn["unmet"] == [f"review: node {nodes['review']} is contained"]
    w.registry.advance(40)
    assert w.registry.prepare_role_assignment(wid)["outcome"] == "assigned"


def test_a_node_kept_out_of_solving_does_not_count_as_an_eligible_solver():
    entry = {"operator_id": "o", "barred": ["derivation", "hypothesis"]}
    assert selection._can_solve([entry, {**entry, "barred": ["review"]}, {"operator_id": "p"},
                                 {**entry, "barred": ["hypothesis"]}]) == [
        {**entry, "barred": ["review"]}, {"operator_id": "p"}, {**entry, "barred": ["hypothesis"]}]


def test_a_run_moves_on_from_a_contained_holder_at_once(world, monkeypatch):
    w = world
    orig, hit = w.registry.record_role_assignment, []

    def record(payload):
        out = orig(payload)
        hit.append(payload["assignments"][1]["node_id"])
        _pass(w, "containNodes", contain(w, hit[:1], ["derivation"], open_work=True))
        return out
    monkeypatch.setattr(w.registry, "record_role_assignment", record)
    result = w.fed.workflow.run(w.tasks[1])
    moved = w.registry.workflow(result.workflow_id).withdrawals
    assert result.ran and [(x["node_id"], x["reason"]) for x in moved] == [(hit[0], "contained")]


# -- item 7: silence under it is not counted --------------------------------------------------------------------

@pytest.mark.parametrize("case", ["to the end", "ended by itself", "released", "renewed after the deadline",
                                  "renewed for new roles only", "released after the deadline"])
def test_a_deadline_missed_while_open_work_was_stopped_is_not_counted(world, case):
    w = world
    node, _ = w.role("hypothesis")
    _pass(w, "containNodes", contain(w, [node], ["hypothesis"], open_work=True,
                                     until=20 if case == "ended by itself" else 200))
    if case.endswith("after the deadline"):
        w.registry.advance(DEADLINE)
    if case.startswith("renewed"):
        _pass(w, "containNodes", contain(w, [node], ["hypothesis"], open_work="only" not in case, until=300))
    if case.startswith("released"):
        _pass(w, "releaseNodes", release(w, [node]))
        with pytest.raises(RegistryError, match="do not stop"):
            _ledger_withdrawal(w, w.wid, "hypothesis", node, "contained")
    assert _miss(w, node) == {}


@pytest.mark.parametrize("case", ["another role", "new roles only", "too late", "over before its turn"])
def test_a_deadline_missed_for_another_reason_is_counted(world, case):
    w = world
    role = "review" if case == "over before its turn" else "hypothesis"
    node, _ = w.role(role)
    if case == "too late":
        w.registry.advance(DEADLINE + 1)
    payload = contain(w, [node], ["derivation"] if case == "another role" else [role],
                      open_work=case != "new roles only", until=6 if role == "review" else 200, valid=5)
    _pass(w, "containNodes", payload)
    if role == "review":
        w.registry.advance(payload["body"]["until"] - w.registry.height)
        w.contribute("hypothesis")
        w.contribute("derivation")
    assert _miss(w, node, role) == {"missed_deadline": 1}


# -- check 6: who may do it ----------------------------------------------------------------------------------------

def test_the_validators_need_more_than_two_thirds(world):
    w = world
    node, _ = w.role("hypothesis")
    for operation, payload, done in (
            ("containNodes", contain(w, [node], ["review"]), lambda: w.registry.node(node).containments),
            ("stopWorkflow", stop(w), lambda: w.registry.workflow(w.wid).stopped)):
        w.registry._append(operation, payload)
        votes = w.approvals(operation, payload, 0, 1, 2)
        for a in votes[:2]:
            w.registry._append("approveValidatorChange", a)
        assert not done()
        w.registry._append("approveValidatorChange", votes[2])
        assert done()
    assert w.registry.workflow(w.wid).stopped == {"height": w.registry.height, **WHY}


class Barred(Nodes):
    """Builders for a bare chain."""

    def contain(self, nodes, *, proposer: int = 1, by: str = BY_VALIDATORS, **kw) -> dict:
        attr = "operator_version" if by == BY_OPERATOR else "validators_version"
        body = {"roles": ["review"], **({"until": self.height + 40, "valid_until": self.until()}
                                        if by == BY_VALIDATORS else {}), **WHY, **kw}
        named = nodes if isinstance(nodes, dict) else {n: getattr(self.rec(n), attr) for n in nodes}
        return build_contain(NET, operator_id=f"op-{proposer}", operator_key=self.okeys[proposer], authority=by,
                             nodes=named, **body)

    def release(self, nodes, *, proposer: int = 1, by: str = BY_VALIDATORS, **kw) -> dict:
        attr = "operator_version" if by == BY_OPERATOR else "validators_version"
        body = {"valid_until": self.until() if by == BY_VALIDATORS else None, **WHY, "reason_code": "resolved", **kw}
        return build_release(NET, operator_id=f"op-{proposer}", operator_key=self.okeys[proposer], authority=by,
                             nodes={n: getattr(self.rec(n), attr) for n in nodes}, **body)

    def passed(self, op: str, payload: dict) -> None:
        from dgi.validators import proposal_id
        self.ok((op, payload))
        self.approve(proposal_id(op, payload["body"]), 0, 1, 2)


def test_an_operator_contains_only_its_own_nodes_and_stops_no_open_work():
    c = Barred()
    mine, other = c.node(1, 0), c.node(2, 1)

    def own(nodes, **kw):
        return c.contain(nodes, proposer=0, by=BY_OPERATOR, **kw)
    c.refused("containNodes", own([other]), "contains only its own nodes")
    c.refused("containNodes", own([mine, other]), "contains only its own nodes")
    c.refused("containNodes", own([mine], open_work=True), "stops no open work")
    c.refused("containNodes", own([mine], until=c.height + 9), "are null")
    c.refused("containNodes", own([mine], valid_until=c.height + 9), "are null")
    c.refused("containNodes", {**own([mine]), "operator_signature": own([other])["operator_signature"]}, "signature")
    c.refused("containNodes", own({mine: 1}), "operator version")
    c.refused("containNodes", c.contain([mine], proposer=0, by="somebody"), "authority is one of")
    c.refused("releaseNodes", c.release([mine], proposer=0, by=BY_OPERATOR), "not contained by its operator")
    first = own([mine])
    c.ok(("containNodes", first))
    c.refused("containNodes", first, "operator version")  # once
    c.passed("containNodes", c.contain([mine], roles=["hypothesis"]))
    held = c.rec(mine).containments
    assert held[BY_OPERATOR]["roles"] == ["review"] and held[BY_VALIDATORS]["roles"] == ["hypothesis"]
    # Neither lifts the other's.
    c.refused("releaseNodes", c.release([mine], proposer=0, by=BY_OPERATOR, incident_id="inc-2"), "for incident inc-2")
    c.refused("releaseNodes", c.release([mine], proposer=0, by=BY_OPERATOR, valid_until=99), "valid_until is null")
    c.ok(("releaseNodes", c.release([mine], proposer=0, by=BY_OPERATOR)))
    assert set(c.rec(mine).containments) == {BY_VALIDATORS} and c.rec(mine).operator_version == 2
    c.passed("releaseNodes", c.release([mine]))
    assert c.rec(mine).containments[BY_VALIDATORS]["until"] == c.height


RESULT = ("assignments", "outcome", "rankings", "weakened", "unmet", "barred_roles")


def _result(w: World, wid: str) -> dict:
    """What the draw gives, without the grants' epochs and numbers."""
    return {k: v for k, v in w.registry.prepare_role_assignment(wid).items() if k in RESULT}


def test_an_operators_containment_acts_on_pools_frozen_after_it_only(world, monkeypatch):
    w = world
    before = _registered(w, 1, monkeypatch)
    drawn = w.registry.prepare_role_assignment(before)
    node = drawn["assignments"][0]["node_id"]
    w.registry._append("containNodes", by_operator(w, node, ["hypothesis"]))
    assert _result(w, before) == {k: v for k, v in drawn.items() if k in RESULT}
    after = _registered(w, 2, monkeypatch)
    entry = {e["node_id"]: e for e in w.registry.workflow(after).pool}[node]
    assert entry["barred"] == ["hypothesis"]
    result = w.registry.prepare_role_assignment(after)
    assert result["barred_roles"] == {node: ["hypothesis"]} and result["assignments"][0]["node_id"] != node
    w.registry._append("releaseNodes", freed(w, node))  # nor does lifting it change that pool's draw
    assert _result(w, after) == {k: v for k, v in result.items() if k in RESULT}
    w.registry.record_role_assignment(w.registry.prepare_role_assignment(after))
    assert "barred" not in {e["node_id"]: e for e in w.registry.workflow(_registered(w, 0, monkeypatch)).pool}[node]
    w.contribute("hypothesis")  # and its open work was its to finish throughout


def test_what_an_operation_may_say():
    c = Barred()
    a, b = c.node(1), c.node(2)
    bad = [({"roles": []}, "one or more"), ({"roles": ["synthesis"]}, "one or more"), ({"roles": [1]}, "one or more"),
           ({"open_work": 1}, "true or false"), ({"incident_id": "a b"}, "identifier"), ({"incident_id": 3}, "identifier"),
           ({"reason_code": "dislike"}, "reason_code"), ({"reason_code": ["abuse"]}, "reason_code"),
           ({"reason_hash": "sha256:x"}, "reason_hash"), ({"until": None}, "until"), ({"until": c.height}, "until"),
           ({"until": c.height + 2 + ConsensusParams().node_suspension_max}, "node_suspension_max")]
    for change, match in bad:
        c.refused("containNodes", c.contain([a], **change), match)
    c.m.check("containNodes", c.contain([a], until=c.height + 1 + ConsensusParams().node_suspension_max), keep=False)
    swapped = c.contain([a, b])
    swapped["body"]["nodes"].reverse()
    c.refused("containNodes", swapped, "in order")
    swapped["body"]["nodes"] = [swapped["body"]["nodes"][0]] * 2
    c.refused("containNodes", swapped, "in order")
    for nodes in ([], [{"node_id": a}], [{"node_id": a, "version": True}], [{"node_id": [], "version": 0}], None):
        swapped["body"]["nodes"] = nodes
        c.refused("containNodes", swapped, "1 to 16 nodes")
    c.refused("containNodes", c.contain({"nobody": 0}), "unknown node")
    c.refused("containNodes", c.contain({a: 1, b: 3}), "changed since")
    unsorted = c.contain([a], roles=["hypothesis", "review"])
    unsorted["body"]["roles"].reverse()
    c.refused("containNodes", unsorted, "in order")
    c.refused("releaseNodes", c.release([a]), "no node named is contained")
    c.refused("releaseNodes", c.release([a], reason_code="abuse"), "reason_code")
    assert "malformed" in c.m.check("containNodes", {"body": {}}, keep=False).log
    with pytest.raises(schemas.SchemaError):
        incident_record("net", incident_id="x", reason_code="abuse", observed=[])
    assert record_hash({**RECORD, "incident_id": "inc-2"}) != WHY["reason_hash"]


def test_each_authority_keeps_one_containment_and_a_newer_one_replaces_it():
    c = Barred()
    a = c.node(1)
    c.passed("containNodes", c.contain([a], roles=["hypothesis", "review"], open_work=True))
    first = c.rec(a).containments[BY_VALIDATORS]
    end = first["until"]
    assert first["stopped"] == {"hypothesis": [c.height, end], "review": [c.height, end]}
    began = c.height
    c.passed("containNodes", c.contain([a], roles=["review"], open_work=True, incident_id="inc-2"))
    now = c.rec(a).containments[BY_VALIDATORS]
    assert now["roles"] == ["review"] and now["incident_id"] == "inc-2" and now["from"] == c.height
    assert now["stopped"] == {"hypothesis": [began, c.height], "review": [began, now["until"]]}
    c.refused("releaseNodes", c.release([a]), "for incident inc-1")  # it was replaced
    c.ok(("exitNode", c.exit(a)))
    assert set(c.rec(a).containments) == {BY_VALIDATORS}
    c.refused("containNodes", c.contain([a]), "has exited")


def test_an_operator_s_containment_goes_with_its_node():
    c = Barred()
    a = c.node(1)
    c.ok(("containNodes", c.contain([a], proposer=0, by=BY_OPERATOR)))
    c.ok(("exitNode", c.exit(a)))
    assert c.rec(a).containments == {}


def test_neither_authority_s_versions_block_the_other(world):
    w = world
    node, _ = w.role("hypothesis")
    payload = contain(w, [node], ["hypothesis"], open_work=True)
    w.registry._append("containNodes", payload)
    w.registry._append("containNodes", by_operator(w, node, ["review"]))  # it changes the node in between
    for a in w.approvals("containNodes", payload, 0, 1, 2):
        w.registry._append("approveValidatorChange", a)
    assert set(w.registry.node(node).containments) == {BY_OPERATOR, BY_VALIDATORS}


# -- check 7: every row of §4 is left by operations alone ------------------------------------------------------------

@pytest.mark.parametrize("way", ["its height", "released"])
def test_a_node_whose_open_work_was_stopped_is_drawn_again_afterwards(world, monkeypatch, way):
    w = world
    node, _ = w.role("hypothesis")
    _pass(w, "containNodes", contain(w, [node], CONTAINABLE, open_work=True))
    _ledger_withdrawal(w, w.wid, "hypothesis", node, "contained")
    if way == "released":
        _pass(w, "releaseNodes", release(w, [node]))
    else:
        w.registry.advance(40)
    drawn = set()
    for i in range(12):
        wid = f"wf-again-{i}.r{w.registry.height + 900}"
        w.fed.workflow._assign(w.tasks[i % 3], wid)
        drawn |= {a["node_id"] for a in w.registry.workflow(wid).current}
        assert "barred_roles" not in w.registry.workflow(wid).assignment
    assert node in drawn


# -- check 9: several nodes in one operation ---------------------------------------------------------------------------

def test_sixteen_nodes_are_contained_and_one_that_changed_is_left_out():
    c = Barred()
    ids = [c.node(i, i % 3) for i in range(MAX_CONTAINED + 1)]
    c.refused("containNodes", c.contain(ids), "1 to 16 nodes")
    payload = c.contain(ids[:16])
    from dgi.validators import proposal_id
    c.ok(("containNodes", payload))
    other = c.contain([ids[3]], roles=["hypothesis"], proposer=2)
    c.passed("containNodes", other)
    c.ok(("exitNode", c.exit(ids[5], 5 % 3)))
    c.approve(proposal_id("containNodes", payload["body"]), 0, 1, 2)
    assert {n: tuple(c.rec(n).containments.get(BY_VALIDATORS, {}).get("roles", ())) for n in ids} == {
        **dict.fromkeys(ids[:16], ("review",)), ids[3]: ("hypothesis",), ids[5]: (), ids[16]: ()}
    # The release of all of them lifts what it named, and leaves alone what has changed since.
    lift = c.release(ids[:16])
    c.ok(("releaseNodes", lift))
    c.passed("containNodes", c.contain([ids[7]], roles=["derivation"], proposer=2, incident_id="inc-2"))
    c.approve(proposal_id("releaseNodes", lift["body"]), 0, 1, 2)
    held = {n for n in ids if (x := c.rec(n).containments.get(BY_VALIDATORS)) and c.height < x["until"]}
    assert held == {ids[7]}


# -- check 8: a stopped workflow, at each stage ----------------------------------------------------------------------------

# The registry call before which it is stopped, and which of the calls of that name.
STAGES = [("record_beacon", 0), ("record_role_assignment", 0), *(("record_checkpoint", i) for i in range(3))]
CHECKED = [*STAGES, ("publish_answer", 0), ("publish_answer", 1), ("reveal_checks", 0), ("comparison_pending", 0),
           ("attest_checks", 0), ("attest_checks", 1), ("submit_synthesis", 0)]
CLAIMED = [("assign_corroboration", 0), ("record_checkpoint", 3), ("submit_synthesis", 0)]
CASES = [("checked", s) for s in CHECKED] + [("claimed", s) for s in CLAIMED]


def _tally(w: World) -> dict:
    """Everything that counts something against someone."""
    s = w.registry.machine.state
    liveness = {n: {k: v for k, v in r.items() if k not in ("assigned", "last_event")}
                for n, r in s.records.get("liveness", {}).items()}
    return {"liveness": {n: r for n, r in liveness.items() if any(r.values())},
            "reveals": {k: dict(v) for k, v in s.reveal_records.items()},
            "claims": sum(v["bad"] for v in s.claim_records.values()), "syntheses": dict(s.missed_syntheses)}


@pytest.mark.parametrize(("kind", "stage"), CASES, ids=[f"{k}-{n}-{i}" for k, (n, i) in CASES])
def test_a_workflow_stopped_at_any_stage_counts_nothing_against_anyone(monkeypatch, kind, stage):
    tasks = load_tasks(ROOT / "benchmarks" / ("nocheck-confirm.jsonl" if kind == "claimed" else "math-120.jsonl"))[:3]
    build = test_gateway.build_federation
    monkeypatch.setattr(test_gateway, "load_tasks", lambda path: tasks)
    if kind == "claimed":  # everyone gives the right answer, so the answers agree and a third solver is asked for
        monkeypatch.setattr(test_gateway, "build_federation", lambda cfg, ts, **kw: build(cfg, ts, providers={
            c.spec.node_id: Table(c.spec.model.model_id, {t.task_id: right(0, t) for t in ts}) for c in cfg.nodes}, **kw))
    w = World(monkeypatch, params=ConsensusParams(workflow_retention=50, max_comparisons_per_block=1))
    reg, sel = w.registry, w.fed.workflow.selection
    for role in selection.ROLES:
        w.contribute(role)
    _pass(w, "stopWorkflow", stop(w))
    if kind == "claimed":
        w.fed.workflow.selection = replace(sel, acceptance="high_stakes")
    before, wids, seen = _tally(w), [], itertools.count()
    name = "append_beacon" if stage[0] == "record_beacon" else stage[0]
    orig = getattr(reg, name)

    def hooked(*args, **kw):
        if next(seen) == stage[1]:
            wids.append(next(reversed(reg.machine.state.workflows)))
            _pass(w, "stopWorkflow", stop(w, wids[0]))
            with pytest.raises(RegistryError, match="was stopped"):
                reg._append("stopWorkflow", stop(w, wids[0]))
        return orig(*args, **kw)
    with monkeypatch.context() as mp:
        mp.setattr(reg, name, hooked)
        result = w.fed.workflow.run(tasks[1])
    assert wids == [result.workflow_id]
    wf = reg.workflow(wids[0])
    if stage[0] == "comparison_pending":
        assert wf.checks["revealed"] is not None
    assert not result.ran and result.status == STOPPED == wf.outcome == result.assignment_outcome
    assert result.record["stopped"] == {"height": wf.ended_at, **WHY} and wf.syntheses == []
    assert "active" not in wf.grant_status.values() and reg.machine.open_role_count() == 0
    machine = reg.machine
    # Every operation left to make on it is refused.
    first = tasks[1].task_id
    for op, payload in (("missedReveal", {"network_id": w.net, "workflow_id": wids[0]}),
                        ("missedSynthesis", {"network_id": w.net, "workflow_id": wids[0]})):
        if wf.checks is not None:
            assert "was stopped" in machine.check(op, payload, keep=False).log
    again = w.fed.workflow.run(tasks[1])  # at once, and it runs to its end
    assert again.ran and again.task_id == first and again.workflow_id != wids[0]
    after = _tally(w)
    counted = {k: {"due": v["due"], "missed": 0} for k, v in after["reveals"].items()}
    assert after["reveals"] == counted  # the second one's reveal may be due, and is not missed
    reg.advance(1100)  # past every window it had
    now = _tally(w)
    assert {k: v for k, v in now.items() if k != "reveals"} == {k: v for k, v in before.items() if k != "reveals"}
    # A reveal made before the stop counts as made. One not made is not due.
    made = wf.checks is not None and wf.checks["revealed"] is not None
    assert all(v == {"due": 1 + made, "missed": 0} for v in now["reveals"].values())
    assert wids[0] not in machine.state.workflows and wids[0] in machine.archive  # it retired like any other


def test_a_workflow_that_has_ended_or_is_not_there_can_not_be_stopped(world):
    w = world
    done = w.fed.workflow.run(w.tasks[1]).workflow_id
    for wid, match in ((done, "ended at height"), ("wf-none", "unknown workflow")):
        with pytest.raises(RegistryError, match=match):
            w.registry._append("stopWorkflow", stop(w, wid))
    # One that ends in the block in which the stop passes, or before, keeps its end.
    wid = _run_to_synthesis(w)
    payload = stop(w, wid[0])
    w.registry._append("stopWorkflow", payload)
    wid[1]()
    for a in w.approvals("stopWorkflow", payload, 0, 1, 2):
        w.registry._append("approveValidatorChange", a)
    wf = w.registry.workflow(wid[0])
    assert wf.stopped is None and wf.syntheses and not w.registry.machine.state.validator_proposals


def test_a_workflow_that_ends_in_the_block_of_the_stop_keeps_its_end(world, monkeypatch):
    wid, synthesize = _run_to_synthesis(world)
    _stopped_in_the_next_block(world.registry, wid, monkeypatch, synthesize)
    wf = world.registry.workflow(wid)
    assert wf.syntheses and wf.outcome != STOPPED and wf.ended_at == world.registry.height


def _run_to_synthesis(w: World):
    held = []
    orig = w.registry.submit_synthesis
    w.registry.submit_synthesis = held.append
    result = w.fed.workflow.run(w.tasks[2])
    w.registry.submit_synthesis = orig
    return result.workflow_id, lambda: orig(held[0])


def test_what_was_counted_before_the_stop_stays(world):
    w = world
    node, _ = w.role("hypothesis")
    assert _miss(w, node) == {"missed_deadline": 1}
    _pass(w, "stopWorkflow", stop(w))
    w.registry.advance(DEADLINE * 3)
    assert _events(w, node) == {"missed_deadline": 1}


@pytest.fixture
def drand_cfg():
    return load_config(sealed.CONFIG)


def _stopped_in_the_next_block(reg, wid: str, monkeypatch, block=None) -> None:
    """As an approved ``stopWorkflow`` does it, on a ledger whose genesis lists no validators to approve one, or
    in the very ``block`` in which something else happens."""
    m = reg.machine
    orig = m._end_validators

    def end(height, *args):
        orig(height, *args)
        m._apply_incident_proposal({"kind": "stopWorkflow", "workflow_id": wid, **WHY}, height)
    with monkeypatch.context() as mp:
        mp.setattr(m, "_end_validators", end)
        (block or (lambda: reg.advance(1)))()
    assert (m.state.workflows[wid].stopped is None) == (block is not None)


def test_a_stopped_workflow_holds_up_no_other_in_the_settlement_queue(drand_cfg, monkeypatch):
    """On a drand network the queue's head waits for its round. The workflow behind it may be stopped, wait its
    turn and be past its retention; then the head is stopped too."""
    f = DrandFlow(drand_cfg, expression_task()).contribute().publish()
    f.m.params = f.reg.orderer.app.params = replace(f.m.params, workflow_retention=1)
    f.reveal()
    f.tick(9000)  # so that no two uses name the same round
    g = copy.copy(f)
    g.wid, g.arts = expiring_workflow_id("wf-second", f.reg.height + 60), {}
    g.register()
    g.contribute().publish()
    g.reveal()
    f.tick(9000)
    last = copy.copy(f)
    last.wid, last.arts = expiring_workflow_id("wf-third", latest_register_by(f.reg)), {}
    last.register()
    last.contribute().publish()
    last.reveal()
    state = f.m.state
    assert state.queued() == [f.wid, g.wid, last.wid] and g.use("points")
    _stopped_in_the_next_block(f.reg, g.wid, monkeypatch)
    assert g.use("points") is None and state.queued() == [f.wid, g.wid, last.wid]
    f.tick(blocks=100)
    assert g.wid in state.workflows  # held: the queue still names it
    assert "settlement queue" in f.m.retirement_hold(state.workflows[g.wid], state.height)
    f.relay(last.named("points"))
    assert state.queued() == [f.wid, g.wid, last.wid]
    _stopped_in_the_next_block(f.reg, f.wid, monkeypatch)
    f.tick(blocks=3)
    assert state.queued() == [] and last.cr["outcomes_settled_at"] and f.m.state.workflows[f.wid].checks["outcomes"] == {}
    f.tick(blocks=3)
    assert g.wid not in state.workflows


def test_a_workflow_waiting_for_its_draws_round_is_stopped(drand_cfg, monkeypatch):
    f = DrandFlow(drand_cfg, expression_task(), register=False)
    f.reg.register_workflow(f.registration())
    r = f.named("draw")
    _stopped_in_the_next_block(f.reg, f.wid, monkeypatch)
    assert f.use("draw") is None and r not in f.m.state.beacon_wanted
    f.reg.advance(f.m.params.assignment_window + 5)
    assert f.wf.outcome == STOPPED


def test_a_calibration_set_with_a_stopped_workflow_is_revealed_and_the_rest_scored(monkeypatch):
    three = load_tasks(ROOT / "benchmarks" / "nocheck-explore.jsonl")[:3]
    fed = build_federation(load_config(sealed.CONFIG), three, clock=True)
    secret, key_ = sealed._commit(fed, three)
    orig = fed.registry.record_role_assignment

    def record(payload):
        out = orig(payload)
        wids.append(payload["workflow_id"])
        if len(wids) == 1:
            _stopped_in_the_next_block(fed.registry, wids[0], monkeypatch)
        return out
    wids = []
    monkeypatch.setattr(fed.registry, "record_role_assignment", record)
    results = [fed.workflow.run(t) for t in three]
    assert [r.ran for r in results] == [False, True, True] and results[0].workflow_id == wids[0]
    sealed._reveal(fed.registry, secret, key_)
    assert all(fed.registry.workflow(r.workflow_id).calibration_set == "cal-1" for r in results)
    sealed._score_all(fed, results[1:])
    assert fed.registry.workflow(results[1].workflow_id).sealed_score is not None


# -- check 12: the state ---------------------------------------------------------------------------------------------------

def test_a_snapshot_with_contained_nodes_restores_the_same_state():
    c = Barred()
    a, b, _ = c.node(1), c.node(2), c.node(3)
    c.ok(("containNodes", c.contain([a], proposer=0, by=BY_OPERATOR)))
    c.passed("containNodes", c.contain([a, b], open_work=True))
    c.ok(("containNodes", c.contain([b], roles=["hypothesis"])))
    meta, chunks = make_snapshot(c.m.state, chain_id=NET, genesis_hash="g", height=c.height, block_hash=GENESIS_HASH)
    r = Restorer(meta)
    for i, chunk in enumerate(chunks):
        r.apply(i, chunk)
    assert_same_state(restore_state(r.leaves, meta["scalars"]), c.m.state)


def test_a_state_that_contains_nothing_is_written_as_before(world):
    s = world.registry.machine.state
    node, wf = next(iter(s.nodes.values())), next(iter(s.workflows.values()))
    assert b'"containments"' not in canonical(node) and b'"stopped"' not in canonical(wf)
    assert not any("barred" in e for e in wf.pool)
    _hold(world, "suspendNode", node.node_id)
    assert b'"containments"' not in canonical(node)

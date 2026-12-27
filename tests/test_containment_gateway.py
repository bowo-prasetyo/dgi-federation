"""Containment and a stopped workflow at the gateways (ADR 0012 §3.2, §6 checks 5, 6, 8 and 10)."""

from __future__ import annotations

import copy

import pytest
from test_containment import (
    WHY,
    by_operator,
    contain,
    freed,
    release,
    stop,
)
from test_gateway import INTERVAL, OKEYS, REASON, World, _forge
from test_gateway_network import Net, _services
from test_incident_faults import _pass

from dgi.gateway import (
    ALLOWED,
    CALL_MODEL,
    COLLECT_ARTIFACT,
    READ_ARTIFACT,
    REFUSED,
    WRITE_ARTIFACT,
    NoticeRefused,
    build_request,
)
from dgi.nodes import build_suspend
from dgi.selection import ROLES

LIMITS = {CALL_MODEL: 9, READ_ARTIFACT: 9, WRITE_ARTIFACT: 9, COLLECT_ARTIFACT: 9}
NOTICED = (REFUSED, "restricted_by_notice")


@pytest.fixture
def world(monkeypatch):
    return World(monkeypatch, limits=LIMITS)


def collect(w: World, role: str, digest: str, gw: int = 0) -> tuple[str, str]:
    """The requester asks for what ``role`` contributed."""
    wf, g, rid = w.registry.workflow(w.wid), w.gateways[gw], w.fed.requester.requester_id
    grant = next(gid for gid, x in wf.grants.items() if x["capability"]["scope"]["role"] == role)
    s = g.standing(f"requester/{rid}")
    d = g.decide(build_request(w.net, gateway_id=g.gateway_id, node_id=rid, key=w.fed.requester.key, workflow_id=w.wid,
                               grant_id=grant, action=COLLECT_ARTIFACT, resource=digest, sequence=s["sequence"],
                               authorization_epoch=0, valid_until=s["upper"] + 50))
    return d.outcome, d.reason


def settle(w: World, times: int = 3) -> None:
    for _ in range(times):  # the proposal, then its approvals
        w.gw.relay()
        w.blocks()


def give(w: World, operation: str, payload: dict, gw: int = 0) -> str:
    return w.gateways[gw].accept_notice(operation, payload, w.approvals(operation, payload, 0, 1, 2))


def last(w: World) -> str:
    return w.gw.log.lines[-1]["event"]["body"]["outcome"]


# -- check 5 ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("open_work", [False, True])
@pytest.mark.parametrize("barred", ROLES)
def test_a_contained_role_uses_nothing_and_the_nodes_other_roles_do(world, barred, open_work):
    w = world
    hypothesis = w.contribute("hypothesis") if barred == "review" else None
    w.blocks()
    asks = {"hypothesis": () if hypothesis else ("hypothesis",), "derivation": ("derivation",),
            "review": ("review", READ_ARTIFACT, hypothesis) if hypothesis else ("review",)}
    asks = {r: a for r, a in asks.items() if a}
    # Every holder is contained, in one role only.
    _pass(w, "containNodes", contain(w, sorted(w.role(r)[0] for r in asks), [barred], open_work=open_work))
    w.blocks()
    for role, ask in asks.items():
        stopped = open_work and role == barred
        assert w.ask(*ask) == ((REFUSED, "node_contained") if stopped else (ALLOWED, "authorized"))
    assert w.gw.sender_key(w.role(barred)[0]) is not None  # it may still write messages: for its other roles
    w.blocks(40)
    assert w.ask(*asks[barred]) == (ALLOWED, "authorized")  # it ended by itself
    w.blocks(2)
    report = w.report()
    assert report["outcomes"]["violation"] == report["outcomes"]["overtaken"] == 0


def test_the_requester_still_collects_what_a_contained_node_wrote(world):
    w = world
    made = {r: w.contribute(r) for r in ROLES}
    node = w.registry.workflow(w.wid).holder("derivation")["node_id"]
    _pass(w, "containNodes", contain(w, [node], ROLES, open_work=True))
    w.blocks()
    assert collect(w, "derivation", made["derivation"]) == (ALLOWED, "authorized")


# -- checks 8 and 10: notices --------------------------------------------------------------------------------------

def test_a_containment_as_a_notice_stops_the_barred_role_in_an_outage(world):
    w = world
    w.blocks()
    w.cut()
    a, b = w.role("hypothesis")[0], w.role("derivation")[0]
    payload = contain(w, [a, b], ["hypothesis"], open_work=True)
    with pytest.raises(NoticeRefused, match="more than two thirds"):
        w.gw.accept_notice("containNodes", payload, w.approvals("containNodes", payload, 0, 1))
    assert w.ask() == (ALLOWED, "authorized")
    give(w, "containNodes", payload)
    assert w.ask() == NOTICED
    assert w.ask("derivation") == (ALLOWED, "authorized")  # it is contained as a hypothesis solver only
    assert w.gw.sender_key(a) is not None
    w.now += 5 * INTERVAL
    assert w.ask() == NOTICED
    w.cut(False)
    settle(w)
    assert w.gw.notices == {} and last(w) == "answered" and w.ask() == (REFUSED, "node_contained")
    _pass(w, "releaseNodes", release(w, [a, b]))
    w.blocks()
    assert w.ask() == (ALLOWED, "authorized")
    w.blocks(3)
    report = w.report()
    assert report["notices"][0]["outcome"] == "reaffirmed" and report["notices"][0]["applied_at"]
    assert report["outcomes"]["violation"] == 0


def test_a_stopped_workflow_is_neither_read_nor_collected_from_a_notice_on(world):
    w = world
    made = {r: w.contribute(r) for r in ("hypothesis", "derivation")}
    w.blocks()
    review = ("review", READ_ARTIFACT, made["hypothesis"])
    node, grant = w.role("review")
    assert w.ask(*review) == (ALLOWED, "authorized")
    assert collect(w, "hypothesis", made["hypothesis"]) == (REFUSED, "role_open")
    w.cut()
    payload = stop(w)
    give(w, "stopWorkflow", payload)
    assert w.ask(*review) == NOTICED and collect(w, "hypothesis", made["hypothesis"]) == NOTICED
    w.cut(False)
    settle(w)
    assert w.registry.workflow(w.wid).stopped and w.gw.notices == {} and last(w) == "answered"
    assert w.ask(*review, node_id=node, grant_id=grant) == (REFUSED, "workflow_stopped")
    assert collect(w, "hypothesis", made["hypothesis"]) == (REFUSED, "workflow_stopped")
    w.blocks(2)
    row = w.report()["notices"][0]
    assert (row["outcome"], row["target"]) == ("reaffirmed", ["workflow", w.wid]) and row["applied_at"]


def test_what_its_requester_could_collect_stops_too(world):
    w = world
    made = {r: w.contribute(r) for r in ROLES}
    w.blocks()
    assert collect(w, "review", made["review"]) == (ALLOWED, "authorized")
    _pass(w, "stopWorkflow", stop(w))
    w.blocks()
    assert collect(w, "review", made["review"]) == (REFUSED, "workflow_stopped")
    assert w.gw.store.has(made["review"])  # kept: it is evidence


def test_what_stops_nothing_at_a_gateway_is_no_notice(world):
    w = world
    node, _ = w.role("hypothesis")
    for operation, payload in (("containNodes", contain(w, [node], ["hypothesis"])),
                               ("containNodes", by_operator(w, node, ["hypothesis"]))):
        with pytest.raises(NoticeRefused, match="nothing to stop"):
            give(w, operation, payload)
    with pytest.raises(NoticeRefused, match="does not restrict"):
        give(w, "releaseNodes", release(w, [node]))
    for operation, payload, match in (
            ("containNodes", {"body": {"authority": "validators", "open_work": True}}, "malformed"),
            ("stopWorkflow", {"body": {}}, "malformed"), ("stopWorkflow", stop(w, "wf-none"), "unknown workflow"),
            ("containNodes", contain(w, [node], ["hypothesis"], open_work=True, until=0), "until")):
        with pytest.raises((NoticeRefused, KeyError), match=match):
            w.gw.accept_notice(operation, payload, [])
    assert w.ask() == (ALLOWED, "authorized")


def test_a_containment_notice_holds_for_each_node_until_the_ledger_has_moved_past_it(world):
    w = world
    a, b = w.role("hypothesis")[0], w.role("derivation")[0]
    payload = contain(w, [a, b], ["derivation", "hypothesis"], open_work=True, valid=20)
    w.gw.accept_notice("containNodes", payload, w.approvals("containNodes", payload, 0, 1, 2))
    assert w.ask() == w.ask("derivation") == NOTICED
    # The validators suspend one of them for 12 heights: for that node the ledger answers now.
    h = w.registry.height
    other = build_suspend(w.net, node_id=a, operator_id="val-op-1", operator_key=OKEYS[1], reason_hash=REASON,
                          version=0, authority="validators", until=h + 12, valid_until=h + 5)
    _pass(w, "suspendNode", other)
    w.blocks()
    assert w.ask() == (REFUSED, "node_inactive") and w.ask("derivation") == NOTICED and w.gw.notices
    w.blocks(7)
    assert w.ask() == (ALLOWED, "authorized") and w.ask("derivation") == NOTICED
    settle(w)
    assert w.gw.notices == {} and w.ask() == (ALLOWED, "authorized")
    assert w.ask("derivation") == (REFUSED, "node_contained")


@pytest.mark.parametrize("operation", ["containNodes", "stopWorkflow"])
def test_a_notice_nobody_records_lapses(world, operation):
    w = world
    node, _ = w.role("hypothesis")
    payload = contain(w, [node], ["hypothesis"], open_work=True, valid=5) if operation == "containNodes" else \
        build_stop_soon(w)
    give(w, operation, payload)
    w.blocks(4)
    assert w.ask() == NOTICED
    w.blocks()
    assert last(w) == "lapsed" and w.ask() == (ALLOWED, "authorized")
    row = w.report()["notices"][0]
    assert row["recorded_at"] is None and row["settled"] == "lapsed" and row["outcome"] != "violation"


def build_stop_soon(w: World) -> dict:
    from dgi.incidents import build_stop

    return build_stop(w.net, operator_id="val-op-0", operator_key=OKEYS[0], workflow_id=w.wid,
                      valid_until=w.registry.height + 5, **WHY)


def test_a_stop_notice_ends_with_a_workflow_that_ends_first(world):
    w = world
    payload = stop(w)
    give(w, "stopWorkflow", payload)
    from test_containment import _ledger_withdrawal  # the workflow runs out of nodes
    for _ in range(6):
        wf = w.registry.workflow(w.wid)
        if wf.ended_at is not None:
            break
        node = wf.holder("hypothesis")["node_id"]
        w.registry._append("suspendNode", w.suspend(node))
        _ledger_withdrawal(w, w.wid, "hypothesis", node, "suspended")
    assert w.registry.workflow(w.wid).ended_at is not None
    w.blocks()
    assert w.gw.notices == {} and last(w) == "answered"
    assert w.report()["notices"][0]["outcome"] in ("reaffirmed", "overtaken")


def test_a_containment_lifted_before_the_gateway_saw_it_is_overtaken(world):
    w = world
    node, _ = w.role("hypothesis")
    payload = contain(w, [node], ["hypothesis"], open_work=True)
    w.blocks()
    w.cut()
    w.now += 20 * INTERVAL
    give(w, "containNodes", payload)
    _pass(w, "containNodes", payload)
    _pass(w, "releaseNodes", release(w, [node]))
    w.registry.advance(3)
    assert w.ask() == NOTICED
    w.cut(False)
    w.blocks(3)
    assert w.ask() == (ALLOWED, "authorized")
    row = w.report()["notices"][0]
    assert (row["outcome"], row["reason"]) == ("overtaken", "lifted")


def test_a_containment_recorded_but_beaten_by_another_never_took_effect(world):
    w = world
    node, _ = w.role("hypothesis")
    payload = contain(w, [node], ["hypothesis"], open_work=True)
    w.blocks()
    w.cut()
    w.now += 20 * INTERVAL
    give(w, "containNodes", payload)
    w.registry._append("containNodes", payload)  # on the ledger, and not yet approved there
    _pass(w, "containNodes", contain(w, [node], ["hypothesis"], proposer=1, open_work=True, incident_id="inc-other"))
    w.registry.advance(3)
    assert w.ask() == NOTICED
    w.cut(False)
    w.blocks(3)
    assert w.gw.notices == {} and w.ask() == (REFUSED, "node_contained")
    row = w.report()["notices"][0]
    assert row["recorded_at"] is not None and row["applied_at"] is None
    assert (row["outcome"], row["reason"]) == ("overtaken", "answered")


@pytest.mark.parametrize("operation", ["containNodes", "stopWorkflow"])
def test_a_use_the_gateway_could_not_know_was_stopped_is_overtaken(world, operation):
    w = world
    w.blocks()
    w.cut()
    node, grant = w.role("hypothesis")
    _pass(w, operation, contain(w, [node], ["hypothesis"], open_work=True) if operation == "containNodes" else stop(w))
    w.now += 6 * INTERVAL
    assert w.ask(node_id=node, grant_id=grant) == (ALLOWED, "authorized")
    w.cut(False)
    w.blocks(10)
    found = w.report()["findings"][0]
    assert (found["outcome"], found["reason"]) == (
        "overtaken", {"containNodes": "node_contained", "stopWorkflow": "workflow_stopped"}[operation])


@pytest.mark.parametrize("operation", ["containNodes", "stopWorkflow"])
@pytest.mark.parametrize("fault", ["notice", "ledger"])
def test_a_use_allowed_against_either_is_a_violation(world, operation, fault):
    w = world
    node, _ = w.role("hypothesis")
    w.blocks()
    payload = contain(w, [node], ["hypothesis"], open_work=True) if operation == "containNodes" else stop(w)
    if fault == "notice":
        give(w, operation, payload)
    else:
        _pass(w, operation, payload)
        w.blocks()
    over = {} if operation == "containNodes" or fault == "notice" else {"grant_id": f"{w.wid}.grant.hypothesis",
                                                                        "node_id": node}
    assert w.ask(**over)[0] == REFUSED

    def allow(bodies):
        kind, body = bodies[-1]
        return [*bodies[:-1], (kind, {**body, "outcome": ALLOWED, "reason": "authorized", "use": 1})]
    logs = _forge(w, allow)
    w.blocks(3)
    found = w.report(logs=logs)["findings"][0]
    reasons = {"notice": "allowed_against_a_notice",
               "ledger": "node_contained" if operation == "containNodes" else "workflow_stopped"}
    assert (found["outcome"], found["reason"]) == ("violation", reasons[fault])


@pytest.mark.parametrize("change", [
    lambda n: n["target"].__setitem__(2, ["review"]), lambda n: n["target"][1].clear(),
    lambda n: n.__setitem__("ends_at", 9), lambda n: n["payload"]["body"].__setitem__("roles", 5),
    lambda n: n["payload"]["body"].__setitem__("open_work", False), lambda n: n["payload"]["body"].__setitem__("nodes", 1),
    lambda n: n["payload"]["body"].__setitem__("authority", "operator"),
    lambda n: n["payload"]["body"]["nodes"].__setitem__(0, {"node_id": [], "version": 0}),
    lambda n: n["target"].__setitem__(1, None), lambda n: n.__setitem__("target", []),
    lambda n: n.__setitem__("target", "nodes"), lambda n: n.__setitem__("target", {})])
def test_a_containment_notice_that_is_not_its_payloads_is_a_violation_and_stops_nothing(world, change):
    w = world
    node, _ = w.role("hypothesis")
    give(w, "containNodes", contain(w, [node], ["hypothesis"], open_work=True))
    w.ask("derivation")

    def edit(bodies):
        out = copy.deepcopy(bodies)
        change(next(b["notice"] for k, b in out if k == "notice"))
        return out
    logs = _forge(w, edit)
    w.blocks(3)
    report = w.report(logs=logs)
    assert report["notices"][0]["outcome"] == "violation" and report["outcomes"]["reaffirmed"] == 1


def test_both_notices_are_handed_on_to_every_gateway(monkeypatch):
    w = Net(monkeypatch, 3)
    try:
        services = _services(w)
        node = w.role("hypothesis")[0]
        w.cut()
        ids = [give(w, "containNodes", contain(w, [node], ["hypothesis"], open_work=True)),
               give(w, "stopWorkflow", stop(w))]
        assert services[0].spread() == 4
        assert [sorted(g.notices) for g in w.gateways] == [sorted(ids)] * 3
        assert [w.ask("review", gw=i) for i in range(3)] == [NOTICED] * 3
    finally:
        w.close()


def test_notices_are_there_after_a_restart(world, tmp_path):
    w = world
    w.gateways[0].close()
    w.gateways[0] = w.gateway(log_path=tmp_path / "gw.jsonl")
    w.gw.sync()
    w.blocks()
    node, _ = w.role("hypothesis")
    give(w, "containNodes", contain(w, [node], ["hypothesis"], open_work=True))
    w.gateways[0].close()
    w.gateways[0] = w.gateway(log_path=tmp_path / "gw.jsonl")
    assert w.ask() == NOTICED and w.ask("derivation") == (ALLOWED, "authorized")


def test_the_operators_own_containment_leaves_the_gateway_alone(world):
    w = world
    node, _ = w.role("hypothesis")
    w.registry._append("containNodes", by_operator(w, node, ROLES))
    w.blocks()
    assert w.ask() == (ALLOWED, "authorized")
    w.registry._append("releaseNodes", freed(w, node))



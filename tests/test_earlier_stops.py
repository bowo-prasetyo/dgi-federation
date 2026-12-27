"""A later suspension or containment takes no excuse away (ADR 0012 §13): silence while the validators had stopped a
node isn't counted against it, however many times they stopped it since. Heights in a case count from the grant,
whose turn is ``DEADLINE`` = 60 long."""

from __future__ import annotations

import pytest
from test_containment import contain, release
from test_gateway import DEADLINE, Follower, World
from test_incident_faults import _hold, _lift, _miss, _pass
from test_state_sync import assert_same_state

from dgi import rules
from dgi.incidents import work_stopped_between
from dgi.nodes import BY_VALIDATORS
from dgi.registry import GENESIS_HASH
from dgi.rules import roles
from dgi.snapshot import Restorer, make_snapshot, restore_state

MISSED = {"missed_deadline": 1}
KINDS = ("suspension", "containment")


class Stops:
    """A node with a role in ``wid``, and what the validators do to it."""

    def __init__(self, monkeypatch, kind: str, role: str = "hypothesis") -> None:
        self.w, self.kind, self.role = World(monkeypatch), kind, role
        self.node, grant = self.w.role(role)
        self.start = self.w.registry.workflow(self.w.wid).grants[grant]["constraints"]["valid_from"]

    def at(self, height: int) -> None:
        """Go to ``height``, counted from the grant."""
        now = self.w.registry.height - self.start
        assert now <= height, (now, height)
        if now < height:
            self.w.registry.advance(height - now)

    def stop(self, first: int, until: int, barred: tuple[str, ...] | None = None) -> None:
        """Stop its work from ``first`` until ``until``: the proposal and its approvals take blocks of their own."""
        w = self.w
        self.at(first - 4)
        for_ = self.start + until - w.registry.height
        if self.kind == "suspension":
            _pass(w, "suspendNode", w.by_validators(self.node, until=for_))
        else:
            _pass(w, "containNodes", contain(w, [self.node], list(barred or [self.role]), open_work=True, until=for_))
        assert self.latest() == [self.start + first, self.start + until]

    def lift(self) -> None:
        if self.kind == "suspension":
            _lift(self.w, self.node)
        else:
            _pass(self.w, "releaseNodes", release(self.w, [self.node]))

    def _kept(self) -> dict:
        rec = self.w.registry.node(self.node)
        return (rec.suspensions if self.kind == "suspension" else rec.containments)[BY_VALIDATORS]

    def latest(self) -> list[int]:
        k = self._kept()
        return [k["from"], k["until"]] if self.kind == "suspension" else k["stopped"][self.role]

    def earlier(self) -> list[list[int]]:
        """Each counted from the grant."""
        k = self._kept().get("earlier", {} if self.kind == "containment" else [])
        return [[a - self.start, b - self.start] for a, b in (k.get(self.role, []) if self.kind == "containment" else k)]

    def missed(self, height: int = 0) -> dict:
        """What the ledger counts once its missed deadline is recorded, at ``height`` at the soonest."""
        if height:
            self.at(height)
        return _miss(self.w, self.node, self.role)


@pytest.fixture(params=KINDS)
def stops(request, monkeypatch):
    return Stops(monkeypatch, request.param)


@pytest.mark.parametrize(("spans", "counted"), [
    ([(10, 20), (70, 95)], {}),  # the first one touched the turn, and the second came after it
    ([(10, 20), (40, 95)], {}),
    ([(10, 20), (30, 40), (70, 95)], {}),
    ([(10, 20), (70, 75), (85, 110)], {}),
    ([(10, 20), (70, 75), (85, 90), (100, 120)], {}),
    ([(70, 95)], MISSED),
    ([(70, 75), (85, 110)], MISSED),  # none touched the turn
])
def test_silence_under_any_of_several_stops_is_not_counted(stops, spans, counted):
    for span in spans:
        stops.stop(*span)
    assert stops.missed(spans[-1][0] + 3) == counted


def test_the_time_between_two_stops_is_not_under_either(stops):
    stops.stop(10, 20)
    stops.stop(70, 95)
    machine, node, s = stops.w.registry.machine, stops.node, stops.start

    def held(first: int, last: int) -> bool:
        if stops.kind == "suspension":
            return machine.stopped_by_validators(node, s + first, s + last)
        return work_stopped_between(stops.w.registry.node(node), stops.role, s + first, s + last)
    assert [held(*x) for x in ((0, 9), (0, 10), (19, 30), (20, 69), (20, 70), (94, 99), (95, 99))] == \
        [False, True, True, False, True, True, False]


def test_a_stop_that_was_lifted_and_one_that_renews_another_are_kept_too(stops):
    stops.stop(10, 200)
    stops.lift()
    lifted = stops.latest()[1] - stops.start
    assert lifted < DEADLINE and stops.earlier() == []
    stops.stop(70, 80)
    assert stops.earlier() == [[10, lifted]]
    w = stops.w
    if stops.kind == "suspension":
        _pass(w, "suspendNode", w.by_validators(stops.node, until=60))
    else:
        _pass(w, "containNodes", contain(w, [stops.node], ["hypothesis"], open_work=True, until=60))
    assert stops.latest()[0] == stops.start + 70 and stops.earlier() == [[10, lifted]]
    stops.lift()
    assert stops.earlier() == [[10, lifted]] and stops.missed() == {}


def test_what_is_kept_survives_the_nodes_exit(stops):
    stops.stop(10, 20)
    stops.stop(70, 80)
    _hold(stops.w, "exitNode", stops.node)
    assert stops.missed() == {}


def test_a_stop_that_no_open_turn_can_need_is_dropped(stops):
    stops.stop(10, 20)
    stops.stop(30, 40)
    assert stops.earlier() == [[10, 20]]
    assert stops.missed() == {}  # its only grant is over
    for a in (90, 110, 130):
        stops.stop(a, a + 5)
        assert stops.earlier() == [] and "earlier" not in stops._kept()


def test_a_stop_from_before_the_oldest_open_grant_is_dropped(monkeypatch):
    s = Stops(monkeypatch, "suspension")
    s.stop(10, 20)
    s.missed()
    s.stop(70, 75)
    w = s.w
    s.at(76)
    wid = w.assign(2)
    while s.node not in {g["subject"]["node_id"] for g in w.registry.workflow(wid).grants.values()}:
        wid = w.assign(2)
    new = min(g["constraints"]["valid_from"] for g in w.registry.workflow(wid).grants.values()) - s.start
    s.stop(new + 10, new + 20)
    assert s.earlier() == []  # over before the grant
    s.stop(new + 30, new + 40)
    assert s.earlier() == [[new + 10, new + 20]]


def test_a_grant_past_its_expiry_still_needs_them(monkeypatch):
    """The ledger's index of open grants no longer has it, and its missed deadline can still be recorded."""
    for module in (rules, roles):
        monkeypatch.setattr(module, "GRANT_TTL", 80)
    s = Stops(monkeypatch, "suspension")
    s.stop(10, 20)
    s.at(85)
    assert not any(wid == s.w.wid for wid in s.w.registry.state.open_grants.values())
    s.stop(95, 120)
    assert s.earlier() == [[10, 20]] and s.missed(100) == {}


def test_each_role_has_its_own_times(monkeypatch):
    s = Stops(monkeypatch, "containment")
    s.stop(10, 20, ("hypothesis", "review"))
    s.at(30)
    _pass(s.w, "containNodes", contain(s.w, [s.node], ["review"], open_work=True, until=60))
    c = s._kept()
    assert s.latest() == [s.start + 10, s.start + 20] and set(c["earlier"]) == {"review"}
    s.stop(90, 110, ("hypothesis",))
    c = s._kept()
    assert s.earlier() == [[10, 20]] and c["earlier"]["review"] == [[s.start + 10, s.start + 20]]
    assert s.missed() == {}


def test_another_roles_times_excuse_nothing(monkeypatch):
    s = Stops(monkeypatch, "containment")
    for first in (10, 70):
        s.at(first)
        _pass(s.w, "containNodes", contain(s.w, [s.node], ["review"], open_work=True, until=8))
    s.stop(90, 110)
    assert set(s._kept()["earlier"]) == {"review"} and s.missed() == MISSED


def test_the_oldest_of_a_nodes_open_grants_decides(stops):
    w = stops.w
    stops.stop(10, 20)
    stops.at(21)
    while stops.node not in {g["subject"]["node_id"] for g in w.registry.workflow(w.assign(2)).grants.values()}:
        pass
    assert w.registry.height - stops.start < 65
    stops.stop(70, 80)  # over before the newer grant, and not before the older
    assert stops.earlier() == [[10, 20]] and stops.missed() == {}


def test_a_role_barred_for_new_work_only_leaves_the_times_as_they_were(monkeypatch):
    s = Stops(monkeypatch, "containment")
    s.stop(10, 20)
    s.stop(70, 80)
    _pass(s.w, "containNodes", contain(s.w, [s.node], ["hypothesis"], open_work=False, until=60))
    assert s.earlier() == [[10, 20]] and s.missed() == {}


def test_replay_and_a_snapshot_give_the_same_state(stops):
    stops.stop(10, 20)
    stops.stop(70, 95)
    w = stops.w
    state = w.registry.state
    assert stops.earlier() == [[10, 20]]
    other = Follower(w.chain, w.genesis)
    other.follow()
    assert_same_state(other.app.machine.state, state)
    meta, chunks = make_snapshot(state, chain_id=w.net, genesis_hash="g", height=w.registry.height, block_hash=GENESIS_HASH)
    r = Restorer(meta)
    for i, chunk in enumerate(chunks):
        r.apply(i, chunk)
    assert_same_state(restore_state(r.leaves, meta["scalars"]), state)

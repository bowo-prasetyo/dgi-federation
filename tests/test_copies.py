"""Copies kept, checked, repaired and deleted, and work that goes on when some are lost (ADR 0013 §3.2, §6 checks 7
to 14). Real TLS servers on the loopback address, over the ledger ordered in process of ``test_gateway_network``.
Check 16 is in ``test_cometbft_copies``."""

from __future__ import annotations

import base64
import copy
import json
import socket
import sys
import threading
import time
from collections import Counter
from itertools import pairwise
from types import SimpleNamespace

import pytest
from test_containment import _tally, stop
from test_gateway_network import HOST, Net
from test_incident_faults import _pass
from test_ledger_gateways import Rules, _clean, entry, keys_of
from test_messages import EIGHT, Mailed
from test_storage import _agreeing, signed

from dgi import cli
from dgi.artifacts import ArtifactStore
from dgi.canonical import content_hash
from dgi.consensus import ConsensusParams
from dgi.gateway import (
    ALLOWED,
    CALL_MODEL,
    COLLECT_ARTIFACT,
    PENDING,
    READ_ARTIFACT,
    REFUSED,
    WRITE_ARTIFACT,
    Decision,
    Gateway,
    GatewayRefused,
    build_request,
    client,
    copies,
)
from dgi.gateway import mail as mail_module
from dgi.gateway.availability import availability
from dgi.gateway.client import NoAnswer, ask_for_copy, call, connect
from dgi.gateway.copies import (
    COPY,
    PROVE,
    Copies,
    CopyRefused,
    build_copy_request,
    proof,
)
from dgi.gateways import current_policy
from dgi.keys import KeyPair
from dgi.selection import CORROBORATION

NONCE = "ab" * 32


class Kept(Net):
    """``Net``, whose gateways look after their copies when ``look`` is called."""

    def __init__(self, monkeypatch, n: int = 3, *, copies: int = 2, **kw) -> None:
        super().__init__(monkeypatch, n, **{"limits": EIGHT, "copies": copies, **kw})
        self.asked: list[tuple[str, str, str]] = []  # (who asks, who is asked, action)
        self.keepers = [self.keeper(g) for g in self.gateways]

    def keeper(self, g: Gateway) -> Copies:
        def ask(listed: dict, request: dict) -> dict:
            self.asked.append((g.gateway_id, listed["gateway_id"], request["body"]["action"]))
            return ask_for_copy(listed, request, timeout=2.0)
        return Copies(g, ask)

    def look(self, *who: int) -> list[int]:
        return [self.keepers[i].step() for i in who or range(len(self.keepers))]

    def pass_blocks(self, n: int) -> None:
        for _ in range(n):
            self.blocks()
            self.look()

    def signers(self, role: str = "hypothesis", wid: str | None = None) -> list[int]:
        """The gateways that signed for what the role wrote, the one its checkpoint names first."""
        cp = self.checkpoint(role, wid)
        first = cp["artifact"]["content_location"].split(":")[1]
        return [self.ids.index(g) for g in sorted(cp["storage"]["receipts"], key=lambda g: g != first)]

    def checkpoint(self, role: str, wid: str | None = None) -> dict:
        s, wid = self.registry.state, wid or self.wid
        return s.checkpoints[s.checkpoints_by_workflow[wid][f"{role}/{self.registry.workflow(wid).holder(role)['node_id']}"]]

    def copy_request(self, to: int, by: int, role: str = "hypothesis", *, signer=None, **over) -> dict:
        cp = self.checkpoint(role)
        return build_copy_request(over.pop("network_id", self.net), key=signer or keys_of(self.ids[by])[1], **{
            "gateway_id": self.ids[to], "asked_by": self.ids[by], "action": COPY, "workflow_id": self.wid,
            "grant_id": cp["authorization"]["capability_grant_id"], "content_hash": cp["artifact"]["content_hash"],
            "nonce": NONCE, "valid_until": self.registry.height + 20, **over})

    def refusal(self, to: int, request) -> str:
        with pytest.raises(CopyRefused) as e:
            self.gateways[to].copy(request)
        return str(e.value)

    def events(self, i: int, kind: str = "copies") -> list[dict]:
        return [x["event"]["body"] for x in self.gateways[i].log.lines if x["event"]["kind"] == kind]

    def rows(self, i: int) -> list[dict]:
        return [r for b in self.events(i) for r in b["copies"]]

    def judged(self) -> None:
        """Reconciliation finds nothing wrong. A gateway that nobody used has no log."""
        self.blocks(4)
        report = self.report()
        assert _clean({**report, "missing_logs": []}) and report["broken_promises"] == [], report

    def available(self, **logs) -> dict:
        return availability(self.genesis, self.chain.app.store.records(),
                            {**{g.gateway_id: g.log.lines for g in self.gateways}, **logs})

    def states(self, report: dict | None = None) -> dict[str, str]:
        return {a["role"]: a["state"] for a in (report or self.available())["artifacts"] if a["workflow_id"] == self.wid}


@pytest.fixture
def make(monkeypatch):
    made = []

    def build(*args, world=Kept, **kw):
        made.append(world(monkeypatch, *args, **kw))
        return made[-1]

    yield build
    for w in made:
        for k in getattr(w, "keepers", ()):
            k.close()
        w.close()


class Quiet:
    """Accepts connections, and says nothing."""

    def __init__(self, port: int) -> None:
        self.listener = socket.create_server((HOST, port))
        self.held: list[socket.socket] = []
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        while True:
            try:
                self.held.append(self.listener.accept()[0])
            except OSError:
                return

    def close(self) -> None:
        self.listener.close()
        for s in self.held:
            s.close()


# -- items 6 and 7: writing to several at once, and silent gateways (check 9) ------------------------------------------------

def test_a_gateway_that_says_nothing_costs_a_use_six_seconds_at_most_and_counts_nothing_twice(make):
    w = make()
    digest = w.contribute_through("hypothesis")
    first = w.signers()[0]
    w.down(first)
    quiet = Quiet(w.ports[first])
    took: dict[str, float] = {}
    before = {i: w.counted(i) for i in range(3)}

    def use(name: str, what) -> None:
        start = time.monotonic()
        what()
        took[name] = time.monotonic() - start

    # The network as a node has it: its own waiting times, and gateways asked from the silent one on.
    network = client.GatewayNetwork(w.net)
    each = client.NetworkAccess._each

    def silent_first(self, action, first_=None):
        return iter(sorted(each(self, action, first_), key=lambda x: x[0].gateway_id != w.ids[first]))
    access = {r: network.access(w.role(r)[0], w.fed.nodes[w.role(r)[0]].key, w.wid, w.role(r)[1], registry=w.registry)
              for r in ("derivation", "review")}
    for a in access.values():
        a._each = silent_first.__get__(a)
    threads = [threading.Thread(target=use, args=x) for x in (
        ("call", lambda: access["derivation"].call_model(w.task_hash(), lambda: 1)),
        ("read", lambda: access["review"].get(digest)),
        ("write", lambda: access["derivation"].put(b"what it found")))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    quiet.close()
    assert set(took) == {"call", "read", "write"} and 4.5 < took["call"] < 6 and took["read"] < 6, took
    assert took["write"] < 3.5, took  # another gateway is written to well before the silent one is given up
    used = Counter()
    for i in set(range(3)) - {first}:
        for (_, action), n in w.gateways[i]._used.items():
            used[action] += n
        assert w.counted(i) > before[i]
    assert used[CALL_MODEL] == used[READ_ARTIFACT] == 1 and used[WRITE_ARTIFACT] == 1 + 2  # one was the hypothesis's


def test_a_silent_gateway_is_asked_again_only_after_the_others(make, monkeypatch):
    w = make()
    asked, back = [], []
    real = client.call

    def recorded(address, key, path, body, *, timeout):
        i = next(i for i, g in enumerate(w.listed) if g["address"] == address)
        asked.append((i, path, timeout))
        if i not in back:
            raise NoAnswer("silent")
        return real(address, key, path, body, timeout=timeout)
    monkeypatch.setattr(client, "call", recorded)
    access = w.access("hypothesis", timeout=15.0)
    order = [w.ids.index(g.gateway_id) for g, _ in access._each(CALL_MODEL)]
    with pytest.raises(GatewayRefused, match="silent") as e:
        access.call_model(w.task_hash(), lambda: 1)
    assert e.value.unavailable and asked == [(i, "/v1/standing", 5.0) for i in order * 3]
    asked.clear()
    monkeypatch.setattr(w, "pauses", type("P", (list,), {"append": lambda self, s: back.append(order[0])})())
    assert w.access("hypothesis").call_model(w.task_hash(), lambda: "said") == "said"  # the first comes back in between
    assert [i for i, _, _ in asked] == [*order, order[0], order[0]] and w.counted(order[0]) == 1
    # Once it has been asked to do something, a gateway is asked for that again, and nobody else is.
    asked.clear()

    def lost_once(address, key, path, body, *, timeout):
        out = recorded(address, key, path, body, timeout=timeout)
        if path == "/v1/use" and sum(p == path for _, p, _ in asked) == 1:
            raise NoAnswer("the answer was lost")
        return out
    monkeypatch.setattr(client, "call", lost_once)
    back[:] = range(3)
    w.access("hypothesis").call_model(w.task_hash(), lambda: 1)
    assert [x[0] for x in asked] == [order[0]] * 3 and w.counted(order[0]) == 2 and sum(map(w.counted, range(3))) == 2


def test_an_author_writes_to_its_gateways_at_once(make, monkeypatch):
    w = make()
    meet, real = threading.Barrier(2, timeout=5), Gateway.use

    def use(self, request, data=None):
        if data is not None:
            meet.wait()  # each waits for the other: one after the other, neither would end
        return real(self, request, data)
    monkeypatch.setattr(Gateway, "use", use)
    cp = signed(w)
    assert len(cp["storage"]["receipts"]) == 2 and cp["artifact"]["content_location"].split(":")[1] in cp["storage"]["receipts"]
    w.registry.record_checkpoint(cp)


def test_one_more_gateway_is_written_to_when_one_can_not_decide(make, monkeypatch):
    monkeypatch.setattr(client, "SPARE", 0.2)
    w, done = make(), threading.Event()
    access = w.access("hypothesis", patience=30.0, sleep=lambda s: done.wait(s))
    slow = next(iter(access._each(WRITE_ARTIFACT)))[0].gateway_id
    real = Gateway.use

    def use(self, request, data=None):
        return (Decision(PENDING, "view_too_old"), None) if self.gateway_id == slow and not done.is_set() \
            else real(self, request, data)
    monkeypatch.setattr(Gateway, "use", use)
    start = time.monotonic()
    digest = access.put(b"what it found")
    done.set()
    assert time.monotonic() - start < 5 and set(access.storage(digest)["receipts"]) == set(w.ids) - {slow}


def test_two_gateways_of_one_operator_are_never_written_to_together(make):
    gateways = [entry(f"gw-{i}") for i in range(3)]
    for g in gateways[:2]:
        g.update(operator_id="operator-of-gw-0", operator_public_key=keys_of("gw-0")[0].public)
    w = make()
    listed = [{**g, "address": w.listed[i]["address"]} for i, g in enumerate(gateways)]
    access = w.access("hypothesis")
    each = access._each
    access._each = lambda action: sorted(
        ((setattr(g, "listed", listed[w.ids.index(g.gateway_id)]) or g, a) for g, a in each(action)),
        key=lambda x: x[0].gateway_id)  # the two of one operator come first
    for _ in range(2):
        got = set(access.storage(access.put(b"x"))["receipts"])
        assert got == {"gw-0", "gw-2"}
    w.down(2)
    with pytest.raises(GatewayRefused) as e:  # not two receipts from the one operator that is left
        access.put(b"x")
    assert e.value.unavailable


# -- item 8: who a reader asks -----------------------------------------------------------------------------------------

def test_a_reader_starts_with_the_gateways_that_signed_for_the_artifact(make, monkeypatch):
    w = make(5, copies=2)
    digest = w.contribute_through("hypothesis")
    signers = w.signers()
    order = [w.ids.index(g.gateway_id) for g, _ in w.access("review")._each(READ_ARTIFACT, w.access("review")._held_by(digest))]
    assert order[:2] == signers and sorted(order) == list(range(5))
    w.stores[signers[0]].delete(digest)
    w.access("review").get(digest)
    asked = [i for i in range(5) for x in w.gateways[i].log.lines if x["event"]["kind"] == "decision"
             and x["event"]["body"]["request"]["body"]["action"] == READ_ARTIFACT]
    assert sorted(asked) == sorted(signers)  # the first no longer had it, the second did, and nobody else was asked


def test_a_gateway_that_answered_is_not_asked_again_while_a_silent_one_is(make):
    w = make()
    digest = w.contribute_through("hypothesis")
    a, b = w.signers()
    w.down(a)
    w.stores[b].delete(digest)
    with pytest.raises(GatewayRefused, match="not_held"):
        w.access("review").get(digest)
    asked = Counter(g.gateway_id for g in w.gateways for x in g.log.lines if x["event"]["kind"] == "decision"
                    and x["event"]["body"]["reason"] == "not_held")
    assert asked == {w.ids[i]: 1 for i in range(3) if i != a}


def test_an_author_asks_no_stopped_gateway_to_store(make, monkeypatch):
    w = make()
    w.stop("gw-1")
    real, asked = client.call, set()

    def recorded(address, key, path, body, *, timeout):
        asked.add(address)
        return real(address, key, path, body, timeout=timeout)
    monkeypatch.setattr(client, "call", recorded)
    access = w.access("hypothesis")
    assert set(access.storage(access.put(b"x"))["receipts"]) == {"gw-0", "gw-2"}
    assert asked == {w.listed[0]["address"], w.listed[2]["address"]}


# -- item 9: who gets a copy or a proof (check 10) ----------------------------------------------------------------------------

def test_only_a_gateway_that_signed_for_the_artifact_gets_it(make):
    w = make()
    digest = w.contribute_through("hypothesis")
    a, b = w.signers()
    c = 3 - a - b
    content = w.stores[a].get(digest)
    assert w.gateways[a].copy(w.copy_request(a, b)) == {"data": base64.b64encode(content).decode()}
    assert w.gateways[a].copy(w.copy_request(a, b, action=PROVE)) == {"proof": proof(w.ids[a], NONCE, content)}
    node, _ = w.role("hypothesis")
    other = w.contribute_through("derivation")
    grant = w.checkpoint("derivation")["authorization"]["capability_grant_id"]
    h = w.registry.height
    for action in (COPY, PROVE):
        for by, over, why in (
                (c, {}, "wrong_resource"),  # listed, and it signed nothing for this
                (b, {"signer": keys_of(w.ids[c])[1]}, "unauthenticated"),
                (b, {"signer": keys_of(w.ids[b])[2]}, "unauthenticated"),  # its TLS key
                (b, {"asked_by": node, "signer": w.fed.nodes[node].key}, "unauthenticated"),
                (b, {"asked_by": "stranger", "signer": KeyPair.from_seed(b"s" * 32)}, "unauthenticated"),
                (b, {"gateway_id": w.ids[c]}, "misaddressed"), (b, {"network_id": "another-net"}, "misaddressed"),
                (b, {"workflow_id": "wf-none"}, "unknown_grant"), (b, {"grant_id": grant}, "wrong_resource"),
                (b, {"content_hash": content_hash(b"else")}, "wrong_resource"),
                (b, {"valid_until": h - 1}, "request_window"), (b, {"valid_until": h + 101}, "request_window"),
                (b, {"nonce": "ab"}, "malformed"), (b, {"action": "read"}, "malformed")):
            assert w.refusal(a, w.copy_request(a, by, **{"action": action, **over})) == why, (by, over)
        assert w.gateways[a].copy(w.copy_request(a, b, action=action, valid_until=h + 100))
        changed = w.copy_request(a, b, action=action)
        changed["body"]["nonce"] = "cd" * 32
        assert w.refusal(a, changed) == "unauthenticated"
    for request in (None, {}, [], {"body": 1, "signature": ""}):
        assert w.refusal(a, request) == "malformed"
        assert call(w.listed[a]["address"], w.listed[a]["tls_public_key"], "/v1/copy", {"request": request}) == \
            {"outcome": REFUSED, "reason": "malformed"}
    assert other and not any(w.events(i) for i in range(3))


def test_nobody_gets_a_copy_from_a_gateway_that_can_not_tell_or_once_the_workflow_is_over(make):
    w = make()
    w.contribute_through("hypothesis")
    a, b = w.signers()
    # A notice to stop the workflow counts before the ledger has it.
    p = stop(w)
    w.gateways[a].accept_notice("stopWorkflow", p, w.approvals("stopWorkflow", p, 0, 1, 2))
    assert w.refusal(a, w.copy_request(a, b)) == "restricted_by_notice"
    w.stores[a].delete(w.checkpoint("hypothesis")["artifact"]["content_hash"])
    w.blocks()
    w.look(a)
    assert not w.asked  # and it asks for none itself
    assert w.gateways[b].copy(w.copy_request(b, a))
    look, w.gateways[b]._sync = w.gateways[b]._sync, lambda now: True
    w.gateways[b].caught_up = False
    assert w.refusal(b, w.copy_request(b, a)) == "not_caught_up"
    w.gateways[b].caught_up, w.gateways[b]._sync = True, look
    w.now -= 10_000  # its clock was set back
    assert w.refusal(b, w.copy_request(b, a)) == "clock_set_back"
    w.now += 10_000
    _pass(w, "stopWorkflow", p)
    w.blocks()
    assert [w.refusal(i, w.copy_request(i, j)) for i, j in ((a, b), (b, a))] == ["workflow_stopped"] * 2
    w.look()
    assert not w.asked and w.gateways[b].store.has(w.checkpoint("hypothesis")["artifact"]["content_hash"])


def test_a_gateway_that_can_not_tell_looks_at_nothing(make):
    w = make()
    digest = w.contribute_through("hypothesis")
    a, _ = w.signers()
    g = w.gateways[a]
    w.stores[a].delete(digest)
    look, g._sync, g.caught_up = g._sync, lambda now: True, False
    assert w.look(a) == [0] and g.settled_height() is None
    g._sync, g.caught_up, w.now = look, True, w.now - 10_000  # its clock was set back
    assert w.look(a) == [0] and g.settled_height() is None and not w.events(a)
    w.now += 10_000
    assert w.look(a) == [1] and w.stores[a].has(digest)


def test_nobody_gets_a_copy_once_the_workflow_has_its_synthesis(make):
    w = make()
    connect(w.fed, w.network())
    w.wid = w.fed.workflow.run(w.tasks[2]).workflow_id
    a, b = w.signers()
    assert w.registry.workflow(w.wid).ended_at is not None and w.refusal(a, w.copy_request(a, b)) == "workflow_over"
    w.look()
    assert not any(r["workflow_id"] == w.wid for i in range(3) for r in w.rows(i))


def test_a_stopped_gateway_gets_no_copy_and_is_asked_for_none(make):
    w = make(copies=3)
    digest = w.contribute_through("hypothesis")
    w.stop("gw-1")
    w.blocks()
    assert w.refusal(0, w.copy_request(0, 1)) == "gateway_stopped"
    w.look()
    assert set(w.asked) == {("gw-0", "gw-2", PROVE), ("gw-2", "gw-0", PROVE)} and w.rows(1) == []
    assert [r["others"] for r in w.rows(0)] == [{"gw-2": "proved"}] and w.stores[0].has(digest)


def test_a_gateway_that_no_longer_has_the_content_can_prove_nothing(make, monkeypatch):
    w = make()
    digest = w.contribute_through("hypothesis")
    a, b = w.signers()
    content = w.stores[b].get(digest)
    w.stores[b].delete(digest)
    assert w.refusal(b, w.copy_request(b, a, action=PROVE)) == "not_held"
    w.stores[b]._mem[digest] = b"x"
    assert w.refusal(b, w.copy_request(b, a, action=PROVE)) == "damaged"
    # Whatever it makes up is wrong: from the hash it knows, another nonce, or what another gateway would say.
    for made in (proof(w.ids[b], NONCE, content), proof(w.ids[b], "x", digest.encode()), "", None, 7):
        monkeypatch.setattr(Gateway, "copy", lambda self, request, m=made: {"proof": m})
        w.keepers[a]._due.clear()
        w.blocks()
        w.look(a)
        assert w.rows(a)[-1]["others"] == {w.ids[b]: "wrong"}

    def passed_on(self, request):
        return {"proof": proof(w.ids[a], request["body"]["nonce"], content)}  # as the one that asks would answer itself
    monkeypatch.setattr(Gateway, "copy", passed_on)
    w.keepers[a]._due.clear()
    w.blocks()
    w.look(a)
    assert w.rows(a)[-1]["others"] == {w.ids[b]: "wrong"}


# -- item 9: checks and repairs (checks 10 and 11) -------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["lost", "damaged"])
def test_a_lost_or_damaged_copy_is_replaced_from_another_holder(make, how):
    w = make()
    digest = w.contribute_through("hypothesis")
    a, b = w.signers()
    content = w.stores[b].get(digest)
    w.look()
    for i, other in ((a, b), (b, a)):
        assert w.rows(i) == [{"workflow_id": w.wid, "grant_id": w.checkpoint("hypothesis")["authorization"]["capability_grant_id"],
                              "content_hash": digest, "own": "held", "repaired_from": None, "others": {w.ids[other]: "proved"}}]
    if how == "lost":
        w.stores[a].delete(digest)
    else:
        w.stores[a].corrupt_for_test(digest, b"x")
    w.look()
    assert len(w.rows(a)) == 1  # not at the same height again
    w.pass_blocks(50)
    assert w.stores[a].get(digest) == content
    assert Counter((r["own"], r["repaired_from"]) for r in w.rows(a)) == {("held", None): 1, (how, w.ids[b]): 1}
    assert not w.events(3 - a - b)  # it signed for nothing, and has nothing to look at
    w.judged()


def test_a_copy_that_nobody_gives_is_asked_for_again_soon_and_then_less_often(make):
    w = make()
    digest = w.contribute_through("hypothesis")
    a, b = w.signers()
    content = w.stores[a].get(digest)
    for i in (a, b):
        w.stores[i].delete(digest)
    heights = []
    for _ in range(90):
        w.blocks()
        if w.look(a)[0]:
            heights.append(w.registry.height)
    assert [y - x for x, y in pairwise(heights)] == [2, 4, 8, 16, 32]
    assert {(r["own"], r["repaired_from"], *r["others"].items()) for r in w.rows(a)} == {("lost", None, (w.ids[b], "refused"))}
    w.stores[b].put(content)
    w.pass_blocks(50)
    assert w.stores[a].get(digest) == content and w.rows(a)[-1]["repaired_from"] == w.ids[b]
    # Once all was well, the next loss is looked at soon again.
    w.pass_blocks(50)
    for i in (a, b):
        w.stores[i].delete(digest)
    heights = []
    while len(heights) < 3:
        w.blocks()
        if w.look(a)[0]:
            heights.append(w.registry.height)
    assert [y - x for x, y in pairwise(heights)] == [2, 4]


def test_what_another_gives_is_checked_and_the_next_is_asked(make, monkeypatch):
    w = make(copies=3)
    digest = w.contribute_through("hypothesis")
    content = w.stores[0].get(digest)
    w.stores[0].delete(digest)
    given = {"gw-1": {"data": base64.b64encode(b"another").decode()}}
    real = Gateway.copy
    monkeypatch.setattr(Gateway, "copy", lambda self, r: given[self.gateway_id] if self.gateway_id in given else real(self, r))
    w.look(0)
    assert w.stores[0].get(digest) == content and list(w.stores[0]._mem) == [digest]
    assert w.rows(0)[0]["others"] == {"gw-1": "wrong", "gw-2": "proved"} and w.rows(0)[0]["repaired_from"] == "gw-2"
    for odd in ({"data": "%"}, {"data": None}, {}):
        given["gw-1"] = given["gw-2"] = odd
        w.stores[0].delete(digest)
        w.keepers[0]._due.clear()
        w.blocks()
        w.look(0)
        assert w.rows(0)[-1]["others"] == {"gw-1": "wrong", "gw-2": "wrong"} and w.rows(0)[-1]["repaired_from"] is None


def test_a_silent_gateway_is_asked_once_in_a_look_and_holds_up_no_other(make):
    w = make(copies=3)
    for role in ("hypothesis", "derivation", "review"):
        w.contribute_through(role)
    w.down(1)
    w.look(0)
    assert Counter(w.asked) == {("gw-0", "gw-1", PROVE): 1, ("gw-0", "gw-2", PROVE): 3}
    assert [r["others"] for r in w.rows(0)] == [{"gw-1": "silent", "gw-2": "proved"}] * 3
    w.stores[0]._mem.clear()
    w.asked.clear()
    w.pass_blocks(3)
    assert len(w.stores[0]._mem) == 3 and Counter(x for x in w.asked if x[0] == "gw-0")[("gw-0", "gw-1", COPY)] == 1


def test_a_disk_that_takes_nothing_stops_no_gateway(make, monkeypatch):
    w = make()
    digest = w.contribute_through("hypothesis")
    a, _ = w.signers()
    w.stores[a].delete(digest)
    monkeypatch.setattr(w.stores[a], "put", lambda data: (_ for _ in ()).throw(OSError("disk full")))
    w.look(a)
    assert w.rows(a)[0]["own"] == "lost" and w.rows(a)[0]["repaired_from"] is None
    monkeypatch.undo()
    w.pass_blocks(3)
    assert w.stores[a].has(digest)


def test_a_gateway_restarted_with_an_empty_store_and_its_log_gets_its_copies_back(make, tmp_path):
    w = make(copies=3)
    log = tmp_path / "log.jsonl"

    def restart(store: ArtifactStore) -> None:
        w.down(0)
        w.gateways[0].close()
        w.gateways[0] = w.gateway(0, log_path=log)
        w.stores[0] = store
        w.servers[0] = w.serve(0)
        w.keepers[0] = w.keeper(w.gateways[0])
        w.start()
    restart(ArtifactStore(tmp_path / "one"))
    digests = {w.contribute_through(r) for r in ("hypothesis", "derivation")}
    held = {d: w.stores[0].get(d) for d in digests}
    restart(ArtifactStore(tmp_path / "two"))
    assert not any(w.stores[0].has(d) for d in digests)
    w.look(0)
    assert {d: w.stores[0].get(d) for d in digests} == held
    assert {(r["own"], r["repaired_from"] in ("gw-1", "gw-2")) for r in w.rows(0)} == {("lost", True)}
    w.settled()


def test_the_gateways_lock_is_never_waited_for_with_the_ledgers_held(make, monkeypatch):
    """A gateway answers in several threads: taken in the other order, the two would stop it for good."""
    w = make(retention=5)
    w.contribute_through("hypothesis")
    a, b = w.signers()
    g, inside = w.gateways[a], threading.local()
    read, lock, taken = g.source.read, g.lock, []

    class Lock:
        def __enter__(self):
            taken.append(getattr(inside, "ledger", False) and not lock._is_owned())
            return lock.__enter__()

        def __exit__(self, *e):
            return lock.__exit__(*e)

    def reading(fn):
        def marked(*args):
            before, inside.ledger = getattr(inside, "ledger", False), True
            try:
                return fn(*args)
            finally:
                inside.ledger = before
        return read(marked)
    monkeypatch.setattr(g, "lock", Lock())
    monkeypatch.setattr(g.source, "read", reading)
    w.look(a)
    g.copy(w.copy_request(a, b))
    _pass(w, "stopWorkflow", stop(w))
    w.blocks(10)
    w.look(a)
    assert w.events(a) and w.events(a, "deleted") and len(taken) > 10 and not any(taken)


def test_many_copies_are_looked_at_in_parts(make, monkeypatch):
    monkeypatch.setattr(copies, "AT_ONCE", 2)
    w = make(copies=3)
    for role in ("hypothesis", "derivation", "review"):
        w.contribute_through(role)
    asked = []
    waiting = w.keepers[0]._waiting
    monkeypatch.setattr(w.keepers[0], "_waiting", lambda *x: (asked.append(1), waiting(*x))[1])
    assert [w.look(0)[0] for _ in range(4)] == [2, 1, 0, 0] and len(asked) == 2  # once a height, when no more is due
    assert [len(b["copies"]) for b in w.events(0)] == [2, 1]


# -- item 11: deletion (check 12) ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("retention", [0, -1, 51, True, "5", None])
def test_retention_is_a_whole_number_no_longer_than_the_ledger_keeps_a_workflow(retention):
    c = Rules(params=ConsensusParams(workflow_retention=50))
    p = c.policy(1, "g1", new=("g1",), retention=50)
    p["body"]["retention"] = retention
    p = {**p, "operator_signature": c.okeys[0].sign(p["body"]["network_id"], "proposeGatewayPolicy", p["body"])}
    c.refused("proposeGatewayPolicy", p, "retention is from 1 to 50")


def test_a_policy_keeps_its_retention_and_one_without_says_nothing_of_it():
    c = Rules(params=ConsensusParams(workflow_retention=50))
    assert c.pass_policy(c.policy(1, "g1", new=("g1",), retention=50)) and current_policy(c.m.state)["retention"] == 50
    assert c.pass_policy(c.policy(2, "g1")) and "retention" not in current_policy(c.m.state)


def _until_gone(w: Kept, digest: str, i: int, most: int = 40) -> int | None:
    """The height at which the gateway deleted it."""
    for _ in range(most):
        w.blocks()
        w.look(i)
        if not w.stores[i].has(digest):
            return w.registry.height
    return None


def test_an_artifact_goes_its_retention_after_its_workflow_ended_and_no_sooner(make):
    w = make(retention=10)
    connect(w.fed, w.network())
    digest = w.contribute_through("hypothesis")
    a, b = w.signers()
    other = w.fed.workflow.run(w.tasks[2])
    kept = w.checkpoint("hypothesis", other.workflow_id)["artifact"]["content_hash"]
    ended = w.registry.workflow(other.workflow_id).ended_at
    i = w.signers("hypothesis", other.workflow_id)[0]
    assert ended is not None and _until_gone(w, kept, i) == ended + 10
    _pass(w, "stopWorkflow", stop(w))
    ended = w.registry.workflow(w.wid).ended_at
    assert w.stores[a].has(digest) and _until_gone(w, digest, a) == ended + 10
    assert w.stores[b].has(digest)  # each gateway deletes its own
    gone = [x for body in w.events(a, "deleted") for x in body["artifacts"]]
    contributed = {c["artifact"]["content_hash"] for c in w.registry.state.checkpoints.values()}
    # Everything a gateway means to delete was an artifact, and a model call's task was none.
    assert {x["content_hash"] for x in gone} <= contributed and {d for g in w.gateways for d in g._written} <= contributed
    assert {"content_hash": digest, "workflow_ids": [w.wid]} in gone and digest not in w.gateways[a]._written
    w.pass_blocks(3)
    assert w.available()["artifacts"] == [] and w.report()["broken_promises"] == []
    w.settled()


def test_nothing_is_deleted_without_a_retention_or_while_the_gateway_can_not_tell(make):
    w = make()
    digest = w.contribute_through("hypothesis")
    a, _ = w.signers()
    _pass(w, "stopWorkflow", stop(w))
    assert _until_gone(w, digest, a) is None
    w.set_policy(2, gateways=w.listed, copies=2, retention=5)  # the policy in force decides, also for what is older
    g = w.gateways[a]
    g.sync()
    look, g._sync = g._sync, lambda now: True
    g.caught_up = False
    assert g.delete_ended(9) == 0 and w.keepers[a].step() == 0
    g._sync = look
    g.caught_up, w.now = True, w.now - 10_000  # its clock was set back
    assert g.delete_ended(9) == 0 and w.keepers[a].step() == 0
    w.now += 10_000
    assert w.stores[a].has(digest) and g.delete_ended(9) == 1 and not w.stores[a].has(digest)
    assert g.delete_ended(9) == 0


def test_what_the_ledger_has_let_go_of_is_deleted_and_an_old_replica_deletes_nothing(make, tmp_path):
    w = make(params=ConsensusParams(workflow_retention=20))
    log = tmp_path / "log.jsonl"
    w.down(0)
    w.gateways[0] = w.gateway(0, log_path=log)
    w.servers[0] = w.serve(0)
    w.start()
    access = w.access("hypothesis")
    each = access._each
    access._each = lambda action: sorted(each(action), key=lambda x: x[0].gateway_id)
    digest = access.put(b"written, and never contributed")
    height = w.registry.height
    _pass(w, "stopWorkflow", stop(w))
    w.registry.advance(1000)  # it can't be registered again by then
    w.blocks(30)
    assert w.wid not in w.registry.state.workflows and w.stores[0].has(digest)
    w.set_policy(2, gateways=w.listed, copies=2, retention=5)
    # A replica that has yet to run the blocks knows none of the workflows either.
    w.down(0)
    w.gateways[0].close()
    follower = w.followers[0] = type(w.followers[0])(w.chain, w.genesis)
    run, follower.follow = follower.follow, lambda: None
    g = w.gateways[0] = w.gateway(0, log_path=log)
    w.servers[0], keeper = w.serve(0), w.keeper(g)
    g.caught_up = True
    assert g.source.read(lambda m, h, a: h) < height and keeper.step() == 0 and w.stores[0].has(digest)
    follower.follow = run
    w.blocks()
    assert keeper.step() == 1 and not w.stores[0].has(digest)
    keeper.close()
    # The log remembers it.
    w.down(0)
    g.close()
    w.gateways[0] = w.gateway(0, log_path=log)
    w.servers[0] = w.serve(0)
    assert w.gateways[0]._written == {}


def test_an_artifact_two_workflows_share_goes_with_the_last(make):
    w = make(retention=5)
    g = w.gateways[0]
    digest = w.stores[0].put(b"shared")
    g._written[digest] = {w.wid, w.before}
    w.blocks(20)
    assert g.delete_ended(9) == 0
    _pass(w, "stopWorkflow", stop(w))
    w.blocks(20)
    assert g.delete_ended(9) == 0 and w.stores[0].has(digest)
    _pass(w, "stopWorkflow", stop(w, w.before))
    w.blocks(20)
    assert g.delete_ended(9) == 1 and not w.stores[0].has(digest)


def test_a_store_on_disk_deletes(tmp_path):
    s = ArtifactStore(tmp_path)
    digest, other = s.put(b"one"), s.put(b"two")
    s.delete(digest)
    s.delete(digest)
    s.delete(content_hash(b"never there"))
    assert not s.has(digest) and s.get(other) == b"two" and s.put(b"one") == digest and s.get(digest) == b"one"


def test_what_is_deleted_while_it_is_asked_for_is_not_held(make, monkeypatch):
    w = make()
    digest = w.contribute_through("hypothesis")
    a, _ = w.signers()
    real = Gateway.decide

    def decide(self, request):
        out = real(self, request)
        w.stores[a].delete(digest)
        return out
    monkeypatch.setattr(Gateway, "decide", decide)
    d, _ = w.remote(a, attempts=1).use(w.request("review", READ_ARTIFACT, digest, gw=a))
    assert (d.outcome, d.reason, d.receipt) == (REFUSED, "not_held", None)


# -- item 12: the reports (check 13) -------------------------------------------------------------------------------------------

def test_the_report_agrees_with_what_was_lost_and_repaired(make):
    w = make(anchor_interval=20)
    digest = w.contribute_through("hypothesis")
    a, b = w.signers()
    assert w.states() == {"hypothesis": "unverified"}  # receipts alone, on the ledger, are not enough
    w.look()
    w.contribute_through("derivation")
    assert w.states() == {"hypothesis": "available", "derivation": "unverified"}
    w.stores[b].delete(digest)
    w.down(a)  # b can't get it back, and a's own word still stands
    w.pass_blocks(20)
    report = w.available()
    one = next(x for x in report["artifacts"] if x["role"] == "hypothesis")
    assert one["state"] == "unavailable" and one["held"] == 0 and one["copies"] == 2
    assert not one["gateways"][w.ids[a]]["held"] and one["gateways"][w.ids[a]]["own_check"]["found"] == "held"
    w.servers[a] = w.serve(a)
    w.pass_blocks(20)
    report = w.available()
    assert w.states(report)["hypothesis"] == "available" and w.stores[b].has(digest)
    mine = [x for x in report["losses"] if x["content_hash"] == digest]
    assert {(x["gateway_id"], x["found"]) for x in mine} == {(w.ids[b], "lost")} and mine[-1]["repaired_from"] == w.ids[a]
    assert [x["repaired_from"] for x in mine[:-1]] == [None] * (len(mine) - 1)
    w.down(b)
    w.pass_blocks(20)
    report = w.available()
    assert w.states(report)["hypothesis"] == "degraded" and report["states"]["degraded"] >= 1
    w.servers[b] = w.serve(b)
    w.blocks(21)  # nobody looks any more
    assert set(w.states().values()) == {"unverified"}
    assert w.available()["report_hash"] == w.available()["report_hash"]


def test_a_stopped_gateway_holds_nothing_for_anybody(make):
    w = make()
    w.contribute_through("hypothesis")
    w.look()
    a, b = w.signers()
    w.stop(w.ids[b])
    w.blocks()
    one = w.available()["artifacts"][0]
    assert one["state"] == "degraded" and one["gateways"][w.ids[b]]["stopped"] and one["gateways"][w.ids[a]]["held"]


def test_what_another_found_comes_before_what_a_gateway_says_of_itself(make, monkeypatch):
    """A gateway that signs that it holds everything, and can prove nothing."""
    w = make()
    digest = w.contribute_through("hypothesis")
    a, b = w.signers()
    monkeypatch.setattr(w.gateways[b], "copy", lambda request: (_ for _ in ()).throw(CopyRefused("not_held")))
    w.look(b)
    only = availability(w.genesis, w.chain.app.store.records(), {w.ids[b]: w.gateways[b].log.lines})
    assert only["artifacts"][0]["state"] == "available" and w.ids[a] in only["missing_logs"]
    w.look(a)
    w.blocks()
    w.keepers[b]._due.clear()
    w.look(b)  # it says so again, later
    one = w.available()["artifacts"][0]
    assert one["state"] == "degraded" and not one["gateways"][w.ids[b]]["held"] and one["gateways"][w.ids[a]]["held"]
    # One that never signed for the artifact has no say in it.
    c = 3 - a - b
    w.blocks()
    w.gateways[c].record_copies([{**w.rows(a)[0], "others": {w.ids[a]: "refused", w.ids[b]: "proved"}}])
    assert [{k: v for k, v in x.items() if k in ("state", "gateways")} for x in w.available()["artifacts"]] == \
        [{"state": one["state"], "gateways": one["gateways"]}]
    assert w.stores[a].has(digest)


def test_the_latest_finding_about_a_gateway_counts(make):
    w = make(copies=3)
    digest = w.contribute_through("hypothesis")
    row = {"workflow_id": w.wid, "grant_id": w.checkpoint("hypothesis")["authorization"]["capability_grant_id"],
           "content_hash": digest, "own": "held", "repaired_from": None, "others": {}}

    def found(i: int, **what) -> bool:
        """Whether gw-0 counts as holding it, after gateway i has said this."""
        w.blocks()
        w.gateways[i].record_copies([{**row, **what}])
        return w.available()["artifacts"][0]["gateways"]["gw-0"]["held"]
    assert not found(0, own="lost") and found(0, own="lost", repaired_from="gw-1")  # its own word, while nobody asked it
    assert found(1, others={"gw-0": "proved"})
    assert not found(2, others={"gw-0": "wrong"})  # a later one that found otherwise
    assert found(1, others={"gw-0": "proved"})
    assert not found(0, own="damaged")  # what it admits itself, since then
    assert found(0) and found(0, own="damaged", repaired_from="gw-2")


def test_a_promise_is_broken_by_a_gateways_own_signed_refusal(make):
    w = make(retention=10)
    connect(w.fed, w.network())
    receipts = []
    digest = w.contribute_through("hypothesis")
    a, b = w.signers()
    c = 3 - a - b
    d, _ = w.remote(b).use(w.request("derivation", READ_ARTIFACT, digest, gw=b))
    assert d.outcome == REFUSED and d.reason != "not_held"  # that it gives it to nobody else breaks no promise
    for i in (a, b, c):
        if i != b:
            w.stores[i].delete(digest)
        d, _ = w.remote(i, keep=receipts.append).use(w.request("review", READ_ARTIFACT, digest, gw=i))
        assert d.outcome == (ALLOWED if i == b else REFUSED)
    w.blocks(4)
    report = w.report()
    assert [(x["gateway_id"], x["reason"], x["workflow_id"], x["content_hash"]) for x in report["broken_promises"]] == \
        [(w.ids[a], "not_held", w.wid, digest)] and _clean(report)
    # What a caller kept shows it, though the gateway's log says nothing of it.
    lines = w.gateways[a].log.lines
    n = next(i for i, x in enumerate(lines) if x["event"]["body"].get("reason") == "not_held")
    logs = {g.gateway_id: g.log.lines for g in w.gateways}
    short = w.report(logs={**logs, w.ids[a]: lines[:n]}, receipts=receipts)
    assert short["broken_promises"] == report["broken_promises"] and len(short["receipts_not_in_a_log"]) == 1
    # Once the retention has passed, nothing was promised.
    result = w.fed.workflow.run(w.tasks[2])
    old = w.checkpoint("review", result.workflow_id)["artifact"]["content_hash"]
    i = w.signers("review", result.workflow_id)[0]
    assert _until_gone(w, old, i) is not None
    r, g = w.fed.workflow.requester, w.gateways[i]
    view, grant = g.view(), w.checkpoint("review", result.workflow_id)["authorization"]["capability_grant_id"]
    d, _ = w.remote(i).use(build_request(
        w.net, key=r.key, gateway_id=g.gateway_id, node_id=r.requester_id, workflow_id=result.workflow_id, grant_id=grant,
        action=COLLECT_ARTIFACT, resource=old, sequence=g.next_sequence(f"requester/{r.requester_id}"),
        authorization_epoch=view.epoch, valid_until=view.upper + 50))
    assert (d.outcome, d.reason) == (REFUSED, "not_held")
    w.blocks(4)
    assert w.report()["broken_promises"] == report["broken_promises"]


def test_an_artifact_deleted_too_early_is_a_broken_promise(make):
    w = make(retention=10)
    digest = w.contribute_through("hypothesis")
    a, _ = w.signers()
    g = w.gateways[a]

    def says() -> int:
        g._record("deleted", {"artifacts": [{"content_hash": digest, "workflow_ids": [w.wid]}]}, g.view(), w.now)
        return len(w.report()["broken_promises"])
    assert says() == 1 and w.report()["broken_promises"][0]["reason"] == "deleted_early"
    _pass(w, "stopWorkflow", stop(w))
    w.blocks(8)
    ended = w.registry.workflow(w.wid).ended_at
    assert w.registry.height < ended + 10 and says() == 2
    w.blocks(10)
    assert says() == 2
    g.log.append("deleted", {"artifacts": [{"content_hash": digest, "workflow_ids": [w.wid]}], "at": w.now, "view": {
        **g.log.lines[-1]["event"]["body"]["view"], "height": ended, "app_hash": "00"}})
    assert len(w.report()["broken_promises"]) == 2  # said of another chain: judged as a use is, not here


def test_no_event_about_copies_stops_a_report(make):
    w = make()
    digest = w.contribute_through("hypothesis")
    w.look()
    a, _ = w.signers()
    g = w.gateways[a]
    good, before = w.rows(a)[0], w.available()
    odd = [{"copies": None}, {"copies": [1]}, {"copies": [{**good, "own": "maybe"}]}, {"copies": [{**good, "others": [1]}]},
           {"copies": [{**good, "others": {"x": []}}]}, {"copies": [{**good, "own": []}]}, {"copies": [{**good, "content_hash": 7}]},
           {"copies": [{**good, "repaired_from": 1}]}]
    gone = [{"artifacts": None}, {"artifacts": [{"content_hash": digest}]}, {"artifacts": [{"content_hash": digest, "workflow_ids": [1]}]},
            {"artifacts": [[]]}]
    view = g.view().record()
    for kind, bodies in (("copies", odd), ("deleted", gone)):
        for body in bodies:
            g.log.append(kind, {**body, "view": view, "at": w.now})
    after = w.available()
    assert after["artifacts"] == before["artifacts"]
    assert Counter(m["reason"] for m in w.report()["malformed_events"]) == {"malformed_copies": len(odd), "malformed_deletion": len(gone)}
    # What it says of a height it had not reached, or of another chain, counts for nothing.
    lost = {"copies": [{**good, "own": "lost"}], "at": w.now}
    g.log.append("copies", {**lost, "view": {**view, "height": view["height"] + 90}})
    g.log.append("copies", {**lost, "view": {**view, "app_hash": "00"}})
    assert w.available()["artifacts"] == before["artifacts"] and w.available()["losses"] == []


def test_dgi_availability(make, tmp_path, monkeypatch, capsys):
    w = make()
    w.contribute_through("hypothesis")
    w.look()
    genesis, blocks = tmp_path / "genesis.json", tmp_path / "application.sqlite"
    genesis.write_text("{}")
    blocks.write_bytes(b"")
    # In its place: the module needs protobuf, which only the ``cometbft`` extra installs.
    monkeypatch.setitem(sys.modules, "dgi.cometbft.app", SimpleNamespace(load_genesis=lambda path: w.genesis))
    monkeypatch.setattr("dgi.orderer.BlockStore", lambda *a: w.chain.app.store)
    args = ["availability", "--genesis", str(genesis), "--blocks", str(blocks)]
    for i, g in enumerate(w.gateways):
        path = tmp_path / f"{i}.jsonl"
        path.write_bytes(b"".join(json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode() + b"\n"
                                  for x in g.log.lines))
        args += ["--log", f"{g.gateway_id}={path}"]
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out) == w.available()
    assert cli.main(args[:3]) == 2 and cli.main([*args[:-1], f"gw-9={tmp_path / '0.jsonl'}"]) == 1


# -- item 10, and checks 7, 8 and 14: runs with losses --------------------------------------------------------------------------

class KeptByMail(Mailed):
    """Nodes, requester and gateways that reach each other over the network alone, and gateways that look after
    their copies each time the requester waits."""

    def __init__(self, monkeypatch, n: int = 3, **kw) -> None:
        super().__init__(monkeypatch, n, **{"copies": 2, **kw})
        self.keepers = [Kept.keeper(self, g) for g in self.gateways] if n > 1 else []

    asked = property(lambda self: self.__dict__.setdefault("_asked", []))
    signers, checkpoint, look = Kept.signers, Kept.checkpoint, Kept.look

    def pause(self, _: float) -> None:
        super().pause(_)
        self.look() if self.keepers else None


def _lose(w: Net, role: str, what: str, how_many: int, wid: str) -> list[int]:
    cp = Kept.checkpoint(w, role, wid)
    digest, lost = cp["artifact"]["content_hash"], Kept.signers(w, role, wid)[:how_many]
    for i in lost:
        if what == "down":
            w.down(i)
        elif what == "disk":
            w.stores[i]._mem.clear()
        else:
            w.stores[i].corrupt_for_test(digest, b"x")
    return lost


def _losing(w: Net, monkeypatch, after: str, what: str, *, roles=("hypothesis",), how_many: int = 1) -> list:
    """Have the copies of ``roles`` lost at ``how_many`` gateways once ``after`` has contributed."""
    record, lost = w.registry.record_checkpoint, []

    def hooked(cp):
        record(cp)
        if cp["participants"][0]["role"] == after and not lost:
            for r in roles:
                lost.append(_lose(w, r, what, how_many, cp["workflow"]["workflow_id"]))
    monkeypatch.setattr(w.registry, "record_checkpoint", hooked)
    return lost


def _blamed(w: Net) -> dict:
    """Everything that counts something against someone; a reveal that was due and came counts nothing."""
    t = _tally(w)
    return {**t, "reveals": {k: v for k, v in t["reveals"].items() if v["missed"]}}


NOBODY = {"liveness": {}, "reveals": {}, "claims": 0, "syntheses": {}}


@pytest.mark.parametrize("after", ["hypothesis", "review"])
@pytest.mark.parametrize("what", ["down", "disk", "damaged"])
def test_a_loss_leaves_the_workflow_complete_and_nobody_blamed_with_nodes_of_their_own(make, monkeypatch, what, after):
    w = make(world=KeptByMail)
    lost = _losing(w, monkeypatch, after, what)
    result = w.fed.workflow.run(w.tasks[2])
    assert lost and result.status == "reproduced" and w.registry.workflow(result.workflow_id).withdrawals == []
    w.registry.advance(100)
    assert _blamed(w) == NOBODY


@pytest.mark.parametrize("role", ["hypothesis", "derivation", "review"])
def test_with_every_copy_lost_after_the_last_role_the_run_ends_without_an_error(make, monkeypatch, role):
    w = make()
    connect(w.fed, w.network())
    lost = _losing(w, monkeypatch, "review", "disk", roles=(role,), how_many=2)
    result = w.fed.workflow.run(w.tasks[2])
    wf = w.registry.workflow(result.workflow_id)
    assert lost and result.status == "unavailable" and not result.ran and result.accepted_answer is None
    assert set(result.roles) == {"hypothesis", "derivation", "review"} and len(result.checkpoint_ids) == 3
    gone = set() if role == "review" else {r for r in ("hypothesis", "derivation") if r == role}
    # The disks held more than this one: what they alone held is missing too, and the rest is published.
    assert gone <= set(wf.checks["missed"]) and wf.checks["revealed"] and not wf.checks["missed_reveal"]
    assert set(wf.checks["answers"]) | set(wf.checks["missed"]) == {"hypothesis", "derivation"}
    w.registry.advance(100)
    assert _blamed(w) == NOBODY


def test_the_answers_that_can_be_read_are_published_and_the_checks_revealed(make, monkeypatch):
    w = make()
    connect(w.fed, w.network())
    record = w.registry.record_checkpoint

    def hooked(cp):
        record(cp)
        if cp["participants"][0]["role"] == "review":
            digest = w.checkpoint("derivation", cp["workflow"]["workflow_id"])["artifact"]["content_hash"]
            for s in w.stores:
                s.delete(digest)
    monkeypatch.setattr(w.registry, "record_checkpoint", hooked)
    result = w.fed.workflow.run(w.tasks[2])
    cr = w.registry.workflow(result.workflow_id).checks
    assert set(cr["answers"]) == {"hypothesis"} and cr["missed"] == ["derivation"] and cr["revealed"]
    assert cr["answers"]["hypothesis"]["height"] < cr["answer_deadline"] and result.status == "unavailable"
    w.registry.advance(100)
    assert _blamed(w) == NOBODY


def test_an_answer_that_was_to_be_carried_in_the_reveal_can_be_missed_meanwhile(make, monkeypatch):
    w = make()
    connect(w.fed, w.network())
    record, publish = w.registry.record_checkpoint, w.registry.publish_answer

    def hooked(cp):
        record(cp)
        if cp["participants"][0]["role"] == "review":
            for s in w.stores:
                s.delete(w.checkpoint("derivation", cp["workflow"]["workflow_id"])["artifact"]["content_hash"])

    def refusing(p):  # as one too large to be published
        if p["role"] == "hypothesis":
            raise mail_module.RegistryError("too large")
        return publish(p)
    monkeypatch.setattr(w.registry, "record_checkpoint", hooked)
    monkeypatch.setattr(w.registry, "publish_answer", refusing)
    result = w.fed.workflow.run(w.tasks[2])
    cr = w.registry.workflow(result.workflow_id).checks
    assert result.status == "unavailable" and sorted(cr["missed"]) == ["derivation", "hypothesis"] and cr["revealed"]


def test_an_author_that_is_still_there_saves_a_run_whose_every_copy_is_lost(make, monkeypatch):
    w = make(world=KeptByMail)
    record = w.registry.record_checkpoint

    def hooked(cp):
        record(cp)
        if cp["participants"][0]["role"] == "review":
            for role in ("hypothesis", "derivation"):
                for s in w.stores:
                    s.delete(w.checkpoint(role, cp["workflow"]["workflow_id"])["artifact"]["content_hash"])
    monkeypatch.setattr(w.registry, "record_checkpoint", hooked)
    wait = w.registry.wait_past

    def waits(height, seed):  # the nodes go on while the requester waits
        w.pause(0)
        wait(height, seed)
    monkeypatch.setattr(w.registry, "wait_past", waits)
    result = w.fed.workflow.run(w.tasks[2])
    assert result.status == "reproduced" and w.registry.workflow(result.workflow_id).checks["missed"] == []
    assert _blamed(w) == NOBODY


@pytest.mark.parametrize("since", ["the start", "the reveal"])
def test_a_refusal_that_is_the_requesters_own_still_ends_its_run(make, monkeypatch, since):
    w = make()
    connect(w.fed, w.network())
    real = Gateway.use

    def use(self, request, data=None):
        if request["body"]["action"] == COLLECT_ARTIFACT and (
                since == "the start" or w.registry.workflow(request["body"]["workflow_id"]).checks["revealed"]):
            return Decision(REFUSED, "unauthenticated"), None
        return real(self, request, data)
    monkeypatch.setattr(Gateway, "use", use)
    with pytest.raises(GatewayRefused, match="unauthenticated"):
        w.fed.workflow.run(w.tasks[2])
    assert w.registry.workflow(next(reversed(w.registry.state.workflows))).checks["missed"] == []  # at once


def test_a_workflow_stopped_while_its_requester_waits_for_an_answer(make, monkeypatch):
    w = make()
    connect(w.fed, w.network())
    _losing(w, monkeypatch, "review", "disk", how_many=2)
    wait, done = w.registry.wait_past, []

    def waits(height, seed):
        if not done:
            done.append(_pass(w, "stopWorkflow", stop(w, next(reversed(w.registry.state.workflows)))))
        wait(height, seed)
    monkeypatch.setattr(w.registry, "wait_past", waits)
    assert w.fed.workflow.run(w.tasks[2]).status == "stopped" and done


def test_a_third_solvers_lost_answer_ends_the_run_without_an_error(make, monkeypatch):
    w = _agreeing(monkeypatch, make)
    record = w.registry.record_checkpoint

    def hooked(cp):
        record(cp)
        if cp["participants"][0]["role"] == CORROBORATION:
            for s in w.stores:
                s.delete(cp["artifact"]["content_hash"])
    monkeypatch.setattr(w.registry, "record_checkpoint", hooked)
    result = w.fed.workflow.run(w.tasks[1])
    assert result.status == "unavailable" and CORROBORATION in result.roles and result.model_calls == 4


def _closed(w: KeptByMail, monkeypatch, task: int = 2) -> str:
    """A workflow whose every role has contributed, and whose requester then does nothing; its id."""
    def gone(*a):
        raise KeyboardInterrupt
    monkeypatch.setattr(w.fed.workflow, "_reveal", gone)
    with pytest.raises(KeyboardInterrupt):
        w.fed.workflow.run(w.tasks[task])
    return next(reversed(w.registry.state.workflows))


@pytest.mark.parametrize("copies", [None, 2])
def test_an_answer_its_requester_does_not_publish_is_published_by_its_author(make, monkeypatch, copies):
    w = make(world=KeptByMail, copies=copies)
    wid = _closed(w, monkeypatch)
    cr = w.registry.workflow(wid).checks
    w.pause(0)
    middle = (cr["closed_at"] + cr["answer_deadline"]) // 2
    assert middle - cr["closed_at"] > 5
    while w.registry.height < middle:
        assert cr["answers"] == {}
        w.pause(0)
    w.pause(0)
    assert set(cr["answers"]) == {"hypothesis", "derivation"} and cr["missed"] == []
    assert {a["height"] for a in cr["answers"].values()} <= {middle + 1, middle + 2}
    w.registry.advance(100)
    assert _tally(w)["liveness"] == {}


def test_an_author_publishes_nothing_that_is_there_or_too_late(make, monkeypatch):
    w = make(world=KeptByMail)
    wid = _closed(w, monkeypatch)
    cr = w.registry.workflow(wid).checks
    holder = cr["answer_roles"]["hypothesis"]["node_id"]
    w.asleep.add(cr["answer_roles"]["derivation"]["node_id"])
    sent = []
    publish = w.registry.publish_answer
    monkeypatch.setattr(w.registry, "publish_answer", lambda p: (sent.append(p), publish(p))[1])
    while not cr["answers"]:
        w.pause(0)
    for _ in range(5):
        w.pause(0)
    assert [p["role"] for p in sent] == ["hypothesis"]
    w.registry.advance(cr["answer_deadline"] - w.registry.height + 1)
    assert cr["missed"] == ["derivation"]
    w.asleep.clear()
    w.pause(0)
    assert len(sent) == 1 and w.services[holder].node.keep  # until the workflow ends
    _pass(w, "stopWorkflow", stop(w, wid))
    w.pause(0)
    assert not any(s.node.keep or s.done for s in w.services.values() if wid in {x.workflow_id for x in s.done.values()})
    assert not w.services[holder].node.keep


def test_an_answer_the_ledger_does_not_take_is_said_once_and_tried_again(make, monkeypatch):
    w = make(world=KeptByMail)
    wid = _closed(w, monkeypatch)
    cr = w.registry.workflow(wid).checks
    publish, tries = w.registry.publish_answer, []

    def refusing(p):
        tries.append(p)
        if len(tries) <= 2:
            raise ConnectionRefusedError("no validator") if len(tries) == 1 else mail_module.RegistryError("full")
        return publish(p)
    monkeypatch.setattr(w.registry, "publish_answer", refusing)
    while len(cr["answers"]) < 2:
        w.pause(0)
    assert any("no validator took its answer" in s for s in w.said) and any("refused its answer" in s for s in w.said)


# -- a gateway stopped between its receipt and the block (§10.4) ------------------------------------------------------------------

def _stop_after_writing(w: KeptByMail, monkeypatch, *gids: str, at: str = "hypothesis") -> list:
    """The gateways that signed for the first contribution are stopped before the ledger has it."""
    record, refused = w.registry.record_checkpoint, []

    def hooked(cp):
        if not refused and cp["participants"][0]["role"] == at:
            for g in gids or sorted(cp["storage"]["receipts"])[:1]:
                w.stop(g)
            try:
                record(cp)
            except mail_module.RegistryError as e:
                refused.append(str(e))
                raise
            raise AssertionError("the ledger took a stopped gateway's receipt")
        return record(cp)
    monkeypatch.setattr(w.registry, "record_checkpoint", hooked)
    return refused


def test_an_author_whose_gateway_was_stopped_meanwhile_writes_to_another(make, monkeypatch):
    w = make(world=KeptByMail)
    refused = _stop_after_writing(w, monkeypatch)
    result = w.fed.workflow.run(w.tasks[2])
    wf = w.registry.workflow(result.workflow_id)
    cp = w.checkpoint("hypothesis", result.workflow_id)
    assert len(refused) == 1 and "has been stopped" in refused[0]
    assert result.status == "reproduced" and wf.withdrawals == [] and len(cp["storage"]["receipts"]) == 2
    assert cp["artifact"]["content_location"].split(":")[1] in cp["storage"]["receipts"]
    assert _blamed(w) == NOBODY


def test_receipts_that_are_enough_without_the_stopped_one_need_no_other_write(make, monkeypatch):
    w = make(2, world=KeptByMail)
    refused = _stop_after_writing(w, monkeypatch, "gw-0")
    result = w.fed.workflow.run(w.tasks[2])
    cp = w.checkpoint("hypothesis", result.workflow_id)
    assert refused and result.status == "reproduced" and list(cp["storage"]["receipts"]) == ["gw-1"]
    writes = [x for x in w.gateways[1].log.lines if x["event"]["kind"] == "decision"
              and x["event"]["body"]["request"]["body"]["resource"] == cp["artifact"]["content_hash"]
              and x["event"]["body"]["request"]["body"]["action"] == WRITE_ARTIFACT]
    assert len(writes) == 1 and cp["artifact"]["content_location"].startswith("gateway:gw-1:")


def test_an_author_left_with_too_few_gateways_says_unavailable(make, monkeypatch):
    w = make(world=KeptByMail)
    real = client.NetworkAccess.put

    def put(self, data, have=None):
        if have is not None:
            raise GatewayRefused(REFUSED, "silent")
        return real(self, data)
    monkeypatch.setattr(client.NetworkAccess, "put", put)
    refused = _stop_after_writing(w, monkeypatch)
    result = w.fed.workflow.run(w.tasks[2])
    gone = w.registry.workflow(result.workflow_id).withdrawals
    assert refused and [(x["role"], x["reason"]) for x in gone] == [("hypothesis", "unavailable")]


def test_work_refused_for_another_reason_is_not_written_again(make):
    w = make()
    cp = signed(w)
    node = w.fed.nodes[w.role("hypothesis")[0]]
    assert node.store_again(cp, b"") is None
    assert node.store_again({k: v for k, v in copy.deepcopy(cp).items() if k != "storage"}, b"") is None


def test_a_node_in_the_requesters_process_keeps_nothing(make):
    w = make()
    signed(w)
    assert all(n.keep is None for n in w.fed.nodes.values())



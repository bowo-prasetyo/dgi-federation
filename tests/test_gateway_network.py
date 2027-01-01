"""Gateways on the network (ADR 0011 §3.2, §5 checks 8, 10 and 11): real TLS servers on the loopback address,
for the gateways of a ledger's policy, over the ledger ordered in process of ``test_ledger_gateways``.

Checks 9 and 12, which need processes of their own, are in ``test_cometbft_gateway_network``.
"""

from __future__ import annotations

import base64
import json
import os
import re
import select
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import ANY

import pytest
from test_gateway import OKEYS, Follower
from test_ledger_gateways import INTERVAL, LedgerWorld, _clean, entry, keys_of

from dgi import artifacts
from dgi.artifacts import ArtifactStore
from dgi.canonical import canonical_bytes, content_hash
from dgi.gateway import (
    ALLOWED,
    CALL_MODEL,
    COLLECT_ARTIFACT,
    PENDING,
    READ_ARTIFACT,
    REFUSED,
    WRITE_ARTIFACT,
    Gateway,
    GatewayRefused,
    LogError,
    build_request,
)
from dgi.gateway.client import GatewayNetwork, NoAnswer, RemoteGateway, call, connect
from dgi.gateway.server import MAX_BODY, GatewayServer, Service
from dgi.gateway.source import FullNodeSource, SourceUnavailable
from dgi.gateway.tls import _client_context, server_context
from dgi.gateways import LIMITED_ACTIONS
from dgi.nodes import build_revoke
from dgi.orderer import Block
from dgi.registry import build_withdrawal_request

HOST = "127.0.0.1"
BLIND = ANY  # each signed content carries its node's blind (ADR 0005 §6)


def hold_ports(n: int) -> list[socket.socket]:
    """``n`` free ports, each kept bound by its socket until that is closed, so that nobody else is given it. It
    doesn't listen, so a server that sets ``SO_REUSEADDR``, as ours do, can still open the port."""
    held = []
    for _ in range(n):
        s = socket.socket()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((HOST, 0))
        held.append(s)
    return held


class Net(LedgerWorld):
    """``LedgerWorld``, with each gateway's server at the address the policy lists, and a store of its own."""

    def __init__(self, monkeypatch, n: int = 1, *, via: list[int] | None = None, server: dict | None = None, **over) -> None:
        self.held = hold_ports(n)
        self.ports = [s.getsockname()[1] for s in self.held]
        self.stores = [ArtifactStore() for _ in range(n)]
        self.listed = [entry(f"gw-{i}", address=f"{HOST}:{(via or self.ports)[i]}") for i in range(n)]
        super().__init__(monkeypatch, n, gateways=self.listed, **over)
        self.servers = [self.serve(i, **server or {}) for i in range(n)]
        self.pauses: list[float] = []

    def serve(self, i: int, **kw) -> GatewayServer:
        g = self.gateways[i]
        g.store = self.stores[i]
        server = GatewayServer((HOST, self.ports[i]), g, keys_of(g.gateway_id)[2], **kw)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        return server

    def down(self, i: int) -> None:
        self.servers[i].shutdown()
        self.servers[i].server_close()

    def close(self) -> None:
        for s in getattr(self, "servers", ()):
            s.shutdown()
            s.server_close()
        for s in self.held:
            s.close()

    def remote(self, i: int = 0, **kw) -> RemoteGateway:
        return RemoteGateway(self.net, self.listed[i], **{"sleep": self.pauses.append, "timeout": 5.0, **kw})

    def network(self, **kw) -> GatewayNetwork:
        return GatewayNetwork(self.net, **{"patience": 0.0, "sleep": self.pauses.append, "timeout": 5.0, **kw})

    def access(self, role: str, **kw):
        node, grant = self.role(role)
        return self.network(**kw).access(node, self.fed.nodes[node].key, self.wid, grant, registry=self.registry)

    def contribute_through(self, role: str) -> str:
        """The role's artifact written through the network and recorded; its hash."""
        node, grant = self.role(role)
        n = self.fed.nodes[node]
        n.gateway, n.store = self.network(), None
        out = n.produce(workflow_id=self.wid, artifact_type=role, content={"answer": role}, parents=[], role=role,
                        sequence={"hypothesis": 1, "derivation": 2, "review": 3}[role], grant_id=grant)
        self.registry.record_checkpoint(out.checkpoint)
        self.blocks()
        return out.artifact.content_hash

    def artifact(self, role: str) -> dict:
        s, node = self.registry.state, self.registry.workflow(self.wid).holder(role)["node_id"]
        return s.checkpoints[s.checkpoints_by_workflow[self.wid][f"{role}/{node}"]]["artifact"]

    def collect_request(self, role: str, resource: str, *, gw: int = 0, who=None, signer=None, grant: str | None = None):
        g, r = self.gateways[gw], self.fed.workflow.requester
        view = g.view()
        who = who or r.requester_id
        return build_request(self.net, key=signer or r.key, gateway_id=g.gateway_id, node_id=who, workflow_id=self.wid,
                             grant_id=grant or self.grants[role], action=COLLECT_ARTIFACT, resource=resource,
                             sequence=g.next_sequence(f"requester/{who}"), authorization_epoch=view.epoch,
                             valid_until=view.upper + 50)

    def settled(self) -> None:
        self.blocks(4)
        report = self.report()
        assert _clean(report), report

    def counted(self, i: int = 0) -> int:
        return sum(self.gateways[i]._used.values())


@pytest.fixture
def make(monkeypatch):
    made = []

    def build(*args, **kw) -> Net:
        made.append(Net(monkeypatch, *args, **kw))
        return made[-1]

    yield build
    for w in made:
        w.close()


class Cutter:
    """Passes bytes between callers and a server, and cuts a connection after so many bytes one way."""

    def __init__(self) -> None:
        self.listener = socket.create_server((HOST, 0))
        self.port = self.listener.getsockname()[1]
        self.target = 0
        self.plan: list[tuple[int | None, int | None]] = []  # for each next connection: (bytes up, bytes down)
        self.seen: list[list[int]] = []
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        while True:
            try:
                near, _ = self.listener.accept()
            except OSError:
                return
            far = socket.create_connection((HOST, self.target))
            limits, seen = self.plan.pop(0) if self.plan else (None, None), [0, 0]
            self.seen.append(seen)
            for way, (a, b) in enumerate(((near, far), (far, near))):
                threading.Thread(target=self._pass, args=(a, b, way, limits[way], seen, (near, far)), daemon=True).start()

    @staticmethod
    def _pass(a, b, way, limit, seen, both) -> None:
        try:
            while data := a.recv(65536):
                if limit is not None and seen[way] + len(data) >= limit:
                    b.sendall(data[:limit - seen[way]])
                    seen[way] = limit
                    break
                b.sendall(data)
                seen[way] += len(data)
        except OSError:
            pass
        for s in both if limit is not None else (b,):
            try:
                s.shutdown(socket.SHUT_RDWR if limit is not None else socket.SHUT_WR)
            except OSError:
                pass


# -- check 8: the network ----------------------------------------------------------------------------------

def test_a_server_without_the_listed_key_is_told_nothing(make):
    w = make()
    w.down(0)
    got, listener = [], socket.create_server((HOST, w.ports[0]))
    context = server_context(keys_of("someone-else")[2])

    def impostor() -> None:
        for _ in range(3):
            conn, _ = listener.accept()
            conn.settimeout(5)
            try:
                with context.wrap_socket(conn, server_side=True) as s:
                    got.append(s.recv(1000))
            except OSError as e:
                got.append(e)

    t = threading.Thread(target=impostor, daemon=True)
    t.start()
    with pytest.raises(GatewayRefused) as e:
        w.remote().standing("node")
    assert e.value.reason == "silent"
    t.join(10)
    listener.close()
    assert len(got) == 3 and not any(isinstance(g, bytes) and g for g in got)  # three handshakes, and no byte of a call


def test_only_tls_1_3_is_spoken(make):
    w = make()
    context = _client_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.maximum_version = ssl.TLSVersion.TLSv1_2
    with pytest.raises(OSError), socket.create_connection((HOST, w.ports[0]), timeout=5) as s:
        context.wrap_socket(s)
    with socket.create_connection((HOST, w.ports[0]), timeout=5) as s, _client_context().wrap_socket(s) as tls:
        assert tls.version() == "TLSv1.3"


def test_an_exchange_cut_anywhere_and_asked_again_is_counted_once(make):
    cut = Cutter()
    w = make(via=[cut.port], limits=dict.fromkeys(LIMITED_ACTIONS, 200))
    cut.target = w.ports[0]
    w.contribute_through("hypothesis")
    digest = w.artifact("hypothesis")["content_hash"]
    receipts: list[dict] = []
    remote, (node, grant) = w.remote(keep=receipts.append), w.role("review")

    def read() -> bytes:
        st = remote.standing(node)
        request = build_request(w.net, key=w.fed.nodes[node].key, gateway_id="gw-0", node_id=node, workflow_id=w.wid,
                                grant_id=grant, action=READ_ARTIFACT, resource=digest, sequence=st["sequence"],
                                authorization_epoch=w.registry.authorization_epoch, valid_until=st["upper"] + 50)
        cut.plan[:] = plan
        decision, data = remote.use(request)
        assert decision.outcome == ALLOWED
        return data

    plan: list = []
    cut.seen.clear()
    data = read()
    up, down = cut.seen[-1]
    assert json.loads(data) == {"answer": "hypothesis", "blind": BLIND}
    used, points = w.counted(), 0
    for limits in [(n, None) for n in range(1, up, up // 12)] + [(None, n) for n in range(1, down, down // 24)] \
            + [(None, down - 1)]:
        plan = [limits]
        assert read() == data
        used += 1
        points += 1
        assert w.counted() == used, limits
    assert points > 30 and len({r["event"]["seq"] for r in receipts}) == points + 1
    w.settled()


def test_a_repeat_gets_nothing_once_its_node_is_stopped_and_survives_a_restart(make, tmp_path):
    w = make()
    request = w.request()
    first = w.gw.decide(request)
    path = tmp_path / "log.jsonl"
    path.write_bytes(b"".join(canonical_bytes(x) + b"\n" for x in w.gw.log.lines))
    w.gateways[0] = g = w.gateway(0, log_path=path)
    g.sync()
    assert g.decide(request).reason == "not_caught_up"
    w.blocks()
    assert g.decide(request) == first and w.counted() == 1
    node = w.role("hypothesis")[0]
    g.accept_notice("suspendNode", w.suspend(node))
    d = g.decide(request)
    assert (d.outcome, d.reason, d.receipt) == (REFUSED, "restricted_by_notice", None)
    events = len(g.log.lines)
    w.registry._append("suspendNode", w.suspend(node))
    w.blocks()
    assert not g.notices and g.decide(request).reason == "node_inactive" and w.counted() == 1
    assert [x["event"]["kind"] for x in g.log.lines[events:]].count("decision") == 0
    # A refused request sent again gets the same refusal and its receipt.
    late = w.request("derivation", resource=w.task_hash(0))
    d = g.decide(late)
    assert d.reason == "wrong_resource" and g.decide(late) == d
    g.close()


def test_the_last_use_of_a_share_asked_for_again_is_not_one_too_many(make):
    w = make()
    for _ in range(4):
        request = w.request()
        last = w.gw.decide(request)
    assert last.receipt["event"]["body"]["use"] == 4 and w.gw.decide(request) == last
    assert w.ask() == (REFUSED, "share_used")


def test_a_repeated_write_whose_first_try_was_not_stored_is_stored(make):
    w = make()
    data = b"{}"
    request = w.request(action=WRITE_ARTIFACT, resource=content_hash(data))
    assert w.gw.decide(request).outcome == ALLOWED  # logged, and the process ended before it stored
    assert not w.stores[0].has(content_hash(data))
    assert w.remote().use(request, data)[0].outcome == ALLOWED
    assert w.stores[0].get(content_hash(data)) == data and w.counted() == 1


def _raw(port: int, data: bytes, *, tls: bool = True, source: str = "127.0.0.2", wait: float = 5) -> bytes:
    s = socket.create_connection((HOST, port), timeout=wait, source_address=(source, 0))
    try:
        if tls:
            s = _client_context().wrap_socket(s)
        s.sendall(data)
        out = b""
        while more := s.recv(65536):
            out += more
        return out
    except OSError:
        return b""
    finally:
        s.close()


def _post(body: bytes, path: str = "/v1/use", length: int | None = None, head: bytes = b"") -> bytes:
    return b"POST %s HTTP/1.1\r\nHost: g\r\n%sContent-Length: %d\r\n\r\n" % (
        path.encode(), head, len(body) if length is None else length) + body


def _status(reply: bytes) -> int | None:
    m = re.match(rb"HTTP/1\.\d (\d{3})", reply)
    return None if m is None else int(m[1])


def test_oversized_malformed_and_unsigned_calls_are_refused_and_leave_nothing(make, capsys):
    w = make()
    port, before = w.ports[0], len(w.gw.log.lines)
    deep = b'{"request": ' + b"[" * 50_000 + b"]" * 50_000 + b"}"
    good = w.request(action=WRITE_ARTIFACT, resource=content_hash(b"x"))
    unsigned = {**good, "signature": good["signature"][:-4] + "AAAA"}
    for sent, status in (
            (_post(b"", length=MAX_BODY + 1), 413), (_post(b'{"data": 1, "request": "' + b"x" * 300_000 + b'"}'), 413),
            (_post(b"{"), 400), (_post(b"[]"), 400), (_post(deep), 400), (_post(b"\xff\xfe"), 400),
            (_post(b"{}", "/v2/use"), 404), (b"POST /v1/use HTTP/1.1\r\n\r\n", 411), (b"GET / HTTP/1.1\r\n\r\n", 501),
            (_post(b'{"caller": "a/b"}', "/v1/standing"), 400), (_post(b'{"caller": 7}', "/v1/standing"), 400),
            (_post(b'{"data": "%"}'), 400), (_post(b'{"operation": 1}', "/v1/notice"), 400),
            (_post(b"{}", head=b"X: " + b"y" * 20_000 + b"\r\n"), None),
            (_post(b"{}", head=b"X: y\r\n" * 5_000), 431)):
        got = _status(_raw(port, sent))
        # A call refused before all of it was read: the connection may end before its answer is.
        assert got == status or got is None and status == 431, sent[:80]
    for body in ({}, {"request": None}, {"request": {"body": 1}}, {"request": unsigned, "data": "eA=="},
                 {"request": good, "data": "eQ=="}, {"request": good},
                 {"request": {**good, "body": {**good["body"], "action": {}}}, "data": "eA=="}):
        assert call(w.listed[0]["address"], w.listed[0]["tls_public_key"], "/v1/use", body)["outcome"] == REFUSED
    odd = ({"operation": "suspendNode", "payload": p} for p in (None, 1, {}, {"body": {}}, {"body": {"a": "\ud800"}},
                                                                {"body": {"valid_until": 1.5}}))
    for body in odd:
        assert call(w.listed[0]["address"], w.listed[0]["tls_public_key"], "/v1/notice", body)["outcome"] == REFUSED
    assert len(w.gw.log.lines) == before and not w.stores[0]._mem and w.servers[0].failed is None
    assert capsys.readouterr().err == ""
    assert w.remote().use(good, b"x")[0].outcome == ALLOWED


def test_deep_json_does_not_kill_a_gateway_whose_process_has_no_recursion_limit(make):
    w = make()
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(1_000_000)  # a library may: py_ecc does. On Python 3.11 nothing else stops the parser
    try:
        for n, left, right in ((130_000, b"[", b"]"), (50_000, b'{"a":', b"}")):
            deep = b'{"request": ' + left * n + b"1" + right * n + b"}"
            assert _status(_raw(w.ports[0], _post(deep))) in (400, 413)
            assert _status(_raw(w.ports[0], _post(b'{"request": "%s"}' % b"[".join([b"x"] * 2_000)))) == 400
        utf16 = ('{"request": ' + "[" * 60_000 + "]" * 60_000 + "}").encode("utf-16")
        assert _status(_raw(w.ports[0], _post(utf16))) == 400
        assert w.remote().standing("node")["sequence"] == 1
    finally:
        sys.setrecursionlimit(limit)


def test_slow_and_idle_callers_are_cut_off_and_stop_nobody_else(make):
    w = make(server={"deadline": 1.5, "max_from_one": 4})
    port, idle = w.ports[0], []
    for _ in range(12):  # connections of one address that say nothing: all but four are closed at once
        idle.append(socket.create_connection((HOST, port), timeout=5, source_address=("127.0.0.2", 0)))
    start = time.monotonic()
    assert w.remote(attempts=1).standing("node")["sequence"] == 1  # another address is served at once
    assert time.monotonic() - start < 1.0
    ended = []
    time.sleep(0.3)
    assert len(select.select(idle, [], [], 0)[0]) == 8  # closed already
    for s in idle:
        assert s.recv(1) == b""
        s.close()
    assert 1.0 < time.monotonic() - start < 4

    def drip() -> None:  # one byte at a time: each read is quick, and the whole is too long
        s = _client_context().wrap_socket(socket.create_connection((HOST, port), timeout=5, source_address=("127.0.0.3", 0)))
        began = time.monotonic()
        try:
            for b in _post(b"{}" + b" " * 500):
                s.sendall(bytes([b]))
                time.sleep(0.05)
        except OSError:
            pass
        ended.append(time.monotonic() - began)
        s.close()

    t = threading.Thread(target=drip)
    t.start()
    assert w.remote(attempts=1).standing("node")["sequence"] == 1
    t.join(10)
    assert 1.0 < ended[-1] < 4
    end = time.monotonic() + 5
    while w.servers[0]._open and time.monotonic() < end:
        time.sleep(0.05)
    assert not w.servers[0]._open  # every connection was given back


def test_all_connections_together_have_a_bound(make):
    w = make(server={"deadline": 2.0, "max_connections": 3})
    held = [socket.create_connection((HOST, w.ports[0]), source_address=(f"127.0.0.{i}", 0)) for i in range(2, 5)]
    time.sleep(0.2)
    with pytest.raises(GatewayRefused, match="silent"):
        w.remote(attempts=1).standing("node")
    for s in held:
        s.close()


def test_a_receipt_or_artifact_that_is_not_the_right_one_is_no_answer(make, monkeypatch):
    w = make(limits=dict.fromkeys(LIMITED_ACTIONS, 50))
    w.contribute_through("hypothesis")
    digest = w.artifact("hypothesis")["content_hash"]
    real = w.servers[0].answer
    changes = [
        lambda a: {**a, "receipt": None},
        lambda a: {**a, "receipt": {**a["receipt"], "signature": a["receipt"]["signature"][:-4] + "AAAA"}},
        lambda a: {**a, "receipt": other},
        lambda a: {**a, "data": base64.b64encode(b"another").decode()},
        lambda a: {k: v for k, v in a.items() if k != "data"},
        lambda a: {**a, "outcome": "maybe"},
        lambda a: {**a, "outcome": REFUSED},
        lambda a: {"outcome": 1},
    ]
    other = w.gw.decide(w.request("derivation", resource=w.task_hash())).receipt or w.gw.log.lines[-1]
    for change in changes:
        monkeypatch.setattr(w.servers[0], "answer", lambda p, b, c=change: c(real(p, b)) if p == "/v1/use" else real(p, b))
        with pytest.raises(GatewayRefused, match="silent"):
            w.remote().use(w.request("review", READ_ARTIFACT, digest))
    monkeypatch.setattr(w.servers[0], "answer", real)
    assert w.remote().use(w.request("review", READ_ARTIFACT, digest))[1] == w.stores[0].get(digest)


def test_a_gateway_whose_log_fails_answers_nobody_and_a_fault_in_one_call_ends_that_call(make, monkeypatch, capsys):
    w = make()
    monkeypatch.setattr(w.gw, "standing", lambda who: 1 // 0)
    with pytest.raises(NoAnswer, match="500"):
        call(w.listed[0]["address"], w.listed[0]["tls_public_key"], "/v1/standing", {"caller": "n"})
    assert w.servers[0].failed is None and "ZeroDivisionError" in capsys.readouterr().err
    monkeypatch.undo()
    request = w.request()
    monkeypatch.setattr(w.gw.log, "_write", lambda data: (_ for _ in ()).throw(OSError("disk full")))
    for _ in range(2):
        with pytest.raises(NoAnswer, match="503"):
            call(w.listed[0]["address"], w.listed[0]["tls_public_key"], "/v1/use", {"request": request})
    assert isinstance(w.servers[0].failed, LogError)


# -- several gateways ---------------------------------------------------------------------------------------

def test_a_caller_goes_on_to_the_next_gateway_when_one_is_silent_or_has_nothing_left(make):
    w = make(2, limits=dict.fromkeys(LIMITED_ACTIONS, 4))
    access = w.access("hypothesis")
    ran = [access.call_model(w.task_hash(1), lambda: "said") for _ in range(4)]
    assert ran == ["said"] * 4 and sorted((w.counted(0), w.counted(1))) == [2, 2]
    with pytest.raises(GatewayRefused, match="share_used"):
        access.call_model(w.task_hash(1), lambda: pytest.fail("not allowed"))
    # A refusal that another gateway would repeat is not taken elsewhere.
    before = [len(g.log.lines) for g in w.gateways]
    with pytest.raises(GatewayRefused, match="wrong_resource"):
        w.access("review").call_model(w.task_hash(0), lambda: 1)
    assert sum(len(g.log.lines) for g in w.gateways) == sum(before) + 1
    w.down(0)
    other = w.access("derivation")
    assert [other.call_model(w.task_hash(1), lambda: 1) for _ in range(2)] == [1, 1] and w.counted(1) == 4
    with pytest.raises(GatewayRefused):
        other.call_model(w.task_hash(1), lambda: 1)
    w.servers.pop(0)


def test_a_node_at_work_on_two_things_at_once_loses_neither_to_a_sequence_number(make):
    w = make(limits=dict.fromkeys(LIMITED_ACTIONS, 40))
    access, errors = w.access("hypothesis"), []
    taken = threading.Barrier(2)
    real = w.gw.standing

    def standing(who: str) -> dict:
        out = real(who)
        try:
            taken.wait(0.5)  # both read the same number, whenever both are asking
        except threading.BrokenBarrierError:
            taken.reset()
        return out

    w.gw.standing = standing

    def work(put: bool) -> None:
        try:
            for i in range(4):
                access.put(b"%d" % i) if put else access.call_model(w.task_hash(1), lambda: 1)
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=work, args=(put,)) for put in (True, False)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and w.counted() == 8


def test_what_a_model_raises_is_the_callers_own(make):
    w = make(2)

    def fails():
        raise GatewayRefused(REFUSED, "share_used")

    with pytest.raises(GatewayRefused):
        w.access("hypothesis").call_model(w.task_hash(1), fails)
    assert w.counted(0) + w.counted(1) == 1


@pytest.mark.parametrize("holder", [0, 1])
def test_an_artifact_is_asked_for_where_its_checkpoint_says_and_a_miss_costs_nothing(make, monkeypatch, holder):
    w = make(2)
    if holder:
        w.down(0)
    else:
        w.down(1)
    digest = w.contribute_through("hypothesis")
    where = w.artifact("hypothesis")["content_location"]
    assert where == f"gateway:gw-{holder}:{digest}" and w.stores[holder].has(digest) and not w.stores[1 - holder].has(digest)
    w.servers[1 - holder] = w.serve(1 - holder)
    assert json.loads(w.access("review").get(digest)) == {"answer": "hypothesis", "blind": BLIND}
    assert w.counted(1 - holder) == 0  # only the one named was asked
    d = w.gateways[1 - holder].decide(w.request("review", READ_ARTIFACT, digest, gw=1 - holder))
    assert (d.outcome, d.reason, d.receipt["event"]["body"]["use"]) == (REFUSED, "not_held", None)
    w.stores[1 - holder].put(w.stores[holder]._mem.pop(digest))  # it is not where the checkpoint says, but at the other
    assert json.loads(w.access("review").get(digest)) == {"answer": "hypothesis", "blind": BLIND} and w.counted(1 - holder) == 1
    w.stores[holder].put(w.stores[1 - holder]._mem.pop(digest))
    w.down(holder)  # lost with its gateway
    with pytest.raises(GatewayRefused, match="not_held"):
        w.access("review").get(digest)
    w.servers.pop(holder)


def test_a_caller_waits_for_a_gateway_behind_its_own_ledger(make):
    w = make()
    access = w.access("hypothesis", patience=5.0)
    w.cut()
    w.registry.advance(2)
    before = len(w.gw.log.lines)

    slept = []

    def sleep(s: float) -> None:
        slept.append(s)
        assert len(w.gw.log.lines) == before  # nothing was asked while it was behind
        w.cut(False)
        w.now += INTERVAL

    access = w.access("hypothesis", patience=5.0, sleep=sleep)
    assert access.call_model(w.task_hash(1), lambda: "said") == "said" and slept
    assert w.gw.log.lines[-1]["event"]["body"]["view"]["height"] >= w.registry.height


# -- item 12: the requester -----------------------------------------------------------------------------------

def _three(w: Net) -> dict[str, str]:
    w.grants = {r: w.role(r)[1] for r in ("hypothesis", "derivation", "review")}
    return {r: w.contribute_through(r) for r in w.grants}


def test_the_requester_collects_its_own_workflows_work_once_no_role_is_open(make):
    w = make()
    w.grants = {r: w.role(r)[1] for r in ("hypothesis", "derivation", "review")}
    made = {r: w.contribute_through(r) for r in ("hypothesis", "derivation")}

    def ask(*args, **kw) -> tuple[str, str]:
        d = w.gw.decide(w.collect_request(*args, **kw))
        return d.outcome, d.reason

    assert ask("hypothesis", made["hypothesis"]) == (REFUSED, "role_open")
    made["review"] = w.contribute_through("review")
    assert ask("hypothesis", made["derivation"]) == (REFUSED, "wrong_resource")
    assert ask("hypothesis", made["hypothesis"], grant="nothing") == (REFUSED, "unknown_grant")
    node = w.role("derivation")[0]
    # No node passes for the requester, in its own name or in the requester's.
    assert ask("hypothesis", made["hypothesis"], signer=w.fed.nodes[node].key) == (REFUSED, "unauthenticated")
    assert ask("hypothesis", made["hypothesis"], who=node, signer=w.fed.nodes[node].key) == (REFUSED, "unauthenticated")
    assert ask("hypothesis", made["hypothesis"]) == (ALLOWED, "authorized")
    data = w.remote().use(w.collect_request("review", made["review"]))[1]
    assert json.loads(data) == {"answer": "review", "blind": BLIND}
    for _ in range(3):
        assert ask("hypothesis", made["hypothesis"]) == (ALLOWED, "authorized")
    assert ask("hypothesis", made["hypothesis"]) == (REFUSED, "share_used")  # four for each grant
    w.settled()


def test_a_requester_of_another_workflow_gets_nothing_and_strict_waits(make):
    from dgi.registry import build_requester_registration
    
    w = make()
    made = _three(w)
    node = w.role("derivation")[0]
    op, okey = w.okey(node)
    from test_validators import key
    w.registry.register_requester(build_requester_registration(
        w.net, requester_id="another", requester_key=key("another"), operator_id=op, operator_key=okey))
    w.blocks()
    d = w.gw.decide(w.collect_request("hypothesis", made["hypothesis"], who="another", signer=key("another")))
    assert (d.outcome, d.reason) == (REFUSED, "not_the_subject")
    request = w.collect_request("hypothesis", made["hypothesis"])
    w.cut()
    w.now += 10 * 60 * INTERVAL
    d = w.gw.decide(request)
    assert (d.outcome, d.reason) == (REFUSED, "request_expired")
    d = w.gw.decide(w.collect_request("hypothesis", made["hypothesis"]))
    assert (d.outcome, d.reason) == (PENDING, "view_too_old")


def test_a_role_that_moved_is_collected_from_who_did_the_work(make):
    w = make()
    node, old = w.role("hypothesis")
    w.registry.record_withdrawal(w.registry.prepare_withdrawal(build_withdrawal_request(
        network_id=w.net, workflow_id=w.wid, role="hypothesis", node_id=node, reason="no_answer", signer_kind="node",
        signer_id=node, key=w.fed.nodes[node].key)))
    w.blocks()
    made = _three(w)
    assert w.grants["hypothesis"] != old
    d = w.gw.decide(w.collect_request("hypothesis", made["hypothesis"], grant=old))
    assert (d.outcome, d.reason) == (REFUSED, "not_recorded")
    assert w.gw.decide(w.collect_request("hypothesis", made["hypothesis"])).outcome == ALLOWED
    # A node stopped since does not take its recorded work with it.
    w.registry._append("suspendNode", w.suspend(w.role("review")[0]))
    w.blocks()
    assert w.gw.decide(w.collect_request("review", made["review"])).outcome == ALLOWED
    w.settled()


def test_a_notice_against_a_grant_does_not_keep_its_recorded_work_from_the_requester(make):
    """The proposal is on the ledger and its approvals are not: a notice is taken though the grant is used."""
    w = make()
    w.grants = {r: w.role(r)[1] for r in ("hypothesis", "derivation", "review")}
    made = {r: w.contribute_through(r) for r in ("hypothesis", "derivation")}
    p = build_revoke(w.net, operator_id="val-op-0", operator_key=OKEYS[0], workflow_id=w.wid, grant_id=w.grants["review"],
                     reason_hash="sha256:" + "ab" * 32, valid_until=w.registry.height + 30)
    w.registry._append("revokeCapability", p)
    w.blocks()
    made["review"] = w.contribute("review")
    w.stores[0].put(w.store.get(made["review"]))
    w.gw.accept_notice("revokeCapability", p, w.approvals("revokeCapability", p, 0, 1, 2))
    d = w.gw.decide(w.collect_request("review", made["review"]))
    assert (d.outcome, d.reason) == (ALLOWED, "authorized")
    w.settled()


# -- check 10: notices ---------------------------------------------------------------------------------------

def _services(w: Net) -> list[Service]:
    from dgi.gateway.client import ask_for_copy, send_notice

    sent = w.sent = []

    def send(i):
        def to(listed, notice):
            sent.append((i, listed["gateway_id"], notice["id"]))
            return send_notice(listed, notice, timeout=5.0)
        return to

    for g in w.gateways:
        g.source.look = lambda: True
    return [Service(s, w.gateways[i].source, send(i), ask_for_copy) for i, s in enumerate(w.servers)]


def test_a_notice_given_to_one_gateway_is_enforced_by_all_while_the_chain_is_stopped(make):
    w = make(3)
    services = _services(w)
    node = w.role("hypothesis")[0]
    w.cut()
    w.down(2)
    nid = w.gateways[0].accept_notice("suspendNode", w.suspend(node))
    assert services[0].spread() == 1 and list(w.gateways[1].notices) == [nid] and not w.gateways[2].notices
    assert [w.ask(gw=i)[1] for i in (0, 1)] == ["restricted_by_notice"] * 2
    w.servers[2] = w.serve(2)  # it was silent, and is asked again
    assert services[0].spread() == 1 and list(w.gateways[2].notices) == [nid]
    # The others hand it on in turn, are told it is held, and then everyone is quiet.
    for _ in range(3):
        for s in services:
            s.spread()
    assert len(w.sent) == 3 + 4 and len({(a, b) for a, b, _ in w.sent}) == 6
    assert [sum(x["event"]["kind"] == "notice" for x in g.log.lines) for g in w.gateways] == [1, 1, 1]
    w.cut(False)
    assert w.gateways[1].relay() == 1  # any of them can have it recorded
    w.blocks()
    assert not any(g.notices for g in w.gateways)
    n = len(w.sent)
    assert [s.spread() for s in services] == [0, 0, 0] and len(w.sent) == n and not any(s._had for s in services)


def test_the_validators_notice_is_handed_on_with_its_approvals_and_a_bad_one_is_not_taken(make):
    w = make(2)
    services = _services(w)
    node = w.role("hypothesis")[0]
    p = w.by_validators(node)
    w.gateways[0].accept_notice("suspendNode", p, w.approvals("suspendNode", p, 0, 1, 2))
    assert services[0].spread() == 1 and w.gateways[1].notices
    # Each checks in full: what one gateway wrongly holds, another refuses, and says it does not have it.
    held = next(iter(w.gateways[0].notices.values()))
    fake = {**held, "id": "fake", "payload": {**w.suspend(w.role("review")[0]), "operator_signature": p["operator_signature"]}}
    w.gateways[0].notices["fake"] = fake
    assert services[0].spread() == 0 and len(w.gateways[1].notices) == 1
    assert ("fake", "gw-1") not in services[0]._had


# -- check 11: the workflow ----------------------------------------------------------------------------------

def _rows(w, tasks) -> list:
    out = []
    for t in tasks:
        r = w.fed.workflow.run(t)
        wf = w.registry.any_workflow(r.workflow_id)
        out.append((r.roles, r.record, r.hypothesis_answer, wf.withdrawals))
    return out


def test_a_federation_gives_the_same_results_through_gateways_on_the_network_and_reads_nowhere_else(monkeypatch):
    plain = Net(monkeypatch, 2, limits=dict.fromkeys(LIMITED_ACTIONS, 8))
    try:
        expected = _rows(plain, plain.tasks[2:])
    finally:
        plain.close()
    w = Net(monkeypatch, 2, limits=dict.fromkeys(LIMITED_ACTIONS, 8))
    try:
        local = w.fed.store
        held = set(local._mem)
        connect(w.fed, w.network())
        assert {n.store for n in w.fed.nodes.values()} == {None} and w.fed.workflow.store is None
        assert _rows(w, w.tasks[2:]) == expected
        done = w.gw.log.lines[-1]["event"]["body"]["request"]["body"]["workflow_id"]
        assert set(local._mem) == held  # nothing went to the process's own store
        actions = [e["event"]["body"]["request"]["body"]["action"] for g in w.gateways for e in g.log.lines
                   if e["event"]["kind"] == "decision"]
        assert {a: actions.count(a) for a in LIMITED_ACTIONS} == {CALL_MODEL: 3, WRITE_ARTIFACT: 3, READ_ARTIFACT: 1,
                                                                  COLLECT_ARTIFACT: 3}
        w.settled()
        # What a finished workflow's score needs is read from the ledger.
        for s in w.registry.any_workflow(done).syntheses:
            for i in s["inputs"].values():
                assert content_hash(w.fed.store.get(i["content_hash"])) == i["content_hash"]
        with pytest.raises(KeyError):
            w.fed.store.get("sha256:" + "0" * 64)
    finally:
        w.close()


# -- the store and the source ----------------------------------------------------------------------------------

def test_a_write_the_disk_cuts_short_leaves_nothing_in_the_artifacts_place(tmp_path, monkeypatch):
    store = ArtifactStore(tmp_path)
    monkeypatch.setattr(artifacts.os, "fsync", lambda fd: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        store.put(b"whole")
    assert not store.has(content_hash(b"whole")) and not [p for p in tmp_path.rglob("*") if p.is_file()]
    monkeypatch.undo()
    assert store.get(store.put(b"whole")) == b"whole"


class _Node:
    """A full node as ``FullNodeSource`` sees it."""

    def __init__(self) -> None:
        self.top, self.catching, self.down_at, self.ran = 3, False, None, []
        self.net = self
        self.network_id = "net"
        self.app = SimpleNamespace(params=SimpleNamespace(block_interval_ms=1000), info=lambda: (len(self.ran), ""),
                                   query=lambda fn: fn(None))

    def catching_up(self) -> bool:
        return self.catching

    def committed(self, i: int) -> int:
        return self.top

    def block(self, height: int, i: int) -> dict:
        if self.down_at == height:
            raise ConnectionResetError("cut")
        return {"height": height, "time_ms": height * 1000}

    def run(self, raw: dict) -> None:
        if raw["height"] == 5:
            raise RuntimeError("the replica failed")
        self.ran.append(raw["height"])


def test_the_background_source_hands_over_whole_looks_dated_by_when_they_began():
    node, now = _Node(), [10_000]
    source = FullNodeSource(node, lambda: now[0])
    with pytest.raises(SourceUnavailable):
        source.sync()  # not asked yet
    assert source.behind()
    node.down_at = 3
    assert not source.look()
    with pytest.raises(SourceUnavailable, match="cut"):
        source.sync()
    assert node.ran == [1, 2] and source.behind()  # run, and not passed off as the end of the chain
    assert source.observed_at == 2_000
    node.down_at = None
    now[0] = 3_500
    assert source.look()
    now[0] = 9_000
    source.sync()
    assert node.ran == [1, 2, 3] and source.observed_at == 3_000 and not source.behind()  # its block's own time
    node.top, now[0] = 4, 3_900
    source.look()
    source.sync()
    assert node.ran[-1] == 4 and source.observed_at == 3_900  # no later than the look began
    node.top = 5
    source.look()
    for _ in range(2):
        with pytest.raises(RuntimeError, match="replica failed"):
            source.sync()
    assert source.failed is not None


class OldNode(FullNodeSource):
    """The gateway's own full node over the world's chain, which can be put back to an old copy."""

    def __init__(self, w: LedgerWorld) -> None:
        self.w, self.made, self.copy = w, {}, None
        follower = w.followers[0]
        node = SimpleNamespace(network_id=w.net, app=follower.app, catching_up=lambda: self.copy is not None)
        node.net = SimpleNamespace(committed=lambda i: self.copy or w.registry.height, block=lambda h, i: {
            "height": h, "time_ms": self.made.get(h, 0)})
        node.run = lambda raw: self._run(follower, raw["height"])
        super().__init__(node, lambda: w.now)
        self.exact = False

    def _run(self, follower, height: int) -> None:
        follower.app.finalize_block(Block.from_dict(follower.chain.engine.get(height)))
        follower.app.commit()

    def blocks(self, n: int) -> None:
        for _ in range(n):
            self.w.now += INTERVAL
            self.w.registry.advance(1)
            self.made[self.w.registry.height] = self.w.now


@pytest.mark.parametrize("restart", [False, True])
def test_a_full_node_restored_from_an_old_copy_makes_no_view_look_newer_than_it_is(monkeypatch, tmp_path, restart):
    w = LedgerWorld(monkeypatch)
    source = OldNode(w)

    def gateway() -> Gateway:
        w.gateways[0] = Gateway(None, "gw-0", keys_of("gw-0")[1], source, clock=lambda: w.now,
                                log_path=tmp_path / "log.jsonl")
        return w.gateways[0]

    g = gateway()
    for _ in range(3):
        source.blocks(1)
        assert source.look() and g.sync() and g.view().height == w.registry.height
    assert w.ask() == (ALLOWED, "authorized")
    seen = w.registry.height
    if restart:  # with the gateway's replica lost as well: it follows the old copy from the genesis
        g.close()
        w.followers[0] = Follower(w.chain, w.genesis)
        source = OldNode(w)
        source.made = {h: w.now - (seen - h) * INTERVAL for h in range(1, seen + 1)}
        g = gateway()
    source.copy = seen - 2
    for _ in range(12):
        source.blocks(1)
        source.look()
        g.sync()
        view = g.view()
        if restart:
            assert w.gw.decide(w.request(valid_until=999)).outcome == PENDING and view.height == seen - 2
        else:
            assert view.height == seen and view.upper >= w.registry.height and view.age_ms == w.now - source.made[seen]
    for copy in (seen + 3, seen + 9):  # the node catches up: its blocks are old, however fast they come
        source.copy = copy
        source.look()
        g.sync()
        assert g.view().upper >= w.registry.height and g.caught_up is not restart
    source.copy = None
    for _ in range(2):
        source.look()
        g.sync()
        source.blocks(1)
    source.look()
    g.sync()
    assert g.caught_up and g.view().age_ms == 0 and w.ask() == (ALLOWED, "authorized")
    g.close()


def test_a_slow_node_delays_no_decision():
    node, gate, entered = _Node(), threading.Event(), threading.Event()
    source = FullNodeSource(node, lambda: 1)
    source.look()

    def slow(i: int) -> int:
        entered.set()
        gate.wait(10)
        return 4

    node.committed = slow
    t = threading.Thread(target=source.look)
    t.start()
    entered.wait(5)
    start = time.monotonic()
    source.sync()
    assert node.ran == [1, 2, 3] and time.monotonic() - start < 1
    gate.set()
    t.join()


def test_a_gateway_takes_its_views_age_from_the_look_and_old_blocks_do_not_catch_it_up(monkeypatch):
    w = LedgerWorld(monkeypatch)
    g = w.gateways[0] = Gateway(None, "gw-0", keys_of("gw-0")[1], w.gateways[0].source, clock=lambda: w.now)
    source = g.source
    source.observed_at = w.now - 60_000
    g.sync()
    w.registry.advance(1)
    g.sync()
    assert not g.caught_up  # a new height, a minute old: a node that is itself behind
    w.registry.advance(1)
    source.observed_at = w.now - 700
    g.sync()
    assert g.caught_up and g.view().age_ms == 700


@pytest.mark.skipif(os.name != "posix", reason="file modes")
def test_a_state_directory_open_to_others_is_refused(tmp_path):
    from dgi.gateway.server import open_gateway

    tmp_path.chmod(0o755)
    with pytest.raises(ValueError, match="open to other users"):
        open_gateway("g", genesis=tmp_path / "g", rpc="", state_dir=tmp_path, log_key=keys_of("g")[1],
                     tls_key=keys_of("g")[2], listen=(HOST, 0))


TOLD_IN_ANOTHER_THREAD = '''
import signal, threading
from types import SimpleNamespace
from dgi.gateway.server import Service

service = SimpleNamespace(stopping=threading.Event(), server=SimpleNamespace(failed=None))
signal.signal(signal.SIGTERM, lambda *_: service.stopping.set())

def other():
    threading.Event().wait(0.5)  # the main thread waits by now
    signal.pthread_kill(threading.get_ident(), signal.SIGTERM)
    threading.Event().wait(60)

threading.Thread(target=other, daemon=True).start()
assert Service.wait(service) is None
'''


@pytest.mark.skipif(not hasattr(signal, "pthread_kill"), reason="signals for one thread")
def test_a_gateway_stops_whichever_thread_the_signal_reaches():
    """CI found a gateway that ran on for 20 seconds after SIGTERM: a wait without a limit sleeps through a signal that the
    system gives to another thread."""
    subprocess.run([sys.executable, "-c", TOLD_IN_ANOTHER_THREAD], check=True, timeout=30,
                   env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)})

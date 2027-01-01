"""A gateway as a process of its own (ADR 0011 §3.2): it alone holds the artifact store, its log and its
keys, and answers its callers over HTTPS.

Every call is one POST of a JSON object on a connection of its own:

========================  =============================================  ==================================
``/v1/standing``          ``{"caller"}``                                 ``{"height", "upper", "sequence"}``
``/v1/use``               ``{"request"}``, with ``"data"`` for a write   ``{"outcome", "reason", "receipt"}``, with ``"data"`` for a read
``/v1/notice``            ``{"operation", "payload", "approvals"}``      ``{"outcome", "reason"}``
``/v1/leave``             ``{"data"}``: a message                          ``{"outcome", "reason"}``
``/v1/collect``           ``{"request"}``                                ``{"outcome", "reason"}``, with ``"data"``: a message
``/v1/copy``              ``{"request"}``, from another gateway          ``{"outcome", "reason"}``, with ``"proof"`` or ``"data"``
========================  =============================================  ==================================

``data`` is base64. Strangers can connect, so everything has a bound before it is read, and nothing a caller
sends reaches the disk before its signature is checked (item 16).
"""

from __future__ import annotations

import base64
import binascii
import json
import re
import socket
import socketserver
import ssl
import sys
import threading
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any

from ..artifacts import ArtifactStore, IntegrityError
from ..gateways import gateway_of
from ..keys import KeyPair
from .copies import Copies, CopyRefused
from .core import ALLOWED, DAMAGED, NOT_HELD, REFUSED, Gateway, wall_ms
from .log import LogError
from .messages import MAX_MESSAGE, MessageRefused
from .notices import NoticeRefused
from .policy import PolicyError
from .source import FullNodeSource
from .tls import cut, server_context

MAX_ARTIFACT = 1024 * 1024  # bytes: as large as a block of the ledger, which must carry it for the synthesis
MAX_BODY = MAX_ARTIFACT // 3 * 4 + 64 * 1024  # the same in base64, and a request
MAX_REST = 256 * 1024  # what is not the artifact: a request, or a notice with its approvals
MAX_HEAD = 16 * 1024  # the request line and the headers
MAX_OPENED = 1024  # objects and lists in a call: several hundred approvals have fewer
DEADLINE = 15.0  # seconds a whole exchange may take, the handshake included
MAX_CONNECTIONS = 64
MAX_FROM_ONE_ADDRESS = 16
_CALLER = re.compile(r"(requester/)?[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
ACCEPTED, KNOWN = "accepted", "known"


def load_json(raw: bytes) -> Any:
    """What a stranger sent, parsed. Its depth is bounded first, by the brackets it opens, those in strings
    included. Python's own bound, the recursion limit, is one that any library may raise for the whole process
    (``py_ecc``, which the tests use, does), and on Python 3.11 deep JSON then overruns the stack and kills it."""
    if raw.count(b"[") + raw.count(b"{") > MAX_OPENED or b"\x00" in raw:
        raise ValueError("too many objects and lists, or not UTF-8")  # UTF-16 and UTF-32 hide brackets from the count
    return json.loads(raw)


class BadCall(Exception):
    def __init__(self, status: int, why: str) -> None:
        super().__init__(why)
        self.status = status


class _Head:
    """The caller's side of a connection, whose lines (the request line and the headers) have a bound together."""

    def __init__(self, stream: Any) -> None:
        self.stream, self.left = stream, MAX_HEAD
        self.read, self.close = stream.read, stream.close

    def readline(self, limit: int = MAX_HEAD) -> bytes:
        line = self.stream.readline(min(limit, self.left + 1))
        self.left -= len(line)
        if self.left < 0:
            raise ValueError("the headers are too long")
        return line


class _Handler(BaseHTTPRequestHandler):
    server: GatewayServer
    server_version, sys_version = "dgi-gateway", ""

    def setup(self) -> None:
        super().setup()
        self.rfile = _Head(self.rfile)

    def do_POST(self) -> None:
        try:
            status, answer = 200, self.server.answer(self.path, self._body())
        except BadCall as e:
            status, answer = e.status, {"error": str(e)}
        raw = json.dumps(answer).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _body(self) -> dict[str, Any]:
        length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,9}", length):
            raise BadCall(411, "a call gives its length")
        if int(length) > MAX_BODY:
            raise BadCall(413, f"a call is at most {MAX_BODY} bytes")
        try:
            body = load_json(self.rfile.read(int(length)))
        except (ValueError, RecursionError):
            body = None
        if not isinstance(body, dict):
            raise BadCall(400, "a call is a JSON object")
        data = body.get("data")
        if int(length) - (len(data) if isinstance(data, str) else 0) > MAX_REST:
            raise BadCall(413, f"besides an artifact, a call is at most {MAX_REST} bytes")
        return body

    def log_message(self, *args: Any) -> None:
        pass


class GatewayServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    """Answers callers for one gateway. ``serve_forever`` in one thread; ``failed`` is set once the gateway
    can't go on, and it then answers nobody."""

    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 128

    def __init__(self, address: tuple[str, int], gateway: Gateway, tls_key: KeyPair, *, deadline: float = DEADLINE,
                 max_connections: int = MAX_CONNECTIONS, max_from_one: int = MAX_FROM_ONE_ADDRESS) -> None:
        if gateway.store is None:
            raise ValueError("a gateway that serves callers guards a store")
        self.gateway, self.deadline = gateway, deadline
        if ":" in address[0]:
            self.address_family = socket.AF_INET6
        self.max_connections, self.max_from_one = max_connections, max_from_one
        self.failed: BaseException | None = None
        self.tls_key = tls_key.public
        self._context = server_context(tls_key)
        self._open: Counter[str] = Counter()
        self._count = threading.Lock()
        super().__init__(address, _Handler)

    # -- connections (item 16) -----------------------------------------------------------------------------
    def process_request(self, request: Any, client_address: Any) -> None:
        """One thread for each connection, up to a bound, and up to a lower one from one address."""
        host = client_address[0]
        with self._count:
            full = self._open.total() >= self.max_connections or self._open[host] >= self.max_from_one
            if not full:
                self._open[host] += 1
        if full:
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._closed(host)
            raise

    def _closed(self, host: str) -> None:
        with self._count:
            self._open[host] -= 1
            if self._open[host] <= 0:
                del self._open[host]

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._closed(client_address[0])

    def finish_request(self, request: Any, client_address: Any) -> None:
        request.settimeout(self.deadline)
        sock = self._context.wrap_socket(request, server_side=True, do_handshake_on_connect=False)
        # A timeout alone is for each read: one byte at a time would never meet it.
        timer = threading.Timer(self.deadline, cut, (sock,))
        timer.daemon = True
        timer.start()
        try:
            sock.do_handshake()
            _Handler(sock, client_address, self)
        finally:
            timer.cancel()
            cut(sock)
            sock.close()

    def handle_error(self, request: Any, client_address: Any) -> None:
        """A caller that left, was cut off or spoke no TLS is its own affair; anything else is a fault here."""
        e = sys.exception()
        if not isinstance(e, (OSError, ssl.SSLError, ValueError)):
            print(f"gateway {self.gateway.gateway_id}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)

    # -- calls ---------------------------------------------------------------------------------------------
    def answer(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        call = {"/v1/standing": self._standing, "/v1/use": self._use, "/v1/notice": self._notice,
                "/v1/leave": self._leave, "/v1/collect": self._collect, "/v1/copy": self._copy}.get(path)
        if call is None:
            raise BadCall(404, "no such call")
        if self.failed is not None:
            raise BadCall(503, "the gateway has stopped")
        try:
            return call(body)
        except (BadCall, OSError):
            raise
        except Exception as e:
            if isinstance(e, (LogError, PolicyError)) or self.gateway.log.failed or self.gateway.source.failed:
                self.failed = e  # the log can't be written or is not the ledger's, or the replica has failed
                raise BadCall(503, "the gateway has stopped") from e
            # Anything else ends this call only: whatever a stranger can send must not stop the gateway.
            print(f"gateway {self.gateway.gateway_id}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            raise BadCall(500, "the call failed") from e

    def _standing(self, body: dict[str, Any]) -> dict[str, Any]:
        who = body.get("caller")
        if not isinstance(who, str) or not _CALLER.fullmatch(who):
            raise BadCall(400, "malformed caller")
        return self.gateway.standing(who)

    def _use(self, body: dict[str, Any]) -> dict[str, Any]:
        data = self._data(body, MAX_ARTIFACT) if body.get("data") is not None else None
        try:
            decision, out = self.gateway.use(body.get("request"), data)
        except IntegrityError:
            return {"outcome": REFUSED, "reason": DAMAGED, "receipt": None}
        except (KeyError, FileNotFoundError):  # deleted since it was decided
            return {"outcome": REFUSED, "reason": NOT_HELD, "receipt": None}
        answer = {"outcome": decision.outcome, "reason": decision.reason, "receipt": decision.receipt}
        if decision.stored is not None:
            answer["stored"] = decision.stored
        return answer if out is None else {**answer, "data": base64.b64encode(out).decode()}

    @staticmethod
    def _data(body: dict[str, Any], most: int) -> bytes:
        try:
            data = base64.b64decode(body.get("data"), validate=True)
        except (binascii.Error, ValueError, TypeError) as e:
            raise BadCall(400, "data is base64") from e
        if len(data) > most:
            raise BadCall(413, f"data is at most {most} bytes here")
        return data

    def _leave(self, body: dict[str, Any]) -> dict[str, Any]:
        try:
            return {"outcome": ACCEPTED if self.gateway.leave(self._data(body, MAX_MESSAGE)) else KNOWN, "reason": ""}
        except MessageRefused as e:
            return {"outcome": REFUSED, "reason": str(e)}

    def _collect(self, body: dict[str, Any]) -> dict[str, Any]:
        try:
            raw = self.gateway.collect_message(body.get("request"))
        except MessageRefused as e:
            return {"outcome": REFUSED, "reason": str(e)}
        return {"outcome": ACCEPTED, "reason": "", "data": base64.b64encode(raw).decode()}

    def _copy(self, body: dict[str, Any]) -> dict[str, Any]:
        try:
            return {"outcome": ALLOWED, "reason": "", **self.gateway.copy(body.get("request"))}
        except CopyRefused as e:
            return {"outcome": REFUSED, "reason": str(e)}

    def _notice(self, body: dict[str, Any]) -> dict[str, Any]:
        approvals = body.get("approvals", [])
        if not isinstance(body.get("operation"), str) or not isinstance(approvals, list) or len(approvals) > 1000:
            raise BadCall(400, "malformed notice")
        try:
            return {"outcome": ACCEPTED, "reason": self.gateway.accept_notice(body["operation"], body.get("payload"), approvals)}
        except NoticeRefused as e:
            return {"outcome": KNOWN if self.gateway.holds_notice(body["operation"], body.get("payload")) else REFUSED,
                    "reason": str(e)}


class Service:
    """What a gateway does besides answering: it looks at the chain, relays notices to it and to the other
    gateways, anchors its log, and looks after its copies. ``send``: (gateway as listed, notice) -> whether it has
    the notice now; ``ask``: see :class:`dgi.gateway.copies.Copies`. Both raise ``OSError`` if it does not answer."""

    def __init__(self, server: GatewayServer, source: FullNodeSource, send: Callable[[dict[str, Any], dict[str, Any]], bool],
                 ask: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]], *, look_every: float = 0.1,
                 work_every: float = 1.0) -> None:
        self.server, self.gateway, self.source, self.send = server, server.gateway, source, send
        self.look_every, self.work_every = look_every, work_every
        self.stopping = threading.Event()
        self.copies = Copies(self.gateway, ask)
        self._had: set[tuple[str, str]] = set()  # (notice, gateway) handed on
        self._pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="dgi-spread")
        self._threads = [threading.Thread(target=self._repeat, args=(work, every), daemon=True, name=f"dgi-{name}")
                         for name, work, every in (("look", source.look, look_every), ("ledger", self._ledger, work_every),
                                                   ("spread", self.spread, work_every),
                                                   ("copies", self.copies.step, work_every))]
        self._threads.append(threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True))

    def start(self) -> Service:
        for t in self._threads:
            t.start()
        return self

    def _repeat(self, work: Callable[[], Any], every: float) -> None:
        while not self.stopping.is_set():
            try:
                work()
            except Exception as e:  # noqa: BLE001  (it ends the gateway, with the reason)
                self.server.failed = self.server.failed or e
            if self.server.failed is not None:
                self.stopping.set()
            self.stopping.wait(every)

    def _ledger(self) -> None:
        self.gateway.sync()
        record = self.source.read(lambda m, h, a: gateway_of(m.state, self.gateway.gateway_id))
        if record is not None and record["tls_public_key"] != self.server.tls_key:
            raise PolicyError(f"the ledger names another TLS key for gateway {self.gateway.gateway_id}: no caller "
                              "would take this one")
        self.gateway.relay()
        self.gateway.anchor()

    def spread(self) -> int:
        """Hand each notice held to every other gateway that has not said it has it (item 14); how many took
        one. A gateway that has a notice says so and hands it on no further, so none goes round for ever."""
        waiting, others = self.gateway.to_hand_on()
        self._had = {(n, g) for n, g in self._had if n in waiting}
        todo = [(n, g) for n in waiting for g in others if (n, g) not in self._had]

        def hand(item: tuple[str, str]) -> bool:
            try:
                return self.send(others[item[1]], waiting[item[0]])
            except OSError:
                return False  # asked again next time

        done = [item for item, took in zip(todo, self._pool.map(hand, todo), strict=True) if took]
        self._had.update(done)
        return len(done)

    def wait(self) -> BaseException | None:
        """Until the gateway stops; why, or None if it was told to."""
        # Never without a time limit: Python runs a signal's handler in the main thread alone, and the system may hand the
        # signal to another one. The main thread then wouldn't wake, and the gateway would go on after it was told to stop.
        while not self.stopping.wait(0.5):
            pass
        return self.server.failed

    def stop(self) -> None:
        self.stopping.set()
        self.server.shutdown()
        self.server.server_close()
        self._pool.shutdown(wait=False, cancel_futures=True)
        self.copies.close()
        for t in self._threads:
            t.join(timeout=5)
        self.gateway.close()


def open_gateway(gateway_id: str, *, genesis: Path, rpc: str, state_dir: Path, log_key: KeyPair, tls_key: KeyPair,
                 listen: tuple[str, int], witness: Path | None = None) -> Service:
    """A gateway of the ledger's policies, from its files, not yet started. ``state_dir`` is made for its
    user alone, and refused if others can read it: it holds every artifact given to it."""
    state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    if state_dir.stat().st_mode & 0o077:
        raise ValueError(f"{state_dir} is open to other users: a gateway's state is its own (chmod 700)")

    from ..cometbft.app import load_genesis
    from ..cometbft.net import FullNode
    from ..cometbft.orderer import NetworkOrderer
    from .client import ask_for_copy, send_notice
    source = FullNodeSource(NetworkOrderer(FullNode(rpc), load_genesis(genesis), ledger=state_dir / "ledger.sqlite"), wall_ms)
    gateway = Gateway(None, gateway_id, log_key, source, store=ArtifactStore(state_dir / "artifacts"),
                      log_path=state_dir / "log.jsonl", witness_path=witness)
    try:
        server = GatewayServer(listen, gateway, tls_key)
    except BaseException:
        gateway.close()
        raise
    return Service(server, source, lambda listed, notice: send_notice(listed, notice, timeout=5.0), ask_for_copy)

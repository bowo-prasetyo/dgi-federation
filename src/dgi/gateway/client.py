"""A caller's side of gateways on the network (ADR 0011 §3.2): nodes, requesters, operators with a notice,
and other gateways.

:class:`RemoteGateway` stands for one gateway, and :class:`GatewayNetwork` for those of the ledger's policies.
What a gateway answers is checked: each use must come with a receipt it signed, and each artifact must be
the one asked for."""

from __future__ import annotations

import base64
import itertools
import json
import queue
import threading
import time
from collections.abc import Callable, Iterable
from http.client import HTTPException
from typing import Any, TypeVar

from ..affiliations import dependencies_of, owner_of
from ..canonical import content_hash, hash_value
from ..gateways import STORE_PURPOSE, copies_needed, gateway_of, storage_receipt
from ..keys import KeyPair, verify
from .core import (
    ALLOWED,
    GATEWAYS_FAIL,
    PENDING,
    REFUSED,
    SILENT,
    Decision,
    GatewayRefused,
    NodeAccess,
)
from .log import EVENT_PURPOSE
from .policy import (
    CALL_MODEL,
    COLLECT_ARTIFACT,
    NO_POLICY,
    READ_ARTIFACT,
    STOPPED,
    WRITE_ARTIFACT,
    GatewayPolicy,
    Policies,
)
from .server import ACCEPTED, DEADLINE, KNOWN, MAX_BODY, load_json
from .tls import PinnedConnection, WrongServer, cut

T = TypeVar("T")

ATTEMPTS = 3
RETRY_PAUSE = 0.5
QUICK = 5.0  # seconds a gateway may take to say that it is there, before anything is asked of it (ADR 0013 §3.2 item 7)
SPARE = 2.0  # seconds after which an author still short of receipts writes to one more gateway (item 6)
# Why another gateway may still serve what this one did not.
ELSEWHERE = GATEWAYS_FAIL | {"share_used"}


class NoAnswer(OSError):
    """The gateway did not answer, or what answered is not the gateway or does not speak as one."""


def _address(text: str) -> tuple[str, int]:
    host, _, port = text.rpartition(":")
    return host.strip("[]"), int(port)


def call(address: str, tls_key: str, path: str, body: dict[str, Any], *, timeout: float = DEADLINE) -> dict[str, Any]:
    """One call to a gateway: its answer. Raises :class:`NoAnswer`."""
    host, port = _address(address)
    connection = PinnedConnection(host, port, tls_key, timeout=timeout)
    timer = threading.Timer(timeout, lambda: connection.opened is not None and cut(connection.opened))
    timer.daemon = True
    timer.start()
    try:
        connection.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
        response = connection.getresponse()
        raw = response.read(MAX_BODY + 1)
        if response.status != 200:
            raise NoAnswer(f"{address} answered {response.status}")
        if len(raw) > MAX_BODY or response.length:
            raise NoAnswer(f"{address} gave a part of an answer, or too long a one")
        answer = load_json(raw)
    except (WrongServer, HTTPException, ValueError, RecursionError) as e:
        raise NoAnswer(f"{address}: {e or type(e).__name__}") from e
    except OSError as e:
        raise e if isinstance(e, NoAnswer) else NoAnswer(f"{address}: {e}") from e
    finally:
        timer.cancel()
        connection.close()
    if not isinstance(answer, dict):
        raise NoAnswer(f"{address} did not answer with an object")
    return answer


def send_notice(listed: dict[str, Any], notice: dict[str, Any], *, timeout: float = DEADLINE) -> bool:
    """Give a gateway, as the policy lists it, a notice. Whether it holds it now; raises :class:`NoAnswer`."""
    answer = call(listed["address"], listed["tls_public_key"], "/v1/notice",
                  {k: notice[k] for k in ("operation", "payload", "approvals")}, timeout=timeout)
    return answer.get("outcome") in (ACCEPTED, KNOWN)


def ask_for_copy(listed: dict[str, Any], request: dict[str, Any], *, timeout: float = QUICK) -> dict[str, Any]:
    """Ask another gateway about a copy: see :mod:`dgi.gateway.copies`. Raises :class:`NoAnswer`."""
    return call(listed["address"], listed["tls_public_key"], "/v1/copy", {"request": request}, timeout=timeout)


class RemoteGateway:
    """One gateway on the network, with what :class:`dgi.gateway.core.NodeAccess` needs of a gateway.
    ``listed``: its entry in the policy. ``keep``: called with each receipt: the caller's only evidence of
    events the gateway's log may lose (ADR 0011 §4). ``quick``: with it, the gateway's standing is asked for once,
    for so many seconds at most, by a caller that goes on to another gateway if there is no answer."""

    def __init__(self, network_id: str, listed: dict[str, Any], *, timeout: float = DEADLINE, attempts: int = ATTEMPTS,
                 quick: float | None = None,
                 keep: Callable[[dict[str, Any]], Any] = lambda receipt: None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.network_id, self.gateway_id, self.listed = network_id, listed["gateway_id"], listed
        self.timeout, self.attempts, self.quick, self.keep, self.sleep = timeout, attempts, quick, keep, sleep

    def _ask(self, path: str, body: dict[str, Any], read: Callable[[dict[str, Any]], T], *, quick: float | None = None) -> T:
        """The same call again if its answer is lost: a use is counted once however often it is asked for
        (§3.2 item 11). Raises :class:`GatewayRefused`, ``silent``, once the gateway has stayed silent."""
        timeout = self.timeout if quick is None else min(quick, self.timeout)
        for attempt in range(self.attempts if quick is None else 1):
            if attempt:
                self.sleep(RETRY_PAUSE)
            try:
                return read(call(self.listed["address"], self.listed["tls_public_key"], path, body, timeout=timeout))
            except (NoAnswer, KeyError, TypeError, ValueError, RecursionError) as e:
                why = e
        raise GatewayRefused(REFUSED, SILENT) from why

    def standing(self, who: str) -> dict[str, int]:
        def read(answer: dict[str, Any]) -> dict[str, int]:
            out = {k: answer[k] for k in ("height", "upper", "sequence")}
            if not all(type(v) is int and 0 <= v < 2 ** 53 for v in out.values()):
                raise NoAnswer(f"{self.gateway_id} gave no standing")
            return out
        try:
            return self._ask("/v1/standing", {"caller": who}, read, quick=self.quick)
        except GatewayRefused as e:
            e.unasked = True
            raise

    def use(self, request: dict[str, Any], data: bytes | None = None) -> tuple[Decision, bytes | None]:
        reads = request["body"]["action"] in (READ_ARTIFACT, COLLECT_ARTIFACT)

        def read(answer: dict[str, Any]) -> tuple[Decision, bytes | None]:
            decision = Decision(answer["outcome"], answer["reason"], answer["receipt"], answer.get("stored"))
            if decision.outcome not in (ALLOWED, REFUSED, PENDING) or not isinstance(decision.reason, str):
                raise NoAnswer(f"{self.gateway_id} gave no decision")
            if decision.receipt is not None:
                self._check_receipt(decision, request)
                self.keep(decision.receipt)
            if decision.outcome != ALLOWED:
                return decision, None
            if decision.receipt is None:
                raise NoAnswer(f"{self.gateway_id} allowed a use and signed no receipt")
            if decision.stored is not None:
                self._check_stored(decision.stored, request["body"], data)
            out = base64.b64decode(answer["data"], validate=True) if reads else None
            if out is not None and content_hash(out) != request["body"]["resource"]:
                raise NoAnswer(f"{self.gateway_id} gave another artifact")
            return decision, out

        body = {"request": request} if data is None else {"request": request, "data": base64.b64encode(data).decode()}
        return self._ask("/v1/use", body, read)

    def _check_receipt(self, decision: Decision, request: dict[str, Any]) -> None:
        receipt = decision.receipt
        event = receipt["event"]
        if event["gateway_id"] != self.gateway_id or event["kind"] != "decision" \
                or event["body"]["outcome"] != decision.outcome or hash_value(event["body"]["request"]) != hash_value(request) \
                or not verify(self.listed["public_key"], self.network_id, EVENT_PURPOSE, event, receipt["signature"]):
            raise NoAnswer(f"{self.gateway_id} gave a receipt that is not of this request, or not signed by it")

    def _check_stored(self, signature: Any, body: dict[str, Any], data: bytes | None) -> None:
        receipt = storage_receipt(self.network_id, gateway_id=self.gateway_id, workflow_id=body["workflow_id"],
                                  grant_id=body["grant_id"], content_hash=body["resource"], size=len(data or b""))
        if not isinstance(signature, str) or not verify(self.listed["public_key"], self.network_id, STORE_PURPOSE, receipt,
                                                        signature):
            raise NoAnswer(f"{self.gateway_id} gave a storage receipt that is not of this artifact, or not signed by it")

    def location(self, digest: str) -> str:
        return f"gateway:{self.gateway_id}:{digest}"


def _apart(free: list[Any], n: int, chosen: list[str], operator: dict[str, str], depends: dict[str, set]) -> Any:
    """The first of the ``n`` gateways in ``free`` (or as many as there are owners) that share the fewest dependencies
    with each other and with those ``chosen``; of equals, the first in order. None if there is none."""
    n = max(1, min(n, len({operator[g.gateway_id] for g, _ in free})))

    def shared(some: tuple[Any, ...]) -> int:
        ids = [g.gateway_id for g, _ in some]
        return sum(len(depends[a] & depends[b]) for i, a in enumerate(ids) for b in (*chosen, *ids[:i]))

    sets = (some for some in itertools.combinations(free, n) if len({operator[g.gateway_id] for g, _ in some}) == n)
    return min(sets, key=shared, default=(None,))[0]


class GatewayNetwork:
    """The gateways of the ledger's policies, for the nodes and requesters that read ``registry``'s ledger.
    ``options``: for each :class:`RemoteGateway`; ``patience`` and ``sleep``: for each :class:`NodeAccess`."""

    def __init__(self, network_id: str, *, patience: float | None = None, **options: Any) -> None:
        self.network_id, self.options = network_id, options
        self.access_options = {k: v for k, v in (("patience", patience), ("sleep", options.get("sleep"))) if v is not None}
        self.policies = Policies(network_id)

    def access(self, caller_id: str, key: KeyPair, workflow_id: str, grant_id: str, *, registry: Any) -> NetworkAccess:
        return NetworkAccess(self, caller_id, key, workflow_id, grant_id, registry)

    def policy(self, registry: Any, body: dict[str, Any]) -> GatewayPolicy | None:
        return self.policies.governing(registry.machine, body)


class NetworkAccess:
    """As :class:`NodeAccess`, over the gateways of the policy that governs the grant. An artifact is asked for
    where its checkpoint says it is, and then at the others that signed for it; other uses start at a gateway the
    grant's id picks, so that not every grant starts at the first. One that has nothing left to give, or stays
    silent, is left for the next, and a silent one is asked again only once the others have been tried."""

    def __init__(self, network: GatewayNetwork, caller_id: str, key: KeyPair, workflow_id: str, grant_id: str,
                 registry: Any) -> None:
        self.network, self.registry = network, registry
        self.caller_id, self.key, self.workflow_id, self.grant_id = caller_id, key, workflow_id, grant_id
        self._written: dict[str, str] = {}  # digest -> where it was put first
        self._stored: dict[str, dict[str, Any]] = {}  # digest -> its size and the gateways' receipts

    def _each(self, action: str, first: list[str] | None = None) -> Iterable[tuple[RemoteGateway, NodeAccess]]:
        """The gateways of the policy: those of ``first`` in that order, then from the one the grant's id picks."""
        policy = self.network.policy(self.registry, {"workflow_id": self.workflow_id, "grant_id": self.grant_id,
                                                     "action": action})
        if policy is None:
            raise GatewayRefused(REFUSED, NO_POLICY)
        listed = list(policy.listed)
        start = int(content_hash(self.grant_id.encode())[-8:], 16) % len(listed)
        rank = {gid: i for i, gid in enumerate(first or ())}
        for g in sorted(listed[start:] + listed[:start], key=lambda g: rank.get(g["gateway_id"], len(rank))):
            gateway = RemoteGateway(self.network.network_id, g, **{"quick": QUICK, **self.network.options})
            yield gateway, NodeAccess(gateway, self.caller_id, self.key, self.workflow_id, self.grant_id,
                                      epoch=self.registry.authorization_epoch, height=self.registry.height,
                                      **self.network.access_options)

    @staticmethod
    def _passed_over(e: GatewayRefused, before: GatewayRefused | None) -> GatewayRefused:
        """Go on to the next gateway, if it may do what this one did not. The refusal that says most is kept."""
        if e.outcome != PENDING and e.reason not in ELSEWHERE:
            raise e
        return before if before is not None and before.reason != SILENT else e

    @property
    def _rounds(self) -> int:
        return self.network.options.get("attempts", ATTEMPTS)

    def _pause(self) -> None:
        self.network.options.get("sleep", time.sleep)(RETRY_PAUSE)

    def _over(self, action: str, use: Callable[[NodeAccess], T], first: list[str] | None = None) -> T:
        refusal: GatewayRefused | None = None
        left = [access for _, access in self._each(action, first)]
        for n in range(self._rounds):
            if n:
                self._pause()
            silent = []
            for access in left:
                try:
                    return use(access)
                except GatewayRefused as e:
                    refusal = self._passed_over(e, refusal)
                    if e.unasked:
                        silent.append(access)
            left = silent
            if not left:
                break
        assert refusal is not None  # a policy lists at least one
        raise refusal

    def _held_by(self, digest: str) -> list[str]:
        """The gateways the ledger has the artifact at: the one its checkpoint names, then the others that signed for
        it (ADR 0013 §3.2 item 8)."""
        machine = self.registry.machine
        wf = machine.state.workflows.get(self.workflow_id)
        for cp_id in machine.state.checkpoints_by_workflow.get(self.workflow_id, {}).values() if wf is not None else ():
            cp = machine.state.checkpoints[cp_id]
            if cp["artifact"]["content_hash"] == digest:
                where = cp["artifact"]["content_location"].split(":", 2)
                named = [where[1]] if where[0] == "gateway" and len(where) == 3 else []
                return named + [g for g in cp.get("storage", {}).get("receipts", {}) if g not in named]
        return []

    def get(self, digest: str) -> bytes:
        return self._over(READ_ARTIFACT, lambda a: a.get(digest), self._held_by(digest))

    def collect(self, digest: str) -> bytes:
        return self._over(COLLECT_ARTIFACT, lambda a: a.collect(digest), self._held_by(digest))

    def put(self, data: bytes, have: dict[str, str] | None = None) -> str:
        """At one gateway, or at as many as the ledger will ask receipts from, each of another operator, all at once
        (ADR 0013 §3.1 item 3, §3.2 item 6). ``have``: the good receipts there are for it already, by gateway."""
        state, digest = self.registry.machine.state, content_hash(data)
        wf = state.workflows.get(self.workflow_id)
        grant = wf.grants.get(self.grant_id) if wf is not None else None
        needed = copies_needed(state, grant) if grant is not None else 0
        if needed:
            where, receipts = self._put_copies(data, digest, needed, dict(have or {}))
        else:
            where, receipts = self._over(WRITE_ARTIFACT, lambda a: (a.gateway.location(a.put(data)), {}))
        self._written[digest], self._stored[digest] = where, {"size": len(data), "receipts": receipts}
        return digest

    def _put_copies(self, data: bytes, digest: str, needed: int, receipts: dict[str, str]) -> tuple[str, dict[str, str]]:
        """Write to ``needed`` gateways at once, to another for each that fails, and to one more whenever nothing has
        come for ``SPARE`` seconds. Of those it can choose from, it takes the ones whose operators share the fewest
        declared dependencies (ADR 0014 §3.2 item 10). Returns as soon as there are enough receipts; a writer that is
        still waiting is left to itself."""
        state = self.registry.machine.state
        # The ledger would not take the receipt of one that has been stopped.
        waiting = [(g, a) for g, a in self._each(WRITE_ARTIFACT)
                   if gateway_of(state, g.gateway_id)["stopped_at"] is None]  # type: ignore[index]
        order = {g.gateway_id: i for i, (g, _) in enumerate(waiting)}
        operator = {g.gateway_id: owner_of(state, g.listed["operator_id"]) for g, _ in waiting}  # a group is one
        depends = {gid: {(kind, name) for kind, names in dependencies_of(state, g["operator_id"]).items() for name in names}
                   for gid, g in state.gateways.items()}
        done: queue.Queue[tuple[RemoteGateway, NodeAccess, BaseException | None]] = queue.Queue()
        running: dict[str, str] = {}  # the operators whose gateways are being written to -> the gateway
        silent: list[tuple[RemoteGateway, NodeAccess]] = []
        refusal: GatewayRefused | None = None
        spare, rounds = 0, 1

        def write(gateway: RemoteGateway, access: NodeAccess) -> None:
            try:
                access.put(data)
                if not access.storage(digest)["receipts"]:
                    raise GatewayRefused(REFUSED, SILENT)
            except BaseException as e:  # noqa: BLE001  (raised again by who waits for it)
                done.put((gateway, access, e))
            else:
                done.put((gateway, access, None))

        while len(receipts) < needed:
            taken = running.keys() | {operator[g] for g in receipts if g in operator}
            free = [x for x in waiting if operator[x[0].gateway_id] not in taken]
            pick = _apart(free, needed - len(receipts) - len(running), [*running.values(), *receipts], operator, depends)
            if pick is not None and len(receipts) + len(running) < needed + spare:
                waiting.remove(pick)
                running[operator[pick[0].gateway_id]] = pick[0].gateway_id
                threading.Thread(target=write, args=pick, daemon=True, name="dgi-write").start()
                continue
            if not running:
                if not silent or rounds >= self._rounds:
                    raise refusal or GatewayRefused(REFUSED, STOPPED)
                waiting, silent, rounds = waiting + silent, [], rounds + 1
                self._pause()
                continue
            try:
                gateway, access, e = done.get(timeout=SPARE if pick is not None else None)
            except queue.Empty:
                spare += 1
                continue
            del running[operator[gateway.gateway_id]]
            if e is None:
                receipts.update(access.storage(digest)["receipts"])
            elif isinstance(e, GatewayRefused):
                refusal = self._passed_over(e, refusal)
                if e.unasked:
                    silent.append((gateway, access))
            else:
                raise e
        first = min(receipts, key=lambda g: order.get(g, len(order)))
        return f"gateway:{first}:{digest}", {g: receipts[g] for g in sorted(receipts)}

    def location(self, digest: str) -> str:
        return self._written[digest]

    def storage(self, digest: str) -> dict[str, Any]:
        return self._stored[digest]

    def call_model(self, task_hash: str, call: Callable[[], T]) -> T:
        self._over(CALL_MODEL, lambda a: a.call_model(task_hash, lambda: None))
        return call()  # outside the loop: what the model raises is no gateway's refusal


class LedgerContents:
    """The contents the ledger's syntheses carry, by hash, with the store's ``get`` and ``has``: for whoever
    needs a finished workflow's answers and has no store (ADR 0011 §3.2 item 12)."""

    def __init__(self, registry: Any) -> None:
        self.registry = registry
        self._read = 0
        self._held: dict[str, bytes] = {}

    def has(self, digest: str) -> bool:
        entries: Iterable[Any] = self.registry.machine.entries[self._read:]
        for e in entries:
            if e["entry"]["operation"] == "recordSynthesis":
                for text in e["entry"]["payload"]["contents"].values():
                    self._held[content_hash(text.encode())] = text.encode()
            self._read += 1
        return digest in self._held

    def get(self, digest: str) -> bytes:
        if not self.has(digest):
            raise KeyError(digest)
        return self._held[digest]


def connect(federation: Any, network: GatewayNetwork) -> None:
    """Have a federation's nodes and requester reach their models and every artifact through the ledger's
    gateways. Nothing of it holds a store after this."""
    for node in federation.nodes.values():
        node.gateway, node.store = network, None
    federation.workflow.gateway, federation.workflow.store = network, None
    federation.store = LedgerContents(federation.registry)

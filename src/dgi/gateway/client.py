"""A caller's side of gateways on the network (ADR 0011 §3.2): nodes, requesters, operators with a notice,
and other gateways.

:class:`RemoteGateway` stands for one gateway, and :class:`GatewayNetwork` for those of the ledger's policies.
What a gateway answers is checked: each use must come with a receipt it signed, and each artifact must be
the one asked for."""

from __future__ import annotations

import base64
import json
import threading
import time
from collections.abc import Callable, Iterable
from http.client import HTTPException
from typing import Any, TypeVar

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


class RemoteGateway:
    """One gateway on the network, with what :class:`dgi.gateway.core.NodeAccess` needs of a gateway.
    ``listed``: its entry in the policy. ``keep``: called with each receipt: the caller's only evidence of
    events the gateway's log may lose (ADR 0011 §4)."""

    def __init__(self, network_id: str, listed: dict[str, Any], *, timeout: float = DEADLINE, attempts: int = ATTEMPTS,
                 keep: Callable[[dict[str, Any]], Any] = lambda receipt: None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.network_id, self.gateway_id, self.listed = network_id, listed["gateway_id"], listed
        self.timeout, self.attempts, self.keep, self.sleep = timeout, attempts, keep, sleep

    def _ask(self, path: str, body: dict[str, Any], read: Callable[[dict[str, Any]], T]) -> T:
        """The same call again if its answer is lost: a use is counted once however often it is asked for
        (§3.2 item 11). Raises :class:`GatewayRefused`, ``silent``, once the gateway has stayed silent."""
        for attempt in range(self.attempts):
            if attempt:
                self.sleep(RETRY_PAUSE)
            try:
                return read(call(self.listed["address"], self.listed["tls_public_key"], path, body, timeout=self.timeout))
            except (NoAnswer, KeyError, TypeError, ValueError, RecursionError) as e:
                why = e
        raise GatewayRefused(REFUSED, SILENT) from why

    def standing(self, who: str) -> dict[str, int]:
        def read(answer: dict[str, Any]) -> dict[str, int]:
            out = {k: answer[k] for k in ("height", "upper", "sequence")}
            if not all(type(v) is int and 0 <= v < 2 ** 53 for v in out.values()):
                raise NoAnswer(f"{self.gateway_id} gave no standing")
            return out
        return self._ask("/v1/standing", {"caller": who}, read)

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
    where its checkpoint says it is; other uses start at a gateway the grant's id picks, so that not every
    grant starts at the first. One that has nothing left to give, or stays silent, is left for the next."""

    def __init__(self, network: GatewayNetwork, caller_id: str, key: KeyPair, workflow_id: str, grant_id: str,
                 registry: Any) -> None:
        self.network, self.registry = network, registry
        self.caller_id, self.key, self.workflow_id, self.grant_id = caller_id, key, workflow_id, grant_id
        self._written: dict[str, str] = {}  # digest -> where it was put first
        self._stored: dict[str, dict[str, Any]] = {}  # digest -> its size and the gateways' receipts

    def _each(self, action: str, first: str | None = None) -> Iterable[tuple[RemoteGateway, NodeAccess]]:
        """The gateways of the policy, from ``first`` on, or from the one the grant's id picks."""
        policy = self.network.policy(self.registry, {"workflow_id": self.workflow_id, "grant_id": self.grant_id,
                                                     "action": action})
        if policy is None:
            raise GatewayRefused(REFUSED, NO_POLICY)
        listed = list(policy.listed)
        start = next((i for i, g in enumerate(listed) if g["gateway_id"] == first),
                     int(content_hash(self.grant_id.encode())[-8:], 16) % len(listed))
        for g in listed[start:] + listed[:start]:
            gateway = RemoteGateway(self.network.network_id, g, **self.network.options)
            yield gateway, NodeAccess(gateway, self.caller_id, self.key, self.workflow_id, self.grant_id,
                                      epoch=self.registry.authorization_epoch, height=self.registry.height,
                                      **self.network.access_options)

    @staticmethod
    def _passed_over(e: GatewayRefused, before: GatewayRefused | None) -> GatewayRefused:
        """Go on to the next gateway, if it may do what this one did not. The refusal that says most is kept."""
        if e.outcome != PENDING and e.reason not in ELSEWHERE:
            raise e
        return before if before is not None and before.reason != SILENT else e

    def _over(self, action: str, use: Callable[[NodeAccess], T], first: str | None = None) -> T:
        refusal: GatewayRefused | None = None
        for _, access in self._each(action, first):
            try:
                return use(access)
            except GatewayRefused as e:
                refusal = self._passed_over(e, refusal)
        assert refusal is not None  # a policy lists at least one
        raise refusal

    def _held_by(self, digest: str) -> str | None:
        """The gateway the ledger's checkpoint of the artifact names."""
        machine = self.registry.machine
        wf = machine.state.workflows.get(self.workflow_id)
        for cp_id in machine.state.checkpoints_by_workflow.get(self.workflow_id, {}).values() if wf is not None else ():
            artifact = machine.state.checkpoints[cp_id]["artifact"]
            where = artifact["content_location"].split(":", 2)
            if artifact["content_hash"] == digest and where[0] == "gateway" and len(where) == 3:
                return where[1]
        return None

    def get(self, digest: str) -> bytes:
        return self._over(READ_ARTIFACT, lambda a: a.get(digest), self._held_by(digest))

    def collect(self, digest: str) -> bytes:
        return self._over(COLLECT_ARTIFACT, lambda a: a.collect(digest), self._held_by(digest))

    def put(self, data: bytes) -> str:
        """At one gateway, or at as many as the ledger will ask receipts from, each of another operator (ADR 0013
        §3.1 item 3)."""
        state, digest = self.registry.machine.state, content_hash(data)
        wf = state.workflows.get(self.workflow_id)
        grant = wf.grants.get(self.grant_id) if wf is not None else None
        needed = copies_needed(state, grant) if grant is not None else 0
        receipts: dict[str, str] = {}
        operators: set[str] = set()
        where: str | None = None
        refusal: GatewayRefused | None = None
        for gateway, access in self._each(WRITE_ARTIFACT):
            if needed and (gateway.listed["operator_id"] in operators
                           or gateway_of(state, gateway.gateway_id)["stopped_at"] is not None):  # type: ignore[index]
                continue  # the ledger would not take its receipt
            try:
                access.put(data)
                if needed and not access.storage(digest)["receipts"]:
                    raise GatewayRefused(REFUSED, SILENT)
            except GatewayRefused as e:
                refusal = self._passed_over(e, refusal)
                continue
            where = where or gateway.location(digest)
            receipts.update(access.storage(digest)["receipts"])
            operators.add(gateway.listed["operator_id"])
            if len(operators) >= needed:
                self._written[digest], self._stored[digest] = where, {"size": len(data), "receipts": receipts}
                return digest
        raise refusal or GatewayRefused(REFUSED, STOPPED)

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

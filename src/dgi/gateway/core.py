"""The authorization gateway (ADR 0010): it decides each use of a resource against a replica of the
ledger, before the use, and keeps deciding when the chain has stopped.

A gateway grants nothing. Its view of the ledger has two heights (§3 item 4): the committed one, up to
which every restriction holds, and an upper one, the highest the chain can have reached, by which every
grant must still be usable. So an old view narrows what is allowed and never widens it.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

from .. import schemas
from ..canonical import content_hash, hash_value
from ..keys import KeyPair, verify
from ..nodes import BY_VALIDATORS
from ..rules import RegistryError, operation_id
from ..validators import power_at, proposal_id
from .authority import (
    MAY_BE_STALE,
    build_request,
    restricted,
    signed_by_node,
    unauthorized,
)
from .log import EventLog
from .policy import (
    ACTIONS,
    CALL_MODEL,
    READ_ARTIFACT,
    STRICT,
    WRITE_ARTIFACT,
    GatewayPolicy,
    PolicyError,
)
from .source import OrdererSource, SourceUnavailable

if TYPE_CHECKING:  # pragma: no cover
    from ..artifacts import ArtifactStore
    from ..registry import StateMachine

T = TypeVar("T")

ALLOWED, REFUSED, PENDING = "allowed", "refused", "pending"
NOTICES = ("suspendNode", "exitNode", "rotateKey", "revokeCapability")
# How far the clock may step back without the gateway taking it for a rollback.
CLOCK_TOLERANCE_MS = 1_000
# How long a node goes on asking while the answer is ``pending``, and the pauses between (seconds): short
# at first, since the next block often settles it, then longer, since each request is an event in the log.
PATIENCE = 30.0
FIRST_PAUSE, LONGEST_PAUSE = 0.1, 2.0


def wall_ms() -> int:
    return time.time_ns() // 1_000_000


class GatewayRefused(Exception):
    """The gateway did not allow the use. ``outcome`` is ``refused``, or ``pending``: ask again."""

    def __init__(self, outcome: str, reason: str, receipt: dict[str, Any] | None = None) -> None:
        super().__init__(f"{outcome}: {reason}")
        self.outcome, self.reason, self.receipt = outcome, reason, receipt


class NoticeRefused(ValueError):
    """The notice restricts nothing: it is not one the ledger would apply now."""


@dataclass(frozen=True)
class Decision:
    outcome: str
    reason: str
    # The signed event, for the caller to keep. None if the request was not the node's, or was seen
    # before: nothing is logged for it, so that only a node's own signatures can grow the log.
    receipt: dict[str, Any] | None = None


@dataclass(frozen=True)
class View:
    """What the gateway holds of the ledger at one moment."""

    height: int
    app_hash: str
    epoch: int
    observed_at: int | None  # when the height was first seen; None: not known
    age_ms: int | None
    upper: int | None  # None: no bound is known
    problem: str | None  # why the view can't be used at all

    def record(self) -> dict[str, Any]:
        return {"height": self.height, "app_hash": self.app_hash, "epoch": self.epoch, "upper": self.upper,
                "observed_at": self.observed_at}


class Gateway:
    """One gateway of a policy, over one source of the chain.

    ``store``: the artifact store it guards. ``log_path`` and ``witness_path``: see
    :class:`dgi.gateway.log.EventLog`; without a path the log is in memory. ``clock``: milliseconds.
    ``sync_interval_ms``: the least time between two looks at the chain."""

    def __init__(self, policy: GatewayPolicy, gateway_id: str, key: KeyPair, source: OrdererSource, *,
                 store: ArtifactStore | None = None, log_path: Path | None = None, witness_path: Path | None = None,
                 clock: Callable[[], int] = wall_ms, sync_interval_ms: int = 0) -> None:
        if policy.key(gateway_id) != key.public:
            raise PolicyError(f"the policy names another key for gateway {gateway_id}")
        if policy.network_id != source.network_id:
            raise PolicyError(f"the policy is for network {policy.network_id}, not {source.network_id}")
        if not source.exact and source.block_interval_ms <= 0:
            raise PolicyError("the genesis sets no pause between blocks: nothing bounds the heights a gateway "
                              "can't see (ADR 0010 §3 item 4)")
        self.policy, self.gateway_id, self.source, self.store = policy, gateway_id, source, store
        self.network_id = policy.network_id
        self.clock, self.sync_interval_ms = clock, sync_interval_ms
        # Taken before the orderer's and the application's locks, which never take it.
        self.lock = threading.RLock()
        self._used: dict[tuple[str, str], int] = {}  # (grant, action) -> uses allowed here
        self._sequences: dict[str, int] = {}  # node -> its last sequence seen here
        self.notices: dict[str, dict[str, Any]] = {}  # notice id -> the notice, until it settles
        self._mark: dict[str, Any] | None = None  # the last view acted on
        self._mark_checked = False
        self._time = 0  # the latest time acted on
        self._last_sync: int | None = None
        self._seen: tuple[int, int | None] | None = None  # the height held, and when it was first seen
        self.log = EventLog(policy.network_id, gateway_id, key, log_path, witness_path)
        try:
            self._replay()
        except BaseException:
            self.log.close()
            raise

    def close(self) -> None:
        self.log.close()

    # -- the log -----------------------------------------------------------------------------------
    def _replay(self) -> None:
        """Rebuild what the gateway knew from its log, or open a new one with the policy."""
        if not self.log.lines:
            self.log.append("open", {"policy": self.policy.to_dict(), "policy_hash": self.policy.hash})
            return
        first = self.log.lines[0]["event"]
        if first["kind"] != "open" or first["body"]["policy_hash"] != self.policy.hash:
            raise PolicyError("the log was opened under another policy: a changed policy needs a new log, once the "
                              "grants issued before it have ended (ADR 0010 §7 item 1)")
        for line in self.log.lines[1:]:
            self._apply_event(line["event"]["kind"], line["event"]["body"])

    def _apply_event(self, kind: str, body: dict[str, Any]) -> None:
        if kind == "decision":
            request = body["request"]["body"]
            self._sequences[request["node_id"]] = request["sequence"]
            if body["outcome"] == ALLOWED:
                self._used[(request["grant_id"], request["action"])] = body["use"]
        elif kind == "notice":
            self.notices[body["notice"]["id"]] = body["notice"]
        elif kind == "notice_settled":
            self.notices.pop(body["id"], None)
        self._time = max(self._time, body["at"])
        if body["view"]["height"] >= (self._mark["height"] if self._mark else 0):
            self._mark = body["view"]

    def _record(self, kind: str, body: dict[str, Any], view: View, now: int) -> dict[str, Any]:
        """Log an event, then act on it: the counters never run ahead of the disk."""
        body = {**body, "view": view.record(), "at": now}
        line = self.log.append(kind, body)
        self._apply_event(kind, line["event"]["body"])
        return line

    # -- the view (§3 item 4) ------------------------------------------------------------------------
    def _now(self) -> tuple[int, bool]:
        """The time, never before the last one acted on; and whether the clock was set back."""
        now = self.clock()
        back = now + CLOCK_TOLERANCE_MS < self._time
        self._time = max(self._time, now)
        return self._time, back

    def sync(self) -> bool:
        """Look at the chain, unless the last look was less than ``sync_interval_ms`` ago. False in an
        outage. Settles the notices the ledger now answers for."""
        with self.lock:
            now, _ = self._now()
            return self._sync(now)

    def _sync(self, now: int) -> bool:
        reachable = True
        if self._last_sync is None or now - self._last_sync >= self.sync_interval_ms:
            try:
                self.source.sync()
            except SourceUnavailable:
                reachable = False
            self._last_sync = now
        height = self.source.read(lambda m, h, a: h)
        if self._seen is None:
            # The first look: how long the chain has been at this height is known only if the log says so.
            at = self._mark["observed_at"] if self._mark is not None and self._mark["height"] == height else None
            self._seen = (height, at)
        elif height > self._seen[0]:
            self._seen = (height, now)
        self._settle_notices(now)
        return reachable

    def _view(self, machine: StateMachine, height: int, app_hash: str, now: int, clock_back: bool) -> View:
        observed = self._seen[1] if self._seen is not None and self._seen[0] == height else None
        if self.source.exact:
            observed, age, upper = now, 0, height
        elif observed is None:
            age = upper = None
        else:
            age = now - observed
            if machine.last_block_time_ms is not None:  # a block's own time, on a drand network (ADR 0009)
                age = max(age, now - machine.last_block_time_ms)
            upper = height + 1 + age // self.source.block_interval_ms
        return View(height, app_hash, machine.authorization_epoch, observed, age, upper,
                    self._problem(height, clock_back))

    def _problem(self, height: int, clock_back: bool) -> str | None:
        if clock_back:
            return "clock_set_back"
        if self._mark is None:
            return None
        if height < self._mark["height"]:
            return "view_behind"
        if not self._mark_checked:
            # A new replica since the log was written: it must hold the chain the gateway acted on.
            if self._mark["height"] and self.source.app_hash_at(self._mark["height"]) != self._mark["app_hash"]:
                return "view_disputed"
            self._mark_checked = True
        return None

    def view(self) -> View:
        with self.lock:
            now, back = self._now()
            self._sync(now)
            return self.source.read(lambda m, h, a: self._view(m, h, a, now, back))

    # -- decisions (§3 items 3 and 5) ------------------------------------------------------------------
    def next_sequence(self, node_id: str) -> int:
        with self.lock:
            return self._sequences.get(node_id, 0) + 1

    def decide(self, request: Any) -> Decision:
        """Decide one use, and count it if it is allowed. The event is on disk when this returns."""
        try:
            schemas.validate("gateway_request", request)
        except (schemas.SchemaError, RecursionError):
            return Decision(REFUSED, "malformed")
        body = request["body"]
        if (body["network_id"], body["gateway_id"]) != (self.network_id, self.gateway_id):
            return Decision(REFUSED, "misaddressed")
        with self.lock:
            now, back = self._now()
            self._sync(now)
            view, outcome, reason = self.source.read(
                lambda m, h, a: self._judge(m, self._view(m, h, a, now, back), request))
            if outcome is None:
                return Decision(REFUSED, reason)
            action = body["action"]
            use = None
            if outcome == ALLOWED:
                use = self._used.get((body["grant_id"], action), 0) + 1
            receipt = self._record("decision", {
                "request": request, "class": ACTIONS[action].consistency_class, "outcome": outcome,
                "reason": reason, "use": use, "policy_hash": self.policy.hash}, view, now)
            return Decision(outcome, reason, receipt)

    def _judge(self, machine: StateMachine, view: View, request: dict[str, Any]) -> tuple[View, str | None, str]:
        """(view, outcome, reason). No outcome: not a new request of the node's, and not logged."""
        body = request["body"]
        if view.problem == "view_disputed" or not signed_by_node(machine, request):
            return view, None, view.problem or "unauthenticated"
        if body["sequence"] <= self._sequences.get(body["node_id"], 0):
            return view, None, "replayed"
        if view.problem is not None:
            return view, PENDING, view.problem
        if self._noticed(body["node_id"], body["grant_id"]):
            return view, REFUSED, "restricted_by_notice"
        reason = restricted(machine, body)
        if reason is not None:
            return view, REFUSED, reason
        if view.upper is None:
            return view, PENDING, "view_age_unknown"
        if body["valid_until"] <= view.upper:
            return view, REFUSED, "request_expired"
        if body["valid_until"] > view.upper + self.policy.request_window:
            return view, REFUSED, "request_window"
        reason = unauthorized(machine, body, view.upper)
        if reason is not None and reason not in MAY_BE_STALE:
            return view, REFUSED, reason
        if ACTIONS[body["action"]].consistency_class == STRICT:
            if view.age_ms is None or view.age_ms > self.policy.strict_max_age_ms:
                return view, PENDING, "view_too_old"
            if body["authorization_epoch"] > view.epoch:
                return view, PENDING, "view_behind_request"
        if reason is not None:
            return view, REFUSED, reason
        if self._used.get((body["grant_id"], body["action"]), 0) >= self.policy.share(self.gateway_id, body["action"]):
            return view, REFUSED, "share_used"
        return view, ALLOWED, "authorized"

    def _noticed(self, node_id: str, grant_id: str | None = None) -> bool:
        return any(n["target"] in (["node", node_id], ["grant", grant_id]) for n in self.notices.values())

    def sender_key(self, sender: str) -> str | None:
        """The key a message from ``sender`` must be signed with, or None if it may send none (best
        effort: an old view serves, one known to be wrong does not). Not logged."""
        with self.lock:
            now, back = self._now()
            self._sync(now)
            if self._noticed(sender):
                return None
            return self.source.read(lambda m, h, a: None if self._problem(h, back) else m.sender_key(sender))

    # -- the resources (§3 item 2) -----------------------------------------------------------------------
    def _allow(self, request: Any, action: str, resource: str | None = None) -> None:
        body = request.get("body") if isinstance(request, dict) else None
        if not isinstance(body, dict) or body.get("action") != action or \
                resource is not None and body.get("resource") != resource:
            raise GatewayRefused(REFUSED, "the request is for another action or resource")
        decision = self.decide(request)
        if decision.outcome != ALLOWED:
            raise GatewayRefused(decision.outcome, decision.reason, decision.receipt)

    def read_artifact(self, request: Any) -> bytes:
        store = self._guarded_store()
        self._allow(request, READ_ARTIFACT)
        return store.get(request["body"]["resource"])  # checked against its hash by the store

    def write_artifact(self, request: Any, data: bytes) -> str:
        store = self._guarded_store()
        self._allow(request, WRITE_ARTIFACT, content_hash(data))
        return store.put(data)

    def call_model(self, request: Any, call: Callable[[], T]) -> T:
        self._allow(request, CALL_MODEL)
        return call()

    def _guarded_store(self) -> ArtifactStore:
        if self.store is None:
            raise RuntimeError("this gateway guards no artifact store")
        return self.store

    # -- notices: revocation before finality (§3 item 7) ---------------------------------------------------
    def accept_notice(self, operation: str, payload: Any, approvals: Iterable[Any] = ()) -> str:
        """Enforce a signed restriction now, whether or not the chain can record it yet. Returns its id;
        raises :class:`NoticeRefused` if the ledger would not apply it."""
        if operation not in NOTICES:
            raise NoticeRefused(f"{operation} does not restrict: a notice is one of {', '.join(NOTICES)}")
        if not isinstance(payload, dict) or not isinstance(payload.get("body"), dict):
            raise NoticeRefused("malformed notice")
        approvals = list(approvals)
        try:
            nid = operation_id(operation, payload)
            hash_value(approvals)
        except (ValueError, RecursionError) as e:
            raise NoticeRefused("malformed notice") from e
        with self.lock:
            now, back = self._now()
            self._sync(now)
            if nid in self.notices:
                raise NoticeRefused("the gateway already enforces this notice")

            def check(machine: StateMachine, height: int, app_hash: str) -> tuple[View, dict[str, Any]]:
                view = self._view(machine, height, app_hash, now, back)
                if view.problem == "view_disputed":
                    raise NoticeRefused(view.problem)
                return view, self._check_notice(machine, height, operation, payload, approvals)

            view, checked = self.source.read(check)
            self._record("notice", {"notice": {"id": nid, "operation": operation, "payload": payload,
                                               "approvals": approvals, **checked}}, view, now)
            return nid

    def _check_notice(self, machine: StateMachine, height: int, operation: str, payload: dict[str, Any],
                      approvals: list[Any]) -> dict[str, Any]:
        """The notice's target and when it ends, if the ledger would apply it to its state now."""
        body = payload["body"]
        collective = operation == "revokeCapability" or body.get("authority") == BY_VALIDATORS
        open_proposal = None
        if collective:
            open_proposal = machine.state.validator_proposals.get(proposal_id(operation, body))
        if open_proposal is not None:  # its body was checked when the ledger recorded it
            key = machine.state.operators.get(body["operator_id"])
            if set(payload) != {"body", "operator_signature"} or key is None or \
                    not verify(key, machine.network_id, operation, body, payload["operator_signature"]):
                raise NoticeRefused("the proposal is not signed by its proposer")
        else:
            result = machine.check(operation, payload, keep=False)
            if not result.applied:
                raise NoticeRefused(result.log)
        if collective:
            held = set() if open_proposal is None else set(open_proposal["approvals"])
            self._check_approvals(machine, height, proposal_id(operation, body), held, approvals)
        elif approvals:
            raise NoticeRefused("an operator's own operation takes no approvals")
        if operation == "revokeCapability":
            return {"target": ["grant", body["grant_id"]], "authority": "validators", "version": None,
                    "ends_at": body["valid_until"]}
        rec = machine.state.nodes[body["node_id"]]
        if collective:
            return {"target": ["node", rec.node_id], "authority": "validators", "version": body["version"],
                    "ends_at": min(body["valid_until"], body["until"])}
        return {"target": ["node", rec.node_id], "authority": "operator", "version": body["version"],
                "ends_at": height + self.policy.notice_ttl}

    @staticmethod
    def _check_approvals(machine: StateMachine, height: int, pid: str, held: set[str], approvals: list[Any]) -> None:
        """More than two thirds of the active power, as the ledger counts it (ADR 0007 §34.3 item 4)."""
        active = {k: power_at(r, height + 1) for k, r in machine.state.validators.items() if r["status"] == "active"}
        keys = set(held)
        for a in approvals:
            body = a.get("body") if isinstance(a, dict) and set(a) == {"body", "signature"} else None
            if not isinstance(body, dict) or set(body) != {"network_id", "proposal_id", "validator_key"} \
                    or body["network_id"] != machine.network_id or body["proposal_id"] != pid:
                raise NoticeRefused("an approval is not one of this proposal")
            key = body["validator_key"]
            if not isinstance(key, str) or active.get(key, 0) <= 0 or \
                    not verify(key, machine.network_id, "approveValidatorChange", body, a["signature"]):
                raise NoticeRefused("an approval is not signed by an active validator")
            keys.add(key)
        power, total = sum(active.get(k, 0) for k in keys), sum(active.values())
        if 3 * power <= 2 * total:
            raise NoticeRefused(f"validators with {power} of {total} power approve: more than two thirds must")

    def _settle_notices(self, now: int) -> None:
        """Drop each notice the ledger now answers for, or that has ended (§3 item 7)."""
        if not self.notices:
            return

        def settled(machine: StateMachine, height: int, app_hash: str) -> tuple[View, list[tuple[str, str]]]:
            view = self._view(machine, height, app_hash, now, False)
            if view.problem is not None:  # behind, or another chain: it answers for nothing
                return view, []
            return view, [(nid, how) for nid, n in self.notices.items()
                          if (how := _notice_ended(machine, height, n)) is not None]

        view, ended = self.source.read(settled)
        for nid, how in ended:
            self._record("notice_settled", {"id": nid, "outcome": how}, view, now)

    def relay(self) -> int:
        """Submit every notice the ledger has not answered for, with its approvals; how many operations a
        validator admitted. Call it again as blocks pass: approvals are admitted only once their proposal
        is recorded, and a refusal here (one already recorded, say) needs nothing done."""
        if not self.sync():
            return 0
        with self.lock:
            waiting = list(self.notices.values())
        admitted = 0
        for n in waiting:  # without the lock: a validator that is slow to answer delays no decision
            for operation, payload in [(n["operation"], n["payload"]),
                                       *(("approveValidatorChange", a) for a in n["approvals"])]:
                try:
                    admitted += self.source.submit(operation, payload)
                except SourceUnavailable:
                    return admitted
        return admitted


def _notice_ended(machine: StateMachine, height: int, notice: dict[str, Any]) -> str | None:
    """``answered``: the ledger has moved past what the notice names, so it holds the notice's effect or
    another at its version. ``lapsed``: the ledger can no longer apply it, or has not in time."""
    kind, target = notice["target"]
    if kind == "grant":
        workflow = machine.state.workflows.get(notice["payload"]["body"]["workflow_id"])
        if workflow is None or workflow.grant_status.get(target) != "active" or target in workflow.authority_revoked:
            return "answered"
    else:
        rec = machine.state.nodes.get(target)
        if rec is None:
            raise RegistryError(f"the ledger no longer knows node {target}")
        version = rec.operator_version if notice["authority"] == "operator" else rec.validators_version
        if version > notice["version"] or rec.status == "Exited":
            return "answered"
    return "lapsed" if height >= notice["ends_at"] else None


class NodeAccess:
    """A node's way to the resources behind a gateway, for one grant: it signs each request. It has the
    store's ``get`` and ``put``, so code that takes a store takes it. ``epoch``: the authorization epoch
    the node has seen. The height its requests run from is the gateway's own: a wrong one costs only a
    refusal, or a signature that stays valid longer at that gateway.

    A use the gateway answers ``pending`` is asked for again, with a new request, for up to ``patience``
    seconds (§3 item 5). Then the last answer is raised."""

    def __init__(self, gateway: Gateway, node_id: str, key: KeyPair, workflow_id: str, grant_id: str, *,
                 epoch: int, window: int = 100, patience: float = PATIENCE,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.gateway, self.node_id, self.key = gateway, node_id, key
        self.workflow_id, self.grant_id = workflow_id, grant_id
        self.epoch, self.window = epoch, window
        self.patience, self.sleep = patience, sleep

    def request(self, action: str, resource: str) -> dict[str, Any]:
        g = self.gateway
        view = g.view()
        return build_request(g.network_id, gateway_id=g.gateway_id, node_id=self.node_id, key=self.key,
                             workflow_id=self.workflow_id, grant_id=self.grant_id, action=action, resource=resource,
                             sequence=g.next_sequence(self.node_id), authorization_epoch=self.epoch,
                             valid_until=(view.height if view.upper is None else view.upper) + self.window)

    def _use(self, action: str, resource: str, use: Callable[[dict[str, Any]], T]) -> T:
        waited, pause = 0.0, FIRST_PAUSE
        while True:
            try:
                return use(self.request(action, resource))
            except GatewayRefused as e:  # raised before the resource is touched
                if e.outcome != PENDING or waited >= self.patience:
                    raise
            pause = min(pause, self.patience - waited)
            self.sleep(pause)
            waited, pause = waited + pause, min(2 * pause, LONGEST_PAUSE)

    def get(self, digest: str) -> bytes:
        return self._use(READ_ARTIFACT, digest, self.gateway.read_artifact)

    def put(self, data: bytes) -> str:
        return self._use(WRITE_ARTIFACT, content_hash(data), lambda r: self.gateway.write_artifact(r, data))

    def call_model(self, task_hash: str, call: Callable[[], T]) -> T:
        return self._use(CALL_MODEL, task_hash, lambda r: self.gateway.call_model(r, call))

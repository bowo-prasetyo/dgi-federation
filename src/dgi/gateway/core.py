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
from ..gateways import build_anchor, current_policy, gateway_of
from ..keys import KeyPair
from ..rules import operation_id
from .authority import (
    MAY_BE_STALE,
    build_request,
    restricted,
    signed_by_node,
    unauthorized,
)
from .log import EventLog, LogError
from .notices import NOTICES, NoticeRefused, check_notice, notice_ended
from .policy import (
    ACTIONS,
    CALL_MODEL,
    NO_POLICY,
    ON_THE_LEDGER,
    READ_ARTIFACT,
    STOPPED,
    STRICT,
    WRITE_ARTIFACT,
    GatewayPolicy,
    Policies,
    PolicyError,
)
from .source import OrdererSource, SourceUnavailable

if TYPE_CHECKING:  # pragma: no cover
    from ..artifacts import ArtifactStore
    from ..registry import StateMachine

T = TypeVar("T")

ALLOWED, REFUSED, PENDING = "allowed", "refused", "pending"
# How far the clock may step back without the gateway taking it for a rollback.
CLOCK_TOLERANCE_MS = 1_000
# How long a node goes on asking while the answer is ``pending``, and the pauses between (seconds): short
# at first, since the next block often settles it, then longer, since each request is an event in the log.
PATIENCE = 30.0
FIRST_PAUSE, LONGEST_PAUSE = 0.1, 2.0
# An anchor no block has recorded is sent again after this many heights.
ANCHOR_RESEND = 5


def wall_ms() -> int:
    return time.time_ns() // 1_000_000


class GatewayRefused(Exception):
    """The gateway did not allow the use. ``outcome`` is ``refused``, or ``pending``: ask again."""

    def __init__(self, outcome: str, reason: str, receipt: dict[str, Any] | None = None) -> None:
        super().__init__(f"{outcome}: {reason}")
        self.outcome, self.reason, self.receipt = outcome, reason, receipt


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
    """One gateway, over one source of the chain. ``policy``: a document, for a network whose ledger has none
    (ADR 0010); None: the policies the validators approved on the ledger, which also names its key and holds
    its log's anchor (ADR 0011).

    ``store``: the artifact store it guards. ``log_path`` and ``witness_path``: see
    :class:`dgi.gateway.log.EventLog`; without a path the log is in memory. ``clock``: milliseconds.
    ``sync_interval_ms``: the least time between two looks at the chain."""

    def __init__(self, policy: GatewayPolicy | None, gateway_id: str, key: KeyPair, source: OrdererSource, *,
                 store: ArtifactStore | None = None, log_path: Path | None = None, witness_path: Path | None = None,
                 clock: Callable[[], int] = wall_ms, sync_interval_ms: int = 0) -> None:
        if policy is not None and policy.key(gateway_id) != key.public:
            raise PolicyError(f"the policy names another key for gateway {gateway_id}")
        if policy is not None and policy.network_id != source.network_id:
            raise PolicyError(f"the policy is for network {policy.network_id}, not {source.network_id}")
        if not source.exact and source.block_interval_ms <= 0:
            raise PolicyError("the genesis sets no pause between blocks: nothing bounds the heights a gateway "
                              "can't see (ADR 0010 §3 item 4)")
        self.policy, self.gateway_id, self.source, self.store = policy, gateway_id, source, store
        self.network_id = source.network_id
        self.policies = Policies(self.network_id, policy)
        self.key = key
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
        # On the ledger's policies, nothing is allowed or logged until the chain has been seen to move since
        # the start: a machine restored whole would not know its log is an old one (ADR 0011 §3.1 item 5).
        self._first_height: int | None = None
        self._anchor_checked: dict[str, Any] | None = None  # the last anchor found in the log
        self._anchor_sent: int | None = None  # the height at which the last one was sent
        self.log = EventLog(self.network_id, gateway_id, key, log_path, witness_path)
        self.caught_up = policy is not None or source.exact or self.log.witnessed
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
            if self.policy is not None:
                self._open()
            return  # on the ledger's policies, with the first event: an empty log may be a lost one
        first = self.log.lines[0]["event"]
        if first["kind"] != "open" or first["body"]["policy_hash"] != (self.policy and self.policy.hash):
            raise PolicyError("the log was opened under another policy: a changed policy needs a new log, once the "
                              "grants issued before it have ended (ADR 0010 §7 item 1)")
        for line in self.log.lines[1:]:
            self._apply_event(line["event"]["kind"], line["event"]["body"])

    def _open(self) -> None:
        self.log.append("open", {"policy": self.policy and self.policy.to_dict(),
                                 "policy_hash": self.policy and self.policy.hash})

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
        if not self.log.lines:
            self._open()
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
        reachable, at_the_tip = True, False
        if self._last_sync is None or now - self._last_sync >= self.sync_interval_ms:
            try:
                # Asked before the blocks are run, so that they reach at least as far as the answer.
                at_the_tip = self.caught_up or not self.source.behind()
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
        if self.policies.on_ledger:
            self._check_log()
            if reachable and at_the_tip and not self.caught_up:
                # Only the end of the chain counts: old blocks run after a break are not news of it.
                if self._first_height is None:
                    self._first_height = height
                self.caught_up = height > self._first_height
        self._settle_notices(now)
        return reachable

    def _check_log(self) -> None:
        """Stop, for good, if the ledger knows the gateway by another key, or if the log does not hold the
        event the ledger has an anchor for: the log is an old copy, or another's (ADR 0011 §3.1 item 5)."""
        record = self.source.read(lambda m, h, a: gateway_of(m.state, self.gateway_id))
        if record is None:
            return
        anchor = record["anchor"]
        if record["public_key"] != self.key.public:
            self.log.failed = True
            raise PolicyError(f"the ledger names another key for gateway {self.gateway_id}")
        if anchor is None or anchor == self._anchor_checked:
            return
        seq = anchor["seq"]
        if seq > len(self.log.lines) or hash_value(self.log.lines[seq - 1]) != anchor["head"]:
            self.log.failed = True
            raise LogError(f"the log does not hold event {seq}, which the ledger has anchored: it has been rolled back "
                           "or replaced")
        self._anchor_checked = anchor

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
            if not self.caught_up:
                return Decision(PENDING, "not_caught_up")
            view, outcome, reason, policy = self.source.read(
                lambda m, h, a: self._judge(m, self._view(m, h, a, now, back), request))
            if outcome is None:
                return Decision(REFUSED, reason)
            action = body["action"]
            use = None
            if outcome == ALLOWED:
                use = self._used.get((body["grant_id"], action), 0) + 1
            receipt = self._record("decision", {
                "request": request, "class": ACTIONS[action].consistency_class, "outcome": outcome,
                "reason": reason, "use": use, "policy_hash": policy and policy.hash}, view, now)
            return Decision(outcome, reason, receipt)

    def _judge(self, machine: StateMachine, view: View, request: dict[str, Any]
               ) -> tuple[View, str | None, str, GatewayPolicy | None]:
        """(view, outcome, reason, the policy it was judged by). No outcome: not a new request of the node's,
        and not logged."""
        policy = self.policies.governing(machine, request["body"])
        return (view, *self._outcome(machine, view, request, policy), policy)

    def _outcome(self, machine: StateMachine, view: View, request: dict[str, Any],
                 policy: GatewayPolicy | None) -> tuple[str | None, str]:
        body = request["body"]
        if view.problem == "view_disputed" or not signed_by_node(machine, request):
            return None, view.problem or "unauthenticated"
        if body["sequence"] <= self._sequences.get(body["node_id"], 0):
            return None, "replayed"
        if view.problem is not None:
            return PENDING, view.problem
        if self._noticed(body["node_id"], body["grant_id"]):
            return REFUSED, "restricted_by_notice"
        reason = restricted(machine, body)
        if reason is not None:
            return REFUSED, reason
        idle = self.policies.not_serving(machine, self.gateway_id, policy)
        if idle in (STOPPED, ON_THE_LEDGER):
            return REFUSED, idle
        if view.upper is None:
            return PENDING, "view_age_unknown"
        windows = policy or self.policies.current(machine)
        if windows is None:
            return REFUSED, NO_POLICY
        if body["valid_until"] <= view.upper:
            return REFUSED, "request_expired"
        if body["valid_until"] > view.upper + windows.request_window:
            return REFUSED, "request_window"
        reason = unauthorized(machine, body, view.upper)
        if reason is not None and reason not in MAY_BE_STALE:
            return REFUSED, reason
        if ACTIONS[body["action"]].consistency_class == STRICT:
            if view.age_ms is None or view.age_ms > windows.strict_max_age_ms:
                return PENDING, "view_too_old"
            if body["authorization_epoch"] > view.epoch:
                return PENDING, "view_behind_request"
        if reason is not None:
            return REFUSED, reason
        if idle is not None or policy is None:  # the grant is good, but not here
            return REFUSED, idle or NO_POLICY
        if self._used.get((body["grant_id"], body["action"]), 0) >= policy.share(self.gateway_id, body["action"]):
            return REFUSED, "share_used"
        return ALLOWED, "authorized"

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
        raises :class:`NoticeRefused` if the ledger, as far as this gateway has seen it, would not apply it.
        On every height it sees after, the gateway asks again whether the ledger still would (ADR 0010 §10)."""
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
            if not self.caught_up:
                raise NoticeRefused("the gateway has not caught up with the chain since it started")
            if nid in self.notices:
                raise NoticeRefused("the gateway already enforces this notice")

            def check(machine: StateMachine, height: int, app_hash: str) -> tuple[View, dict[str, Any]]:
                view = self._view(machine, height, app_hash, now, back)
                if view.problem == "view_disputed":
                    raise NoticeRefused(view.problem)
                policy = self.policies.current(machine)
                if policy is None:
                    raise NoticeRefused(NO_POLICY)
                return view, check_notice(machine, height, operation, payload, approvals, policy.notice_ttl)

            view, checked = self.source.read(check)
            self._record("notice", {"notice": {"id": nid, "operation": operation, "payload": payload,
                                               "approvals": approvals, **checked}}, view, now)
            return nid

    def _settle_notices(self, now: int) -> None:
        """Drop each notice the ledger now answers for, or that has ended (§3 item 7)."""
        if not self.notices or not self.caught_up:
            return

        def settled(machine: StateMachine, height: int, app_hash: str) -> tuple[View, list[tuple[str, str]]]:
            view = self._view(machine, height, app_hash, now, False)
            if view.problem is not None:  # behind, or another chain: it answers for nothing
                return view, []
            return view, [(nid, how) for nid, n in self.notices.items()
                          if (how := notice_ended(machine, height, n)) is not None]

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

    # -- the log's anchor (ADR 0011 §3.1 item 4) ------------------------------------------------------------
    def anchor(self) -> bool:
        """Send the log's head to the ledger if one is due; whether a validator admitted it. Call it again as
        blocks pass. Nothing is sent while the last one waits for its block, or with no event since it."""
        if not self.policies.on_ledger or not self.sync():
            return False
        with self.lock:
            seq = len(self.log.lines)
            height = self.source.read(lambda m, h, a: h if self._anchor_due(m, h, seq) else None)
            if height is None:
                return False
            payload = build_anchor(self.network_id, gateway_id=self.gateway_id, seq=seq, head=self.log.head,
                                   key=self.key)
        try:  # without the lock, as in relay()
            admitted = self.source.submit("anchorGatewayLog", payload)
        except SourceUnavailable:
            return False
        if admitted:
            self._anchor_sent = height
        return admitted

    def _anchor_due(self, machine: StateMachine, height: int, seq: int) -> bool:
        record, policy = gateway_of(machine.state, self.gateway_id), current_policy(machine.state)
        if not self.caught_up or not seq or record is None or policy is None or record["stopped_at"] is not None:
            return False
        last = record["anchor"]
        if last is not None and (seq <= last["seq"] or height + 1 < last["height"] + policy["anchor_interval"]):
            return False
        return self._anchor_sent is None or height >= self._anchor_sent + ANCHOR_RESEND \
            or last is not None and last["height"] > self._anchor_sent  # the last one sent is recorded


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

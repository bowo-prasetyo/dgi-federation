"""The authorization gateway (ADR 0010): it decides each use of a resource against a replica of the
ledger, before the use, and keeps deciding when the chain has stopped.

A gateway grants nothing. Its view of the ledger has two heights (§3 item 4): the committed one, up to
which every restriction holds, and an upper one, the highest the chain can have reached, by which every
grant must still be usable. So an old view narrows what is allowed and never widens it.
"""

from __future__ import annotations

import base64
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from itertools import islice
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

from .. import schemas
from ..artifacts import IntegrityError
from ..canonical import content_hash, hash_value
from ..gateways import (
    STORE_PURPOSE,
    build_anchor,
    current_policy,
    gateway_of,
    storage_receipt,
)
from ..keys import KeyPair
from ..rules import operation_id
from .authority import (
    MAY_BE_STALE,
    build_request,
    caller,
    contribution,
    noticed,
    requester,
    restricted,
    signed_by_caller,
    unauthorized,
)
from .copies import PROVE, CopyRefused, check_request, over, proof
from .log import EventLog, LogError
from .messages import (
    MALFORMED,
    MISADDRESSED,
    NO_MESSAGE,
    REPLY,
    Box,
    MessageRefused,
    check_collection,
    check_message,
    decode,
    held_for,
)
from .notices import NOTICES, NoticeRefused, check_notice, notice_ended
from .policy import (
    ACTIONS,
    CALL_MODEL,
    COLLECT_ARTIFACT,
    NO_POLICY,
    ON_THE_LEDGER,
    READ_ARTIFACT,
    STOPPED,
    STRICT,
    UNLISTED,
    WRITE_ARTIFACT,
    GatewayPolicy,
    Policies,
    PolicyError,
    written_under,
)
from .source import OrdererSource, SourceUnavailable

if TYPE_CHECKING:  # pragma: no cover
    from ..artifacts import ArtifactStore
    from ..registry import StateMachine

T = TypeVar("T")

ALLOWED, REFUSED, PENDING = "allowed", "refused", "pending"
NOT_HELD = "not_held"  # this gateway does not have the artifact: another may
DAMAGED = "damaged"  # what it has no longer matches its hash
SILENT = "silent"  # the gateway did not answer, or not as a gateway does
# What fails in the gateways, whoever asks. A node refused for one of these could not do its work (ADR 0013 §3.1 item 5).
GATEWAYS_FAIL = frozenset({SILENT, NOT_HELD, DAMAGED, STOPPED, UNLISTED})
# How far the clock may step back without the gateway taking it for a rollback.
CLOCK_TOLERANCE_MS = 1_000
# How long a node goes on asking while the answer is ``pending``, and the pauses between (seconds): short
# at first, since the next block often settles it, then longer, since each request is an event in the log.
PATIENCE = 30.0
FIRST_PAUSE, LONGEST_PAUSE = 0.1, 2.0
# An anchor no block has recorded is sent again after this many heights.
ANCHOR_RESEND = 5
# How often a caller asks again because another request of its own took the sequence number.
COLLISIONS = 20
# After a start, the newest block must be no older than this for the replica to count as caught up.
RECENT_MS = 10_000


def wall_ms() -> int:
    return time.time_ns() // 1_000_000


class GatewayRefused(Exception):
    """The gateway did not allow the use. ``outcome`` is ``refused``, or ``pending``: ask again."""

    def __init__(self, outcome: str, reason: str, receipt: dict[str, Any] | None = None) -> None:
        super().__init__(f"{outcome}: {reason}")
        self.outcome, self.reason, self.receipt = outcome, reason, receipt

    unasked = False  # silent before the use was sent: it may be asked for again anywhere

    @property
    def unavailable(self) -> bool:
        """Is it the gateways that failed, and not the caller?"""
        return self.outcome == PENDING or self.reason in GATEWAYS_FAIL


@dataclass(frozen=True)
class Decision:
    outcome: str
    reason: str
    # The signed event, for the caller to keep. None if the request was not the node's, or was seen
    # before: nothing is logged for it, so that only a node's own signatures can grow the log.
    receipt: dict[str, Any] | None = None
    # For a write: the gateway's signature on its storage receipt (:func:`dgi.gateways.storage_receipt`).
    stored: str | None = None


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
        self._sequences: dict[str, int] = {}  # caller -> its last sequence seen here
        self._last: dict[str, dict[str, Any]] = {}  # caller -> the event of its last request
        self.notices: dict[str, dict[str, Any]] = {}  # notice id -> the notice, until it settles
        self._written: dict[str, set[str]] = {}  # digest -> the workflows it was written for here, until it is deleted
        self.box = Box()  # messages between requesters and nodes (ADR 0012 §3.3)
        self._swept = -1  # the height at which those of no more use were last dropped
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
            self._apply_event(line)

    def _open(self) -> None:
        self.log.append("open", {"policy": self.policy and self.policy.to_dict(),
                                 "policy_hash": self.policy and self.policy.hash})

    def _apply_event(self, line: dict[str, Any]) -> None:
        kind, body = line["event"]["kind"], line["event"]["body"]
        if kind == "decision":
            request = body["request"]["body"]
            who = caller(request)
            self._sequences[who], self._last[who] = request["sequence"], line
            if body["outcome"] == ALLOWED:
                self._used[(request["grant_id"], request["action"])] = body["use"]
                if request["action"] == WRITE_ARTIFACT:
                    self._written.setdefault(request["resource"], set()).add(request["workflow_id"])
        elif kind == "notice":
            self.notices[body["notice"]["id"]] = body["notice"]
        elif kind == "notice_settled":
            self.notices.pop(body["id"], None)
        elif kind == "deleted":
            for one in body["artifacts"]:
                self._written.pop(one["content_hash"], None)
        self._time = max(self._time, body["at"])
        if body["view"]["height"] >= (self._mark["height"] if self._mark else 0):
            self._mark = body["view"]

    def _record(self, kind: str, body: dict[str, Any], view: View, now: int) -> dict[str, Any]:
        """Log an event, then act on it: the counters never run ahead of the disk."""
        if not self.log.lines:
            self._open()
        body = {**body, "view": view.record(), "at": now}
        line = self.log.append(kind, body)
        self._apply_event(line)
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
        height, made = self.source.read(lambda m, h, a: (h, self.source.observed_at))
        since = now if made is None else min(now, made)
        if self._seen is None:
            # The first look: how long the chain has been at this height is known only if the log says so.
            at = self._mark["observed_at"] if self._mark is not None and self._mark["height"] == height else None
            self._seen = (height, at)
        elif height > self._seen[0]:
            self._seen = (height, since)
        if self.policies.on_ledger:
            self._check_log()
            if reachable and at_the_tip and not self.caught_up:
                # Only the end of the chain counts: old blocks run after a break are not news of it.
                if self._first_height is None:
                    self._first_height = height
                self.caught_up = height > self._first_height and now - since <= RECENT_MS
        self._settle_notices(now)
        self._sweep()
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
    def next_sequence(self, who: str) -> int:
        with self.lock:
            return self._sequences.get(who, 0) + 1

    def standing(self, who: str) -> dict[str, int]:
        """What a caller needs to make its next request: the heights held, and its sequence here."""
        view = self.view()
        return {"height": view.height, "upper": view.height if view.upper is None else view.upper,
                "sequence": self.next_sequence(who)}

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
            # The caller's last request, sent again because its answer was lost (ADR 0011 §3.2 item 11): it gets the
            # same receipt and is not counted, but what it allowed must be allowed still.
            last = self._last.get(caller(body))
            again = last is not None and last["event"]["body"]["request"] == request
            if again and last["event"]["body"]["outcome"] != ALLOWED:
                return Decision(last["event"]["body"]["outcome"], last["event"]["body"]["reason"], last)
            view, outcome, reason, policy = self.source.read(
                lambda m, h, a: self._judge(m, self._view(m, h, a, now, back), request, again))
            if again:
                return Decision(outcome or REFUSED, reason, last if outcome == ALLOWED else None)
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

    def _judge(self, machine: StateMachine, view: View, request: dict[str, Any], again: bool
               ) -> tuple[View, str | None, str, GatewayPolicy | None]:
        """(view, outcome, reason, the policy it was judged by). No outcome: not a new request of the caller's,
        and not logged. ``again``: the caller's last one, whose use is counted already."""
        policy = self.policies.governing(machine, request["body"])
        return (view, *self._outcome(machine, view, request, policy, again), policy)

    def _outcome(self, machine: StateMachine, view: View, request: dict[str, Any],
                 policy: GatewayPolicy | None, again: bool) -> tuple[str | None, str]:
        body = request["body"]
        if view.problem == "view_disputed" or not signed_by_caller(machine, request):
            return None, view.problem or "unauthenticated"
        if not again and body["sequence"] <= self._sequences.get(caller(body), 0):
            return None, "replayed"
        if view.problem is not None:
            return PENDING, view.problem
        if any(noticed(machine, n["target"], body) for n in self.notices.values()):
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
        if body["action"] in (READ_ARTIFACT, COLLECT_ARTIFACT) and self.store is not None \
                and not self.store.has(body["resource"]):
            return REFUSED, NOT_HELD
        if not again and self._used.get((body["grant_id"], body["action"]), 0) >= policy.share(self.gateway_id, body["action"]):
            return REFUSED, "share_used"
        return ALLOWED, "authorized"

    def sender_key(self, sender: str) -> str | None:
        """The key a message from ``sender`` must be signed with, or None if it may send none (best
        effort: an old view serves, one known to be wrong does not). Not logged."""
        with self.lock:
            now, back = self._now()
            self._sync(now)
            if any(n["target"] == ["node", sender] for n in self.notices.values()):
                return None
            return self.source.read(lambda m, h, a: None if self._problem(h, back) else m.sender_key(sender))

    # -- messages (ADR 0012 §3.3): best effort, and not logged ------------------------------------------------
    def leave(self, raw: bytes) -> bool:
        """Hold a message for its recipient; False if it is held already. Raises :class:`MessageRefused`."""
        envelope = decode(raw)
        with self.lock:
            def check(machine: StateMachine, height: int, app_hash: str) -> Any:
                slot = check_message(machine, envelope)
                self._may_message(machine, height, back, slot, envelope["body"]["payload"]["workflow_id"], False)
                return slot

            back = self._look()
            return self.box.put(self.source.read(check), envelope, raw)

    def collect_message(self, request: Any) -> bytes:
        """The message its recipient asks for. Raises :class:`MessageRefused`."""
        try:
            schemas.validate("message_collection", request)
        except (schemas.SchemaError, RecursionError) as e:
            raise MessageRefused(MALFORMED) from e
        body = request["body"]
        if (body["network_id"], body["gateway_id"]) != (self.network_id, self.gateway_id):
            raise MessageRefused(MISADDRESSED)
        with self.lock:
            def check(machine: StateMachine, height: int, app_hash: str) -> Any:
                slot = check_collection(machine, request)
                policy = self._may_message(machine, height, back, slot, body["workflow_id"], slot.which == REPLY)
                if not height <= body["valid_until"] <= height + policy.request_window:
                    raise MessageRefused("request_window")
                return slot

            back = self._look()
            raw = self.box.get(self.source.read(check))
        if raw is None:
            raise MessageRefused(NO_MESSAGE)
        return raw

    def _look(self) -> bool:
        """Look at the chain, and drop the messages it has no more use for. Whether the clock was set back."""
        now, back = self._now()
        self._sync(now)
        if not self.caught_up:
            raise MessageRefused("not_caught_up")
        return back

    def _sweep(self) -> None:
        def sweep(machine: StateMachine, height: int, app_hash: str) -> None:
            if height != self._swept:
                self.box.drop_unless(lambda slot, wid: held_for(machine, slot, wid, height))
                self._swept = height
        if len(self.box):
            self.source.read(sweep)

    def _may_message(self, machine: StateMachine, height: int, back: bool, slot: Any, workflow_id: str,
                     by_requester: bool) -> GatewayPolicy:
        """The policy of the message's grant, if this gateway serves it and nobody was stopped. An old view serves,
        as for a model call. ``by_requester``: what a node left before it was stopped stays its requester's to
        collect, unless the workflow was stopped (ADR 0012 §3.2 item 8)."""
        problem = self._problem(height, back)
        if problem is not None:
            raise MessageRefused(problem)
        node_id = machine.state.workflows[workflow_id].grants[slot.grant_id]["subject"]["node_id"]
        use = {"workflow_id": workflow_id, "grant_id": slot.grant_id, "node_id": node_id,
               "action": COLLECT_ARTIFACT if by_requester else CALL_MODEL}
        if any(noticed(machine, n["target"], use) for n in self.notices.values()):
            raise MessageRefused("restricted_by_notice")
        policy = self.policies.governing(machine, use)
        reason = restricted(machine, use) or self.policies.not_serving(machine, self.gateway_id, policy)
        if reason is not None or policy is None:
            raise MessageRefused(reason or NO_POLICY)
        return policy

    # -- the resources (§3 item 2) -----------------------------------------------------------------------
    def use(self, request: Any, data: bytes | None = None) -> tuple[Decision, bytes | None]:
        """Decide a use and, if it is allowed, do the gateway's part of it: store ``data``, or return the
        artifact asked for. A model call is its caller's to make (ADR 0011 §3.2 item 17)."""
        body = request.get("body") if isinstance(request, dict) else None
        action = body.get("action") if isinstance(body, dict) else None
        if (data is not None) != (action == WRITE_ARTIFACT) or \
                data is not None and body.get("resource") != content_hash(data):
            return Decision(REFUSED, "the request is for another action or resource"), None
        store = None if action == CALL_MODEL else self._guarded_store()
        decision = self.decide(request)
        if decision.outcome != ALLOWED or store is None:
            return decision, None
        if data is not None:
            store.put(data)
            return replace(decision, stored=self.key.sign(self.network_id, STORE_PURPOSE, storage_receipt(
                self.network_id, gateway_id=self.gateway_id, workflow_id=body["workflow_id"], grant_id=body["grant_id"],
                content_hash=body["resource"], size=len(data)))), None
        return decision, store.get(body["resource"])  # checked against its hash by the store

    def _done(self, request: Any, action: str, data: bytes | None = None) -> bytes | None:
        body = request.get("body") if isinstance(request, dict) else None
        if not isinstance(body, dict) or body.get("action") != action:
            raise GatewayRefused(REFUSED, "the request is for another action or resource")
        decision, out = self.use(request, data)
        if decision.outcome != ALLOWED:
            raise GatewayRefused(decision.outcome, decision.reason, decision.receipt)
        return out

    def read_artifact(self, request: Any) -> bytes:
        return self._done(request, READ_ARTIFACT)

    def write_artifact(self, request: Any, data: bytes) -> str:
        self._done(request, WRITE_ARTIFACT, data)
        return content_hash(data)

    def call_model(self, request: Any, call: Callable[[], T]) -> T:
        self._done(request, CALL_MODEL)
        return call()

    def _guarded_store(self) -> ArtifactStore:
        if self.store is None:
            raise RuntimeError("this gateway guards no artifact store")
        return self.store

    def location(self, digest: str) -> str:
        return self._guarded_store().location(digest)

    def access(self, caller_id: str, key: KeyPair, workflow_id: str, grant_id: str, *, registry: Any) -> NodeAccess:
        """A node's, or a requester's, way through this gateway for one grant. ``registry``: its own ledger."""
        return NodeAccess(self, caller_id, key, workflow_id, grant_id, epoch=registry.authorization_epoch,
                          height=registry.height)

    # -- copies (ADR 0013 §3.2 items 9 and 11): what :class:`dgi.gateway.copies.Copies` needs of the gateway ------------
    def copy(self, request: Any) -> dict[str, Any]:
        """Answer another gateway that signed for the same artifact: with a proof that this one holds it, or with the
        content. Raises :class:`CopyRefused`. Not logged: what the other finds goes into its own log."""
        try:
            schemas.validate("copy_request", request)
        except (schemas.SchemaError, RecursionError) as e:
            raise CopyRefused(MALFORMED) from e
        body = request["body"]
        if (body["network_id"], body["gateway_id"]) != (self.network_id, self.gateway_id):
            raise CopyRefused(MISADDRESSED)
        with self.lock:
            now, back = self._now()
            self._sync(now)
            if not self.caught_up:
                raise CopyRefused("not_caught_up")
            if any(n["target"] == ["workflow", body["workflow_id"]] for n in self.notices.values()):
                raise CopyRefused("restricted_by_notice")

            def check(machine: StateMachine, height: int, app_hash: str) -> None:
                problem = self._problem(height, back)
                if problem is not None:
                    raise CopyRefused(problem)
                check_request(machine, request, height)
            self.source.read(check)
        try:
            data = self._guarded_store().get(body["content_hash"])
        except (KeyError, FileNotFoundError) as e:
            raise CopyRefused(NOT_HELD) from e
        except IntegrityError as e:
            raise CopyRefused(DAMAGED) from e
        return {"proof": proof(self.gateway_id, body["nonce"], data)} if body["action"] == PROVE \
            else {"data": base64.b64encode(data).decode()}

    def settled_height(self) -> int | None:
        """The height held, or None if nothing may be concluded from it: the replica has not caught up with the chain,
        or is behind what this gateway has acted on."""
        view = self.view()
        return view.height if self.caught_up and view.problem is None and self.policies.on_ledger else None

    def held_notices(self) -> list[dict[str, Any]]:
        with self.lock:
            return list(self.notices.values())

    def record_copies(self, rows: list[dict[str, Any]]) -> None:
        with self.lock:
            view = self.view()
            self._record("copies", {"copies": rows}, view, self._time)

    def delete_ended(self, most: int) -> int:
        """Delete up to ``most`` artifacts whose every workflow ended at least the policy's ``retention`` ago; how many.
        Under a policy without one, nothing is ever deleted."""
        store = self._guarded_store()
        with self.lock:
            view = self.view()
            if view.problem is not None or not self.caught_up:
                return 0

            # The replica has reached the height at which each was written, so each workflow has been registered in it.
            gone = self.source.read(lambda m, h, a: list(islice(
                (d for d, ids in self._written.items() if all(over(m, w, h) for w in ids)), most)))
            if not gone:
                return 0
            for digest in gone:  # before the event: if this stops in between, it is done again
                store.delete(digest)
            self._record("deleted", {"artifacts": [{"content_hash": d, "workflow_ids": sorted(self._written[d])}
                                                   for d in gone]}, view, self._time)
        return len(gone)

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

    def holds_notice(self, operation: str, payload: Any) -> bool:
        with self.lock:
            return any(n["operation"] == operation and n["payload"] == payload for n in self.notices.values())

    def to_hand_on(self) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
        """The notices held, and the other gateways of the policies still in the state (ADR 0011 §3.2 item 14)."""
        with self.lock:
            notices = dict(self.notices)
        return notices, self.source.read(lambda m, h, a: self.policies.others(m, self.gateway_id)) if notices else {}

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
    """A caller's way to the resources behind a gateway, for one grant: it signs each request. It has the
    store's ``get``, ``put`` and ``location``, so code that takes a store takes it. ``gateway``: a
    :class:`Gateway`, or :class:`dgi.gateway.client.RemoteGateway` for one on another host. ``epoch`` and
    ``height``: the authorization epoch and the ledger height the caller has seen. The height its requests
    run from is the gateway's own: a wrong one costs only a refusal, or a signature that stays valid longer
    at that gateway.

    A use the gateway answers ``pending`` is asked for again, with a new request, for up to ``patience``
    seconds (ADR 0010 §3 item 5), as is a gateway that has not reached the caller's height. Then the last
    answer is raised."""

    def __init__(self, gateway: Any, node_id: str, key: KeyPair, workflow_id: str, grant_id: str, *,
                 epoch: int, height: int = 0, window: int = 100, patience: float = PATIENCE,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.gateway, self.node_id, self.key = gateway, node_id, key
        self.workflow_id, self.grant_id = workflow_id, grant_id
        self.epoch, self.height, self.window = epoch, height, window
        self.patience, self.sleep = patience, sleep
        self._stored: dict[str, dict[str, Any]] = {}  # digest -> its size and the gateway's receipt

    def _request(self, action: str, resource: str, standing: dict[str, int]) -> dict[str, Any]:
        g = self.gateway
        return build_request(g.network_id, gateway_id=g.gateway_id, node_id=self.node_id, key=self.key,
                             workflow_id=self.workflow_id, grant_id=self.grant_id, action=action, resource=resource,
                             sequence=standing["sequence"], authorization_epoch=self.epoch,
                             valid_until=standing["upper"] + self.window)

    def _use(self, action: str, resource: str, data: bytes | None = None) -> bytes | None:
        who = requester(self.node_id) if action == COLLECT_ARTIFACT else self.node_id
        waited, pause, taken = 0.0, FIRST_PAUSE, 0
        while True:
            standing = self.gateway.standing(who)
            last = waited >= self.patience
            # A gateway behind the caller may not know its grant yet, and would refuse it.
            if standing["height"] >= self.height or last:
                decision, out = self.gateway.use(self._request(action, resource, standing), data)
                if decision.outcome == ALLOWED:
                    if data is not None:
                        self._stored[resource] = {"size": len(data), "receipts":
                                                  {self.gateway.gateway_id: decision.stored} if decision.stored else {}}
                    return out
                if decision.reason == "replayed" and taken < COLLISIONS:
                    taken += 1  # another of the caller's threads used the number first: nothing was counted
                    continue
                if decision.outcome != PENDING or last:
                    raise GatewayRefused(decision.outcome, decision.reason, decision.receipt)
            pause = min(pause, self.patience - waited)
            self.sleep(pause)
            waited, pause = waited + pause, min(2 * pause, LONGEST_PAUSE)

    def get(self, digest: str) -> bytes:
        return self._use(READ_ARTIFACT, digest)

    def collect(self, digest: str) -> bytes:
        """As the workflow's requester: what was written under the grant (ADR 0011 §3.2 item 12)."""
        return self._use(COLLECT_ARTIFACT, digest)

    def put(self, data: bytes) -> str:
        digest = content_hash(data)
        self._use(WRITE_ARTIFACT, digest, data)
        return digest

    def location(self, digest: str) -> str:
        return self.gateway.location(digest)

    def storage(self, digest: str) -> dict[str, Any]:
        """What a checkpoint carries of an artifact it wrote: its size, and the receipts for it (ADR 0013 §3.1)."""
        return self._stored[digest]

    def call_model(self, task_hash: str, call: Callable[[], T]) -> T:
        self._use(CALL_MODEL, task_hash)
        return call()


class Collected:
    """What the roles of one workflow contributed, for its requester, through ``gateway``: it has the store's
    ``get``. Each artifact is collected once, and kept."""

    def __init__(self, gateway: Any, registry: Any, requester_id: str, key: KeyPair, workflow_id: str) -> None:
        self.gateway, self.registry, self.requester_id, self.key = gateway, registry, requester_id, key
        self.workflow_id = workflow_id
        self._held: dict[str, bytes] = {}

    def get(self, digest: str) -> bytes:
        if digest not in self._held:
            machine, wf = self.registry.machine, self.registry.workflow(self.workflow_id)
            for answer in (wf.checks or {}).get("answers", {}).values():  # its author may have published it (ADR 0013)
                if content_hash(answer["text"].encode()) == digest:
                    self._held[digest] = answer["text"].encode()
                    return self._held[digest]
            role = next((r for r in wf.contributed if contribution(machine, wf, r) == digest), None)
            grant_id = None if role is None else written_under(wf, role)
            if grant_id is None:
                raise GatewayRefused(REFUSED, f"no role of workflow {self.workflow_id} contributed {digest}")
            self._held[digest] = self.gateway.access(self.requester_id, self.key, self.workflow_id, grant_id,
                                                     registry=self.registry).collect(digest)
        return self._held[digest]

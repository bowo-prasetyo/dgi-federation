"""Reconciliation (ADR 0010 §3 item 9): the gateways' logs judged against the chain.

A pure computation. The same genesis, blocks, policy, logs and receipts give the same report, whoever
runs it and in whatever order the logs are given.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import Any

from .. import schemas
from ..canonical import hash_value
from ..consensus import Genesis
from ..keys import verify
from ..orderer import Application, Block, BlockStore, RecoveryError
from ..registry import StateMachine
from ..rules import operation_id
from .authority import restricted, signed_by_node, unauthorized
from .log import EVENT_PURPOSE, check_events
from .notices import (
    ANSWERED,
    LAPSED,
    NOTICES,
    UNAUTHORIZED,
    NoticeRefused,
    check_notice,
    notice_ended,
    notice_terms,
)
from .policy import ACTIONS, STRICT, GatewayPolicy

REAFFIRMED, OVERTAKEN, VIOLATION = "reaffirmed", "overtaken", "violation"
DISPUTED, UNSETTLED = "disputed", "unsettled"
ALLOWED = "allowed"
OUTCOMES = (REAFFIRMED, OVERTAKEN, VIOLATION, DISPUTED, UNSETTLED)


class ReconcileError(ValueError):
    """The inputs can't be compared: a damaged log, another policy, or blocks that do not replay."""


def replay(genesis: Genesis, records: Iterable[dict[str, Any]]) -> Iterator[tuple[int, str, StateMachine]]:
    """(height, app hash, state machine) after each committed block, from the genesis. The state machine
    is the same object each time: read it before asking for the next."""
    app = Application(genesis.chain_id, BlockStore(None, genesis.chain_id, "application"), None, genesis=genesis)
    yield (*app.info(), app.machine)
    for record in records:
        try:
            _, app_hash = app.finalize_block(Block.from_dict(record))
            app.commit()
        except (RecoveryError, RuntimeError) as e:
            raise ReconcileError(f"block {record.get('height')} does not replay: {e}") from e
        if app_hash != record["app_hash"]:
            raise ReconcileError(f"block {record['height']} replays to a different app hash than was recorded")
        yield record["height"], app_hash, app.machine


class _Use:
    """One use a gateway allowed, and what is found out about it."""

    def __init__(self, gateway_id: str, event: dict[str, Any], noticed: bool) -> None:
        body = event["body"]
        self.gateway_id, self.seq, self.at = gateway_id, event["seq"], body["at"]
        self.request, self.view = body["request"], body["view"]
        self.body = self.request["body"]
        self.key: str | None = None  # the node's key at the view's height
        self.outcome: str | None = None
        self.reason: str | None = "allowed_against_a_notice" if noticed else None
        self.height: int | None = None
        if noticed:
            self.outcome = VIOLATION

    def find(self, outcome: str, reason: str, height: int) -> None:
        if self.outcome is None:
            self.outcome, self.reason, self.height = outcome, reason, height

    def row(self) -> dict[str, Any]:
        return {"gateway_id": self.gateway_id, "seq": self.seq, "node_id": self.body["node_id"],
                "workflow_id": self.body["workflow_id"], "grant_id": self.body["grant_id"],
                "action": self.body["action"], "view_height": self.view["height"], "upper": self.view["upper"],
                "outcome": self.outcome, "reason": self.reason, "height": self.height}


class _Notice:
    """One notice a gateway enforced, and what is found out about it (ADR 0010 §10.3)."""

    def __init__(self, gateway_id: str, event: dict[str, Any]) -> None:
        body = event["body"]
        self.gateway_id, self.seq = gateway_id, event["seq"]
        self.notice, self.view = body["notice"], body["view"]
        self.settled: str | None = None
        self.settled_view: dict[str, Any] | None = None
        self.outcome: str | None = None
        self.reason: str | None = None
        self.height: int | None = None
        self.recorded_at: int | None = None  # its operation: for the validators', only the proposal
        self.applied_at: int | None = None  # when it took effect

    def find(self, outcome: str, reason: str, height: int) -> None:
        if self.outcome is None:
            self.outcome, self.reason, self.height = outcome, reason, height

    def last(self) -> int | None:
        """The last height the chain can have reached while the gateway relied on what it held. None: its
        view had no known age, and the notice was never settled, so nothing bounds it."""
        ends = [v for v in (self.view["upper"], self.settled_view and self.settled_view["height"]) if v is not None]
        return min(ends) if ends else None

    def row(self) -> dict[str, Any]:
        n = self.notice
        return {"gateway_id": self.gateway_id, "seq": self.seq, "id": n["id"], "operation": n["operation"],
                "target": n["target"], "outcome": self.outcome, "reason": self.reason, "height": self.height,
                "recorded_at": self.recorded_at, "applied_at": self.applied_at, "settled": self.settled,
                "settled_at": self.settled_view and self.settled_view["height"]}


def reconcile(genesis: Genesis, blocks: Iterable[dict[str, Any]], policy: GatewayPolicy,
              logs: dict[str, list[dict[str, Any]]], receipts: Iterable[dict[str, Any]] = ()) -> dict[str, Any]:
    """The report. ``blocks``: the committed blocks from height 1, as a block store holds them. ``logs``:
    gateway id -> its whole log. ``receipts``: signed events callers kept."""
    if policy.network_id != genesis.chain_id:
        raise ReconcileError(f"the policy is for network {policy.network_id}, not {genesis.chain_id}")
    uses: list[_Use] = []
    notices: list[_Notice] = []
    totals = {ALLOWED: 0, "refused": 0, "pending": 0}
    malformed: list[dict[str, Any]] = []
    for gid in sorted(logs):
        checked = check_events(logs[gid], policy.network_id, gid, policy.key(gid))
        first = checked[0]["event"] if checked else None
        if first is not None and (first["kind"] != "open" or not isinstance(first["body"], dict)
                                  or first["body"].get("policy_hash") != policy.hash):
            raise ReconcileError(f"gateway {gid}'s log was opened under another policy")
        _read_log(gid, checked[1:], policy, uses, notices, totals, malformed)
    _judge(genesis, blocks, policy, uses, notices)
    counts: dict[tuple[str, str], dict[str, int]] = {}
    for u in uses:
        by = counts.setdefault((u.body["grant_id"], u.body["action"]), {})
        by[u.gateway_id] = by.get(u.gateway_id, 0) + 1
    exceeded = [{"grant_id": g, "action": a, "limit": policy.limits[a], "uses": dict(sorted(by.items()))}
                for (g, a), by in sorted(counts.items())
                if sum(by.values()) > policy.limits[a] or any(n > policy.share(gid, a) for gid, n in by.items())]
    report = {
        "network_id": policy.network_id,
        "policy_hash": policy.hash,
        "decisions": totals,
        "outcomes": {o: sum(u.outcome == o for u in uses) for o in OUTCOMES},
        "findings": [u.row() for u in uses if u.outcome != REAFFIRMED],
        "limits_exceeded": exceeded,
        "notices": [n.row() for n in notices],
        "malformed_events": malformed,
        "missing_logs": sorted({g for g, _ in policy.gateways} - {g for g, lines in logs.items() if lines}),
        "receipts_not_in_a_log": _lost_receipts(policy, logs, receipts),
    }
    return {**report, "report_hash": hash_value(report)}




def _count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _malformed(event: dict[str, Any]) -> str | None:
    """What is wrong with the form of an event, or None. A gateway signs what it likes: nothing of an event
    is read before this, so that one gateway's log can't stop the judgement of the others."""
    kind, body = event["kind"], event["body"]
    if not isinstance(body, dict):
        return "no_body"
    view = body.get("view")
    if not isinstance(view, dict) or not {"height", "app_hash", "upper", "observed_at"} <= set(view) \
            or not _count(view["height"]) or not isinstance(view["app_hash"], str) \
            or not all(view[k] is None or _count(view[k]) for k in ("upper", "observed_at")):
        return "no_view"
    if kind == "decision":
        try:
            schemas.validate("gateway_request", body.get("request"))
        except (schemas.SchemaError, RecursionError):
            return "malformed_request"
        return None if body.get("outcome") in ("allowed", "refused", "pending") and _count(body.get("at")) \
            else "malformed_decision"
    if kind == "notice":
        n = body.get("notice")
        ok = isinstance(n, dict) and {"id", "operation", "payload", "approvals", "target", "authority", "version",
                                      "ends_at"} <= set(n) and n["operation"] in NOTICES \
            and isinstance(n["payload"], dict) and isinstance(n["payload"].get("body"), dict) \
            and isinstance(n["approvals"], list)
        return None if ok else "malformed_notice"
    if kind == "notice_settled":
        return None if isinstance(body.get("id"), str) and body.get("outcome") in (ANSWERED, LAPSED, UNAUTHORIZED) \
            else "malformed_settlement"
    return "unknown_kind"


def _not_its_payload(policy: GatewayPolicy, notice: dict[str, Any], height: int) -> str | None:
    """Whether what the log says of a notice differs from what its signed payload says."""
    operation, payload = notice["operation"], notice["payload"]
    if notice["id"] != operation_id(operation, payload):
        return "other_id"
    try:
        terms = notice_terms(operation, payload["body"], height, policy.notice_ttl)
    except (KeyError, TypeError):
        return "not_authorized"  # the ledger takes no such payload
    return None if all(notice[k] == v for k, v in terms.items()) else "other_terms"


def _read_log(gid: str, lines: list[dict[str, Any]], policy: GatewayPolicy, uses: list[_Use], notices: list[_Notice],
              totals: dict[str, int], malformed: list[dict[str, Any]]) -> None:
    active: dict[str, _Notice] = {}
    for line in lines:
        event = line["event"]
        body = event["body"]
        reason = _malformed(event)
        if reason is None and event["kind"] == "notice_settled" and body["id"] not in active:
            reason = "settles_no_notice"
        if reason is not None:
            malformed.append({"gateway_id": gid, "seq": event["seq"], "reason": reason})
        elif event["kind"] == "decision":
            totals[body["outcome"]] += 1
            if body["outcome"] == ALLOWED:
                asked = body["request"]["body"]
                targets = (["node", asked["node_id"]], ["grant", asked["grant_id"]])
                uses.append(_Use(gid, event, any(n.notice["target"] in targets for n in active.values())))
        elif event["kind"] == "notice":
            held = _Notice(gid, event)
            notices.append(held)
            reason = _not_its_payload(policy, held.notice, held.view["height"])
            if reason is not None:
                held.find(VIOLATION, reason, held.view["height"])
            if isinstance(held.notice["id"], str):
                active[held.notice["id"]] = held
        else:
            held = active.pop(body["id"])
            held.settled, held.settled_view = body["outcome"], body["view"]


def _judge(genesis: Genesis, blocks: Iterable[dict[str, Any]], policy: GatewayPolicy, uses: list[_Use],
           notices: list[_Notice]) -> None:
    decided: dict[int, list[_Use]] = {}
    for u in uses:
        decided.setdefault(u.view["height"], []).append(u)
    wanted: dict[str, list[_Notice]] = {}
    for n in notices:
        if n.outcome is None:  # one whose id is not its payload's names no operation of the ledger
            wanted.setdefault(n.notice["id"], []).append(n)
    seen_requests: dict[str, set[int]] = {}  # "<gateway>/<node>" -> sequences used
    open_uses: list[_Use] = []  # decided, and their upper height not reached
    top = entries = 0
    for height, app_hash, machine in replay(genesis, blocks):
        top = height
        for entry in machine.entries[entries:]:
            for n in wanted.get(entry["entry"]["op_id"], ()):
                n.recorded_at = height
        entries = len(machine.entries)
        for n in notices:
            _judge_notice(policy, machine, n, height, app_hash)
        for u in open_uses:  # what the gateway could not see when it decided
            reason = restricted(machine, u.body)
            if reason is None and machine.state.nodes[u.body["node_id"]].public_key != u.key:
                reason = "key_rotated"
            if reason is not None:
                u.find(OVERTAKEN, reason, height)
        for u in decided.get(height, ()):
            if u.view["app_hash"] != app_hash:
                u.find(DISPUTED, "another_chain", height)
                continue
            reason = _against_the_rules(genesis, policy, machine, u)
            sequences = seen_requests.setdefault(f"{u.gateway_id}/{u.body['node_id']}", set())
            if u.body["sequence"] in sequences:
                reason = reason or "replayed"
            sequences.add(u.body["sequence"])
            if reason is not None:
                u.find(VIOLATION, reason, height)
                continue
            u.key = machine.state.nodes[u.body["node_id"]].public_key
            open_uses.append(u)
        for u in open_uses:
            if height >= u.view["upper"]:
                u.find(REAFFIRMED, "authorized", height)
        open_uses = [u for u in open_uses if u.outcome is None]
    for u in uses:
        u.find(UNSETTLED, "the blocks end before it can be judged", top)
    for n in notices:
        n.find(UNSETTLED, "the blocks end before it can be judged", top)


def _judge_notice(policy: GatewayPolicy, machine: StateMachine, n: _Notice, height: int, app_hash: str) -> None:
    """What the ledger at ``height`` says of a notice: whether it was to be taken, whether it took effect,
    whether its authority ended before the gateway could see that, and whether it was dropped rightly."""
    if n.recorded_at is not None and n.applied_at is None and _took_effect(machine, n, height):
        n.applied_at = height
    taken = n.view["height"]
    if height < taken or n.outcome in (DISPUTED, VIOLATION):
        return
    if height == taken:
        if n.view["app_hash"] != app_hash:
            n.find(DISPUTED, "another_chain", height)
            return
        reason = _taken_wrongly(policy, machine, n.notice, height)
        if reason is not None:
            n.find(VIOLATION, reason, height)
            return
    elif n.outcome is None:
        ended = notice_ended(machine, height, n.notice)
        if ended is not None and (ended != ANSWERED or n.applied_at is None):
            n.find(OVERTAKEN, ended, height)
        elif ended is not None and _lifted(machine, n.notice):
            n.find(OVERTAKEN, "lifted", height)
    if n.settled_view is not None and height == n.settled_view["height"]:
        # A notice dropped early frees the node it stopped: that is the gateway's fault, whatever else holds.
        if n.settled_view["app_hash"] != app_hash:
            n.outcome, n.reason, n.height = DISPUTED, "another_chain", height
        elif notice_ended(machine, height, n.notice) != n.settled:
            n.outcome, n.reason, n.height = VIOLATION, "settled_wrongly", height
    last = n.last()
    if last is not None and height >= last:
        n.find(REAFFIRMED, "authorized", height)


def _taken_wrongly(policy: GatewayPolicy, machine: StateMachine, notice: dict[str, Any], height: int) -> str | None:
    """Why the ledger at the height the gateway held would not have applied the notice."""
    try:
        check_notice(machine, height, notice["operation"], notice["payload"], notice["approvals"], policy.notice_ttl)
    except NoticeRefused:
        return "not_authorized"
    return None


def _took_effect(machine: StateMachine, n: _Notice, height: int) -> bool:
    """Whether a recorded notice has taken effect. An operator's does when it is recorded. The validators' is
    a proposal: it does when its approvals pass, and until it ends no other can be open for its subject."""
    notice = n.notice
    if notice["authority"] == "operator":
        return True
    kind, target = notice["target"]
    body = notice["payload"]["body"]
    if height > body["valid_until"]:
        return False
    if kind == "grant":
        # A finished workflow retires from the state (ADR 0007 Amendment 14). A revocation takes effect only on
        # an active grant of one still there, and one that did was seen at its own height.
        workflow = machine.state.workflows.get(body["workflow_id"])
        return workflow is not None and target in workflow.authority_revoked
    return machine.state.nodes[target].validators_version > notice["version"]


def _lifted(machine: StateMachine, notice: dict[str, Any]) -> bool:
    """Whether a suspension that took effect has been lifted since."""
    return notice["operation"] == "suspendNode" and machine.is_active(notice["target"][1])


def _against_the_rules(genesis: Genesis, policy: GatewayPolicy, machine: StateMachine, u: _Use) -> str | None:
    """Why the gateway should not have allowed the use, on what it says it held."""
    body, view = u.body, u.view
    height, upper, observed = view["height"], view["upper"], view["observed_at"]
    if (body["network_id"], body["gateway_id"]) != (policy.network_id, u.gateway_id):
        return "misaddressed"
    if not signed_by_node(machine, u.request):
        return "unauthenticated"
    if not isinstance(upper, int) or not isinstance(observed, int) or observed > u.at:
        return "view_age_unknown"
    age = u.at - observed
    if genesis.validators:  # a gateway that follows validators; else every height was made beside it
        if upper < height + 1 + age // max(genesis.params.block_interval_ms, 1):
            return "upper_height_too_low"
    elif upper < height:
        return "upper_height_too_low"
    if ACTIONS[body["action"]].consistency_class == STRICT and age > policy.strict_max_age_ms:
        return "view_too_old"
    if not upper < body["valid_until"] <= upper + policy.request_window:
        return "request_expired"
    return unauthorized(machine, body, upper)


def _lost_receipts(policy: GatewayPolicy, logs: dict[str, list[dict[str, Any]]],
                   receipts: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Events a gateway signed and its log does not hold: the log was cut, or rewritten."""
    out = {}
    for r in receipts:
        event = r.get("event") if isinstance(r, dict) else None
        if not isinstance(event, dict) or not {"gateway_id", "seq"} <= set(event) or not _count(event["seq"]) \
                or "signature" not in r:
            raise ReconcileError("a receipt is not an event")
        gid = event["gateway_id"]
        if not verify(policy.key(gid), policy.network_id, EVENT_PURPOSE, event, r["signature"]):
            raise ReconcileError("a receipt is not signed by the gateway it names")
        lines, seq = logs.get(gid, []), event["seq"]
        if not 1 <= seq <= len(lines) or hash_value(lines[seq - 1]) != hash_value(r):
            out[(gid, seq, hash_value(r))] = {"gateway_id": gid, "seq": seq, "event_hash": hash_value(r)}
    return [out[k] for k in sorted(out)]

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
from .authority import restricted, signed_by_node, unauthorized
from .log import EVENT_PURPOSE, check_events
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


def reconcile(genesis: Genesis, blocks: Iterable[dict[str, Any]], policy: GatewayPolicy,
              logs: dict[str, list[dict[str, Any]]], receipts: Iterable[dict[str, Any]] = ()) -> dict[str, Any]:
    """The report. ``blocks``: the committed blocks from height 1, as a block store holds them. ``logs``:
    gateway id -> its whole log. ``receipts``: signed events callers kept."""
    if policy.network_id != genesis.chain_id:
        raise ReconcileError(f"the policy is for network {policy.network_id}, not {genesis.chain_id}")
    uses: list[_Use] = []
    notices: list[dict[str, Any]] = []
    totals = {ALLOWED: 0, "refused": 0, "pending": 0}
    for gid in sorted(logs):
        checked = check_events(logs[gid], policy.network_id, gid, policy.key(gid))
        first = checked[0]["event"] if checked else None
        if first is not None and (first["kind"] != "open" or first["body"].get("policy_hash") != policy.hash):
            raise ReconcileError(f"gateway {gid}'s log was opened under another policy")
        _read_log(gid, checked, uses, notices, totals)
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
        "notices": notices,
        "missing_logs": sorted({g for g, _ in policy.gateways} - {g for g, lines in logs.items() if lines}),
        "receipts_not_in_a_log": _lost_receipts(policy, logs, receipts),
    }
    return {**report, "report_hash": hash_value(report)}




def _read_log(gid: str, lines: list[dict[str, Any]], uses: list[_Use], notices: list[dict[str, Any]],
              totals: dict[str, int]) -> None:
    active: dict[str, dict[str, Any]] = {}
    for line in lines:
        event = line["event"]
        body = event["body"]
        if event["kind"] == "decision":
            totals[body["outcome"]] += 1
            if body["outcome"] == ALLOWED:
                try:
                    schemas.validate("gateway_request", body["request"])
                except schemas.SchemaError as e:
                    raise ReconcileError(f"gateway {gid}'s event {event['seq']} allows a malformed request") from e
                asked = body["request"]["body"]
                targets = (["node", asked["node_id"]], ["grant", asked["grant_id"]])
                uses.append(_Use(gid, event, any(n["target"] in targets for n in active.values())))
        elif event["kind"] == "notice":
            n = body["notice"]
            active[n["id"]] = n
            notices.append({"gateway_id": gid, "seq": event["seq"], "id": n["id"], "operation": n["operation"],
                            "target": n["target"], "settled": None, "recorded_at": None})
        elif event["kind"] == "notice_settled":
            active.pop(body["id"], None)
            for row in reversed(notices):
                if row["gateway_id"] == gid and row["id"] == body["id"]:
                    row["settled"] = body["outcome"]
                    break


def _judge(genesis: Genesis, blocks: Iterable[dict[str, Any]], policy: GatewayPolicy, uses: list[_Use],
           notices: list[dict[str, Any]]) -> None:
    decided: dict[int, list[_Use]] = {}
    for u in uses:
        decided.setdefault(u.view["height"], []).append(u)
    wanted = {n["id"]: [m for m in notices if m["id"] == n["id"]] for n in notices}
    seen_requests: dict[str, set[int]] = {}  # "<gateway>/<node>" -> sequences used
    open_uses: list[_Use] = []  # decided, and their upper height not reached
    top = entries = 0
    for height, app_hash, machine in replay(genesis, blocks):
        top = height
        for entry in machine.entries[entries:]:
            for row in wanted.get(entry["entry"]["op_id"], ()):
                row["recorded_at"] = height
        entries = len(machine.entries)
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
        event = r["event"]
        gid = event["gateway_id"]
        if not verify(policy.key(gid), policy.network_id, EVENT_PURPOSE, event, r["signature"]):
            raise ReconcileError("a receipt is not signed by the gateway it names")
        lines, seq = logs.get(gid, []), event["seq"]
        if not 1 <= seq <= len(lines) or hash_value(lines[seq - 1]) != hash_value(r):
            out[(gid, seq, hash_value(r))] = {"gateway_id": gid, "seq": seq, "event_hash": hash_value(r)}
    return [out[k] for k in sorted(out)]

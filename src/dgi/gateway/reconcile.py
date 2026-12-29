"""Reconciliation (ADR 0010 §3 item 9): the gateways' logs judged against the chain.

A pure computation. The same genesis, blocks, policy, logs and receipts give the same report, whoever
runs it and in whatever order the logs are given. On a ledger with gateway policies (ADR 0011), the
policies, the gateways' keys and their logs' anchors all come from the blocks, and no policy is given.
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
from .authority import (
    caller,
    caller_key,
    noticed,
    restricted,
    signed_by_caller,
    targets,
    unauthorized,
)
from .copies import OTHERS, OWN, over, signed_for
from .log import EVENT_PURPOSE, check_events, check_signatures
from .notices import (
    ANSWERED,
    LAPSED,
    NOTICES,
    UNAUTHORIZED,
    NoticeRefused,
    check_notice,
    containment_applied,
    containment_over,
    notice_ended,
    notice_terms,
)
from .policy import ACTIONS, NO_POLICY, STOPPED, STRICT, GatewayPolicy, Policies

REAFFIRMED, OVERTAKEN, VIOLATION = "reaffirmed", "overtaken", "violation"
DISPUTED, UNSETTLED = "disputed", "unsettled"
ALLOWED = "allowed"
OUTCOMES = (REAFFIRMED, OVERTAKEN, VIOLATION, DISPUTED, UNSETTLED)


class ReconcileError(ValueError):
    """The inputs can't be compared: a damaged log, another policy, or blocks that do not replay."""


def replay(genesis: Genesis, records: Iterable[dict[str, Any]]) -> Iterator[tuple[int, str, StateMachine]]:
    """(height, app hash, state machine) after each committed block, from the genesis. The state machine
    is the same object each time: read it before asking for the next."""
    app = Application(genesis.chain_id, BlockStore(None, genesis.chain_id, "application", genesis.start), None, genesis=genesis)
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

    def __init__(self, gateway_id: str, event: dict[str, Any], held: list[_Notice]) -> None:
        body = event["body"]
        self.gateway_id, self.seq, self.at = gateway_id, event["seq"], body["at"]
        self.request, self.view = body["request"], body["view"]
        self.body = self.request["body"]
        self.key: str | None = None  # the node's key at the view's height
        self.outcome: str | None = None
        self.reason: str | None = None
        self.height: int | None = None
        self.policy_hash = body.get("policy_hash")  # the policy the gateway says it judged by
        self.policy: GatewayPolicy | None = None  # the one that governs the use, once known
        # A containment is held against the use once its grant's role is read from the ledger.
        self.contained = [n.notice["target"] for n in held if n.outcome is None and n.notice["target"][:1] == ["nodes"]]
        if any(n.notice["target"] in targets(self.body) for n in held):
            self.outcome, self.reason = VIOLATION, "allowed_against_a_notice"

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


class _Promise:
    """A gateway's own signed word that it does not hold an artifact, or that it deleted one. If the ledger has its
    receipt for it and it was to be kept at that height, a promise was broken (ADR 0013 §3.2 item 12)."""

    def __init__(self, gateway_id: str, event: dict[str, Any], reason: str, digest: str, workflow_ids: list[str]) -> None:
        self.gateway_id, self.seq, self.view = gateway_id, event["seq"], event["body"]["view"]
        self.reason, self.digest, self.workflow_ids = reason, digest, workflow_ids
        self.broken: list[str] = []  # the workflows whose artifact it was to have

    def judge(self, machine: StateMachine, height: int, app_hash: str) -> None:
        if self.view["app_hash"] == app_hash:
            self.broken = [w for w in self.workflow_ids if signed_for(machine, self.gateway_id, w, self.digest) is not None
                           and not over(machine, w, height)]

    def rows(self) -> list[dict[str, Any]]:
        return [{"gateway_id": self.gateway_id, "seq": self.seq, "reason": self.reason, "workflow_id": w,
                 "content_hash": self.digest, "height": self.view["height"]} for w in self.broken]


def _promises(gid: str, event: dict[str, Any]) -> list[_Promise]:
    """What a well-formed event says that may break a promise."""
    body = event["body"]
    if event["kind"] == "decision" and (body["outcome"], body.get("reason")) == ("refused", "not_held"):
        request = body["request"]["body"]
        return [_Promise(gid, event, "not_held", request["resource"], [request["workflow_id"]])]
    if event["kind"] == "deleted":
        return [_Promise(gid, event, "deleted_early", a["content_hash"], a["workflow_ids"]) for a in body["artifacts"]]
    return []


class _Anchor:
    """One anchor of a gateway's log on the ledger."""

    def __init__(self, body: dict[str, Any], height: int) -> None:
        self.seq, self.head, self.height = body["seq"], body["head"], height


def reconcile(genesis: Genesis, blocks: Iterable[dict[str, Any]], policy: GatewayPolicy | None,
              logs: dict[str, list[dict[str, Any]]], receipts: Iterable[dict[str, Any]] = ()) -> dict[str, Any]:
    """The report. ``blocks``: the committed blocks from height 1, as a block store holds them. ``policy``:
    the document the gateways' users agreed on, or None for the policies on the ledger. ``logs``: gateway id ->
    its whole log. ``receipts``: signed events callers kept."""
    network = genesis.chain_id
    if policy is not None and policy.network_id != network:
        raise ReconcileError(f"the policy is for network {policy.network_id}, not {network}")
    policies = Policies(network, policy)
    uses: list[_Use] = []
    notices: list[_Notice] = []
    totals = {ALLOWED: 0, "refused": 0, "pending": 0}
    malformed: list[dict[str, Any]] = []
    receipts = list(receipts)
    for gid in sorted(logs):
        # On the ledger's policies the key is known only once the blocks are replayed: the signatures are
        # checked then, before anything is reported.
        checked = check_events(logs[gid], network, gid, None if policy is None else policy.key(gid))
        first = checked[0]["event"] if checked else None
        if first is not None and (first["kind"] != "open" or not isinstance(first["body"], dict)
                                  or first["body"].get("policy_hash", "") != (policy and policy.hash)):
            raise ReconcileError(f"gateway {gid}'s log was opened under another policy")
        _read_log(gid, checked[1:], uses, notices, totals, malformed)
    for u in uses:
        u.policy = policy
    promises = _all_promises(logs, receipts)
    machine, anchors = _judge(genesis, blocks, policies, uses, notices, promises)
    if policy is None:
        keys = {gid: g["public_key"] for gid, g in machine.state.gateways.items()}
        for gid in sorted(logs):
            if gid not in keys:
                raise ReconcileError(f"the ledger has no gateway {gid}")
            check_signatures(logs[gid], keys[gid])
    else:
        keys = dict(policy.gateways)
        if machine.state.gateway_policies:
            raise ReconcileError("the ledger has a gateway policy: no other document governs its gateways")
    report = {
        "network_id": network,
        "policy_hash": policy and policy.hash,
        "decisions": totals,
        "outcomes": {o: sum(u.outcome == o for u in uses) for o in OUTCOMES},
        "findings": [u.row() for u in uses if u.outcome != REAFFIRMED],
        "limits_exceeded": _exceeded(uses),
        "notices": [n.row() for n in notices],
        "malformed_events": malformed,
        "missing_logs": sorted(set(keys) - {g for g, lines in logs.items() if lines}),
        "broken_promises": sorted((row for p in promises for row in p.rows()),
                                  key=lambda r: (r["gateway_id"], r["seq"], r["content_hash"], r["workflow_id"])),
        "receipts_not_in_a_log": _lost_receipts(network, keys, logs, receipts),
        "anchor_faults": [f for gid in sorted(logs) for f in _anchor_faults(gid, logs[gid], anchors.get(gid, []))],
        "unanchored_events": {} if policy is not None else {
            gid: max(0, len(logs[gid]) - max((a.seq for a in anchors.get(gid, [])), default=0)) for gid in sorted(logs)},
    }
    return {**report, "report_hash": hash_value(report)}


def _all_promises(logs: dict[str, list[dict[str, Any]]], receipts: list[dict[str, Any]]) -> list[_Promise]:
    """From the logs, and from what callers were given that a log may have lost."""
    found: dict[str, list[_Promise]] = {}
    events = [(gid, line) for gid in logs for line in logs[gid][1:]]
    for r in receipts:  # their signatures are checked with the rest of them, before anything is reported
        event = r.get("event") if isinstance(r, dict) else None
        if isinstance(event, dict) and {"gateway_id", "seq", "kind", "body"} <= set(event) \
                and isinstance(event["gateway_id"], str):
            events.append((event["gateway_id"], r))
    for gid, line in events:
        if _malformed(line["event"]) is None:
            found[hash_value(line)] = _promises(gid, line["event"])
    return [p for ps in found.values() for p in ps]


def _exceeded(uses: list[_Use]) -> list[dict[str, Any]]:
    """The grants used beyond the limit, or beyond one gateway's share, of the policy that governs them."""
    groups: dict[tuple[str, str, str], tuple[GatewayPolicy, dict[str, int]]] = {}
    for u in uses:
        if u.policy is not None:
            _, by = groups.setdefault((u.body["grant_id"], u.body["action"], u.policy.hash), (u.policy, {}))
            by[u.gateway_id] = by.get(u.gateway_id, 0) + 1
    return [{"grant_id": g, "action": a, "limit": policy.limits[a], "uses": dict(sorted(by.items()))}
            for (g, a, _), (policy, by) in sorted(groups.items(), key=lambda x: x[0])
            if sum(by.values()) > policy.limits[a]
            or any(n > (policy.share(gid, a) if policy.lists(gid) else 0) for gid, n in by.items())]


def _anchor_faults(gid: str, lines: list[dict[str, Any]], anchors: list[_Anchor]) -> list[dict[str, Any]]:
    """Where a log is not the one its gateway anchored (ADR 0011 §3.1 item 6). ``anchor_mismatch``: the event
    anchored is missing, or is another. ``anchored_too_early``: an event says it was decided at a height, but an
    anchor recorded no later already covers it."""
    out, before = [], 0
    for a in anchors:  # in the ledger's order: the numbers rise
        if a.seq > len(lines) or hash_value(lines[a.seq - 1]) != a.head:
            out.append({"gateway_id": gid, "fault": "anchor_mismatch", "seq": a.seq, "anchored_at": a.height})
            continue
        for line in lines[before:a.seq]:
            if line["event"]["kind"] != "open" and _malformed(line["event"]) is None \
                    and line["event"]["body"]["view"]["height"] >= a.height:
                out.append({"gateway_id": gid, "fault": "anchored_too_early", "seq": line["event"]["seq"],
                            "anchored_at": a.height})
        before = a.seq
    return out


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
    if kind == "copies":
        rows = body.get("copies")
        return None if isinstance(rows, list) and all(map(_is_copy, rows)) else "malformed_copies"
    if kind == "deleted":
        rows = body.get("artifacts")
        return None if isinstance(rows, list) and all(
            isinstance(r, dict) and isinstance(r.get("content_hash"), str) and isinstance(r.get("workflow_ids"), list)
            and all(isinstance(w, str) for w in r["workflow_ids"]) for r in rows) else "malformed_deletion"
    return "unknown_kind"


def _is_copy(row: Any) -> bool:
    return isinstance(row, dict) and all(isinstance(row.get(k), str) for k in ("workflow_id", "grant_id", "content_hash")) \
        and row.get("own") in OWN and (row.get("repaired_from") is None or isinstance(row["repaired_from"], str)) \
        and isinstance(row.get("others"), dict) and all(v in OTHERS for v in row["others"].values())


def _not_its_payload(notice: dict[str, Any], height: int, notice_ttl: int | None) -> str | None:
    """Whether what the log says of a notice differs from what its signed payload says. ``notice_ttl``: None
    while it is not known; an operator's notice's end is then not compared."""
    operation, payload = notice["operation"], notice["payload"]
    if notice["id"] != operation_id(operation, payload):
        return "other_id"
    try:
        terms = notice_terms(operation, payload["body"], height, notice_ttl or 0)
    except (KeyError, TypeError):
        return "not_authorized"  # the ledger takes no such payload
    if notice_ttl is None and terms["authority"] == "operator":
        del terms["ends_at"]
    return None if all(notice[k] == v for k, v in terms.items()) else "other_terms"


def _read_log(gid: str, lines: list[dict[str, Any]], uses: list[_Use], notices: list[_Notice],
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
                uses.append(_Use(gid, event, list(active.values())))
        elif event["kind"] == "notice":
            held = _Notice(gid, event)
            notices.append(held)
            reason = _not_its_payload(held.notice, held.view["height"], None)
            if reason is not None:
                held.find(VIOLATION, reason, held.view["height"])
            if isinstance(held.notice["id"], str):
                active[held.notice["id"]] = held
        elif event["kind"] == "notice_settled":
            held = active.pop(body["id"])
            held.settled, held.settled_view = body["outcome"], body["view"]


def _judge(genesis: Genesis, blocks: Iterable[dict[str, Any]], policies: Policies, uses: list[_Use],
           notices: list[_Notice], promises: list[_Promise]) -> tuple[StateMachine, dict[str, list[_Anchor]]]:
    """Judge every use and notice, in one replay. Returns the state machine at the end of the blocks, and
    every anchor they hold, by gateway."""
    anchors: dict[str, list[_Anchor]] = {}
    decided: dict[int, list[_Use]] = {}
    for u in uses:
        decided.setdefault(u.view["height"], []).append(u)
    given: dict[int, list[_Promise]] = {}
    for p in promises:
        given.setdefault(p.view["height"], []).append(p)
    wanted: dict[str, list[_Notice]] = {}
    for n in notices:
        if n.outcome is None:  # one whose id is not its payload's names no operation of the ledger
            wanted.setdefault(n.notice["id"], []).append(n)
    seen_requests: dict[str, set[int]] = {}  # "<gateway>/<caller>" -> sequences used
    open_uses: list[_Use] = []  # decided, and their upper height not reached
    top = entries = 0
    for height, app_hash, machine in replay(genesis, blocks):
        top = height
        for entry in machine.entries[entries:]:
            for n in wanted.get(entry["entry"]["op_id"], ()):
                n.recorded_at = height
            if entry["entry"]["operation"] == "anchorGatewayLog":
                anchor = entry["entry"]["payload"]["body"]
                anchors.setdefault(anchor["gateway_id"], []).append(_Anchor(anchor, height))
        entries = len(machine.entries)
        for p in given.get(height, ()):
            p.judge(machine, height, app_hash)
        for n in notices:
            _judge_notice(policies, machine, n, height, app_hash)
        for u in open_uses:  # what the gateway could not see when it decided
            reason = restricted(machine, u.body)
            if reason is None and caller_key(machine, u.body) != u.key:
                reason = "key_rotated"
            if reason is None and policies.not_serving(machine, u.gateway_id, u.policy) == STOPPED:
                reason = STOPPED
            if reason is not None:
                u.find(OVERTAKEN, reason, height)
        for u in decided.get(height, ()):
            if u.view["app_hash"] != app_hash:
                u.find(DISPUTED, "another_chain", height)
                continue
            u.policy = policies.governing(machine, u.body)
            reason = "allowed_against_a_notice" if any(noticed(machine, t, u.body) for t in u.contained) \
                else _against_the_rules(genesis, policies, machine, u)
            sequences = seen_requests.setdefault(f"{u.gateway_id}/{caller(u.body)}", set())
            if u.body["sequence"] in sequences:
                reason = reason or "replayed"
            sequences.add(u.body["sequence"])
            if reason is not None:
                u.find(VIOLATION, reason, height)
                continue
            u.key = caller_key(machine, u.body)
            open_uses.append(u)
        for u in open_uses:
            if height >= u.view["upper"]:
                u.find(REAFFIRMED, "authorized", height)
        open_uses = [u for u in open_uses if u.outcome is None]
    for u in uses:
        u.find(UNSETTLED, "the blocks end before it can be judged", top)
    for n in notices:
        n.find(UNSETTLED, "the blocks end before it can be judged", top)
    return machine, anchors


def _judge_notice(policies: Policies, machine: StateMachine, n: _Notice, height: int, app_hash: str) -> None:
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
        reason = _taken_wrongly(policies.current(machine), machine, n.notice, height)
        if reason is not None:
            n.find(VIOLATION, reason, height)
            return
    elif n.outcome is None:
        ended = notice_ended(machine, height, n.notice)
        if ended is not None and (ended != ANSWERED or n.applied_at is None):
            n.find(OVERTAKEN, ended, height)
        elif ended is not None and _lifted(machine, n.notice, height):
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


def _taken_wrongly(policy: GatewayPolicy | None, machine: StateMachine, notice: dict[str, Any],
                   height: int) -> str | None:
    """Why the ledger at the height the gateway held would not have applied the notice, or not until then."""
    if policy is None:
        return NO_POLICY
    try:
        check_notice(machine, height, notice["operation"], notice["payload"], notice["approvals"], policy.notice_ttl)
    except NoticeRefused:
        return "not_authorized"
    return _not_its_payload(notice, height, policy.notice_ttl)


def _took_effect(machine: StateMachine, n: _Notice, height: int) -> bool:
    """Whether a recorded notice has taken effect. An operator's does when it is recorded. The validators' is
    a proposal: it does when its approvals pass, and until it ends no other can be open for its subject."""
    notice = n.notice
    if notice["authority"] == "operator":
        return True
    kind, target = notice["target"][:2]
    body = notice["payload"]["body"]
    if height > body["valid_until"]:
        return False
    if kind == "workflow":
        stopped = machine.state.workflows[target].stopped if target in machine.state.workflows else None
        return stopped is not None and stopped["incident_id"] == body["incident_id"]
    if kind == "nodes":
        return containment_applied(machine, notice, height)
    if kind == "grant":
        # A finished workflow retires from the state (ADR 0007 Amendment 14). A revocation takes effect only on
        # an active grant of one still there, and one that did was seen at its own height.
        workflow = machine.state.workflows.get(body["workflow_id"])
        return workflow is not None and target in workflow.authority_revoked
    return machine.state.nodes[target].validators_version > notice["version"]


def _lifted(machine: StateMachine, notice: dict[str, Any], height: int) -> bool:
    """Whether a suspension or a containment that took effect has been lifted since."""
    if notice["target"][0] == "nodes":
        return containment_over(machine, notice, height)
    return notice["operation"] == "suspendNode" and machine.is_active(notice["target"][1])


def _against_the_rules(genesis: Genesis, policies: Policies, machine: StateMachine, u: _Use) -> str | None:
    """Why the gateway should not have allowed the use, on what it says it held."""
    body, view = u.body, u.view
    height, upper, observed = view["height"], view["upper"], view["observed_at"]
    if (body["network_id"], body["gateway_id"]) != (genesis.chain_id, u.gateway_id):
        return "misaddressed"
    if not signed_by_caller(machine, u.request):
        return "unauthenticated"
    policy = u.policy
    idle = policies.not_serving(machine, u.gateway_id, policy)
    if policy is None or idle is not None:
        return unauthorized(machine, body, height) or idle or NO_POLICY
    if u.policy_hash != policy.hash:
        return "judged_by_another_policy"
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


def _lost_receipts(network: str, keys: dict[str, str], logs: dict[str, list[dict[str, Any]]],
                   receipts: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Events a gateway signed and its log does not hold: the log was cut, or rewritten."""
    out = {}
    for r in receipts:
        event = r.get("event") if isinstance(r, dict) else None
        if not isinstance(event, dict) or not {"gateway_id", "seq"} <= set(event) or not _count(event["seq"]) \
                or "signature" not in r:
            raise ReconcileError("a receipt is not an event")
        gid = event["gateway_id"]
        if not isinstance(gid, str) or gid not in keys or not verify(keys[gid], network, EVENT_PURPOSE, event, r["signature"]):
            raise ReconcileError("a receipt is not signed by the gateway it names")
        lines, seq = logs.get(gid, []), event["seq"]
        if not 1 <= seq <= len(lines) or hash_value(lines[seq - 1]) != hash_value(r):
            out[(gid, seq, hash_value(r))] = {"gateway_id": gid, "seq": seq, "event_hash": hash_value(r)}
    return [out[k] for k in sorted(out)]

"""The incident report (ADR 0012 §3.2 item 10): what was done for each incident, from the blocks and the
gateways' logs. A pure computation, and nothing is kept in the state for it.

An incident's instructions are the containments, releases and stopped workflows that name it, and the
suspensions, reinstatements and revocations whose ``reason_hash`` is one of its own. A containment that ran
out with nobody lifting it ended without review.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from .canonical import hash_value
from .consensus import Genesis
from .gateway import GatewayPolicy
from .gateway.reconcile import _malformed, _not_its_payload, reconcile, replay
from .incidents import CONTAIN_NODES, INCIDENT_PROPOSALS, RELEASE_NODES, STOP_WORKFLOW
from .nodes import BY_OPERATOR, BY_VALIDATORS, in_force
from .rules import operation_id
from .validators import proposal_id

SUSPEND, REINSTATE, REVOKE = "suspendNode", "reinstateNode", "revokeCapability"
OPERATIONS = (*INCIDENT_PROPOSALS, SUSPEND, REINSTATE, REVOKE)
KEPT_IN = {CONTAIN_NODES: "containments", SUSPEND: "suspensions"}  # what each kind that holds writes to a node
LIFTS = {CONTAIN_NODES: RELEASE_NODES, SUSPEND: REINSTATE}
# How what an instruction imposed ended, or "in_force".
IN_FORCE, RELEASED, REPLACED, RENEWED = "in_force", "released", "replaced", "renewed"
WITHOUT_REVIEW, NODE_EXITED, FINAL = "ended_without_review", "node_exited", "final"
# What became of an instruction itself.
APPLIED, OPEN, EXPIRED, NO_EFFECT, NOT_ON_LEDGER = "applied", "open", "expired", "no_effect", "not_on_ledger"


class _Instruction:
    def __init__(self, operation: str, payload: dict[str, Any], height: int | None) -> None:
        self.operation, self.payload, self.body = operation, payload, payload["body"]
        self.id = operation_id(operation, payload)
        self.recorded_at = height
        self.by = BY_VALIDATORS if operation in (STOP_WORKFLOW, REVOKE) else self.body["authority"]
        self.pid = proposal_id(operation, self.body) if self.by == BY_VALIDATORS else None
        self.approvals: dict[str, int] = {}  # validator key -> height
        self.status, self.applied_at = OPEN, None  # type: ignore[var-annotated]
        self.effects: list[dict[str, Any]] = []
        self.gateways: list[dict[str, Any]] = []

    @property
    def nodes(self) -> list[str]:
        if self.operation in (CONTAIN_NODES, RELEASE_NODES):
            return [n["node_id"] for n in self.body["nodes"]]
        return [self.body["node_id"]] if "node_id" in self.body else []

    def applied(self, height: int) -> None:
        self.status, self.applied_at = APPLIED, height

    def row(self) -> dict[str, Any]:
        named = ("roles", "open_work", "until", "workflow_id", "grant_id", "reason_code", "reason_hash")
        hit = {e["node_id"] for e in self.effects if "node_id" in e}
        return {"id": self.id, "operation": self.operation, "authority": self.by, "operator_id": self.body["operator_id"],
                **{k: self.body[k] for k in named if k in self.body}, "nodes": self.nodes,
                "left_out": sorted(set(self.nodes) - hit) if self.status == APPLIED and self.pid is not None and self.operation in KEPT_IN else [],
                "recorded_at": self.recorded_at,
                "approvals": [{"validator_key": k, "height": h} for k, h in sorted(self.approvals.items())],
                "status": self.status, "applied_at": self.applied_at, "effects": self.effects,
                "gateways": self.gateways}


class _Ledger:
    """What the blocks show of every instruction."""

    def __init__(self) -> None:
        self.all: dict[str, _Instruction] = {}
        self.proposed: dict[str, _Instruction] = {}  # proposal id -> the instruction, while it is open
        self.holding: dict[tuple[str, str, str], dict[str, Any]] = {}  # (operation, node, authority) -> its effect
        self.entries = 0

    def block(self, machine: Any, height: int) -> None:
        new = []
        for entry in machine.entries[self.entries:]:
            operation, payload = entry["entry"]["operation"], entry["entry"]["payload"]
            if operation == "approveValidatorChange":
                prop = self.proposed.get(payload["body"]["proposal_id"])
                if prop is not None:
                    prop.approvals[payload["body"]["validator_key"]] = height
            elif operation in OPERATIONS:
                one = _Instruction(operation, payload, height)
                self.all[one.id] = one
                if one.pid is None:  # an operator's own takes effect when it is recorded
                    one.applied(height)
                    new.append(one)
                else:
                    self.proposed[one.pid] = one
        self.entries = len(machine.entries)
        still = machine.state.validator_proposals
        for pid in sorted(self.proposed):  # the ledger applies those that pass in one block in this order
            if pid not in still:
                one = self.proposed.pop(pid)
                if height < one.body["valid_until"]:
                    one.status = NO_EFFECT  # it passed; what it did, if anything, is read below
                    new.append(one)
                else:
                    one.status = EXPIRED
        for one in new:
            self._impose(machine, one, height)
        self._ends(machine, new, height)

    def _impose(self, machine: Any, one: _Instruction, height: int) -> None:
        state, body = machine.state, one.body
        if one.operation == STOP_WORKFLOW:
            wf = state.workflows.get(body["workflow_id"])
            said = {"height": height, **{k: body[k] for k in ("incident_id", "reason_code", "reason_hash")}}
            if wf is not None and wf.stopped == said:
                one.applied(height)
                one.effects.append({"workflow_id": wf.workflow_id, "from": height, "ended_at": None, "how": FINAL})
        elif one.operation == REVOKE:
            wf = state.workflows.get(body["workflow_id"])
            if wf is not None and body["grant_id"] in wf.authority_revoked and \
                    not any(o.applied_at is not None and o.body.get("grant_id") == body["grant_id"]
                            for o in self.all.values() if o.operation == REVOKE):
                one.applied(height)
                one.effects.append({"grant_id": body["grant_id"], "from": height, "ended_at": None, "how": FINAL})
        elif one.operation in KEPT_IN:
            for node_id in one.nodes:
                kept = getattr(state.nodes[node_id], KEPT_IN[one.operation]).get(one.by)
                said = ("until", "reason_hash", "roles", "open_work", "incident_id", "reason_code")
                if kept is None or not in_force(kept, height) or any(kept[k] != body[k] for k in said if k in body):
                    continue
                version = state.nodes[node_id].operator_version if one.by == BY_OPERATOR \
                    else state.nodes[node_id].validators_version
                key = (one.operation, node_id, one.by)
                held = self.holding.get(key)
                if held is not None:
                    if held["version"] == version:
                        continue  # another instruction with the same words did this, in this block or before
                    same = held["one"].body.get("incident_id", held["one"].body["reason_hash"]) == \
                        body.get("incident_id", body["reason_hash"])
                    self._end(key, height, RENEWED if same else REPLACED)
                one.applied(height)
                effect = {"node_id": node_id, "from": height, "until": kept["until"], "ended_at": None,
                          "how": IN_FORCE}
                one.effects.append(effect)
                self.holding[key] = {"effect": effect, "one": one, "version": version}

    def _end(self, key: tuple[str, str, str], height: int, how: str, **more: Any) -> None:
        self.holding.pop(key)["effect"].update(ended_at=height, how=how, **more)

    def _ends(self, machine: Any, new: list[_Instruction], height: int) -> None:
        for key, held in list(self.holding.items()):
            operation, node_id, authority = key
            rec, effect = machine.state.nodes[node_id], held["effect"]
            kept = getattr(rec, KEPT_IN[operation]).get(authority)
            if kept is not None and in_force(kept, height) and rec.status != "Exited":
                continue
            lift = next((one for one in new if one.operation == LIFTS[operation] and one.by == authority
                         and node_id in one.nodes and one.body.get("incident_id") ==
                         held["one"].body.get("incident_id")), None)
            if lift is not None and rec.status != "Exited" and (kept is None or kept["until"] != effect["until"]):
                lift.applied(height)
                lift.effects.append({"node_id": node_id, "from": height, "ended_at": None, "how": FINAL})
                self._end(key, height, RELEASED, **({"release_code": lift.body["reason_code"]}
                                                    if "reason_code" in lift.body else {}))
            else:
                self._end(key, height, NODE_EXITED if rec.status == "Exited" else WITHOUT_REVIEW)


def incidents(genesis: Genesis, blocks: Iterable[dict[str, Any]], policy: GatewayPolicy | None = None,
              logs: dict[str, list[dict[str, Any]]] | None = None) -> dict[str, Any]:
    """The report. Its arguments are :func:`dgi.gateway.reconcile`'s: a log or a block that does not hold is
    refused as it is there, and each notice carries what reconciliation finds of it."""
    records, logs = list(blocks), logs or {}
    judged = {(n["gateway_id"], n["seq"]): n
              for n in reconcile(genesis, records, policy, logs)["notices"]} if logs else {}
    ledger, top = _Ledger(), 0
    for height, _, machine in replay(genesis, records):
        ledger.block(machine, height)
        top = height
    for gid in sorted(logs):
        _notices(ledger, gid, logs[gid], judged)
    found: dict[str, dict[str, Any]] = {}
    for one in ledger.all.values():
        if one.operation in INCIDENT_PROPOSALS:
            i = found.setdefault(one.body["incident_id"], {"reason_hashes": set(), "instructions": []})
            i["reason_hashes"].add(one.body["reason_hash"])
            i["instructions"].append(one)
    for one in ledger.all.values():  # those that name no incident refer to its record by the same hash
        if one.operation not in INCIDENT_PROPOSALS:
            for i in found.values():
                if one.body["reason_hash"] in i["reason_hashes"]:
                    i["instructions"].append(one)
    report = {"network_id": genesis.chain_id, "height": top, "gateways": sorted(logs),
              "incidents": [_incident(iid, found[iid]) for iid in sorted(found)]}
    return {**report, "report_hash": hash_value(report)}


def _notices(ledger: _Ledger, gid: str, lines: list[dict[str, Any]], judged: dict[tuple[str, int], Any]) -> None:
    for line in lines:
        event = line["event"]
        if event["kind"] != "notice" or _malformed(event) is not None:
            continue
        notice, view = event["body"]["notice"], event["body"]["view"]
        if notice["operation"] not in OPERATIONS or _not_its_payload(notice, view["height"], None) is not None \
                or not isinstance(notice["payload"]["body"].get("reason_hash"), str) \
                or notice["operation"] in INCIDENT_PROPOSALS \
                and not isinstance(notice["payload"]["body"].get("incident_id"), str):
            continue  # reconciliation reports it: it is no instruction of anyone
        one, row = ledger.all.get(notice["id"]), judged[(gid, event["seq"])]
        if one is None:
            if row["outcome"] in ("violation", "disputed"):
                continue  # only the gateway says so
            one = ledger.all[notice["id"]] = _Instruction(notice["operation"], notice["payload"], None)
            one.status = NOT_ON_LEDGER
        one.gateways.append({
            "gateway_id": gid, "seq": event["seq"], "taken_at_height": view["height"], "taken_at_ms": event["body"].get("at"),
            "approved_by": sorted(a["body"]["validator_key"] for a in notice["approvals"])
            if row["outcome"] not in ("violation", "disputed") else [],
            "settled": row["settled"], "settled_at_height": row["settled_at"],
            "finding": row["outcome"], "reason": row["reason"]})


def _incident(incident_id: str, found: dict[str, Any]) -> dict[str, Any]:
    ones = sorted(found["instructions"], key=lambda o: (o.recorded_at is None, o.recorded_at or 0, o.id))
    held = [e for o in ones if o.operation in KEPT_IN for e in o.effects]
    return {"incident_id": incident_id, "reason_hashes": sorted(found["reason_hashes"]),
            "in_force": any(e["how"] == IN_FORCE for e in held),
            "renewals": sum(e["how"] == RENEWED for e in held),
            "ended_without_review": sorted({e["node_id"] for e in held if e["how"] == WITHOUT_REVIEW}),
            "workflows_stopped": sorted(o.body["workflow_id"] for o in ones
                                        if o.operation == STOP_WORKFLOW and o.status == APPLIED),
            "instructions": [o.row() for o in ones]}

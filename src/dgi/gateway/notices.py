"""Notices (ADR 0010 §3 item 7, §10): signed restrictions a gateway enforces before the chain has them.

What the ledger would accept, and when a notice ends. The gateway and reconciliation use the same rules.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..incidents import CONTAIN_NODES, STOP_WORKFLOW, open_work_stopped
from ..keys import verify
from ..nodes import BY_VALIDATORS
from ..rules import RegistryError
from ..validators import latest_power, power_at, proposal_id

if TYPE_CHECKING:  # pragma: no cover
    from ..registry import StateMachine

NOTICES = ("suspendNode", "exitNode", "rotateKey", "revokeCapability", CONTAIN_NODES, STOP_WORKFLOW)
ANSWERED, LAPSED, UNAUTHORIZED = "answered", "lapsed", "unauthorized"


class NoticeRefused(ValueError):
    """The notice restricts nothing: it is not one the ledger would apply now."""


def _active_power(machine: StateMachine, height: int) -> dict[str, int]:
    """Each active validator's power in the block after ``height``."""
    return {k: power_at(r, height + 1) for k, r in machine.state.validators.items() if r["status"] == "active"}


def check_notice(machine: StateMachine, height: int, operation: str, payload: dict[str, Any],
                 approvals: list[Any], notice_ttl: int) -> dict[str, Any]:
    """The notice's target and when it ends, if the ledger would apply it to its state now."""
    body = payload["body"]
    if operation == CONTAIN_NODES and (body.get("authority") != BY_VALIDATORS or body.get("open_work") is not True):
        raise NoticeRefused("a containment that stops no open work has nothing to stop at a gateway")
    collective = operation in ("revokeCapability", STOP_WORKFLOW) or body.get("authority") == BY_VALIDATORS
    open_proposal = None
    if collective:
        open_proposal = machine.state.validator_proposals.get(proposal_id(operation, body))
    if open_proposal is not None:  # its body was checked when the ledger recorded it
        # Its proposer may have replaced its key since (ADR 0019 §3.4).
        if set(payload) != {"body", "operator_signature"} or not any(
                verify(key, machine.network_id, operation, body, payload["operator_signature"]) for key in machine.keys_held(body["operator_id"])):
            raise NoticeRefused("the proposal is not signed by its proposer")
    else:
        result = machine.check(operation, payload, keep=False)
        if not result.applied:
            raise NoticeRefused(result.log)
    if collective:
        held = set() if open_proposal is None else set(open_proposal["approvals"])
        _check_approvals(machine, height, proposal_id(operation, body), held, approvals)
    elif approvals:
        raise NoticeRefused("an operator's own operation takes no approvals")
    return notice_terms(operation, body, height, notice_ttl)


def notice_terms(operation: str, body: dict[str, Any], height: int, notice_ttl: int) -> dict[str, Any]:
    """What a notice taken at ``height`` stops, by whose authority, and when it ends at the latest."""
    if operation == STOP_WORKFLOW:
        return {"target": ["workflow", body["workflow_id"]], "authority": "validators", "version": None,
                "ends_at": body["valid_until"]}
    if operation == CONTAIN_NODES:
        if body["authority"] != BY_VALIDATORS or body["open_work"] is not True:
            raise TypeError("the containment stops nothing at a gateway")
        named = {n["node_id"]: n["version"] for n in body["nodes"]}
        return {"target": ["nodes", named, list(body["roles"])], "authority": "validators", "version": None,
                "ends_at": min(body["valid_until"], body["until"])}
    if operation == "revokeCapability":
        return {"target": ["grant", body["grant_id"]], "authority": "validators", "version": None,
                "ends_at": body["valid_until"]}
    if body.get("authority") == BY_VALIDATORS:
        return {"target": ["node", body["node_id"]], "authority": "validators", "version": body["version"],
                "ends_at": min(body["valid_until"], body["until"])}
    return {"target": ["node", body["node_id"]], "authority": "operator", "version": body["version"],
            "ends_at": height + notice_ttl}


def _check_approvals(machine: StateMachine, height: int, pid: str, held: set[str], approvals: list[Any]) -> None:
    """More than two thirds of the active power, as the ledger counts it (ADR 0007 §34.3 item 4)."""
    active = _active_power(machine, height)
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


def _still_authorized(machine: StateMachine, height: int, notice: dict[str, Any]) -> bool:
    """Would the validators' approvals still carry the proposal in the next block? The set may have changed
    since the gateway took the notice. The approvals' signatures were checked then.

    Only what can't be a passing state of the ledger is asked here. The ledger also refuses a proposal while
    its proposer has another open: that ends, so it doesn't end a notice."""
    body = notice["payload"]["body"]
    proposal = machine.state.validator_proposals.get(proposal_id(notice["operation"], body))
    keys = {a["body"]["validator_key"] for a in notice["approvals"]}
    if proposal is not None:
        keys |= set(proposal["approvals"])
    elif not any(r["operator_id"] == body["operator_id"] and r["status"] == "active" and latest_power(r) > 0
                 for r in machine.state.validators.values()):
        return False  # not on the ledger, and its proposer can no longer propose
    active = _active_power(machine, height)
    return 3 * sum(active.get(k, 0) for k in keys) > 2 * sum(active.values())


def notice_ended(machine: StateMachine, height: int, notice: dict[str, Any]) -> str | None:
    """``answered``: the ledger has moved past what the notice names, so it holds the notice's effect or
    another at its version. ``lapsed``: the ledger can no longer apply it, or has not in time.
    ``unauthorized``: the validators who approved it no longer have the power to. None: it holds."""
    kind, target = notice["target"][:2]
    if kind == "workflow":
        workflow = machine.state.workflows.get(target)
        if workflow is None or workflow.ended_at is not None:  # stopped, or ended before it could be
            return ANSWERED
    elif kind == "nodes":  # until the ledger has moved past every node named
        recs = [(machine.state.nodes[n], v) for n, v in target.items()]
        if not any(rec.validators_version == v and rec.status != "Exited" for rec, v in recs):
            return ANSWERED
    elif kind == "grant":
        workflow = machine.state.workflows.get(notice["payload"]["body"]["workflow_id"])
        if workflow is None or workflow.grant_status.get(target) != "active" or target in workflow.authority_revoked:
            return ANSWERED
    else:
        rec = machine.state.nodes.get(target)
        if rec is None:
            raise RegistryError(f"the ledger no longer knows node {target}")
        version = rec.operator_version if notice["authority"] == "operator" else rec.validators_version
        if version > notice["version"] or rec.status == "Exited":
            return ANSWERED
    if height >= notice["ends_at"]:
        return LAPSED
    if notice["authority"] == "validators" and not _still_authorized(machine, height, notice):
        return UNAUTHORIZED
    return None


def containment_applied(machine: StateMachine, notice: dict[str, Any], height: int) -> bool:
    """Whether the containment that the notice names took effect in block ``height``."""
    body = notice["payload"]["body"]
    said = ("roles", "open_work", "until", "incident_id", "reason_code", "reason_hash")
    held = (machine.state.nodes[n].containments.get(BY_VALIDATORS) for n in notice["target"][1])
    return any(c is not None and c["from"] == height and all(c[k] == body[k] for k in said) for c in held)


def containment_over(machine: StateMachine, notice: dict[str, Any], height: int) -> bool:
    """Whether none of the nodes named is stopped any more in a role named."""
    _, named, roles = notice["target"]
    return not any(open_work_stopped(machine.state.nodes[n], r, height + 1) for n in named for r in roles)

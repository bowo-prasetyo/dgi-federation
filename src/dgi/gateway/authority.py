"""Whether the ledger authorizes a request, by a replica of the state machine (ADR 0010 §3 items 2 to 4).

One rule, read by the gateway when it decides and by reconciliation when it checks that decision, so
the two can't drift apart. Everything here reads committed state and changes nothing.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..keys import KeyPair, verify
from .policy import ACTIONS, CALL_MODEL, READ_ARTIFACT, READABLE

if TYPE_CHECKING:  # pragma: no cover
    from ..registry import StateMachine

REQUEST_PURPOSE = "gatewayRequest"

# Why a request is not authorized. The first group restricts: seen on a stale view, it still holds. The
# second may only mean that the view is old.
NODE_INACTIVE, GRANT_REVOKED, GRANT_OVER = "node_inactive", "grant_revoked", "grant_over"
NOT_THE_SUBJECT, ROLE_NOT_ALLOWED, WRONG_RESOURCE = "not_the_subject", "role_not_allowed", "wrong_resource"
UNKNOWN_GRANT, NOT_RECORDED = "unknown_grant", "not_recorded"
MAY_BE_STALE = frozenset({UNKNOWN_GRANT, NOT_RECORDED})


def build_request(network_id: str, *, gateway_id: str, node_id: str, key: KeyPair, workflow_id: str, grant_id: str,
                  action: str, resource: str, sequence: int, authorization_epoch: int,
                  valid_until: int) -> dict[str, Any]:
    body = {"network_id": network_id, "gateway_id": gateway_id, "node_id": node_id, "workflow_id": workflow_id,
            "grant_id": grant_id, "action": action, "resource": resource, "sequence": sequence,
            "authorization_epoch": authorization_epoch, "valid_until": valid_until}
    return {"body": body, "signature": key.sign(network_id, REQUEST_PURPOSE, body)}


def signed_by_node(machine: StateMachine, request: dict[str, Any]) -> bool:
    """Signed with the key the node holds now, whatever the node's status."""
    body = request["body"]
    rec = machine.state.nodes.get(body["node_id"])
    return rec is not None and verify(rec.public_key, machine.network_id, REQUEST_PURPOSE, body, request["signature"])


def restricted(machine: StateMachine, body: dict[str, Any]) -> str | None:
    """Has an authority stopped the node or its grant, at the committed height? A restriction with an end
    holds until the height of its end is committed (§3 item 4)."""
    if not machine.is_active(body["node_id"]):
        return NODE_INACTIVE
    wf = machine.state.workflows.get(body["workflow_id"])
    if wf is not None and body["grant_id"] in wf.authority_revoked:
        return GRANT_REVOKED
    return None


def unauthorized(machine: StateMachine, body: dict[str, Any], upper: int) -> str | None:
    """Why the ledger does not authorize the request, or None if it does. ``upper``: the highest height the
    chain can have reached; the grant must still be usable in the block after it."""
    reason = restricted(machine, body)
    if reason is not None:
        return reason
    wf = machine.state.workflows.get(body["workflow_id"])
    grant = wf.grants.get(body["grant_id"]) if wf is not None else None
    if wf is None or grant is None:
        return UNKNOWN_GRANT
    if grant["subject"]["node_id"] != body["node_id"]:
        return NOT_THE_SUBJECT
    if wf.grant_status[body["grant_id"]] != "active":
        return GRANT_OVER
    role = grant["capability"]["scope"]["role"]
    # The last height at which a contribution under the grant is recorded: its role's deadline, and never
    # past its expiry (ADR 0004). Work beyond it could not be used.
    last = machine.role_deadline(wf, role, body["node_id"])
    if last is None or upper + 1 > min(last, grant["constraints"]["expires_at"]):
        return GRANT_OVER
    if role not in ACTIONS[body["action"]].roles:
        return ROLE_NOT_ALLOWED
    if body["action"] == CALL_MODEL and body["resource"] != wf.body["task_hash"]:
        return WRONG_RESOURCE
    if body["action"] == READ_ARTIFACT:
        recorded = [h for h in (_contribution(machine, wf, r) for r in READABLE.get(role, ())) if h is not None]
        if not recorded:
            return NOT_RECORDED
        if body["resource"] not in recorded:
            return WRONG_RESOURCE
    return None


def _contribution(machine: StateMachine, wf: Any, role: str) -> str | None:
    """The content hash of what ``role`` contributed to the workflow, once recorded."""
    holder = wf.holder(role)
    if role not in wf.contributed or holder is None:
        return None
    cp_id = machine.state.checkpoints_by_workflow.get(wf.workflow_id, {}).get(f"{role}/{holder['node_id']}")
    return None if cp_id is None else machine.state.checkpoints[cp_id]["artifact"]["content_hash"]

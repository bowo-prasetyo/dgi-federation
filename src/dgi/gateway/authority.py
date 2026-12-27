"""Whether the ledger authorizes a request, by a replica of the state machine (ADR 0010 §3 items 2 to 4).

One rule, read by the gateway when it decides and by reconciliation when it checks that decision, so
the two can't drift apart. Everything here reads committed state and changes nothing.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..incidents import open_work_stopped
from ..keys import KeyPair, verify
from .policy import (
    ACTIONS,
    CALL_MODEL,
    COLLECT_ARTIFACT,
    READ_ARTIFACT,
    READABLE,
    written_under,
)

if TYPE_CHECKING:  # pragma: no cover
    from ..registry import StateMachine

REQUEST_PURPOSE = "gatewayRequest"

# Why a request is not authorized. The first group restricts: seen on a stale view, it still holds. The
# second may only mean that the view is old.
NODE_INACTIVE, GRANT_REVOKED, GRANT_OVER = "node_inactive", "grant_revoked", "grant_over"
NODE_CONTAINED, WORKFLOW_STOPPED = "node_contained", "workflow_stopped"
NOT_THE_SUBJECT, ROLE_NOT_ALLOWED, WRONG_RESOURCE = "not_the_subject", "role_not_allowed", "wrong_resource"
UNKNOWN_GRANT, NOT_RECORDED, ROLE_OPEN = "unknown_grant", "not_recorded", "role_open"
MAY_BE_STALE = frozenset({UNKNOWN_GRANT, NOT_RECORDED, ROLE_OPEN})


def build_request(network_id: str, *, gateway_id: str, node_id: str, key: KeyPair, workflow_id: str, grant_id: str,
                  action: str, resource: str, sequence: int, authorization_epoch: int,
                  valid_until: int) -> dict[str, Any]:
    body = {"network_id": network_id, "gateway_id": gateway_id, "node_id": node_id, "workflow_id": workflow_id,
            "grant_id": grant_id, "action": action, "resource": resource, "sequence": sequence,
            "authorization_epoch": authorization_epoch, "valid_until": valid_until}
    return {"body": body, "signature": key.sign(network_id, REQUEST_PURPOSE, body)}


def requester(requester_id: str) -> str:
    """The name a gateway counts a requester's requests by. No node's id holds a slash."""
    return f"requester/{requester_id}"


def caller(body: dict[str, Any]) -> str:
    """Who asks: a node, or for ``collect_artifact`` the requester that ``node_id`` then names."""
    return requester(body["node_id"]) if body["action"] == COLLECT_ARTIFACT else body["node_id"]


def caller_key(machine: StateMachine, body: dict[str, Any]) -> str | None:
    """The key the caller holds now, whatever a node's status."""
    if body["action"] == COLLECT_ARTIFACT:
        return machine.state.requesters.get(body["node_id"])
    rec = machine.state.nodes.get(body["node_id"])
    return None if rec is None else rec.public_key


def signed_by_caller(machine: StateMachine, request: dict[str, Any]) -> bool:
    body = request["body"]
    key = caller_key(machine, body)
    return key is not None and verify(key, machine.network_id, REQUEST_PURPOSE, body, request["signature"])


def targets(body: dict[str, Any]) -> tuple[list[str], ...]:
    """What a notice can stop, of a request: its workflow, and for a node's its node and its grant. Of a
    containment, see :func:`noticed`."""
    workflow = ["workflow", body["workflow_id"]]
    if body["action"] == COLLECT_ARTIFACT:
        return (workflow,)
    return (["node", body["node_id"]], ["grant", body["grant_id"]], workflow)


def role_of(machine: StateMachine, body: dict[str, Any]) -> str | None:
    """The role of the request's grant, if the ledger has the grant."""
    wf = machine.state.workflows.get(body["workflow_id"])
    grant = wf.grants.get(body["grant_id"]) if wf is not None else None
    return None if grant is None else grant["capability"]["scope"]["role"]


def noticed(machine: StateMachine, target: list[Any], body: dict[str, Any]) -> bool:
    """Does a notice with this target stop the request? A containment's names nodes, each with its version, and
    roles. Once a node's version has moved on, the ledger answers for that node (ADR 0012 §3.2 item 11)."""
    if target[0] != "nodes":
        return target in targets(body)
    rec = machine.state.nodes.get(body["node_id"])
    return body["action"] != COLLECT_ARTIFACT and rec is not None \
        and target[1].get(rec.node_id) == rec.validators_version and role_of(machine, body) in target[2]


def restricted(machine: StateMachine, body: dict[str, Any]) -> str | None:
    """Has an authority stopped the node, its grant, its role or the workflow, at the committed height? A restriction with an end
    holds until the height of its end is committed (§3 item 4)."""
    wf = machine.state.workflows.get(body["workflow_id"])
    if wf is not None and wf.stopped is not None:
        return WORKFLOW_STOPPED  # for its requester too (ADR 0012 §3.2 item 8)
    if body["action"] == COLLECT_ARTIFACT:
        return None  # what a grant's holder recorded before it was stopped stays the requester's to read
    if not machine.is_active(body["node_id"]):
        return NODE_INACTIVE
    if wf is not None and body["grant_id"] in wf.authority_revoked:
        return GRANT_REVOKED
    if open_work_stopped(machine.state.nodes[body["node_id"]], role_of(machine, body), machine.state.height + 1):
        return NODE_CONTAINED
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
    if body["action"] == COLLECT_ARTIFACT:
        return _not_collectable(machine, wf, grant, body)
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
        recorded = [h for h in (contribution(machine, wf, r) for r in READABLE.get(role, ())) if h is not None]
        if not recorded:
            return NOT_RECORDED
        if body["resource"] not in recorded:
            return WRONG_RESOURCE
    return None


def _not_collectable(machine: StateMachine, wf: Any, grant: dict[str, Any], body: dict[str, Any]) -> str | None:
    """Why the workflow's requester may not have the artifact yet, or at all (ADR 0011 §3.2 item 12)."""
    if wf.body["requester_id"] != body["node_id"]:
        return NOT_THE_SUBJECT
    if any(a["role"] not in wf.contributed for a in wf.current):
        return ROLE_OPEN
    role = grant["capability"]["scope"]["role"]
    if written_under(wf, role) != body["grant_id"]:
        return NOT_RECORDED
    return None if contribution(machine, wf, role) == body["resource"] else WRONG_RESOURCE


def contribution(machine: StateMachine, wf: Any, role: str) -> str | None:
    """The content hash of what ``role`` contributed to the workflow, once recorded."""
    holder = wf.holder(role)
    if role not in wf.contributed or holder is None:
        return None
    cp_id = machine.state.checkpoints_by_workflow.get(wf.workflow_id, {}).get(f"{role}/{holder['node_id']}")
    return None if cp_id is None else machine.state.checkpoints[cp_id]["artifact"]["content_hash"]

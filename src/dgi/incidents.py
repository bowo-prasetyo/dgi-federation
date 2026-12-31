"""Incident containment (ADR 0012 §3.2): barring nodes from roles, and stopping a workflow.

``containNodes`` bars 1 to 16 nodes from one or more roles. The validators may do it, by more than two
thirds of the power, until a height, and may also stop the open work in those roles. A node's operator may
do it to its own nodes, for new roles only and until it lifts it. ``releaseNodes`` lifts either sooner.
``stopWorkflow``, by the validators only, ends a workflow whose recorded work can't be trusted.

Each names its incident, a reason code and the hash of the incident record, which is kept off the ledger
(:func:`incident_record`). :class:`IncidentRules` is mixed into :class:`dgi.registry.StateMachine`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from . import schemas
from .beacon import DRAW, POINTS
from .canonical import hash_value
from .keys import KeyPair, verify
from .nodes import (
    AUTHORITIES,
    BY_OPERATOR,
    BY_VALIDATORS,
    _error,
    _int,
    _signed,
    held_between,
    in_force,
)
from .rules import _IDENTIFIER
from .selection import CORROBORATION, ROLES

if TYPE_CHECKING:  # pragma: no cover
    from .registry import RegistryState, WorkflowState
    from .state import NodeRecord

CONTAIN_NODES, RELEASE_NODES, STOP_WORKFLOW = "containNodes", "releaseNodes", "stopWorkflow"
INCIDENT_PROPOSALS = (CONTAIN_NODES, RELEASE_NODES, STOP_WORKFLOW)
CONTAINABLE = (*ROLES, CORROBORATION)
MAX_CONTAINED = 16  # nodes in one operation
# Why an instruction was given. It says what is suspected, not what was found.
REASON_CODES = ("abuse", "compromise", "disclosure", "false_claim", "maintenance", "malfunction", "manipulation",
                "other")
RELEASE_CODES = ("resolved", "superseded", "unfounded")
STOPPED = "stopped"  # the outcome of a workflow stopped by the validators


# -- the incident record, off the ledger ---------------------------------------------------------------

def incident_record(network_id: str, *, incident_id: str, reason_code: str, observed: list[dict[str, str]],
                    evidence: list[str] = ()) -> dict[str, Any]:  # type: ignore[assignment]
    """The record an instruction's ``reason_hash`` is the hash of: what was seen (``what``) and when (``at``,
    an RFC 3339 time in UTC), and the hashes of the evidence."""
    record = {"network_id": network_id, "incident_id": incident_id, "reason_code": reason_code,
              "observed": [dict(o) for o in observed], "evidence": sorted(evidence)}
    schemas.validate("incident_record", record)
    return record


def record_hash(record: dict[str, Any]) -> str:
    schemas.validate("incident_record", record)
    return hash_value(record)


# -- builders --------------------------------------------------------------------------------------------

def _named(nodes: dict[str, int]) -> list[dict[str, Any]]:
    return [{"node_id": n, "version": v} for n, v in sorted(nodes.items())]


def build_contain(network_id: str, *, operator_id: str, operator_key: KeyPair, nodes: dict[str, int],
                  roles: list[str] | tuple[str, ...], incident_id: str, reason_code: str, reason_hash: str,
                  authority: str = BY_OPERATOR, open_work: bool = False, until: int | None = None,
                  valid_until: int | None = None) -> dict[str, Any]:
    """``containNodes``. ``nodes``: node id -> its operator version, or for the validators its validators
    version, which an active validator's operator proposes for."""
    body = {"network_id": network_id, "operator_id": operator_id, "authority": authority, "nodes": _named(nodes),
            "roles": sorted(roles), "open_work": open_work, "until": until, "incident_id": incident_id,
            "reason_code": reason_code, "reason_hash": reason_hash, "valid_until": valid_until}
    return _signed(network_id, CONTAIN_NODES, body, operator_key)


def build_release(network_id: str, *, operator_id: str, operator_key: KeyPair, nodes: dict[str, int],
                  incident_id: str, reason_code: str, reason_hash: str, authority: str = BY_OPERATOR,
                  valid_until: int | None = None) -> dict[str, Any]:
    """``releaseNodes``: lifts the containment that ``authority`` imposed for this incident."""
    body = {"network_id": network_id, "operator_id": operator_id, "authority": authority, "nodes": _named(nodes),
            "incident_id": incident_id, "reason_code": reason_code, "reason_hash": reason_hash,
            "valid_until": valid_until}
    return _signed(network_id, RELEASE_NODES, body, operator_key)


def build_stop(network_id: str, *, operator_id: str, operator_key: KeyPair, workflow_id: str, incident_id: str,
               reason_code: str, reason_hash: str, valid_until: int) -> dict[str, Any]:
    """``stopWorkflow``: proposed by an active validator's operator."""
    body = {"network_id": network_id, "operator_id": operator_id, "workflow_id": workflow_id,
            "incident_id": incident_id, "reason_code": reason_code, "reason_hash": reason_hash,
            "valid_until": valid_until}
    return _signed(network_id, STOP_WORKFLOW, body, operator_key)


# -- reading ----------------------------------------------------------------------------------------------

def barred_from(rec: NodeRecord, authority: str, height: int) -> tuple[str, ...]:
    """The roles that ``authority`` keeps the node out of, for new work, at ``height``."""
    c = rec.containments.get(authority)
    return tuple(c["roles"]) if c is not None and in_force(c, height) else ()


def open_work_stopped(rec: NodeRecord, role: str | None, height: int) -> bool:
    """Do the validators stop the node's open work in ``role`` at ``height``?"""
    return work_stopped_between(rec, role, height, height)


def work_stopped_between(rec: NodeRecord, role: str | None, first: int, last: int) -> bool:
    """Did they at a height from ``first`` to ``last``, of a turn that is still open?"""
    c = rec.containments.get(BY_VALIDATORS)
    if c is None or role not in c["stopped"]:
        return False
    return held_between([*c.get("earlier", {}).get(role, ()), c["stopped"][role]], first, last)


class IncidentRules:
    """The operations of an incident (mixed into the state machine)."""

    state: RegistryState
    network_id: str
    touched: dict[str, set]

    def barred_by_validators(self, pool: list[dict[str, Any]]) -> dict[str, tuple[str, ...]]:
        """Of a frozen pool: node -> the roles no draw gives it now, by the validators' word. What its operator
        said is in the pool, as it was when the pool was frozen (ADR 0012 §3.2 item 6)."""
        h = self._exec_height()  # type: ignore[attr-defined]
        found = ((e["node_id"], barred_from(self.state.nodes[e["node_id"]], BY_VALIDATORS, h)) for e in pool)
        return {node_id: roles for node_id, roles in found if roles}

    @staticmethod
    def still_running(wf: WorkflowState) -> None:
        if wf.stopped is not None:
            raise _error(f"workflow {wf.workflow_id} was stopped by the validators at height {wf.stopped['height']} "
                         f"for incident {wf.stopped['incident_id']} (ADR 0012 §3.2 item 8)")

    # -- checks ------------------------------------------------------------------------------------------
    def _incident(self, body: dict[str, Any], codes: tuple[str, ...]) -> None:
        if not isinstance(body["incident_id"], str) or not _IDENTIFIER.match(body["incident_id"]):
            raise _error("incident_id is an identifier")
        if not isinstance(body["reason_code"], str) or body["reason_code"] not in codes:
            raise _error(f"reason_code is one of {codes}")
        self._reason(body["reason_hash"])  # type: ignore[attr-defined]

    def _named_nodes(self, body: dict[str, Any]) -> dict[str, int]:
        nodes = body["nodes"]
        if not isinstance(nodes, list) or not 1 <= len(nodes) <= MAX_CONTAINED or not all(
                isinstance(n, dict) and set(n) == {"node_id", "version"} and isinstance(n["node_id"], str)
                and _int(n["version"]) for n in nodes):
            raise _error(f"nodes lists 1 to {MAX_CONTAINED} nodes, each with its version")
        ids = [n["node_id"] for n in nodes]
        if ids != sorted(set(ids)):
            raise _error("nodes are in order, each named once")
        for n in nodes:
            rec = self.state.nodes.get(n["node_id"])
            if rec is None:
                raise _error(f"unknown node {n['node_id']}")
        return {n["node_id"]: n["version"] for n in nodes}

    def _authority_signed(self, body: dict[str, Any], payload: dict[str, Any], purpose: str) -> None:
        """The validators' proposer, or the operator of every node named, signed."""
        if body["authority"] == BY_VALIDATORS:
            self._validators_operator(body, payload, purpose)  # type: ignore[attr-defined]
            return
        if body["authority"] != BY_OPERATOR:
            raise _error(f"authority is one of {AUTHORITIES}")
        for n in body["nodes"]:
            rec = self.state.nodes[n["node_id"]]
            if rec.operator_id != body["operator_id"]:
                raise _error(f"node {rec.node_id} is operator {rec.operator_id}'s: an operator contains only its own "
                             "nodes (ADR 0012 §3.2 item 6)")
        if not verify(self.signing_key(body["operator_id"]), self.network_id, purpose, body,  # type: ignore[attr-defined]
                      payload["operator_signature"]):
            raise _error("invalid operator signature")

    def _own_versions(self, nodes: dict[str, int]) -> list[NodeRecord]:
        """An operator's own nodes: all of them as it says, since nothing comes between."""
        out = []
        for node_id, version in nodes.items():
            rec = self.state.nodes[node_id]
            if rec.status == "Exited":
                raise _error(f"node {node_id} has exited")
            self._version(version, rec.operator_version, "operator")  # type: ignore[attr-defined]
            out.append(rec)
        return out

    def _as_named(self, nodes: dict[str, int]) -> list[NodeRecord]:
        """Of the nodes the validators name, those still as named: another is left out, and the rest go on
        (ADR 0012 §3.2 item 11). So one operator's exit doesn't spare the others."""
        recs = [(self.state.nodes[n], v) for n, v in nodes.items()]
        return [rec for rec, v in recs if rec.status != "Exited" and rec.validators_version == v]

    def _proposal(self, operation: str, body: dict[str, Any], record: dict[str, Any]) -> Any:
        self._valid_until(body["valid_until"])  # type: ignore[attr-defined]
        self._one_open(body["operator_id"])  # type: ignore[attr-defined]
        return self._open_proposal(operation, body, {  # type: ignore[attr-defined]
            "kind": operation, "last_change": None, **record,
            **{k: body[k] for k in ("incident_id", "reason_code", "reason_hash")}})

    # -- the operations -----------------------------------------------------------------------------------
    def _validate_contain(self, payload: Any):
        body = self._node_body(payload, {"network_id", "operator_id", "authority", "nodes",  # type: ignore[attr-defined]
                                         "roles", "open_work", "until", "incident_id", "reason_code", "reason_hash",
                                         "valid_until"}, {"operator_signature"}, "containment")
        self._incident(body, REASON_CODES)
        roles = body["roles"]
        if not isinstance(roles, list) or not roles or not all(isinstance(r, str) and r in CONTAINABLE for r in roles) \
                or roles != sorted(set(roles)):
            raise _error(f"roles are one or more of {CONTAINABLE}, in order, each once")
        if not isinstance(body["open_work"], bool):
            raise _error("open_work is true or false")
        nodes = self._named_nodes(body)
        self._authority_signed(body, payload, CONTAIN_NODES)
        if body["authority"] == BY_OPERATOR:
            if body["open_work"]:
                raise _error("an operator's containment stops no open work: for that it suspends the node "
                             "(ADR 0012 §3.2 item 6)")
            if body["until"] is not None or body["valid_until"] is not None:
                raise _error("an operator's containment holds until it lifts it and needs no approval: until and "
                             "valid_until are null")
            recs = self._own_versions(nodes)

            def commit() -> None:
                for rec in recs:
                    rec.containments[BY_OPERATOR] = {
                        "roles": roles, "open_work": False, "from": self._exec_height(),  # type: ignore[attr-defined]
                        "until": None, **{k: body[k] for k in ("incident_id", "reason_code", "reason_hash")}}
                    rec.operator_version += 1
                    self._change_node(rec)  # type: ignore[attr-defined]
            return commit
        h = self._exec_height()  # type: ignore[attr-defined]
        most = self.params.node_suspension_max  # type: ignore[attr-defined]
        if not _int(body["until"]) or not h < body["until"] <= h + most:
            raise _error(f"until must be above the height {h} and at most node_suspension_max ({most}) ahead "
                         "(ADR 0012 §3.2 item 5)")
        if not self._as_named(nodes):
            raise _error("every node named has exited or changed since: the operation is for its validators version then")
        return self._proposal(CONTAIN_NODES, body, {
            "subject": f"incident:{body['incident_id']}", "nodes": nodes, "roles": roles,
            "open_work": body["open_work"], "until": body["until"]})

    def _validate_release(self, payload: Any):
        body = self._node_body(payload, {"network_id", "operator_id", "authority", "nodes",  # type: ignore[attr-defined]
                                         "incident_id", "reason_code", "reason_hash", "valid_until"},
                               {"operator_signature"}, "release")
        self._incident(body, RELEASE_CODES)
        nodes = self._named_nodes(body)
        self._authority_signed(body, payload, RELEASE_NODES)
        h, incident = self._exec_height(), body["incident_id"]  # type: ignore[attr-defined]
        if body["authority"] == BY_OPERATOR:
            if body["valid_until"] is not None:
                raise _error("an operator's release needs no approval: valid_until is null")
            recs = self._own_versions(nodes)
            for rec in recs:
                if not self._held_for(rec, BY_OPERATOR, incident, h):
                    raise _error(f"node {rec.node_id} is not contained by its operator for incident {incident}")

            def commit() -> None:
                for rec in recs:
                    del rec.containments[BY_OPERATOR]
                    rec.operator_version += 1
                    self._change_node(rec)  # type: ignore[attr-defined]
            return commit
        if not any(self._held_for(rec, BY_VALIDATORS, incident, h) for rec in self._as_named(nodes)):
            raise _error(f"no node named is contained by the validators for incident {incident}, at its version")
        return self._proposal(RELEASE_NODES, body, {"subject": f"incident:{incident}", "nodes": nodes})

    def _validate_stop(self, payload: Any):
        body = self._node_body(payload, {"network_id", "operator_id", "workflow_id",  # type: ignore[attr-defined]
                                         "incident_id", "reason_code", "reason_hash", "valid_until"},
                               {"operator_signature"}, "workflow stop")
        self._incident(body, REASON_CODES)
        self._validators_operator(body, payload, STOP_WORKFLOW)  # type: ignore[attr-defined]
        wf = self.state.workflows.get(body["workflow_id"]) if isinstance(body["workflow_id"], str) else None
        if wf is None:
            raise _error(f"unknown workflow {body['workflow_id']}")
        self.still_running(wf)
        if wf.ended_at is not None:
            raise _error(f"workflow {wf.workflow_id} ended at height {wf.ended_at}: what has ended can't be stopped "
                         "(ADR 0012 §3.2 item 8)")
        return self._proposal(STOP_WORKFLOW, body, {"subject": f"workflow:{wf.workflow_id}",
                                                    "workflow_id": wf.workflow_id})

    # -- approved proposals ----------------------------------------------------------------------------------
    @staticmethod
    def _held_for(rec: NodeRecord, authority: str, incident_id: str, height: int) -> bool:
        c = rec.containments.get(authority)
        return c is not None and in_force(c, height) and c["incident_id"] == incident_id

    def _apply_incident_proposal(self, prop: dict[str, Any], height: int) -> None:
        if prop["kind"] == STOP_WORKFLOW:
            wf = self.state.workflows.get(prop["workflow_id"])
            # One that ends in this very block, by its synthesis say, has ended.
            if wf is not None and wf.ended_at is None and wf.workflow_id not in self._ending:  # type: ignore[attr-defined]
                self._stop(wf, prop, height)
            return
        for rec in self._as_named(prop["nodes"]):
            if prop["kind"] == RELEASE_NODES:
                if not self._held_for(rec, BY_VALIDATORS, prop["incident_id"], height):
                    continue
                c = rec.containments[BY_VALIDATORS]
                rec.containments[BY_VALIDATORS] = {**c, "until": height, "stopped": _ended(c, height)}
            else:
                if prop["until"] <= height:
                    return
                self._contain(rec, prop, height)
            rec.validators_version += 1
            self._change_node(rec)  # type: ignore[attr-defined]

    def _contain(self, rec: NodeRecord, prop: dict[str, Any], height: int) -> None:
        """A newer containment replaces the last. When each role's open work was last stopped is kept after it,
        and so are the times before that a turn still open may need: no silence in them counts against the node
        (ADR 0012 §3.1 item 3, §13)."""
        last = rec.containments.get(BY_VALIDATORS, {"stopped": {}})
        stopped, earlier = _ended(last, height), {r: list(spans) for r, spans in last.get("earlier", {}).items()}
        for role in prop["roles"] if prop["open_work"] else ():
            held = last["stopped"].get(role)
            if held is not None and held[1] <= height:
                earlier.setdefault(role, []).append(held)
            stopped[role] = [held[0] if held is not None and held[1] > height else height, prop["until"]]
        earlier = {r: kept for r, spans in earlier.items() if (kept := self._still_needed(rec.node_id, spans))}  # type: ignore[attr-defined]
        rec.containments[BY_VALIDATORS] = {
            "from": height, "stopped": stopped, **({"earlier": earlier} if earlier else {}),
            **{k: prop[k] for k in ("roles", "open_work", "until", "incident_id", "reason_code", "reason_hash")}}

    def _stop(self, wf: WorkflowState, prop: dict[str, Any], height: int) -> None:
        """End a workflow with no status. Nobody owes it anything more, so nothing about it is counted from here
        on: no answer, reveal, claim or synthesis. What was counted stays (ADR 0012 §3.2 item 8)."""
        state, wid, cr = self.state, wf.workflow_id, wf.checks
        wf.stopped = {"height": height, **{k: prop[k] for k in ("incident_id", "reason_code", "reason_hash")}}
        wf.outcome = STOPPED
        state.unclosed.pop(wid, None)
        state.answer_pending.pop(wid, None)
        self._attested.discard(wid)  # type: ignore[attr-defined]
        if wf.claim is not None and wf.claim["outcome"] is None:
            wf.claim["outcome"] = STOPPED
        if cr is not None and cr["reveal_deadline"] is not None and cr["revealed"] is None:
            self._unschedule(cr["reveal_deadline"], "reveal", wid)  # type: ignore[attr-defined]
        if self.beacon is not None:  # type: ignore[attr-defined]
            for use in (DRAW, POINTS):
                self.release_use(use, wid)  # type: ignore[attr-defined]
        self._ending[wid] = False  # type: ignore[attr-defined]  # its grants close, at the end of this block
        self.touched["workflows"].add(wid)
        self.state.authorization_epoch += 1

    def _incident_handlers(self) -> dict[str, Any]:
        return {CONTAIN_NODES: self._validate_contain, RELEASE_NODES: self._validate_release,
                STOP_WORKFLOW: self._validate_stop}


def _ended(containment: dict[str, Any], height: int) -> dict[str, list[int]]:
    return {role: [a, min(b, height)] for role, (a, b) in containment["stopped"].items()}

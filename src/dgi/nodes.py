"""The node lifecycle (ADR 0007 Amendment 19, §36).

A node is ``Registered``, ``Active`` or ``Exited`` in its record, and ``Suspended`` while it is
Active and a suspension is in force (§36.3 items 1 and 4). Its operator may rotate its key, suspend
it and lift that suspension, and make it exit, with one signed operation each. The validators may
suspend it until a height, lift their suspension sooner, or revoke one of its role grants, by a
proposal that validators with more than two thirds of the power approve (Amendment 17's approval,
§34.3 item 4).

A suspension by the validators ends by itself at its ``until``: a node's status is read against the
height, so nothing is processed at the end of a block for it.

:class:`NodeRules` is mixed into :class:`dgi.registry.StateMachine`, as
:class:`dgi.validators.ValidatorRules` is: its methods read and write ``self.state`` and follow the
state machine's rules (a handler validates and returns the change; nothing is changed by a refusal).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from . import schemas
from .canonical import hash_value
from .keys import KeyPair, decode_public_key, verify
from .provenance import provenance_differences
from .rules import RegistryError
from .state import NodeRecord

if TYPE_CHECKING:  # pragma: no cover
    from .registry import RegistryState, WorkflowState

# Who imposed a suspension (§36.3 item 4).
BY_OPERATOR, BY_VALIDATORS = "operator", "validators"
AUTHORITIES = (BY_OPERATOR, BY_VALIDATORS)
# Proposal kinds, in the validators' proposals (§36.3 item 2).
SUSPEND_NODE, REINSTATE_NODE, REVOKE_GRANT = "suspendNode", "reinstateNode", "revokeCapability"
NODE_PROPOSALS = (SUSPEND_NODE, REINSTATE_NODE, REVOKE_GRANT)
# The withdrawal reasons a ledger signs once a node or a grant can no longer be used (§36.3 items 4 to 6).
LEDGER_REASONS = ("suspended", "exited", "revoked", "contained")
# \Z, not $: in Python, $ also matches before a final newline (ADR 0007 §42).
_HASH = re.compile(r"^sha256:[0-9a-f]{64}\Z")


def _error(message: str) -> Exception:
    from .registry import RegistryError

    return RegistryError(message)


def _int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


# -- builders ---------------------------------------------------------------------------------------

def _signed(network_id: str, purpose: str, body: dict[str, Any], operator_key: KeyPair,
            new_key: KeyPair | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"body": body, "operator_signature": operator_key.sign(network_id, purpose, body)}
    if new_key is not None:
        out["new_key_signature"] = new_key.sign(network_id, f"{purpose}/proof-of-possession", body)
    return out


def build_rotate_key(network_id: str, *, node_id: str, operator_id: str, operator_key: KeyPair, new_key: KeyPair,
                     version: int) -> dict[str, Any]:
    """``rotateKey``: the node's operator replaces its key, with the new key's proof of possession."""
    body = {"network_id": network_id, "node_id": node_id, "operator_id": operator_id, "new_key": new_key.public,
            "version": version}
    return _signed(network_id, "rotateKey", body, operator_key, new_key)


def build_suspend(network_id: str, *, node_id: str, operator_id: str, operator_key: KeyPair, reason_hash: str,
                  version: int, authority: str = BY_OPERATOR, until: int | None = None,
                  valid_until: int | None = None) -> dict[str, Any]:
    """``suspendNode``: by the node's operator (``version`` is the node's operator version), or proposed
    by an active validator's operator (``version`` is the node's validators version) until ``until``."""
    body = {"network_id": network_id, "node_id": node_id, "operator_id": operator_id, "authority": authority,
            "reason_hash": reason_hash, "version": version, "until": until, "valid_until": valid_until}
    return _signed(network_id, "suspendNode", body, operator_key)


def build_reinstate(network_id: str, *, node_id: str, operator_id: str, operator_key: KeyPair, reason_hash: str,
                    version: int, authority: str = BY_OPERATOR, valid_until: int | None = None) -> dict[str, Any]:
    """``reinstateNode``: lifts the suspension its ``authority`` imposed."""
    body = {"network_id": network_id, "node_id": node_id, "operator_id": operator_id, "authority": authority,
            "reason_hash": reason_hash, "version": version, "valid_until": valid_until}
    return _signed(network_id, "reinstateNode", body, operator_key)


def build_revoke(network_id: str, *, operator_id: str, operator_key: KeyPair, workflow_id: str, grant_id: str,
                 reason_hash: str, valid_until: int) -> dict[str, Any]:
    """``revokeCapability``: proposed by an active validator's operator; revokes one role grant."""
    body = {"network_id": network_id, "operator_id": operator_id, "workflow_id": workflow_id, "grant_id": grant_id,
            "reason_hash": reason_hash, "valid_until": valid_until}
    return _signed(network_id, "revokeCapability", body, operator_key)


def build_exit_node(network_id: str, *, node_id: str, operator_id: str, operator_key: KeyPair,
                    version: int) -> dict[str, Any]:
    """``exitNode``: voluntary, signed by the node's operator only."""
    body = {"network_id": network_id, "node_id": node_id, "operator_id": operator_id, "version": version}
    return _signed(network_id, "exitNode", body, operator_key)


# -- status -------------------------------------------------------------------------------------------

def in_force(suspension: dict[str, Any], height: int) -> bool:
    """A suspension by the operator holds until it is lifted; one by the validators, until its
    ``until`` (§36.3 item 4)."""
    return suspension["until"] is None or height < suspension["until"]


def held_between(spans: list[list[int]], first: int, last: int) -> bool:
    """Did one of ``spans``, each [from, until], hold at a height from ``first`` to ``last``?"""
    return any(a <= last and b > first for a, b in spans)


def node_status(rec: NodeRecord, height: int) -> str:
    """``Registered``, ``Active``, ``Suspended`` or ``Exited``, at ``height``."""
    if rec.status == "Active" and any(in_force(s, height) for s in rec.suspensions.values()):
        return "Suspended"
    return rec.status


class NodeRules:
    """The node lifecycle operations (mixed into the state machine)."""

    state: RegistryState
    network_id: str
    touched: dict[str, set]

    # -- reading ----------------------------------------------------------------------------
    def node_status(self, node_id: str, height: int | None = None) -> str | None:
        rec = self.state.nodes.get(node_id)
        if rec is None:
            return None
        status = node_status(rec, self._exec_height() if height is None else height)  # type: ignore[attr-defined]
        # One whose operator has left the network does nothing until it is back (ADR 0017 §3.1 item 1).
        return "Suspended" if status == "Active" and self.is_away(rec.operator_id) else status  # type: ignore[attr-defined]

    def stopped_nodes(self, pool: list[dict[str, Any]]) -> frozenset[str]:
        """The nodes of a frozen pool that no draw takes: those the validators suspend at the executing height.
        Each was Active when the pool was frozen, so what its operator did to it since, a suspension or an exit,
        came when the draw's randomness may have been known. It changes no draw: the node is drawn, and its role
        moves on (ADR 0012 §3.1 item 2, amending ADR 0007 §36.3 item 7)."""
        h = self._exec_height()  # type: ignore[attr-defined]
        return frozenset(e["node_id"] for e in pool
                         if (s := self.state.nodes[e["node_id"]].suspensions.get(BY_VALIDATORS)) and in_force(s, h))

    def stopped_by_validators(self, node_id: str, first: int, last: int) -> bool:
        """Did a suspension by the validators hold at a height from ``first`` to ``last``, a turn of the node's that
        is still open?"""
        s = self.state.nodes[node_id].suspensions.get(BY_VALIDATORS)
        return s is not None and held_between([*s.get("earlier", ()), [s["from"], s["until"]]], first, last)

    def _still_needed(self, node_id: str, spans: list[list[int]]) -> list[list[int]]:
        """Of the times the validators stopped a node, those that an open turn of its may have touched: all but the
        ones over when the oldest grant it still holds was issued. A grant past its expiry counts too, since its
        missed deadline can still be recorded, so this doesn't read ``open_grants``."""
        since = min((g["constraints"]["valid_from"] for wf in self.state.workflows.values() if wf.ended_at is None
                     for gid, g in wf.grants.items()
                     if g["subject"]["node_id"] == node_id and wf.grant_status[gid] == "active"), default=None)
        return [] if since is None else [s for s in spans if s[1] > since]

    # -- checks shared by the operations ----------------------------------------------------
    def _node_body(self, payload: Any, keys: set[str], sigs: set[str], what: str) -> dict[str, Any]:
        body = payload.get("body") if isinstance(payload, dict) else None
        if not isinstance(body, dict) or set(payload) != {"body"} | sigs or set(body) != keys:
            raise _error(f"malformed {what}")
        if body["network_id"] != self.network_id:
            raise _error(f"{what} for a different network")
        return body

    def _operator_of_node(self, body: dict[str, Any], payload: dict[str, Any], purpose: str) -> NodeRecord:
        """The node, if the body's operator runs it and signed."""
        rec = self.state.nodes.get(body["node_id"]) if isinstance(body["node_id"], str) else None
        if rec is None:
            raise _error(f"unknown node {body['node_id']}")
        if body["operator_id"] != rec.operator_id:
            raise _error(f"node {rec.node_id} is operator {rec.operator_id}'s; only its operator signs this "
                         "(ADR 0007 §36.3 item 2)")
        if not verify(self.signing_key(rec.operator_id), self.network_id, purpose, body,  # type: ignore[attr-defined]
                      payload["operator_signature"]):
            raise _error("invalid operator signature")
        return rec

    def _validators_operator(self, body: dict[str, Any], payload: dict[str, Any], purpose: str) -> str:
        """The proposer: an active validator's operator, who signed."""
        if not self.state.validators:
            raise _error("the genesis names no validator operators: there is no one to approve "
                         "(ADR 0007 §34.3 item 1)")
        op = body["operator_id"]
        key = self.signing_key(op) if isinstance(op, str) else None  # type: ignore[attr-defined]
        if key is None or not verify(key, self.network_id, purpose, body, payload["operator_signature"]):
            raise _error("invalid operator signature")
        if not self._has_active_validator(op):  # type: ignore[attr-defined]
            raise _error(f"operator {op} runs no active validator: only an active validator's operator proposes "
                         "(ADR 0007 §36.3 item 2)")
        return op

    @staticmethod
    def _reason(value: Any) -> None:
        if not (isinstance(value, str) and _HASH.match(value)):
            raise _error("reason_hash is the sha256 hash of the incident record, kept off the ledger "
                         "(ADR 0007 §36.3 item 2)")

    @staticmethod
    def _version(value: Any, expected: int, which: str) -> None:
        if not _int(value) or value != expected:
            raise _error(f"the node's {which} version is {expected}, not {value}: the operation is for its state then")

    def _node_proposal(self, operation: str, body: dict[str, Any], record: dict[str, Any]) -> Any:
        self._valid_until(body["valid_until"])  # type: ignore[attr-defined]
        self._one_open(body["operator_id"])  # type: ignore[attr-defined]
        return self._open_proposal(operation, body, record)  # type: ignore[attr-defined]

    def _change_node(self, rec: NodeRecord) -> None:
        """Log an in-place change of a node record for the app hash, and raise the epoch."""
        self.touched["nodes"].add(rec.node_id)
        self.state.authorization_epoch += 1

    def not_a_node_key(self, *keys: str) -> None:
        """A key a node has held is used for nothing else, ever (§36.3 item 1)."""
        for key in keys:
            if key in self.state.node_keys:
                raise _error("this key has been a node's key: it is used for nothing else (ADR 0007 §36.3 item 1)")
        self.not_a_former_key(*keys)  # type: ignore[attr-defined]
        self.not_a_gateway_key(*keys)  # type: ignore[attr-defined]

    def node_key_free(self, key: str) -> None:
        """A key never used by a node, and no operator, validator, checker, requester or supplier key
        (§36.3 item 1)."""
        s = self.state
        if key in s.node_keys:
            raise _error("this key has been a node's key: a node key is never used again (ADR 0007 §36.3 item 1)")
        self.not_a_former_key(key)  # type: ignore[attr-defined]
        others = set(s.operators.values()) | set(s.requesters.values()) | set(s.suppliers.values())
        others |= {c["public_key"] for c in s.checkers.values()}
        if key in others:
            raise _error("a node key must not be an operator, checker, requester or supplier key "
                         "(ADR 0007 §36.3 item 1)")
        self._not_a_validator_key(key)  # type: ignore[attr-defined]
        self.not_a_gateway_key(key)  # type: ignore[attr-defined]

    # -- the operations ---------------------------------------------------------------------------
    def _validate_rotate_key(self, payload: Any):
        body = self._node_body(payload, {"network_id", "node_id", "operator_id", "new_key", "version"},
                               {"operator_signature", "new_key_signature"}, "key rotation")
        rec = self._operator_of_node(body, payload, "rotateKey")
        self._version(body["version"], rec.operator_version, "operator")
        if rec.status == "Exited":
            raise _error(f"node {rec.node_id} has exited")
        key = body["new_key"]
        try:
            decode_public_key(key) if isinstance(key, str) else None
        except ValueError:
            key = None
        if not isinstance(key, str):
            raise _error("new_key is an Ed25519 public key")
        self.node_key_free(key)
        if not verify(key, self.network_id, "rotateKey/proof-of-possession", body, payload["new_key_signature"]):
            raise _error("invalid proof of possession of the new key")

        def commit() -> None:
            h = self._exec_height()  # type: ignore[attr-defined]
            rec.public_key = key
            rec.key_history.append([h, key])
            rec.operator_version += 1
            self.state.node_keys[key] = rec.node_id
            self._change_node(rec)
        return commit

    def _validate_suspend(self, payload: Any):
        body = self._node_body(payload, {"network_id", "node_id", "operator_id", "authority", "reason_hash", "version",
                                         "until", "valid_until"}, {"operator_signature"}, "suspension")
        self._reason(body["reason_hash"])
        rec = self.state.nodes.get(body["node_id"]) if isinstance(body["node_id"], str) else None
        if rec is None:
            raise _error(f"unknown node {body['node_id']}")
        if rec.status != "Active":
            raise _error(f"node {rec.node_id} is {rec.status}: only an Active node is suspended (ADR 0007 §36.3 item 1)")
        if body["authority"] == BY_OPERATOR:
            if body["until"] is not None or body["valid_until"] is not None:
                raise _error("an operator's suspension has no until and needs no approval: both are null")
            self._operator_of_node(body, payload, "suspendNode")
            self._version(body["version"], rec.operator_version, "operator")
            if BY_OPERATOR in rec.suspensions:
                raise _error(f"node {rec.node_id} is already suspended by its operator")

            def commit() -> None:
                rec.suspensions[BY_OPERATOR] = {"reason_hash": body["reason_hash"],
                                                "from": self._exec_height(),  # type: ignore[attr-defined]
                                                "until": None}
                rec.operator_version += 1
                self._change_node(rec)
            return commit
        if body["authority"] != BY_VALIDATORS:
            raise _error(f"authority is one of {AUTHORITIES}")
        self._validators_operator(body, payload, "suspendNode")
        self._version(body["version"], rec.validators_version, "validators")
        h = self._exec_height()  # type: ignore[attr-defined]
        most = self.params.node_suspension_max  # type: ignore[attr-defined]
        if not _int(body["until"]) or not h < body["until"] <= h + most:
            raise _error(f"until must be above the height {h} and at most node_suspension_max ({most}) ahead "
                         "(ADR 0007 §36.3 item 4)")
        return self._node_proposal("suspendNode", body, {
            "kind": SUSPEND_NODE, "subject": f"node:{rec.node_id}", "node_id": rec.node_id, "until": body["until"],
            "reason_hash": body["reason_hash"], "version": body["version"], "last_change": None})

    def _validate_reinstate(self, payload: Any):
        body = self._node_body(payload, {"network_id", "node_id", "operator_id", "authority", "reason_hash", "version",
                                         "valid_until"}, {"operator_signature"}, "reinstatement")
        self._reason(body["reason_hash"])
        rec = self.state.nodes.get(body["node_id"]) if isinstance(body["node_id"], str) else None
        if rec is None:
            raise _error(f"unknown node {body['node_id']}")
        if rec.status != "Active":
            raise _error(f"node {rec.node_id} is {rec.status}")
        if body["authority"] == BY_OPERATOR:
            if body["valid_until"] is not None:
                raise _error("an operator's reinstatement needs no approval: valid_until is null")
            self._operator_of_node(body, payload, "reinstateNode")
            self._version(body["version"], rec.operator_version, "operator")
            if BY_OPERATOR not in rec.suspensions:
                raise _error(f"node {rec.node_id} is not suspended by its operator: an operator lifts only its own "
                             "suspension (ADR 0007 §36.3 item 4)")

            def commit() -> None:
                del rec.suspensions[BY_OPERATOR]
                rec.operator_version += 1
                self._change_node(rec)
            return commit
        if body["authority"] != BY_VALIDATORS:
            raise _error(f"authority is one of {AUTHORITIES}")
        self._validators_operator(body, payload, "reinstateNode")
        self._version(body["version"], rec.validators_version, "validators")
        s = rec.suspensions.get(BY_VALIDATORS)
        if s is None or not in_force(s, self._exec_height()):  # type: ignore[attr-defined]
            raise _error(f"node {rec.node_id} is not suspended by the validators")
        return self._node_proposal("reinstateNode", body, {
            "kind": REINSTATE_NODE, "subject": f"node:{rec.node_id}", "node_id": rec.node_id,
            "reason_hash": body["reason_hash"], "version": body["version"], "last_change": None})

    def _validate_revoke(self, payload: Any):
        body = self._node_body(payload, {"network_id", "operator_id", "workflow_id", "grant_id", "reason_hash",
                                         "valid_until"}, {"operator_signature"}, "revocation")
        self._reason(body["reason_hash"])
        self._validators_operator(body, payload, "revokeCapability")
        wf = self.state.workflows.get(body["workflow_id"]) if isinstance(body["workflow_id"], str) else None
        if wf is None:
            raise _error(f"unknown workflow {body['workflow_id']}")
        gid = body["grant_id"]
        if not isinstance(gid, str) or wf.grant_status.get(gid) != "active":
            raise _error(f"grant {gid} is not an active grant of workflow {wf.workflow_id}")
        if gid in wf.authority_revoked:
            raise _error(f"grant {gid} is already revoked")
        return self._node_proposal("revokeCapability", body, {
            "kind": REVOKE_GRANT, "subject": f"grant:{gid}", "workflow_id": wf.workflow_id, "grant_id": gid,
            "reason_hash": body["reason_hash"], "last_change": None})

    def _validate_exit_node(self, payload: Any):
        body = self._node_body(payload, {"network_id", "node_id", "operator_id", "version"}, {"operator_signature"},
                               "node exit")
        rec = self._operator_of_node(body, payload, "exitNode")
        self._version(body["version"], rec.operator_version, "operator")
        if rec.status == "Exited":
            raise _error(f"node {rec.node_id} has exited")

        def commit() -> None:  # accepted whatever its suspensions: no one can be made to stay (§36.3 item 6)
            self._exit_node(rec, self._exec_height())  # type: ignore[attr-defined]
        return commit

    def _exit_node(self, rec: NodeRecord, h: int) -> None:
        rec.status, rec.exited_at = "Exited", h
        # Those in force say how it left; the validators' last one, what it can't be blamed for (ADR 0012).
        rec.suspensions = {k: v for k, v in rec.suspensions.items() if in_force(v, h) or k == BY_VALIDATORS}
        rec.containments.pop(BY_OPERATOR, None)
        rec.model, rec.runtime, rec.infrastructure, rec.provenance_history = {}, {}, [], []
        rec.operator_version += 1
        self._change_node(rec)

    # -- approved proposals ------------------------------------------------------------------------
    def _apply_node_proposal(self, prop: dict[str, Any], height: int) -> None:
        """Apply an approved node proposal if it still holds; otherwise it is dropped (§36.3 item 2)."""
        if prop["kind"] == REVOKE_GRANT:
            wf: WorkflowState | None = self.state.workflows.get(prop["workflow_id"])
            gid = prop["grant_id"]
            if wf is None or wf.grant_status.get(gid) != "active" or gid in wf.authority_revoked:
                return
            wf.authority_revoked.append(gid)
            self.touched["workflows"].add(wf.workflow_id)
            self.state.authorization_epoch += 1
            return
        rec = self.state.nodes.get(prop["node_id"])
        if rec is None or rec.status != "Active" or rec.validators_version != prop["version"]:
            return
        if prop["kind"] == SUSPEND_NODE:
            if prop["until"] <= height:
                return
            # One that renews another in force keeps its beginning. One after a gap leaves the other as it was: a
            # later suspension takes no excuse away (ADR 0012 §13).
            held, since, earlier = rec.suspensions.get(BY_VALIDATORS), height, []
            if held is not None:
                earlier = held.get("earlier", [])
                if in_force(held, height):
                    since = held["from"]
                else:
                    earlier = [*earlier, [held["from"], held["until"]]]
                earlier = self._still_needed(rec.node_id, earlier) if earlier else []
            rec.suspensions[BY_VALIDATORS] = {"reason_hash": prop["reason_hash"], "from": since,
                                              "until": prop["until"], **({"earlier": earlier} if earlier else {})}
        else:
            s = rec.suspensions.get(BY_VALIDATORS)
            if s is None or not in_force(s, height):
                return
            # Kept as one that has ended: no silence in it counts against the node (ADR 0012 §3.1 item 3).
            rec.suspensions[BY_VALIDATORS] = {**s, "until": height}
        rec.validators_version += 1
        self._change_node(rec)

    # -- withdrawals the ledger signs (§36.3 items 4 to 6) ------------------------------------------
    def ledger_withdrawal_allowed(self, wf: WorkflowState, reason: str, role: str, node_id: str, grant_id: str) -> None:
        if reason == "suspended":
            if self.node_status(node_id) != "Suspended":
                raise _error(f"node {node_id} is not suspended")
        elif reason == "exited":
            if self.node_status(node_id) != "Exited":
                raise _error(f"node {node_id} has not exited")
        elif reason == "contained":
            from .incidents import open_work_stopped

            if not open_work_stopped(self.state.nodes[node_id], role, self._exec_height()):  # type: ignore[attr-defined]
                raise _error(f"the validators do not stop node {node_id}'s open work in {role} (ADR 0012 §3.2 item 7)")
        elif grant_id not in wf.authority_revoked:
            raise _error(f"grant {grant_id} is not revoked")

    def check_nodes(self) -> None:
        """For ``check_indexes``: every key a node has held is in ``node_keys``, under that node, and
        nothing else is; statuses and suspensions are well formed."""
        want: dict[str, str] = {}
        for nid, rec in self.state.nodes.items():
            if rec.status not in ("Registered", "Active", "Exited"):
                raise RuntimeError(f"node {nid} is {rec.status}")
            if set(rec.suspensions) - set(AUTHORITIES) or (rec.suspensions and rec.status == "Registered"):
                raise RuntimeError(f"node {nid}'s suspensions are wrong")
            if set(rec.containments) - set(AUTHORITIES) or (rec.status == "Exited" and BY_OPERATOR in rec.containments):
                raise RuntimeError(f"node {nid}'s containments are wrong")
            if not rec.key_history or rec.key_history[-1][1] != rec.public_key:
                raise RuntimeError(f"node {nid}'s key history does not end with its key")
            for _, key in rec.key_history:
                want[key] = nid
        if want != dict(self.state.node_keys):
            raise RuntimeError("node_keys is not the keys the nodes have held")

    # -- wiring -------------------------------------------------------------------------------------
    def _node_handlers(self) -> dict[str, Any]:
        return {
            "rotateKey": self._validate_rotate_key,
            "suspendNode": self._validate_suspend,
            "reinstateNode": self._validate_reinstate,
            "revokeCapability": self._validate_revoke,
            "exitNode": self._validate_exit_node,
        }

    def _validate_register(self, payload: dict[str, Any]):
        try:
            schemas.validate("node_registration", payload)
        except schemas.SchemaError as e:
            raise RegistryError(str(e)) from e
        body = payload["body"]
        if body["network_id"] != self.network_id:
            raise RegistryError("registration for a different network")
        node_id, operator_id = body["node_id"], body["operator_id"]
        if node_id in self.state.nodes:
            raise RegistryError(f"node {node_id} already registered")
        if node_id in self.state.requesters:
            raise RegistryError(f"{node_id} is already a requester id")
        known_operator_key = self.state.operators.get(operator_id)
        if known_operator_key is not None and known_operator_key != body["operator_public_key"]:
            raise RegistryError(f"operator {operator_id} is bound to a different key")
        if operator_id in self.checker_operators:
            raise RegistryError(f"operator {operator_id} is a checker operator: it runs no nodes "
                                "(Amendment 10 item 4)")
        if not verify(body["operator_public_key"], self.network_id, "registerNode", body, payload["operator_signature"]):
            raise RegistryError("invalid operator signature")
        if not verify(body["node_public_key"], self.network_id, "registerNode/proof-of-possession", body, payload["node_signature"]):
            raise RegistryError("invalid node proof of possession")
        self.runs_no_gateway(operator_id)  # type: ignore[attr-defined]
        self._not_a_validator_key(body["node_public_key"], body["operator_public_key"])
        self.not_a_gateway_key(body["node_public_key"])  # type: ignore[attr-defined]
        self.not_a_former_key(body["node_public_key"])  # type: ignore[attr-defined]
        self.not_a_node_key(body["operator_public_key"])
        if body["node_public_key"] in self.state.node_keys:
            raise RegistryError("this key has been a node's key: a node key is never used again (ADR 0007 §36.3 item 1)")
        if hash_value(body["model"]) != body["model_provenance_id"]:
            raise RegistryError("model_provenance_id does not match model record")
        if hash_value(body["runtime"]) != body["runtime_provenance_id"]:
            raise RegistryError("runtime_provenance_id does not match runtime record")
        make_room = self._node_place(operator_id, body["operator_public_key"])  # type: ignore[attr-defined]  (ADR 0020 §3.2 item 12)

        def commit() -> None:
            for rec in make_room:
                self._exit_node(rec, self._exec_height())  # type: ignore[attr-defined]
            self.state.operators.setdefault(operator_id, body["operator_public_key"])
            self.state.nodes[node_id] = NodeRecord(
                node_id=node_id,
                operator_id=operator_id,
                public_key=body["node_public_key"],
                status="Registered",
                model=body["model"],
                model_provenance_id=body["model_provenance_id"],
                runtime=body["runtime"],
                runtime_provenance_id=body["runtime_provenance_id"],
                infrastructure=list(body["infrastructure"]),
                capabilities=list(body["capabilities"]) if "capabilities" in body else None,
                provenance_history=[{"version": 1, "height": self._exec_height(),
                                     "model_provenance_id": body["model_provenance_id"],
                                     "runtime_provenance_id": body["runtime_provenance_id"],
                                     "changed_fields": []}],
                key_history=[[self._exec_height(), body["node_public_key"]]],
            )
            self.state.node_keys[body["node_public_key"]] = node_id
            self.state.authorization_epoch += 1

        return commit

    def _validate_activate(self, payload: dict[str, Any]):
        body = payload.get("body")
        if set(payload) != {"operation", "body", "operator_signature"} or payload["operation"] != "activateNode":
            raise RegistryError("malformed activation")
        if not isinstance(body, dict) or not isinstance(body.get("node_id"), str):
            raise RegistryError("an activation carries a body naming its node")
        if set(body) != {"network_id", "node_id"}:  # as its schema says (ADR 0007 §41)
            raise RegistryError("an activation's body has exactly network_id and node_id")
        if body.get("network_id") != self.network_id:
            raise RegistryError("activation for a different network")
        rec = self.node(body["node_id"])
        if rec.status != "Registered":
            raise RegistryError(f"cannot activate node in state {rec.status}")
        operator_key = self.signing_key(rec.operator_id)  # type: ignore[attr-defined]
        if not verify(operator_key, self.network_id, "activateNode", body, payload.get("operator_signature", "")):
            raise RegistryError("invalid operator signature on activation")

        def commit() -> None:
            rec.status = "Active"
            self.state.authorization_epoch += 1

        return commit

    def _validate_provenance_update(self, payload: dict[str, Any]):
        try:
            schemas.validate("provenance_update", payload)
        except schemas.SchemaError as e:
            raise RegistryError(str(e)) from e
        body = payload["body"]
        if body["network_id"] != self.network_id:
            raise RegistryError("provenance update for a different network")
        rec = self.node(body["node_id"])
        if not verify(self.signing_key(rec.operator_id), self.network_id, "updateProvenance", body,  # type: ignore[attr-defined]
                      payload["operator_signature"]):
            raise RegistryError("invalid operator signature on provenance update")
        if (body["previous_model_provenance_id"], body["previous_runtime_provenance_id"]) != \
                (rec.model_provenance_id, rec.runtime_provenance_id):
            raise RegistryError("provenance update does not start from the node's current provenance")
        if body["provenance_version"] != rec.provenance_version + 1:
            raise RegistryError(f"provenance_version must be {rec.provenance_version + 1}")
        if hash_value(body["model"]) != body["model_provenance_id"]:
            raise RegistryError("model_provenance_id does not match model record")
        if hash_value(body["runtime"]) != body["runtime_provenance_id"]:
            raise RegistryError("runtime_provenance_id does not match runtime record")
        if (body["model_provenance_id"], body["runtime_provenance_id"]) == \
                (rec.model_provenance_id, rec.runtime_provenance_id):
            raise RegistryError("provenance update changes nothing")
        expected = provenance_differences(rec.model, body["model"], "model") + \
            provenance_differences(rec.runtime, body["runtime"], "runtime")
        if sorted(body["changed_fields"]) != sorted(expected):
            raise RegistryError("changed_fields does not match the actual differences")

        def commit() -> None:
            rec.model, rec.model_provenance_id = body["model"], body["model_provenance_id"]
            rec.runtime, rec.runtime_provenance_id = body["runtime"], body["runtime_provenance_id"]
            rec.provenance_version = body["provenance_version"]
            rec.provenance_history.append({"version": rec.provenance_version, "height": self._exec_height(),
                                           "model_provenance_id": rec.model_provenance_id,
                                           "runtime_provenance_id": rec.runtime_provenance_id,
                                           "changed_fields": list(body["changed_fields"])})
            # Capabilities may depend on the changed properties (spec §5.7): bump the epoch so
            # authorizations taken before the change are distinguishable from those after it.
            self.state.authorization_epoch += 1

        return commit

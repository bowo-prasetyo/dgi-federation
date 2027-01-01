"""Leaving the network, and coming back (ADR 0017 §3.1).

One operation ends everything that an operator does, and the state then keeps one mark for it, however many nodes it
has. While the mark is there, its nodes count as suspended, and nothing that the operator or something it runs starts is
taken: :meth:`PresenceRules.not_away` asks after every operation's own checks, so a new operation is refused too unless
:data:`WHILE_AWAY` names it. What somebody promised before can still be done, and is still recorded if it isn't.
"""

from __future__ import annotations

from typing import Any

from .keys import KeyPair
from .offices import LEFT_NETWORK
from .state import RegistryState
from .validators import _error, _int, _signed, latest_power

LEAVE, JOIN = PRESENCE_OPERATIONS = ("leaveNetwork", "joinNetwork")
# What an operator that is away may still send, though it names the operator or something it runs: what finishes a thing, or
# makes it do even less; and a new key in the place of one that is at risk.
WHILE_AWAY = frozenset({JOIN, "rotateOperatorKey", "recordWithdrawal", "revealCalibration", "suspendNode", "exitNode"})
WITHDRAWN = "withdrawn"  # how a change of the rules ends when its proposer leaves


def build_leave_network(network_id: str, *, operator_id: str, operator_key: KeyPair, number: int) -> dict[str, Any]:
    """``leaveNetwork``. ``number``: the next of the operator's leavings and returns, 1 for the first."""
    return _signed(network_id, LEAVE, {"network_id": network_id, "operator_id": operator_id, "number": number}, operator_key)


def build_join_network(network_id: str, *, operator_id: str, operator_key: KeyPair, number: int) -> dict[str, Any]:
    """``joinNetwork``: an operator that left comes back. ``number`` as in :func:`build_leave_network`."""
    return _signed(network_id, JOIN, {"network_id": network_id, "operator_id": operator_id, "number": number}, operator_key)


class PresenceRules:
    """The operations of ADR 0017 §3.1 (mixed into the state machine)."""

    state: RegistryState
    network_id: str

    # -- reading -----------------------------------------------------------------------------------------------
    def is_away(self, operator_id: str) -> bool:
        return self.state.operator_presence.get(operator_id, {"away_since": None})["away_since"] is not None

    def _sender(self, body: dict[str, Any]) -> str | None:
        """The operator that an operation comes from, by its body: itself, or the one that runs what is named."""
        s = self.state
        if "operator_id" in body:
            return body["operator_id"]
        if "requester_id" in body:  # one that no operator registered is nobody's
            return s.requester_operators.get(body["requester_id"])
        if "supplier_id" in body:
            return s.supplier_operators.get(body["supplier_id"])
        if "checker_id" in body:
            return s.checkers[body["checker_id"]]["operator_id"]
        return s.nodes[body["node_id"]].operator_id if "node_id" in body else None

    def not_away(self, operation: str, payload: dict[str, Any]) -> None:
        """Asked once the operation's own checks have passed, so what it names is known and signed."""
        body = payload.get("body")
        if operation in WHILE_AWAY or not isinstance(body, dict):
            return
        op = self._sender(body)
        if op is not None:
            self._not_left(op)

    def _not_left(self, op: str) -> None:
        if self.is_away(op):
            raise _error(f"operator {op} left the network at height {self.state.operator_presence[op]['away_since']}: "
                         "until it comes back with joinNetwork, it only finishes what it has begun (ADR 0017 §3.1 item 5)")

    def _bring_in(self, operators: list[str]) -> None:
        """Whoever signed a branch's record takes part in it from its first block (ADR 0017 §3.2 item 11)."""
        for op in dict.fromkeys(operators):
            if op in self.state.operator_presence:
                self.state.operator_presence[op] = {"number": self.state.operator_presence[op]["number"] + 1, "away_since": None}

    # -- the operations ------------------------------------------------------------------------------------------
    def _presence_body(self, payload: Any, purpose: str, what: str) -> tuple[str, int]:
        body = self._body(payload, {"network_id", "operator_id", "number"}, {"operator_signature"}, what,  # type: ignore[attr-defined]
                          needs_validators=False)
        op = self._operator_signed(body, payload, purpose)  # type: ignore[attr-defined]
        last = self.state.operator_presence.get(op, {"number": 0})["number"]
        if not _int(body["number"]) or body["number"] != last + 1:
            raise _error(f"number is {last + 1}, the next of operator {op}'s leavings and returns")
        return op, body["number"]

    def _validate_leave_network(self, payload: Any):
        op, number = self._presence_body(payload, LEAVE, "leaving of the network")
        if self.is_away(op):
            raise _error(f"operator {op} has left the network already")
        power = {k: latest_power(r) for k, r in self.state.validators.items()}
        mine = [k for k in sorted(power) if self.state.validators[k]["operator_id"] == op
                and self.state.validators[k]["status"] != "exited"]
        if any(power[k] for k in mine) and sum(power.values()) == sum(power[k] for k in mine):
            raise _error(f"operator {op} has the last validator: the chain would stop (ADR 0017 §3.1 item 2)")

        def commit() -> None:
            state, h = self.state, self._exec_height()  # type: ignore[attr-defined]
            state.operator_presence[op] = {"number": number, "away_since": h}
            state.operators_served.pop(op, None)  # what it vouches for ends with the block (ADR 0020 §3.2)
            for key in mine:
                self._exit_validator(key, h)  # type: ignore[attr-defined]
            aid = state.validator_applicants.get(op, {}).get("open")
            if aid in state.validator_applications:
                self._end_application(aid)  # type: ignore[attr-defined]
            aid = state.member_applicants.get(op, {}).get("open")
            if aid is not None:
                self._end_member_application(aid)  # type: ignore[attr-defined]
            cid = state.office_candidates.get(op, {}).get("open")
            if cid is not None:  # an office that it holds ends with the block (ADR 0018 §3.1 item 8)
                self._end_candidacy(cid, LEFT_NETWORK)  # type: ignore[attr-defined]
            if op in state.governance_members:
                self._end_membership(op, "left")  # type: ignore[attr-defined]
            for book in (state.validator_proposals, state.member_removals):
                for pid in [i for i, p in book.items() if p["proposer"] == op]:
                    del book[pid]
            cid = state.rule_proposers.get(op, {}).get("open")
            if cid is not None:  # one already accepted is no longer its proposer's, and goes on
                self._end_change(cid, WITHDRAWN, f"operator {op}, which proposed it, left the network")  # type: ignore[attr-defined]
            self._withdraw_grant(op)  # type: ignore[attr-defined]
            for gid in [g for g, r in state.gateways.items() if r["operator_id"] == op]:
                self._stop_gateway(gid, h)  # type: ignore[attr-defined]
            state.authorization_epoch += 1
        return commit

    def _validate_join_network(self, payload: Any):
        op, number = self._presence_body(payload, JOIN, "return to the network")
        if not self.is_away(op):
            raise _error(f"operator {op} hasn't left the network")

        def commit() -> None:
            self.state.operator_presence[op] = {"number": number, "away_since": None}
            self.state.authorization_epoch += 1
        return commit

    # -- for check_indexes ------------------------------------------------------------------------------------------
    def check_presence(self) -> None:
        s = self.state
        for op, p in s.operator_presence.items():
            # Every leaving is followed by a return, so the number says which of them was the last.
            if op not in s.operators or (p["number"] % 2 == 1) != (p["away_since"] is not None):
                raise RuntimeError(f"the presence of operator {op} is wrong")
        away = {op for op in s.operator_presence if self.is_away(op)}
        still = [r["operator_id"] for r in s.validators.values() if r["status"] != "exited"]
        still += [r["operator_id"] for r in s.gateways.values() if r["stopped_at"] is None]
        still += [a["operator_id"] for book in (s.validator_applications, s.member_applications) for a in book.values()]
        still += [p["proposer"] for book in (s.validator_proposals, s.member_removals) for p in book.values()]
        still += [c["proposer"] for c in s.rule_changes.values() if not c["accepted"]]
        still += [c["operator_id"] for c in s.office_candidacies.values()]
        still += [g["proposer"] for g in s.treasury_grants.values() if not g["accepted"]]
        if found := sorted(away & {*still, *s.governance_members}):
            raise RuntimeError(f"operator {found[0]} is away, and takes part")

    def _presence_handlers(self) -> dict[str, Any]:
        return {LEAVE: self._validate_leave_network, JOIN: self._validate_join_network}

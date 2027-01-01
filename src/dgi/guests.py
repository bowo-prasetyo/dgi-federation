"""Guests, and who vouches for them (ADR 0020 §3.2).

Anybody can register operators and nodes, and say of them what they like. So where the setting ``guests`` is on, an operator
that nobody has vouched for is a guest, and all guests together count as one owner wherever work asks for different ones.

Known are the operators that hold a place which the genesis or a vote gave them (a member, a validator with power, a checker
operator), those that held one to the end of its term, and those that two others of different owners vouch for. A vouch lasts as
long as whoever gave it holds such a place, or held it to the end of its term: whoever is voted out, signs two blocks or goes
early takes its vouches along. A group is known if one of its operators is: it is one owner anyway.

:class:`GuestRules` is mixed into the state machine, and follows its rules, as :mod:`dgi.validators` does.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from . import selection
from .affiliations import GUESTS, owner_of
from .keys import KeyPair, decode_public_key
from .rules import CapError
from .state import NodeRecord, RegistryState, WorkflowState
from .validators import _error, _int, _signed

if TYPE_CHECKING:  # pragma: no cover
    from .consensus import ConsensusParams

VOUCH, WITHDRAW = OPERATIONS = ("vouchFor", "withdrawVouch")
NEEDED = 2  # vouches, of different owners
VOUCHES = 5  # that an owner can give in one ``guest_period``
PLACES = 200  # nodes of guests
SHARE = 4  # guests have at most one in so many of the open roles for the work that they ask for
NONE_YET: dict[str, Any] = {"number": 0, "given": [], "for": []}
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")


def build_vouch(network_id: str, *, operator_id: str, operator_key: KeyPair, number: int, subject: str,
                subject_key: str) -> dict[str, Any]:
    """``vouchFor``: this operator says that ``subject``, whose public key is ``subject_key``, is somebody of its own. ``number``:
    the next of the operator's vouches and withdrawals, 1 for the first."""
    return _signed(network_id, VOUCH, {"network_id": network_id, "operator_id": operator_id, "number": number, "subject": subject,
                                       "subject_key": subject_key}, operator_key)


def build_vouch_withdrawal(network_id: str, *, operator_id: str, operator_key: KeyPair, number: int, subject: str) -> dict[str, Any]:
    """``withdrawVouch``: it says so no longer. ``number`` as in :func:`build_vouch`."""
    return _signed(network_id, WITHDRAW, {"network_id": network_id, "operator_id": operator_id, "number": number,
                                          "subject": subject}, operator_key)


class GuestRules:
    """The operations of ADR 0020 §3.2, and what the other rules ask about guests."""

    state: RegistryState
    params: ConsensusParams
    network_id: str
    start: int
    checker_operators: dict[str, str]

    # -- who is known ------------------------------------------------------------------------------------------------
    def _placed(self) -> set[str]:
        """The operators that hold a place which the genesis or a vote gave them: members, and those of validators with power."""
        return {*self.state.governance_members,
                *(r["operator_id"] for r in self.state.validators.values() if r["status"] == "active")}  # it has power, or soon has

    def vouched_by(self, op: str, key: str | None = None) -> list[str]:
        """Who vouches for this operator, one for each owner, and never its own. ``key``: of an operator that isn't registered."""
        said = self.state.vouches.get(op)
        if not said:
            return []
        if key is None:
            own, held = {self.group_of(op)}, lambda k: self.had_key(op, k)  # type: ignore[attr-defined]
        else:  # its key may be another operator's already: that one's owner is its own
            own = {self.group_of(o) for o in {op, *(o for o, k in self.state.operators.items() if k == key)}}  # type: ignore[attr-defined]
            held = key.__eq__
        by: dict[str, str] = {}
        for who in sorted(said):
            if held(said[who]["key"]) and (group := self.group_of(who)) not in own:  # type: ignore[attr-defined]
                by.setdefault(group, who)
        return sorted(by.values())

    def known_owners(self) -> set[str]:
        known = {*self._placed(), *self.state.operators_served, *self.checker_operators}
        known |= {op for op in self.state.vouches if op not in known and len(self.vouched_by(op)) >= NEEDED}
        return {owner_of(self.state, op) for op in known}

    def counting(self, params: ConsensusParams) -> Callable[[str], str]:
        """What an operator counts as in work that runs by these parameters: its owner, or all guests together."""
        if not params.guests:
            return lambda op: owner_of(self.state, op)
        known = self.known_owners()

        def counts(op: str) -> str:
            who = owner_of(self.state, op)
            return who if who in known else GUESTS
        return counts

    def counting_in(self, wf: WorkflowState) -> Callable[[str], str]:
        """The same, by the rules under which the workflow began (ADR 0016 §3.2 item 16)."""
        return self.counting(self.params_at(wf.height))  # type: ignore[attr-defined]

    def is_guest(self, op: str) -> bool:
        return self.counting(self.params)(op) == GUESTS

    # -- a vouch ---------------------------------------------------------------------------------------------------------
    def _may_vouch(self, op: str, h: int) -> bool:
        """Is it a member that counts, or does it have a validator with power that is past its trial?"""
        return op in self.counted_members(h) or any(  # type: ignore[attr-defined]
            r["operator_id"] == op and r["status"] == "active"
            for k, r in self.state.validators.items() if k != self.state.validator_on_trial)

    def vouches_given(self, op: str, h: int) -> list[int]:
        """When this operator's owner has vouched in the last ``guest_period``. Taking one back doesn't make room for another."""
        mine = self.group_of(op)  # type: ignore[attr-defined]
        return sorted(at for who, rec in self.state.vouchers.items() if rec["given"] and self.group_of(who) == mine  # type: ignore[attr-defined]
                      for at in rec["given"] if at > h - self.params.guest_period)

    def _vouch_body(self, payload: Any, keys: set[str], purpose: str, what: str) -> tuple[str, str, dict[str, Any]]:
        body = self._body(payload, {"network_id", "operator_id", "number", "subject"} | keys, {"operator_signature"}, what,  # type: ignore[attr-defined]
                          needs_validators=False)
        op, subject = self._operator_signed(body, payload, purpose), body["subject"]  # type: ignore[attr-defined]
        last = self.state.vouchers.get(op, NONE_YET)["number"]
        if not _int(body["number"]) or body["number"] != last + 1:
            raise _error(f"number is {last + 1}, the next of operator {op}'s vouches and withdrawals")
        if not isinstance(subject, str) or not _IDENTIFIER.match(subject):
            raise _error("subject is the id of an operator")
        return op, subject, body

    def _validate_vouch(self, payload: Any):
        op, subject, body = self._vouch_body(payload, {"subject_key"}, VOUCH, "vouch")
        h, key = self._exec_height(), body["subject_key"]  # type: ignore[attr-defined]
        if not self._may_vouch(op, h):
            raise _error(f"operator {op} is no member and has no validator with power past its trial: it can't vouch for others, and "
                         "being vouched for doesn't change that (ADR 0020 §3.2 item 9)")
        try:
            decode_public_key(key)
        except (ValueError, TypeError, AttributeError):
            raise _error("subject_key is the operator's Ed25519 public key") from None
        self.not_a_former_key(key)  # type: ignore[attr-defined]
        if self.state.operators.get(subject, key) != key:
            raise _error(f"operator {subject} has another key: make sure that it is who you mean")
        mine = self.group_of(op)  # type: ignore[attr-defined]
        if any(self.group_of(o) == mine for o in {subject, *(o for o, k in self.state.operators.items() if k == key)}):  # type: ignore[attr-defined]
            raise _error(f"operator {subject} is of operator {op}'s own owner: nobody vouches for itself (ADR 0020 §3.2 item 9)")
        if op in self.state.vouches.get(subject, ()):
            raise _error(f"operator {op} vouches for operator {subject} already")
        given = self.vouches_given(op, h)
        if len(given) >= VOUCHES:
            raise _error(f"the owner of operator {op} has vouched {len(given)} times in the last {self.params.guest_period} heights: "
                         f"the next time is after height {given[-VOUCHES] + self.params.guest_period - 1} (ADR 0020 §3.2 item 10)")

        def commit() -> None:
            rec = self.state.vouchers.get(op, NONE_YET)
            self.state.vouchers[op] = {"number": body["number"], "for": sorted([*rec["for"], subject]),
                                       "given": [at for at in rec["given"] if at > h - self.params.guest_period] + [h]}
            self.state.vouches[subject] = {**self.state.vouches.get(subject, {}), op: {"key": key, "at": h}}
        return commit

    def _validate_vouch_withdrawal(self, payload: Any):
        op, subject, body = self._vouch_body(payload, set(), WITHDRAW, "withdrawal of a vouch")
        if op not in self.state.vouches.get(subject, ()):
            raise _error(f"operator {op} doesn't vouch for operator {subject}")

        def commit() -> None:
            self._end_vouch(op, subject)
            self.state.vouchers[op] = {**self.state.vouchers[op], "number": body["number"]}
        return commit

    def _end_vouch(self, op: str, subject: str) -> None:
        rec = self.state.vouchers[op]
        self.state.vouchers[op] = {**rec, "for": [s for s in rec["for"] if s != subject]}
        left = {who: v for who, v in self.state.vouches[subject].items() if who != op}
        if left:
            self.state.vouches[subject] = left
        else:
            del self.state.vouches[subject]

    # -- a place, and how it ends ------------------------------------------------------------------------------------------
    def _served_out(self, op: str, height: int) -> None:
        """Its term ended as it was to end. It stays known, and so do those it vouches for."""
        if self.params.guests or op in self.state.vouchers:
            self.state.operators_served[op] = height

    def _run_guests(self) -> None:
        """At the end of the block, and where a branch begins: whoever lost its place otherwise takes its vouches along."""
        state = self.state
        if not (state.operators_served or state.vouchers):
            return
        placed = self._placed()
        for op in [op for op in state.operators_served if op in placed]:
            del state.operators_served[op]  # the end of this place will say how it goes on
        for op in sorted(op for op, rec in state.vouchers.items() if rec["for"] and op not in placed and op not in state.operators_served):
            for subject in state.vouchers[op]["for"]:
                self._end_vouch(op, subject)

    # -- a guest's nodes (item 12) ---------------------------------------------------------------------------------------------
    def _seen(self, operation: str, payload: dict[str, Any]) -> None:
        """Whoever sends an operation of its own is still there."""
        if not self.params.guests:
            return
        body = payload.get("body")
        op: str | None
        if operation == "recordCheckpoint":
            rec = self.state.nodes.get(payload["participants"][0]["node_id"])
            op = rec.operator_id if rec is not None else None
        elif not isinstance(body, dict) or operation == "recordWithdrawal" and body["reason"] not in ("withdrawn", "no_answer", "unavailable"):
            return  # nobody's own: others, or the ledger, say that it missed something
        else:
            op = self._sender(body)  # type: ignore[attr-defined]
        if op in self.state.operators:
            self.state.operators_seen[op] = self._exec_height()  # type: ignore[attr-defined]

    def _guests_since(self) -> int:
        """Since when the setting has been on without a break: nobody was seen before."""
        since = self.start
        for (_, before), (h, now) in zip(self._params_from, self._params_from[1:], strict=False):  # type: ignore[attr-defined]
            if now.guests and not before.guests:
                since = h
        return since

    def _node_place(self, op: str, key: str) -> list[NodeRecord]:
        """Before operator ``op`` registers a node: the nodes that must go to make room for it. A known one needs no place."""
        if not self.params.guests:
            return []
        counts = self.counting(self.params)
        if counts(op) != GUESTS or op not in self.state.operators and len(self.vouched_by(op, key)) >= NEEDED:
            return []
        h, period, on = self._exec_height(), self.params.guest_period, self._guests_since()  # type: ignore[attr-defined]
        taken, idle, guests = 0, [], {o: counts(o) == GUESTS for o in self.state.operators}
        for rec in self.state.nodes.values():
            if not guests[rec.operator_id]:
                continue
            began = rec.key_history[0][0]
            if rec.status == "Exited":  # or one could come and go for ever, and each time leave a record behind
                taken += began > h - period
                continue
            taken += 1
            last = began if self.is_away(rec.operator_id) else max(began, on, self.state.operators_seen.get(rec.operator_id, 0))  # type: ignore[attr-defined]
            if last <= h - period:
                idle.append((last, rec.node_id))
        over = max(0, taken + 1 - PLACES)
        if over > len(idle):
            raise _error(f"all {PLACES} places for nodes of guests are taken: operator {op} can register one once two members or validators of "
                         "different owners vouch for it, or once a place is free (ADR 0020 §3.2 item 12)")
        return [self.state.nodes[n] for _, n in sorted(idle)[:over]]

    # -- the work that guests ask for (item 11) -----------------------------------------------------------------------------------
    def guest_load(self) -> int:
        """The roles of work that guests asked for: those open, and those of work still to be drawn."""
        out = 0
        for wid in self.state.guest_work:
            wf = self.state.workflows[wid]
            out += len(selection.ROLES) if wf.assignment is None else \
                sum(gid in self.state.open_grants for gid in wf.grants) + len(self._pending_answers(wf))  # type: ignore[attr-defined]
        return out

    def _guest_room(self, roles: int) -> None:
        most = self.params.g_max // SHARE
        if (load := self.guest_load()) + roles > most:
            raise CapError(f"the work that guests asked for has {load} open roles, and this adds {roles}: above their share, {most} of "
                           f"{self.params.g_max}. Ask again once roles close, or through an operator that is known (ADR 0020 §3.2 item 11)")

    def _asked_by_guest(self, requester_id: str) -> bool:
        """Checked when work is registered. Nobody known stands behind a requester that no operator has registered."""
        if not self.params.guests:
            return False
        op = self.state.requester_operators.get(requester_id)
        if op is not None and not self.is_guest(op):
            return False
        self._guest_room(len(selection.ROLES))
        return True

    # -- for check_indexes ----------------------------------------------------------------------------------------------------------
    def check_guests(self) -> None:
        s = self.state
        by: dict[str, list[str]] = {}
        for subject in sorted(s.vouches):
            if not s.vouches[subject]:
                raise RuntimeError(f"nobody vouches for operator {subject}, and it is kept")
            for who in s.vouches[subject]:
                by.setdefault(who, []).append(subject)
        if by != {op: rec["for"] for op, rec in s.vouchers.items() if rec["for"]}:
            raise RuntimeError("the vouches differ from what those who gave them have on record")
        placed = self._placed()
        if s.operators_served.keys() & placed or set(by) - placed - set(s.operators_served):
            raise RuntimeError("somebody vouches without a place, or has one and is said to have had it")
        if any(wid not in s.workflows or s.workflows[wid].ended_at is not None for wid in s.guest_work):
            raise RuntimeError("guest_work names work that doesn't run")

    def _guest_handlers(self) -> dict[str, Any]:
        return {VOUCH: self._validate_vouch, WITHDRAW: self._validate_vouch_withdrawal}

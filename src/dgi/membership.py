"""The members: the second group beside the validators (ADR 0016 §3.1).

A member is an operator admitted to take part in governance, with one vote. It gets in as a validator does
(:mod:`dgi.admission`): an open application, time to look, and public votes, here of the members. Its membership ends
unless it renews it. An owner that has a validator with power is counted among the validators, and its membership rests.
While fewer than ``min_members`` count, the validators decide on applications.

:class:`MemberRules` is mixed into :class:`dgi.registry.StateMachine`, and follows its rules, as :mod:`dgi.validators` does.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .admission import REASON_CODES
from .affiliations import members as operators_in
from .canonical import hash_value
from .consensus import GenesisError, Governance
from .keys import KeyPair
from .validators import _error, _int, _signed, power_at

if TYPE_CHECKING:  # pragma: no cover
    from .consensus import ConsensusParams
    from .registry import RegistryState

APPLY, VOTE, RENEW, LEAVE, REMOVE = OPERATIONS = (
    "applyMember", "voteAsMember", "renewMembership", "leaveMembership", "proposeMemberRemoval")
# Why a member is to be removed, and why somebody votes against that.
REMOVAL_CODES = ("compromise", "conflict_of_interest", "false_statement", "misbehaviour", "not_independent", "other")
KEEP_CODES = ("other", "resolved", "unfounded")
# How a membership ends.
LEFT, LAPSED, REMOVED = "left", "lapsed", "removed"
# Why a membership rests.
HAS_VALIDATOR, SAME_OWNER = "validator", "owner"


def build_member_application(network_id: str, *, operator_id: str, operator_key: KeyPair, number: int, criteria_hash: str,
                             disclosure_hash: str, valid_until: int, affiliation: dict[str, Any] | None = None) -> dict[str, Any]:
    """``applyMember``. ``number``: the next of the operator's applications to become a member. ``criteria_hash``: the
    ``member_criteria`` in force. ``disclosure_hash`` and ``affiliation``: as in ``applyValidator``."""
    body = {"network_id": network_id, "operator_id": operator_id, "operator_public_key": operator_key.public,
            "number": number, "criteria_hash": criteria_hash, "disclosure_hash": disclosure_hash, "valid_until": valid_until,
            **({} if affiliation is None else {"affiliation": affiliation})}
    return _signed(network_id, APPLY, body, operator_key)


def build_member_vote(network_id: str, *, operator_id: str, operator_key: KeyPair, ballot_id: str, number: int,
                      reason_code: str | None = None, evidence_hash: str | None = None) -> dict[str, Any]:
    """``voteAsMember`` on an application or a removal: a yes, or with a reason a no. ``number``: the next of this
    member's votes on it; the last one counts."""
    body = {"network_id": network_id, "operator_id": operator_id, "ballot_id": ballot_id, "number": number,
            "vote": "yes" if reason_code is None else "no", "reason_code": reason_code, "evidence_hash": evidence_hash}
    return _signed(network_id, VOTE, body, operator_key)


def build_renewal(network_id: str, *, operator_id: str, operator_key: KeyPair, until: int) -> dict[str, Any]:
    """``renewMembership``. ``until``: the last height of the membership as it is."""
    return _signed(network_id, RENEW, {"network_id": network_id, "operator_id": operator_id, "until": until}, operator_key)


def build_leave(network_id: str, *, operator_id: str, operator_key: KeyPair, since: int) -> dict[str, Any]:
    """``leaveMembership``. ``since``: the height at which the member was admitted, 0 for one of the genesis."""
    return _signed(network_id, LEAVE, {"network_id": network_id, "operator_id": operator_id, "since": since}, operator_key)


def build_member_removal(network_id: str, *, operator_id: str, operator_key: KeyPair, subject: str, since: int,
                         reason_code: str, evidence_hash: str, valid_until: int) -> dict[str, Any]:
    """``proposeMemberRemoval``, by a member. ``since``: when the ``subject`` was admitted."""
    return _signed(network_id, REMOVE, {"network_id": network_id, "operator_id": operator_id, "subject": subject,
                                        "since": since, "reason_code": reason_code, "evidence_hash": evidence_hash,
                                        "valid_until": valid_until}, operator_key)


def member_application_id(body: dict[str, Any]) -> str:
    return "ma-" + hash_value({"operation": APPLY, "body": body}).split(":", 1)[1][:32]


def removal_id(body: dict[str, Any]) -> str:
    return "mr-" + hash_value({"operation": REMOVE, "body": body}).split(":", 1)[1][:32]


class MemberRules:
    """The operations of §3.1, and what they bring about at the end of a block."""

    state: RegistryState
    params: ConsensusParams
    network_id: str
    governance: Governance | None
    # For the report, not state: what the open block, or the last, did about members: (how a membership ended, operator),
    # or ("decided", ballot, the count that decided it).
    member_events: list[tuple[Any, ...]]

    def _init_members(self) -> None:
        for op, key in self.governance.members if self.governance is not None else ():
            if self.state.operators.setdefault(op, key) != key:
                raise GenesisError(f"operator {op} is given two keys")
            self._admit_member(op, self.start)  # type: ignore[attr-defined]

    # -- reading ---------------------------------------------------------------------------------------------
    def member_standing(self, height: int) -> dict[str, str | None]:
        """Each member at ``height``: None if it counts, or why it rests (item 2). An owner counts once, by the member
        that has been one longest, and not at all while it has a validator with power."""
        busy = {self.group_of(r["operator_id"]) for r in self.state.validators.values() if power_at(r, height) > 0}  # type: ignore[attr-defined]
        out: dict[str, str | None] = {}
        seen: set[str] = set()
        held = self.state.governance_members
        for op in sorted(held, key=lambda o: (held[o]["since"], o)):
            if held[op]["until"] < height:
                continue
            own = self.group_of(op)  # type: ignore[attr-defined]
            out[op] = HAS_VALIDATOR if own in busy else SAME_OWNER if own in seen else None
            seen.add(own)
        return out

    def counted_members(self, height: int) -> list[str]:
        return [op for op, rests in self.member_standing(height).items() if rests is None]

    def too_few(self, counted: list[str]) -> bool:
        """The validators then decide on applications, so that a group that died out can come back (item 6)."""
        return len(counted) < self.params.min_members

    def member_voters(self, subject: str, counted: list[str]) -> list[str]:
        """Those of ``counted`` that may vote on this operator: not its own owner."""
        own = self.group_of(subject)  # type: ignore[attr-defined]
        return [op for op in counted if self.group_of(op) != own]  # type: ignore[attr-defined]

    def member_tally(self, app: dict[str, Any], counted: list[str], height: int) -> dict[str, Any]:
        """How an application stands: who decides on it now, the votes that count, and whether they are enough."""
        if self.too_few(counted):
            power, votes = self.voters(app["operator_id"], height), app["validator_votes"]  # type: ignore[attr-defined]
        else:
            power, votes = dict.fromkeys(self.member_voters(app["operator_id"], counted), 1), app["votes"]
        yes, no = (sum(p for k, p in power.items() if votes.get(k, {}).get("vote") == v) for v in ("yes", "no"))
        all_ = sum(power.values())
        few = self.too_few(counted)
        return {"decided_by": "validators" if few else "members", "yes": yes, "no": no, "of": all_,
                "enough": 3 * yes > 2 * all_ if few else 2 * yes > all_,
                "not_voted": sorted(k for k in power if k not in votes)}

    def removal_tally(self, removal: dict[str, Any], counted: list[str]) -> dict[str, Any]:
        voters, votes = self.member_voters(removal["operator_id"], counted), removal["votes"]
        yes, no = (sum(votes.get(op, {}).get("vote") == v for op in voters) for v in ("yes", "no"))
        return {"yes": yes, "no": no, "of": len(voters), "enough": 3 * yes > 2 * len(voters) and not self.too_few(counted),
                "not_voted": sorted(op for op in voters if op not in votes)}

    def _of_one_owner(self, op: str, group: str | None) -> set[str]:
        return self.shared_a_key({op, *(operators_in(self.state, group) if group else ())})  # type: ignore[attr-defined]

    def _owner_is_member(self, op: str, group: str | None, height: int) -> str | None:
        """The member that this operator's owner has already. Operators that had one key have one owner (ADR 0019 §16)."""
        held = self.state.governance_members
        return next((o for o in sorted(self._of_one_owner(op, group))
                     if o in held and held[o]["until"] >= height), None)

    # -- the operations -----------------------------------------------------------------------------------------
    def _member_body(self, payload: Any, keys: set[str], what: str) -> dict[str, Any]:
        body = self._body(payload, {"network_id", "operator_id"} | keys, {"operator_signature"}, what)  # type: ignore[attr-defined]
        if self.governance is None:
            raise _error("the genesis names no members: nobody can become one (ADR 0016 §3)")
        return body

    def _enough_members(self, h: int) -> list[str]:
        counted = self.counted_members(h)
        if self.too_few(counted):
            raise _error(f"{len(counted)} members count, fewer than min_members ({self.params.min_members}): until there "
                         "are enough, the validators decide on applications, nobody is removed and no rule changes (ADR 0016 §3.1 item 6)")
        return counted

    def _membership(self, op: Any) -> dict[str, Any]:
        rec = self.state.governance_members.get(op) if isinstance(op, str) else None
        if rec is None or rec["until"] < self._exec_height():  # type: ignore[attr-defined]
            raise _error(f"operator {op} is not a member")
        return rec

    def _validate_member_application(self, payload: Any):
        body = self._member_body(payload, {"operator_public_key", "number", "criteria_hash", "disclosure_hash", "valid_until"}
                                 | self._brings_affiliation(payload), "member application")  # type: ignore[attr-defined]
        if body["criteria_hash"] != self.member_criteria:  # type: ignore[attr-defined]
            raise _error(f"criteria_hash is not that of the member_criteria in force, {self.member_criteria}")  # type: ignore[attr-defined]
        op, okey, h = body["operator_id"], body["operator_public_key"], self._exec_height()  # type: ignore[attr-defined]
        self._applicant(op, okey, body, payload["operator_signature"], APPLY)  # type: ignore[attr-defined]
        said, group = self._says_who(body, op, okey)  # type: ignore[attr-defined]
        self._evidence(body["disclosure_hash"], "disclosure_hash")  # type: ignore[attr-defined]
        self._next(body["number"], self.state.member_applicants.get(op, {"number": 0})["number"],  # type: ignore[attr-defined]
                   f"operator {op}'s applications to become a member")
        self._application_ends(body["valid_until"], h)  # type: ignore[attr-defined]
        if twin := next((o for o, k in self.state.operators.items() if k == okey and o != op), None):
            raise _error(f"operator {twin} has the same key: they are one owner")
        if other := self._owner_is_member(op, group, h):
            raise _error(f"operator {other} is a member: an owner has one membership (ADR 0016 §3.1 item 3)")
        for o in sorted(self._of_one_owner(op, group)):
            if self.state.member_applicants.get(o, {}).get("open") is not None:
                raise _error(f"operator {o} has an application open: an owner has one at a time (ADR 0016 §3.1 item 3)")
        aid = member_application_id(body)

        def commit() -> None:
            self.state.operators.setdefault(op, okey)
            if said is not None:
                said()
            self.state.member_applications[aid] = {
                "operator_id": op, "applied_at": h, "criteria_hash": body["criteria_hash"],
                "disclosure_hash": body["disclosure_hash"], "valid_until": body["valid_until"], "answers": 0, "votes": {},
                "validator_votes": {}}
            self.state.member_applicants[op] = {"number": body["number"], "open": aid}
            self._schedule(body["valid_until"], "memberApplication", aid)  # type: ignore[attr-defined]
        return commit

    def _validate_member_vote(self, payload: Any):
        body = self._member_body(payload, {"ballot_id", "number", "vote", "reason_code", "evidence_hash"}, "member's vote")
        op, bid, h = self._operator_signed(body, payload, VOTE), body["ballot_id"], self._exec_height()  # type: ignore[attr-defined]
        name = "member_removals" if isinstance(bid, str) and bid in self.state.member_removals else "member_applications"
        ballot = getattr(self.state, name).get(bid) if isinstance(bid, str) else None
        if ballot is None:
            raise _error(f"no open application or removal {bid}")
        if name == "member_applications":
            self._after_notice(bid, ballot, h, "members")  # type: ignore[attr-defined]
        counted = self._enough_members(h)
        if op not in self.member_voters(ballot["operator_id"], counted):
            raise _error("only a member that counts votes, and never on its own owner (ADR 0016 §3.1 items 2 and 5)")
        self._next(body["number"], ballot["votes"].get(op, {"number": 0})["number"], "this member's votes on it")  # type: ignore[attr-defined]
        self._yes_or_no(body, KEEP_CODES if name == "member_removals" else REASON_CODES)  # type: ignore[attr-defined]

        def commit() -> None:
            getattr(self.state, name)[bid]["votes"][op] = {k: body[k] for k in ("number", "vote")}
            if body["vote"] == "yes" and name == "member_applications":
                self.state.member_supported[bid] = None
        return commit

    def _validate_renewal(self, payload: Any):
        body = self._member_body(payload, {"until"}, "renewal of a membership")
        op = self._operator_signed(body, payload, RENEW)  # type: ignore[attr-defined]
        rec, until = self._membership(op), self._exec_height() + self.params.member_term  # type: ignore[attr-defined]
        if not _int(body["until"]) or body["until"] != rec["until"]:
            raise _error(f"operator {op}'s membership lasts until height {rec['until']}: a renewal names it")
        if until <= rec["until"]:
            raise _error(f"operator {op}'s membership lasts longer than a renewal would give it now")

        def commit() -> None:
            self._set_term(op, until)
        return commit

    def _validate_leave(self, payload: Any):
        body = self._member_body(payload, {"since"}, "end of a membership")
        op = self._operator_signed(body, payload, LEAVE)  # type: ignore[attr-defined]
        self._since(op, body["since"])

        def commit() -> None:
            self._end_membership(op, LEFT)
        return commit

    def _since(self, op: Any, since: Any) -> None:
        rec = self._membership(op)
        if not _int(since) or since != rec["since"]:
            raise _error(f"operator {op} is a member since height {rec['since']}, not {since}")

    def _validate_member_removal(self, payload: Any):
        body = self._member_body(payload, {"subject", "since", "reason_code", "evidence_hash", "valid_until"},
                                 "removal of a member")
        op, h = self._operator_signed(body, payload, REMOVE), self._exec_height()  # type: ignore[attr-defined]
        counted = self._enough_members(h)
        if op not in counted:
            raise _error("only a member that counts proposes to remove one (ADR 0016 §3.1 item 5)")
        self._since(body["subject"], body["since"])
        own = self.group_of(op)  # type: ignore[attr-defined]
        if self.group_of(body["subject"]) == own:  # type: ignore[attr-defined]
            raise _error("a member leaves by its own word, and nobody proposes to remove its own owner")
        if body["reason_code"] not in REMOVAL_CODES:
            raise _error(f"reason_code is one of {REMOVAL_CODES}")
        self._evidence(body["evidence_hash"])  # type: ignore[attr-defined]
        life = self.params.application_life
        if not _int(body["valid_until"]) or not h < body["valid_until"] <= h + life:
            raise _error(f"valid_until must be above the height {h} and at most application_life ({life}) ahead")
        for rid, r in self.state.member_removals.items():
            if self.group_of(r["proposer"]) == own:  # type: ignore[attr-defined]
                raise _error(f"operator {r['proposer']} has proposal {rid} open: an owner has one at a time")
        rid = removal_id(body)

        def commit() -> None:
            self.state.member_removals[rid] = {"operator_id": body["subject"], "proposer": op, "proposed_at": h,
                                               "valid_until": body["valid_until"], "votes": {}}
            self._schedule(body["valid_until"], "memberRemoval", rid)  # type: ignore[attr-defined]
        return commit

    # -- without an operation --------------------------------------------------------------------------------------
    def _admit_member(self, op: str, height: int) -> None:
        self.state.governance_members[op] = {"since": height, "until": height}
        self._set_term(op, height + self.params.member_term)

    def _set_term(self, op: str, until: int) -> None:
        """One entry in the schedule for each member, however often it renews."""
        rec = self.state.governance_members[op]
        self._unschedule(rec["until"] + 1, "memberTerm", op)  # type: ignore[attr-defined]
        rec["until"] = until
        self._schedule(until + 1, "memberTerm", op)  # type: ignore[attr-defined]

    def _end_membership(self, op: str, how: str) -> None:
        rec = self.state.governance_members.pop(op)
        self.member_events.append((how, op))
        self._unschedule(rec["until"] + 1, "memberTerm", op)  # type: ignore[attr-defined]
        for rid in [r for r, p in self.state.member_removals.items() if p["operator_id"] == op]:
            del self.state.member_removals[rid]

    def _end_member_application(self, aid: str) -> None:
        app = self.state.member_applications.pop(aid)
        self.state.member_supported.pop(aid, None)
        self.state.member_applicants[app["operator_id"]]["open"] = None

    def _member_schedule(self, kind: str, name: str, height: int) -> bool:
        """What is due at the start of block ``height``; False if it isn't about members."""
        if kind == "memberTerm":
            self._end_membership(name, LAPSED)  # a renewal takes its entry back, so this one has run out
        elif kind == "memberApplication":
            if name in self.state.member_applications:
                self._end_member_application(name)
        elif kind == "memberRemoval":
            self.state.member_removals.pop(name, None)
        else:
            return False
        return True

    def _run_members(self, height: int) -> None:
        """At the end of the block: the removals that passed, then the applications. All applications of one block are
        judged by the same voters, so that none of them depends on another."""
        state = self.state
        if self.governance is None or not (state.member_removals or state.member_supported):
            return
        counted = self.counted_members(height)
        for rid in sorted(state.member_removals, key=lambda r: (state.member_removals[r]["proposed_at"], r)):
            removal = state.member_removals.get(rid)  # another one may have ended it
            if removal is not None and (tally := self.removal_tally(removal, counted))["enough"]:
                self.member_events.append(("decided", rid, tally))
                self._end_membership(removal["operator_id"], REMOVED)
                counted = self.counted_members(height)
        apps = state.member_applications
        for aid in sorted(state.member_supported, key=lambda a: (apps[a]["applied_at"], a)):
            op = apps[aid]["operator_id"]
            group = state.validator_affiliations.get(op, {}).get("group")
            tally = self.member_tally(apps[aid], counted, height)
            if tally["enough"] and not self._owner_is_member(op, group, height):
                self.member_events.append(("decided", aid, tally))
                self._end_member_application(aid)
                self._admit_member(op, height)

    # -- for check_indexes ---------------------------------------------------------------------------------------------
    def check_members(self) -> None:
        s = self.state
        if self.governance is None:
            if any((s.governance_members, s.member_applications, s.member_applicants, s.member_supported, s.member_removals)):
                raise RuntimeError("there are members, and the genesis names none")
            return
        due = [(int(at), kind, name) for at, entries in s.schedule.items() for kind, name, *_ in entries]
        terms = sorted((at, name) for at, kind, name in due if kind == "memberTerm")
        if terms != sorted((m["until"] + 1, op) for op, m in s.governance_members.items()):
            raise RuntimeError("the schedule differs from the members' terms")
        if any(op not in s.operators or m["until"] < s.height for op, m in s.governance_members.items()):
            raise RuntimeError("a member isn't an operator, or its term is over")
        if {a["operator_id"]: aid for aid, a in s.member_applications.items()} != {
                op: a["open"] for op, a in s.member_applicants.items() if a["open"] is not None}:
            raise RuntimeError("member_applicants differs from the open applications")
        if set(s.member_supported) != {aid for aid, a in s.member_applications.items() if aid in s.member_supported or any(
                v["vote"] == "yes" for v in (*a["votes"].values(), *a["validator_votes"].values()))}:
            raise RuntimeError("member_supported misses an application, or names one that has ended")
        for kind, held in (("memberApplication", s.member_applications), ("memberRemoval", s.member_removals)):
            if any((b["valid_until"], kind, bid) not in due or b["valid_until"] <= s.height for bid, b in held.items()):
                raise RuntimeError("an open application or removal is not scheduled to end")
        if any(r["operator_id"] not in s.governance_members for r in s.member_removals.values()):
            raise RuntimeError("a removal names nobody who is a member")

    def _member_handlers(self) -> dict[str, Any]:
        return {APPLY: self._validate_member_application, VOTE: self._validate_member_vote, RENEW: self._validate_renewal,
                LEAVE: self._validate_leave, REMOVE: self._validate_member_removal}

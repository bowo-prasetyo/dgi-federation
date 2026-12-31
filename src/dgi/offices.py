"""The Presidium: seven offices, and who holds them (ADR 0018 §3.1), on a network whose rules say ``presidium``.

An operator from either group, with an AI node, stands for one or more offices. The members accept candidates, and a draw
picks among those accepted, one office at a time:

    listed (the candidates are fixed) -> drawn (by a later beacon round) -> holds it, or is next once the term is over

**No other rule reads anything from here.** An office gives its holder nothing that it couldn't do before, and a holder
loses nothing but the office with it.

:class:`OfficeRules` is mixed into :class:`dgi.registry.StateMachine`, and follows its rules, as :mod:`dgi.validators` does.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .canonical import hash_value
from .consensus import OFFICES, Governance, office_lead
from .keys import KeyPair
from .statements import STATEMENT
from .validators import _error, _int, _signed, power_at

if TYPE_CHECKING:  # pragma: no cover
    from .consensus import ConsensusParams
    from .registry import RegistryState

STAND, VOTE, AGAINST, LEAVE, ABSENCE = OPERATIONS = (
    "standForOffice", "voteOnCandidate", "voteOnHolder", "leaveOffice", "announceAbsence")
# Why somebody votes against a candidate, and against a holder.
CANDIDATE_CODES = ("conflict_of_interest", "false_statement", "not_independent", "other", "undisclosed", "unfit")
HOLDER_CODES = ("compromise", "conflict_of_interest", "exceeds_its_office", "false_statement", "misbehaviour",
                "not_independent", "other", "silent")
OPPOSED, WITHDRAWN = "against", "withdrawn"  # what ``voteOnHolder`` says
# How a holder leaves its office (item 8).
TERM_OVER, GAVE_UP, VOTED_OUT, NOT_IN_A_GROUP, LEFT_NETWORK, SAME_OWNER, ABOLISHED, SILENT = (
    "term_over", "gave_up", "voted_out", "not_in_a_group", "left_network", "same_owner", "abolished", "missed_reports")
# How a candidacy ends.
DRAWN, TAKEN_BACK, EXPIRED, NO_NODE = "drawn", "taken_back", "expired", "no_node"
CANDIDACY = "officeCandidacy"  # in the schedule
OFFICE = "office"  # the kind of beacon use
LAST = "last"  # the one key of ``office_draw``


def draw_key(number: int) -> str:
    return f"office-{number}"


def build_candidacy(network_id: str, *, operator_id: str, operator_key: KeyPair, number: int, offices: list[str],
                    document_hash: str, valid_until: int) -> dict[str, Any]:
    """``standForOffice``. ``number``: the next of the operator's candidacies. ``offices``: those it would take, in the
    order of :data:`OFFICES`. ``document_hash``: of what it intends to do, who is accountable, and its conflicts of
    interest."""
    return _signed(network_id, STAND, {"network_id": network_id, "operator_id": operator_id, "number": number,
                                       "offices": offices, "document_hash": document_hash, "valid_until": valid_until}, operator_key)


def build_candidate_vote(network_id: str, *, operator_id: str, operator_key: KeyPair, candidacy_id: str, number: int,
                         reason_code: str | None = None, evidence_hash: str | None = None) -> dict[str, Any]:
    """``voteOnCandidate``, by a member: a yes, or with a reason a no. ``number``: the next of its votes on it."""
    body = {"network_id": network_id, "operator_id": operator_id, "candidacy_id": candidacy_id, "number": number,
            "vote": "yes" if reason_code is None else "no", "reason_code": reason_code, "evidence_hash": evidence_hash}
    return _signed(network_id, VOTE, body, operator_key)


def build_holder_vote(network_id: str, *, operator_id: str, operator_key: KeyPair, office: str, since: int, number: int,
                      reason_code: str | None = None, evidence_hash: str | None = None) -> dict[str, Any]:
    """``voteOnHolder``, by a member or a validator's operator: against the holder, with a reason, or without one what it
    said before is withdrawn. ``since``: the first height of the holder's term. ``number``: the next of its votes in it."""
    body = {"network_id": network_id, "operator_id": operator_id, "office": office, "since": since, "number": number,
            "vote": WITHDRAWN if reason_code is None else OPPOSED, "reason_code": reason_code, "evidence_hash": evidence_hash}
    return _signed(network_id, AGAINST, body, operator_key)


def build_leave_office(network_id: str, *, operator_id: str, operator_key: KeyPair, since: int | None = None,
                       candidacy_id: str | None = None) -> dict[str, Any]:
    """``leaveOffice``: the holder gives up its office, held from the height ``since`` on; or a candidate its candidacy."""
    return _signed(network_id, LEAVE, {"network_id": network_id, "operator_id": operator_id, "since": since,
                                       "candidacy_id": candidacy_id}, operator_key)


def build_absence(network_id: str, *, operator_id: str, operator_key: KeyPair, since: int, until: int) -> dict[str, Any]:
    """``announceAbsence``: the holder, in office from the height ``since`` on, is absent up to the height ``until``."""
    return _signed(network_id, ABSENCE, {"network_id": network_id, "operator_id": operator_id, "since": since, "until": until},
                   operator_key)


def candidacy_id(body: dict[str, Any]) -> str:
    return "oc-" + hash_value({"operation": STAND, "body": body}).split(":", 1)[1][:32]


class OfficeRules:
    """The operations of §3.1, and what they bring about at the end of a block."""

    state: RegistryState
    params: ConsensusParams
    network_id: str
    governance: Governance | None
    start: int
    # For the report, not state: what the open block, or the last, did: ("left", office, operator, how), ("holds", office,
    # operator), ("next", office, operator), ("ended", candidacy, how), ("listed" or "drawn", the draw), ("missed", office,
    # operator, how many in a row), ("closed", statement, how, what the state had of it).
    office_events: list[tuple[Any, ...]]

    def _init_offices(self) -> None:
        self.office_events = []
        if self.params.presidium:
            self._establish(self.start)

    def _establish(self, height: int) -> None:
        """Seven empty offices, whose terms end one after the other (items 1 and 6)."""
        self._begin_period(1, height)  # type: ignore[attr-defined]
        for i, name in enumerate(OFFICES):
            self.state.offices[name] = self._empty(height + (i + 1) * self.params.office_term // len(OFFICES), height)

    @staticmethod
    def _empty(ends: int, height: int) -> dict[str, Any]:
        return {"holder": None, "since": None, "ends": ends, "empty_since": height, "next": None, "absent_until": None,
                "votes": {}, "said": 0, "missed": None}

    # -- reading -------------------------------------------------------------------------------------------
    def _offices(self) -> list[tuple[str, dict[str, Any]]]:
        return [(name, self.state.offices[name]) for name in OFFICES if name in self.state.offices]

    def chair(self) -> str | None:
        """The office whose holder is the chair: of those held, the one whose term ends next (item 7)."""
        held = [(o["ends"], i, name) for i, (name, o) in enumerate(self._offices()) if o["holder"] is not None]
        return min(held)[2] if held else None

    def office_of(self, operator_id: str) -> str | None:
        return next((name for name, o in self._offices() if o["holder"] == operator_id), None)

    def offices_of(self, who: str) -> list[str]:
        """The offices that an owner holds, or is next in."""
        return [name for name, o in self._offices()
                if any(op is not None and self.group_of(op) == who for op in (o["holder"], o["next"]))]  # type: ignore[attr-defined]

    def in_a_group(self, height: int) -> set[str]:
        """The members that count, and the operators of validators with power (item 2)."""
        found = {*self.counted_members(height), *(r["operator_id"] for r in self.state.validators.values() if power_at(r, height) > 0)}  # type: ignore[attr-defined]
        return {op for op in found if not self.is_away(op)}  # type: ignore[attr-defined]

    def office_terms(self, operator_id: str, height: int) -> int:
        """In a row, of its owner, through whichever of its operators. A full term outside starts the count again (item 6)."""
        book = self.state.office_served
        served = [book[op] for op in self.of_owner(self.group_of(operator_id), book)]  # type: ignore[attr-defined]
        return max((s["terms"] for s in served
                    if (s["left"] is None or height < s["left"] + self.params.office_term)), default=0)

    def candidate_tally(self, candidacy: dict[str, Any], counted: list[str]) -> dict[str, Any]:
        """More than half of all members that count, but for the candidate's own owner (item 4)."""
        voters, votes = self.member_voters(candidacy["operator_id"], counted), candidacy["votes"]  # type: ignore[attr-defined]
        yes, no = (sum(votes.get(op, {}).get("vote") == v for op in voters) for v in ("yes", "no"))
        return {"yes": yes, "no": no, "of": len(voters),
                "enough": 2 * yes > len(voters) and not self.too_few(counted),  # type: ignore[attr-defined]
                "not_voted": sorted(op for op in voters if op not in votes)}

    def _against_voters(self, holder: str, height: int) -> dict[str, dict[str, int]]:
        """Who may vote against a holder, and with what: either group, but for the holder's own owner (item 8)."""
        own = self.group_of(holder)  # type: ignore[attr-defined]
        return {group: {op: p for op, p in voters.items() if self.group_of(op) != own}  # type: ignore[attr-defined]
                for group, voters in self.electorate(height, height + 1).items()}  # type: ignore[attr-defined]

    def holder_tally(self, office: dict[str, Any], height: int) -> dict[str, Any]:
        """How far a holder is from being voted out: more than half of either group is enough."""
        out: dict[str, Any] = {}
        for group, voters in self._against_voters(office["holder"], height).items():
            against = sum(p for op, p in voters.items() if office["votes"].get(op, {}).get("vote") == OPPOSED
                          and not self.is_away(op))  # type: ignore[attr-defined]
            all_ = sum(voters.values())
            few = group == "members" and self.too_few(self.counted_members(height))  # type: ignore[attr-defined]
            out[group] = {OPPOSED: against, "of": all_, "enough": 2 * against > all_ and not few}
        return out

    # -- the operations -----------------------------------------------------------------------------------------
    def _has_presidium(self) -> None:
        """In the block that establishes it, there are candidates, and no offices yet."""
        if not self.params.presidium:
            raise _error("the network has no Presidium (ADR 0018 §3)")

    def _office_body(self, payload: Any, keys: set[str], purpose: str, what: str) -> tuple[dict[str, Any], str, int]:
        body = self._member_body(payload, keys, what)  # type: ignore[attr-defined]
        self._has_presidium()
        return body, self._operator_signed(body, payload, purpose), self._exec_height()  # type: ignore[attr-defined]

    def _validate_candidacy(self, payload: Any):
        body, op, h = self._office_body(payload, {"number", "offices", "document_hash", "valid_until"}, STAND, "candidacy")
        named = body["offices"]
        if not isinstance(named, list) or not named or named != [o for o in OFFICES if o in named]:
            raise _error(f"offices are one or more of {', '.join(OFFICES)}, in this order, each once")
        self._evidence(body["document_hash"], "document_hash")  # type: ignore[attr-defined]
        self._next(body["number"], self.state.office_candidates.get(op, {"number": 0})["number"],  # type: ignore[attr-defined]
                   f"operator {op}'s candidacies")
        self._application_ends(body["valid_until"], h)  # type: ignore[attr-defined]
        if op not in self.in_a_group(h):
            raise _error("only a member that counts, or an operator with a validator that has power, stands for an office "
                         "(ADR 0018 §3.1 item 2)")
        if not self._has_a_node(op, h):
            raise _error(f"operator {op} runs no active node: an office is for one that does (ADR 0018 §3.1 item 2)")
        for o in self.of_owner(self.group_of(op), self.state.office_candidates):  # type: ignore[attr-defined]
            if self.state.office_candidates.get(o, {}).get("open") is not None:
                raise _error(f"operator {o} is a candidate already: an owner stands once at a time")
        cid = candidacy_id(body)

        def commit() -> None:
            self.state.office_candidacies[cid] = {
                "operator_id": op, "offices": named, "applied_at": h, "document_hash": body["document_hash"],
                "valid_until": body["valid_until"], "votes": {}}
            self.state.office_candidates[op] = {"number": body["number"], "open": cid}
            self._schedule(body["valid_until"], CANDIDACY, cid)  # type: ignore[attr-defined]
        return commit

    def _candidacy(self, cid: Any) -> dict[str, Any]:
        found = self.state.office_candidacies.get(cid) if isinstance(cid, str) else None
        if found is None:
            raise _error(f"no open candidacy {cid}")
        return found

    def _validate_candidate_vote(self, payload: Any):
        body, op, h = self._office_body(payload, {"candidacy_id", "number", "vote", "reason_code", "evidence_hash"}, VOTE,
                                        "vote on a candidate")
        cid = body["candidacy_id"]
        candidacy = self._candidacy(cid)
        self._after_notice(cid, candidacy, h, "members")  # type: ignore[attr-defined]
        if op not in self.member_voters(candidacy["operator_id"], self.counted_members(h)):  # type: ignore[attr-defined]
            raise _error("only a member that counts votes on a candidate, and never on its own owner (ADR 0018 §3.1 item 4)")
        self._next(body["number"], candidacy["votes"].get(op, {"number": 0})["number"], "this member's votes on it")  # type: ignore[attr-defined]
        self._yes_or_no(body, CANDIDATE_CODES)  # type: ignore[attr-defined]

        def commit() -> None:
            self.state.office_candidacies[cid]["votes"][op] = {k: body[k] for k in ("number", "vote")}
            if body["vote"] == "yes":
                self.state.office_supported[cid] = None
        return commit

    def _held(self, name: Any, since: Any) -> dict[str, Any]:
        office = self.state.offices.get(name) if isinstance(name, str) else None
        if office is None or office["holder"] is None:
            raise _error(f"nobody holds an office {name}")
        if not _int(since) or since != office["since"]:
            raise _error(f"the holder's term in {name} began at height {office['since']}, not {since}")
        return office

    def _validate_holder_vote(self, payload: Any):
        body, op, h = self._office_body(payload, {"office", "since", "number", "vote", "reason_code", "evidence_hash"}, AGAINST,
                                        "vote on a holder")
        name = body["office"]
        office = self._held(name, body["since"])
        if not any(op in voters for voters in self._against_voters(office["holder"], h).values()):
            raise _error("only a member that counts, or an operator with a validator that has power, votes against a holder, and "
                         "never on its own owner (ADR 0018 §3.1 item 8)")
        self._next(body["number"], office["votes"].get(op, {"number": 0})["number"], "its votes in this term")  # type: ignore[attr-defined]
        if body["vote"] == OPPOSED:
            self._reason_given(body, HOLDER_CODES)  # type: ignore[attr-defined]
        elif body["vote"] != WITHDRAWN or body["reason_code"] is not None or body["evidence_hash"] is not None:
            raise _error("a vote is against the holder, with a reason, or withdrawn")

        def commit() -> None:
            self.state.offices[name]["votes"][op] = {k: body[k] for k in ("number", "vote")}
        return commit

    def _own_office(self, op: str, since: Any) -> str:
        name = self.office_of(op)
        if name is None:
            raise _error(f"operator {op} holds no office")
        self._held(name, since)
        return name

    def _validate_leave_office(self, payload: Any):
        body, op, h = self._office_body(payload, {"since", "candidacy_id"}, LEAVE, "end of an office")
        cid = body["candidacy_id"]
        if cid is not None:
            if body["since"] is not None:
                raise _error("one operation gives up an office, or a candidacy: the other is null")
            if self._candidacy(cid)["operator_id"] != op:
                raise _error(f"candidacy {cid} is not operator {op}'s")
            return lambda: self._end_candidacy(cid, TAKEN_BACK)
        name = self._own_office(op, body["since"])
        return lambda: self._vacate(name, GAVE_UP, h)

    def _validate_absence(self, payload: Any):
        body, op, h = self._office_body(payload, {"since", "until"}, ABSENCE, "absence")
        name = self._own_office(op, body["since"])
        if self.state.offices[name]["absent_until"] is not None:
            raise _error("an absence is announced once a term (ADR 0018 §3.1 item 9)")
        longest = self.params.office_report_period
        if not _int(body["until"]) or not h < body["until"] <= h + longest:
            raise _error(f"until must be above the height {h} and at most office_report_period ({longest}) ahead")

        def commit() -> None:
            self.state.offices[name]["absent_until"] = body["until"]
        return commit

    # -- an office is taken and left ---------------------------------------------------------------------------------
    def _has_a_node(self, op: str, height: int) -> bool:
        return any(rec.operator_id == op and self.node_status(rec.node_id, height) == "Active"  # type: ignore[attr-defined]
                   for rec in self.state.nodes.values())

    def _end_candidacy(self, cid: str, how: str) -> None:
        candidacy = self.state.office_candidacies.pop(cid)
        self.state.office_supported.pop(cid, None)
        self.state.office_candidates[candidacy["operator_id"]]["open"] = None
        self.office_events.append(("ended", cid, how))

    def _vacate(self, name: str, how: str, height: int) -> None:
        """The holder is out. If it was to go on, it isn't any more; another that is next takes the office at the end of
        this block."""
        office = self.state.offices[name]
        op, next_ = office["holder"], office["next"]
        self.state.office_served[op]["left"] = height
        self.state.offices[name] = {**self._empty(office["ends"], height), "next": None if next_ == op else next_}
        self.office_events.append(("left", name, op, how))

    def _takes(self, name: str, op: str, height: int) -> None:
        """From the next block on. An office is up once in every term, however late it was filled (item 6)."""
        term, ends = self.params.office_term, self.state.offices[name]["ends"]
        if (late := height + office_lead(self.params) - ends) >= 0:
            ends += (late // term + 1) * term
        terms = self.office_terms(op, height) + 1  # what is left of a term counts as one
        self.state.offices[name] = {**self._empty(ends, height), "holder": op, "since": height + 1, "empty_since": None}
        self.state.office_served[op] = {"terms": terms, "left": None}
        self.office_events.append(("holds", name, op))

    def _may_hold(self, name: str, op: str, eligible: set[str], height: int) -> bool:
        """It is in one of the groups, its owner has no other office, and hasn't had too many terms in a row."""
        return op in eligible and self.offices_of(self.group_of(op)) in ([], [name]) \
            and self.office_terms(op, height) < self.params.office_terms_in_a_row  # type: ignore[attr-defined]

    # -- at the end of a block -------------------------------------------------------------------------------------------
    def _run_offices(self, height: int) -> None:
        if not self.params.presidium:
            if self.state.offices:
                self._abolish(height)
            return
        if not self.state.offices:
            self._establish(height)
        eligible = self.in_a_group(height + 1)
        silent = self._run_periods(height)  # type: ignore[attr-defined]
        self._check_holders(eligible, height)
        for name in silent:
            if self.state.offices[name]["holder"] is not None:
                self._vacate(name, SILENT, height)
        missed: dict[str, int | None] = {}
        for name, office in self._offices():
            if office["ends"] <= height and office["holder"] is not None:
                goes_on = office["next"] == office["holder"]
                missed[name] = office["missed"] if goes_on else None
                op = office["holder"]
                self._vacate(name, TERM_OVER, height)
                if goes_on:
                    self.state.offices[name]["next"] = op
            office = self.state.offices[name]
            if office["holder"] is None and office["next"] is not None:
                self._takes(name, office["next"], height)
                self.state.offices[name]["missed"] = missed.get(name)  # a second term doesn't wipe out a missed report
        draw = self.state.office_draw.get(LAST)
        if draw is not None and draw["drawn_at"] is None:
            struck = self._strike_tickets(  # type: ignore[attr-defined]
                draw, self.state.office_candidacies, lambda c: self._may_hold(draw["office"], c["operator_id"], eligible, height))
            if struck is not draw:
                self.state.office_draw[LAST] = struck
            self._draw_office(struck, eligible, height)
        else:
            self._list_office(eligible, height)
        held = [o["holder"] for _, o in self._offices() if o["holder"] is not None]
        if len(held) != len({self.group_of(op) for op in held}):  # type: ignore[attr-defined]
            raise RuntimeError("an owner holds two offices")

    def _check_holders(self, eligible: set[str], height: int) -> None:
        """Whoever may no longer hold an office, or take one next, is out (item 8)."""
        owners: dict[str, str] = {}
        for name, office in sorted(self._offices(), key=lambda x: (x[1]["since"] or 0, OFFICES.index(x[0]))):
            if (op := office["holder"]) is None:
                continue
            how = None
            if op not in eligible:
                how = LEFT_NETWORK if self.is_away(op) else NOT_IN_A_GROUP  # type: ignore[attr-defined]
            elif owners.setdefault(self.group_of(op), name) != name:  # type: ignore[attr-defined]
                how = SAME_OWNER  # found or declared since: it keeps the office that it has held longest
            elif office["votes"] and any(g["enough"] for g in self.holder_tally(office, height).values()):
                how = VOTED_OUT
            if how is not None:
                self._vacate(name, how, height)
        for name, office in self._offices():
            if (op := office["next"]) is not None and (
                    op not in eligible or owners.setdefault(self.group_of(op), name) != name):  # type: ignore[attr-defined]
                office["next"] = None

    def _abolish(self, height: int) -> None:
        """The rules no longer have a Presidium. The numbers of candidacies and the terms served stay."""
        for name, office in self._offices():
            if office["holder"] is not None:
                self._vacate(name, ABOLISHED, height)
        for cid in list(self.state.office_candidacies):
            self._end_candidacy(cid, ABOLISHED)
        draw = self.state.office_draw.get(LAST)
        if draw is not None and draw["drawn_at"] is None:
            self.release_use(OFFICE, draw_key(draw["number"]))  # type: ignore[attr-defined]
            self.state.office_draw[LAST] = {**draw, "drawn_at": height}
        for sid in list(self.state.office_statements):
            self._end_statement(sid, ABOLISHED)  # type: ignore[attr-defined]
        self.state.offices, self.state.office_period = {}, {}

    def _list_office(self, eligible: set[str], height: int) -> None:
        """Fix the candidates for the office that has waited longest and has any (item 5)."""
        if not self.state.office_supported:
            return
        lead, waits = office_lead(self.params), []
        for i, (name, o) in enumerate(self._offices()):
            if o["next"] is None and (o["holder"] is None or o["ends"] - lead <= height):
                waits.append((o["empty_since"] if o["holder"] is None else o["ends"] - lead, i, name))
        if not waits:
            return
        book, counted = self.state.office_candidacies, self.counted_members(height)  # type: ignore[attr-defined]
        accepted = [cid for cid in sorted(self.state.office_supported, key=lambda c: (book[c]["applied_at"], c))
                    if self.candidate_tally(book[cid], counted)["enough"]]
        for _, _, name in sorted(waits):
            tickets: dict[str, str] = {}  # owner -> its candidacy: one ticket each
            for cid in accepted:
                if name in book[cid]["offices"] and self._may_hold(name, book[cid]["operator_id"], eligible, height):
                    tickets.setdefault(self.group_of(book[cid]["operator_id"]), cid)  # type: ignore[attr-defined]
            if tickets:
                number = self.state.office_draw.get(LAST, {"number": 0})["number"] + 1
                self.state.office_draw[LAST] = {"number": number, "office": name, "listed_at": height,
                                                "candidates": dict(sorted(tickets.items())), "drawn_at": None, "round": None,
                                                "winner": None}
                self.office_events.append(("listed", self.state.office_draw[LAST]))
                if self.beacon is not None:  # type: ignore[attr-defined]
                    self.name_use(OFFICE, draw_key(number))  # type: ignore[attr-defined]
                return

    def _draw_office(self, draw: dict[str, Any], eligible: set[str], height: int) -> None:
        """The first in the round's order that can still take the office. Votes given since the list was fixed don't matter:
        by now, those who vote can know whom the round draws."""
        key, name = draw_key(draw["number"]), draw["office"]
        found = self.first_beacon(draw["listed_at"] + 1) if self.beacon is None else self.ready_round(OFFICE, key)  # type: ignore[attr-defined]
        if found is None:
            return
        self.release_use(OFFICE, key)  # type: ignore[attr-defined]
        book, winner = self.state.office_candidacies, None
        for cid in self._drawn_order(draw, found["value"]):  # type: ignore[attr-defined]
            if cid not in book or not self._may_hold(name, book[cid]["operator_id"], eligible, height):
                continue
            if self._has_a_node(book[cid]["operator_id"], height + 1):
                winner = cid
                break
            self._end_candidacy(cid, NO_NODE)
        self.state.office_draw[LAST] = {**draw, "drawn_at": height, "round": found, "winner": winner}
        self.office_events.append(("drawn", self.state.office_draw[LAST]))
        if winner is None:
            return
        op = book[winner]["operator_id"]
        self._end_candidacy(winner, DRAWN)
        if self.state.offices[name]["holder"] is None:
            self._takes(name, op, height)
        else:  # it waits for the end of the term
            self.state.offices[name]["next"] = op
            self.office_events.append(("next", name, op))

    # -- without an operation ------------------------------------------------------------------------------------------------
    def _office_schedule(self, kind: str, cid: str) -> bool:
        """What is due at the start of a block; False if it isn't about offices."""
        if kind == CANDIDACY and cid in self.state.office_candidacies:
            self._end_candidacy(cid, EXPIRED)
        elif kind == STATEMENT:
            self._statement_schedule(cid)  # type: ignore[attr-defined]
        return kind in (CANDIDACY, STATEMENT)

    # -- for check_indexes and the report ---------------------------------------------------------------------------------------
    def check_offices(self) -> None:
        s = self.state
        if set(s.offices) != (set(OFFICES) if self.params.presidium else set()):
            raise RuntimeError("the offices differ from those of the rules")
        if not s.offices and (s.office_candidacies or s.office_supported):
            raise RuntimeError("somebody stands for an office, and there is none")
        # That an owner has one office is not asked here: a state of the release before §17 of ADR 0019 can say otherwise, until
        # the next block puts it right.
        held = [o["holder"] for o in s.offices.values() if o["holder"] is not None]
        if set(held) != {op for op, r in s.office_served.items() if r["left"] is None}:
            raise RuntimeError("office_served differs from the holders")
        if any(self.is_away(op) for op in held):  # type: ignore[attr-defined]
            raise RuntimeError("a holder has left the network")
        for name, o in s.offices.items():
            if (o["holder"] is None) != (o["since"] is None) or (o["holder"] is None) == (o["empty_since"] is None) \
                    or o["holder"] is not None and o["ends"] <= s.height or o["holder"] is None and (o["votes"] or o["absent_until"]):
                raise RuntimeError(f"the office {name} is neither held nor empty")
        if {c["operator_id"]: cid for cid, c in s.office_candidacies.items()} != {
                op: c["open"] for op, c in s.office_candidates.items() if c["open"] is not None}:
            raise RuntimeError("office_candidates differs from the open candidacies")
        if not {cid for cid, c in s.office_candidacies.items() if any(v["vote"] == "yes" for v in c["votes"].values())} \
                <= set(s.office_supported) <= set(s.office_candidacies):
            raise RuntimeError("office_supported misses a candidacy, or names one that has ended")
        due = {(int(at), name) for at, entries in s.schedule.items() for kind, name, *_ in entries if kind == CANDIDACY}
        if any((c["valid_until"], cid) not in due or c["valid_until"] <= s.height for cid, c in s.office_candidacies.items()):
            raise RuntimeError("an open candidacy is not scheduled to end")

    def _office_handlers(self) -> dict[str, Any]:
        return {STAND: self._validate_candidacy, VOTE: self._validate_candidate_vote, AGAINST: self._validate_holder_vote,
                LEAVE: self._validate_leave_office, ABSENCE: self._validate_absence}

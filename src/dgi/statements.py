"""What an office of the Presidium says, and who answers (ADR 0018 §3.2).

The holder of an office publishes statements: a report in every period, and calls and assessments. One of its AI nodes signs
too. The chair also speaks for an office that is empty or whose holder is absent, and opens the joint report. Until its time
is up, others agree or disagree in the open. Then a statement leaves the state, and the blocks keep it.

Nothing here binds anybody. The ledger judges one thing: a holder that misses two reports in a row loses its office.

:class:`StatementRules` is mixed into :class:`dgi.registry.StateMachine`, beside :class:`dgi.offices.OfficeRules`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .canonical import hash_value
from .consensus import OFFICES
from .keys import KeyPair, verify
from .nodes import BY_VALIDATORS, in_force
from .rules import _IDENTIFIER
from .validators import _error, _int

if TYPE_CHECKING:  # pragma: no cover
    from .consensus import ConsensusParams
    from .registry import RegistryState

PUBLISH, ANSWER = STATEMENT_OPERATIONS = ("publishStatement", "answerStatement")
REPORT, JOINT, CALL, ASSESSMENT = KINDS = ("report", "joint_report", "call", "assessment")
MEMBERS, VALIDATORS, GATEWAYS = ADDRESSEES = ("members", "validators", "gateways")
AGREE, DISAGREE = ANSWERS = ("agree", "disagree")
# The computed reports that an office's own report can be based on: ``dgi`` has a command of each name (item 11).
BASED_ON = {"research": ("work",), "operations": ("dependencies",), "coordination": ("admissions", "governance"),
            "security": ("incidents",), "knowledge": ("availability",), "innovation": ("governance",),
            "ethics": ("governance", "incidents")}
# What an office can call for. Each thing belongs to one office, so no two ask for opposite things in one name (item 11).
CALLS = {"research": ("second_look",), "operations": ("repairs", "variety"), "coordination": ("candidates", "reviewers", "votes"),
         "security": ("containment", "end_of_containment", "renewal", "review"), "knowledge": ("copies",),
         "innovation": ("changes",), "ethics": ("reasons", "second_thoughts")}
ABOUT = ("application", "candidacy", "change", "gateway", "incident", "member_application", "member_removal", "node", "operator",
         "proposal", "workflow")
OPEN_STATEMENTS = 3  # the calls and assessments of an office whose time isn't up, at most (item 14)
OF_THE_PRESIDIUM = 4  # offices that agree (item 13)
MISSED_IN_A_ROW = 2  # reports (item 12)
STATEMENT = "officeStatement"  # in the schedule
NOW = "now"  # the one key of ``office_period``
# How a statement ends: its time is up, the next report of its office is there, or the Presidium is abolished.
TIME_UP, REPLACED = "time_up", "replaced"


def build_statement(network_id: str, *, operator_id: str, operator_key: KeyPair, node_id: str, node_key: KeyPair, since: int,
                    number: int, kind: str, office: str | None, document_hash: str, valid_until: int,
                    basis: dict[str, Any] | None = None, call: str | None = None, to: str | None = None,
                    about: dict[str, str] | None = None) -> dict[str, Any]:
    """``publishStatement``. ``since``: the first height of the author's own term; ``number``: the next of its statements in
    it. ``office``: in whose name, None for the joint report. ``basis``: of a report, {"report", "height", "hash"}: the
    computed report that it starts from, as the blocks up to that height give it, without logs where they suffice. ``call`` and ``to``: of a call, what for and to whom. ``about``: {"kind", "id"}."""
    body = {"network_id": network_id, "operator_id": operator_id, "node_id": node_id, "since": since, "number": number,
            "kind": kind, "office": office, "document_hash": document_hash, "valid_until": valid_until, "basis": basis,
            "call": call, "to": to, "about": about}
    return {"body": body, "operator_signature": operator_key.sign(network_id, PUBLISH, body),
            "node_signature": node_key.sign(network_id, f"{PUBLISH}/node", body)}


def build_statement_answer(network_id: str, *, operator_id: str, operator_key: KeyPair, statement_id: str, number: int, answer: str,
                           reasons_hash: str | None = None) -> dict[str, Any]:
    """``answerStatement``. ``number``: the next of its owner's answers to this statement; the last one counts."""
    body = {"network_id": network_id, "operator_id": operator_id, "statement_id": statement_id, "number": number,
            "answer": answer, "reasons_hash": reasons_hash}
    return {"body": body, "operator_signature": operator_key.sign(network_id, ANSWER, body)}


def statement_id(body: dict[str, Any]) -> str:
    return "os-" + hash_value({"operation": PUBLISH, "body": body}).split(":", 1)[1][:32]


class StatementRules:
    """The operations of §3.2, and what they bring about at the end of a block."""

    state: RegistryState
    params: ConsensusParams
    network_id: str
    start: int
    office_events: list[tuple[Any, ...]]

    # -- periods -------------------------------------------------------------------------------------------
    def _begin_period(self, number: int, height: int) -> None:
        """All offices report in the same periods, counted from when there is a Presidium."""
        self.state.office_period[NOW] = {"number": number, "from": height + 1, "ends": height + self.params.office_report_period,
                                         "reported": [], "joint": False}

    def is_absent(self, name: str, height: int) -> bool:
        """Its holder has announced it, or the validators have suspended every node that it has (item 9)."""
        office = self.state.offices[name]
        if office["absent_until"] is not None and height <= office["absent_until"]:
            return True
        nodes = [rec for rec in self.state.nodes.values() if rec.operator_id == office["holder"] and rec.status != "Exited"]
        return bool(nodes) and all((s := rec.suspensions.get(BY_VALIDATORS)) is not None and in_force(s, height) for rec in nodes)

    def _run_periods(self, height: int) -> list[str]:
        """At the end of a period, who had to report and didn't (item 12). The offices whose holder has to go."""
        period, out = self.state.office_period[NOW], []
        if height < period["ends"]:
            return out
        for name in OFFICES:
            office = self.state.offices[name]
            if office["holder"] is None:
                continue
            new = office["missed"] is None and office["since"] > period["from"]
            office["missed"] = office["missed"] or 0
            # Whoever came into office during the period, or is absent when it ends, owes none.
            if new or name in period["reported"] or self.is_absent(name, height):
                continue
            office["missed"] += 1
            self.office_events.append(("missed", name, office["holder"], office["missed"]))
            if office["missed"] >= MISSED_IN_A_ROW:
                out.append(name)
        self._begin_period(period["number"] + 1, height)
        return out

    # -- a statement ---------------------------------------------------------------------------------------------
    def _spoken_for(self, own: str, name: Any, kind: str, h: int) -> None:
        """May the holder of ``own`` speak for the office ``name``? For the joint report it is None (items 7 and 13)."""
        if kind == JOINT:
            if name is not None:
                raise _error("a joint report is in the name of no single office")
            if own != self.chair():  # type: ignore[attr-defined]
                raise _error("only the chair opens the joint report (ADR 0018 §3.2 item 13)")
            return
        if name not in OFFICES:
            raise _error(f"office is one of {OFFICES}")
        if name == own:
            return
        if own != self.chair():  # type: ignore[attr-defined]
            raise _error("a holder speaks for its own office, and only the chair for another (ADR 0018 §3.1 item 7)")
        if self.state.offices[name]["holder"] is not None and not self.is_absent(name, h):
            raise _error(f"the holder of {name} is there: it speaks for itself")

    def _statement_fits(self, body: dict[str, Any], h: int) -> None:
        """Each kind has its own fields; the others are null."""
        kind, name, basis, about = body["kind"], body["office"], body["basis"], body["about"]
        if kind == REPORT:
            if not isinstance(basis, dict) or set(basis) != {"report", "height", "hash"} or basis["report"] not in BASED_ON[name]:
                raise _error(f"a report of {name} names what it is based on: {{report, height, hash}}, of {BASED_ON[name]}")
            self._evidence(basis["hash"], "the basis")  # type: ignore[attr-defined]
            if not _int(basis["height"]) or not self.start <= basis["height"] < h:
                raise _error("a report is based on what the blocks before it show, up to a height that it names")
        elif basis is not None:
            raise _error("only a report has a basis")
        if kind == CALL:
            if body["call"] not in CALLS[name]:
                raise _error(f"{name} calls for one of {CALLS[name]} (ADR 0018 §3.2 item 11)")
            if body["to"] not in ADDRESSEES:
                raise _error(f"a call is to one of {ADDRESSEES}")
        elif body["call"] is not None or body["to"] is not None:
            raise _error("only a call has a call, and to whom it is")
        if about is None:
            if kind == ASSESSMENT:
                raise _error("an assessment names what it is about")
        elif kind in (REPORT, JOINT):
            raise _error("a report is about its period, and names nothing else")
        elif not isinstance(about, dict) or set(about) != {"kind", "id"} or about["kind"] not in ABOUT \
                or not isinstance(about["id"], str) or not _IDENTIFIER.match(about["id"]):
            raise _error(f"about is {{kind, id}}: what it is about, one of {ABOUT}")

    def _validate_statement(self, payload: Any):
        body = self._body(payload, {"network_id", "operator_id", "node_id", "since", "number", "kind", "office", "document_hash",  # type: ignore[attr-defined]
                                    "valid_until", "basis", "call", "to", "about"}, {"operator_signature", "node_signature"},
                          "statement", needs_validators=False)
        self._has_presidium()  # type: ignore[attr-defined]
        op, h = self._operator_signed(body, payload, PUBLISH), self._exec_height()  # type: ignore[attr-defined]
        own = self._own_office(op, body["since"])  # type: ignore[attr-defined]
        nid, kind, name = body["node_id"], body["kind"], body["office"]
        node = self.state.nodes.get(nid) if isinstance(nid, str) else None
        if node is None or node.operator_id != op or self.node_status(nid, h) != "Active":  # type: ignore[attr-defined]
            raise _error("a statement is by an active node of its operator (ADR 0018 §3.2 item 10)")
        if not verify(node.public_key, self.network_id, f"{PUBLISH}/node", body, payload["node_signature"]):
            raise _error("invalid node signature on the statement")
        self._next(body["number"], self.state.offices[own]["said"], "its statements in this term")  # type: ignore[attr-defined]
        if kind not in KINDS:
            raise _error(f"kind is one of {KINDS}")
        self._spoken_for(own, name, kind, h)
        self._evidence(body["document_hash"], "document_hash")  # type: ignore[attr-defined]
        self._statement_fits(body, h)
        longest = self.params.office_report_period
        if not _int(body["valid_until"]) or not h < body["valid_until"] <= h + longest:
            raise _error(f"valid_until must be above the height {h} and at most office_report_period ({longest}) ahead")
        period, book = self.state.office_period[NOW], self.state.office_statements
        before = [sid for sid, s in book.items() if s["office"] == name and s["kind"] == kind]
        if kind == REPORT and name in period["reported"] or kind == JOINT and period["joint"]:
            raise _error("there is one such report in each period (ADR 0018 §3.2 item 14)")
        if kind in (CALL, ASSESSMENT) and sum(
                s["office"] == name and s["kind"] in (CALL, ASSESSMENT) for s in book.values()) >= OPEN_STATEMENTS:
            raise _error(f"{name} has {OPEN_STATEMENTS} calls and assessments whose time isn't up (ADR 0018 §3.2 item 14)")
        sid = statement_id(body)

        def commit() -> None:
            self.state.offices[own]["said"] = body["number"]
            if kind == REPORT:
                self.state.office_period[NOW]["reported"] = sorted([*period["reported"], name])
                if self.state.offices[name]["holder"] is not None:  # also by the chair, for a holder that is absent
                    self.state.offices[name]["missed"] = 0
            elif kind == JOINT:
                self.state.office_period[NOW]["joint"] = True
            if kind in (REPORT, JOINT):
                for old in before:
                    self._end_statement(old, REPLACED)
            self.state.office_statements[sid] = {
                "office": name, "kind": kind, "operator_id": op, "to": body["to"], "published_at": h,
                "valid_until": body["valid_until"], "answers": {}, "offices": {own: {"operator_id": op, "answer": AGREE}}}
            self._schedule(body["valid_until"], STATEMENT, sid)  # type: ignore[attr-defined]
        return commit

    def _end_statement(self, sid: str, how: str) -> None:
        self.office_events.append(("closed", sid, how, self.state.office_statements.pop(sid)))

    # -- an answer --------------------------------------------------------------------------------------------------
    def may_answer(self, op: str, statement: dict[str, Any], height: int) -> bool:
        """Members that count and validators' operators, and to a call to them, those of gateways too (item 13)."""
        return op in self.in_a_group(height) or statement["to"] == GATEWAYS and any(  # type: ignore[attr-defined]
            g["operator_id"] == op and g["stopped_at"] is None for g in self.state.gateways.values())

    def _validate_statement_answer(self, payload: Any):
        body = self._body(payload, {"network_id", "operator_id", "statement_id", "number", "answer", "reasons_hash"},  # type: ignore[attr-defined]
                          {"operator_signature"}, "answer to a statement", needs_validators=False)
        self._has_presidium()  # type: ignore[attr-defined]
        op, h, sid = self._operator_signed(body, payload, ANSWER), self._exec_height(), body["statement_id"]  # type: ignore[attr-defined]
        statement = self.state.office_statements.get(sid) if isinstance(sid, str) else None
        if statement is None:
            raise _error(f"no open statement {sid}")
        mine = self.group_of(op)  # type: ignore[attr-defined]
        if self.group_of(statement["operator_id"]) == mine:  # type: ignore[attr-defined]
            raise _error("nobody answers its own statement")
        if not self.may_answer(op, statement, h):
            raise _error("members that count and validators' operators answer, and to a call to the gateways, theirs too "
                         "(ADR 0018 §3.2 item 13)")
        # An owner has one answer, through whichever of its operators.
        said = {who: a for who, a in statement["answers"].items() if self.group_of(who) == mine}  # type: ignore[attr-defined]
        self._next(body["number"], max((a["number"] for a in said.values()), default=0), "its owner's answers to this statement")  # type: ignore[attr-defined]
        if body["answer"] not in ANSWERS:
            raise _error(f"answer is one of {ANSWERS}")
        if body["reasons_hash"] is not None or body["answer"] == DISAGREE:
            self._evidence(body["reasons_hash"], "reasons_hash")  # type: ignore[attr-defined]
        office = self.office_of(op)  # type: ignore[attr-defined]

        def commit() -> None:
            now = self.state.office_statements[sid]
            now["answers"] = {**{who: a for who, a in now["answers"].items() if who not in said},
                              op: {"number": body["number"], "answer": body["answer"]}}
            # A holder speaks for its office, also if it leaves that later; its owner never for two.
            offices = {name: a for name, a in now["offices"].items() if self.group_of(a["operator_id"]) != mine}  # type: ignore[attr-defined]
            now["offices"] = offices if office is None else {
                **offices, office: {"operator_id": op, "answer": body["answer"]}}
        return commit

    def of_the_presidium(self, statement: dict[str, Any]) -> bool:
        """At least four offices agree, the author's own included, and of four owners. Empty offices don't lower that number."""
        agree = {self.group_of(a["operator_id"]) for a in statement["offices"].values() if a["answer"] == AGREE}  # type: ignore[attr-defined]
        return len(agree) >= OF_THE_PRESIDIUM

    # -- without an operation ----------------------------------------------------------------------------------------
    def _statement_schedule(self, sid: str) -> None:
        if sid in self.state.office_statements:
            self._end_statement(sid, TIME_UP)

    def check_statements(self) -> None:
        s = self.state
        if bool(s.offices) != bool(s.office_period) or s.office_statements and not s.offices:
            raise RuntimeError("there is a period, or a statement, without offices")
        due = {(int(at), sid) for at, entries in s.schedule.items() for kind, sid, *_ in entries if kind == STATEMENT}
        count: dict[Any, int] = {}
        for sid, x in s.office_statements.items():
            if (x["valid_until"], sid) not in due or x["valid_until"] <= s.height:
                raise RuntimeError("an open statement is not scheduled to end")
            key = (x["office"], "said" if x["kind"] in (CALL, ASSESSMENT) else x["kind"])
            count[key] = count.get(key, 0) + 1
        if any(n > (OPEN_STATEMENTS if what == "said" else 1) for (_, what), n in count.items()):
            raise RuntimeError("an office has more open statements than it may")
        if s.office_period and not s.office_period[NOW]["from"] <= s.height + 1 <= s.office_period[NOW]["ends"]:
            raise RuntimeError("the period of reports is not the one that runs")

    def _statement_handlers(self) -> dict[str, Any]:
        return {PUBLISH: self._validate_statement, ANSWER: self._validate_statement_answer}

"""The Presidium's seven offices, and who holds them (ADR 0018 §3.1, checks 1 to 6, 12, 13, 15 and 16 of §6)."""

from __future__ import annotations

import copy
import random
from collections import Counter
from dataclasses import replace

import pytest
from test_members import Members
from test_rule_changes import Voting, force
from test_validators import NET, NOTICE, key

from dgi.canonical import hash_value
from dgi.consensus import (
    OFFICES,
    ConsensusParams,
    GenesisError,
    check_params,
    office_lead,
)
from dgi.nodes import build_exit_node, build_suspend
from dgi.offices import (
    ABSENCE,
    AGAINST,
    CANDIDATE_CODES,
    HOLDER_CODES,
    LEAVE,
    OPERATIONS,
    STAND,
    VOTE,
    build_absence,
    build_candidacy,
    build_candidate_vote,
    build_holder_vote,
    build_leave_office,
    candidacy_id,
)
from dgi.presence import build_join_network, build_leave_network
from dgi.provenance import ModelProvenance, NodeSpec, RuntimeProvenance
from dgi.registry import (
    BlockContext,
    Context,
    StateMachine,
    build_activation,
    build_registration,
)
from dgi.seats import rank
from dgi.state import RegistryState
from dgi.statements import (
    ADDRESSEES,
    ANSWER,
    BASED_ON,
    CALLS,
    PUBLISH,
    REPORT,
    STATEMENT_OPERATIONS,
    build_statement,
    build_statement_answer,
)
from dgi.statetree import full_root
from dgi.validators import (
    address_of,
    build_affiliation_proposal,
    build_approval,
    proposal_id,
)

DOCUMENT, PROOF = hash_value("what it intends to do"), hash_value("evidence")
TERM, PERIOD = 210, 30
ENDS = {name: TERM * (i + 1) // 7 for i, name in enumerate(OFFICES)}
RESEARCH, OPERATIONS_, COORDINATION, SECURITY, KNOWLEDGE, INNOVATION, ETHICS = OFFICES
FIELDS = ("offices", "office_candidacies", "office_supported", "office_candidates", "office_served", "office_draw",
          "office_statements", "office_period")


def one_ticket_each(m: StateMachine, draw: dict | None, book: dict) -> None:
    """No owner has two in an open draw, whenever it was known to be one."""
    if draw is not None and draw["drawn_at"] is None:
        owners = [m.group_of(book[cid]["operator_id"]) for who, cid in draw["candidates"].items()
                  if cid in book and who not in draw.get("struck", ())]
        assert len(owners) == len(set(owners))


class Presidium(Voting):
    """Six validators, ``op-0`` and on, and nine members, ``m-0`` and on, each with a node and on an owner of its own. Every
    block checks what has to hold at every height."""

    def __init__(self, m: int = 9, on: bool = True, nodes: bool = True, n: int = 6, **params) -> None:
        self.beacons, self.drawn = True, []
        self.reports = True  # each holder with an active node reports in the last block of every period
        self.extra: list = []  # operations to go into the next block, whoever makes it
        self.results: dict[int, list] = {}
        params = {"office_term": TERM, "office_report_period": PERIOD, "block_interval_ms": 0, **params}
        super().__init__(m, n, term=100_000, presidium=on, **params)
        self.node_of: dict[str, str] = {}
        if nodes:
            self.run_nodes(*(o for o in self.keys))

    def block(self, *ops, misbehaviour=(), signers=None):
        draw = self.m.state.office_draw.get("last")
        if self.beacons and draw is not None and draw["drawn_at"] is None:
            ops = (*ops, ("beaconRound", self.m.beacon_round("seed")))
        ops, self.extra = (*ops, *self.extra), []
        period = self.m.state.office_period.get("now")
        if self.reports and period and self.height + 1 == period["ends"]:
            ops = (*[self.reports_on(n) for n in self.holders() if n not in period["reported"] and self.speaker(self.holder(n))], *ops)
        out = super().block(*ops, misbehaviour=misbehaviour, signers=signers)
        self.results[self.height] = [(r.code, r.log) for r in out]
        self.m.check_indexes()
        for e in self.m.office_events:
            if e[0] == "drawn":
                self.drawn.append(e[1])
        s, h = self.m.state, self.height
        one_ticket_each(self.m, s.office_draw.get("last"), s.office_candidacies)
        held = {n: o for n, o in s.offices.items() if o["holder"]}
        chair = self.m.chair()
        assert (chair is None) == (not held)  # check 4
        assert chair is None or all(s.offices[chair]["ends"] <= o["ends"] for o in held.values())
        assert all(h < o["ends"] <= h + 2 * self.m.params.office_term for o in held.values())
        return out

    def run_nodes(self, *ops: str) -> None:
        """All in one block."""
        sent = []
        for op in ops:
            nid = f"node-{op}-{self.height}"
            spec = NodeSpec(node_id=nid, operator_id=op, role="hypothesis", model=ModelProvenance("m", "fam", "mock"),
                            runtime=RuntimeProvenance("rt", "1"))
            sent += [("registerNode", build_registration(NET, spec, self.okey(op), key(nid))),
                     ("activateNode", build_activation(NET, nid, self.okey(op)))]
            self.node_of[op] = nid
        self.ok(*sent)

    def office(self, name: str) -> dict:
        return self.m.state.offices[name]

    def holder(self, name: str) -> str | None:
        return self.office(name)["holder"]

    def holders(self) -> dict[str, str]:
        return {n: o["holder"] for n, o in self.m.state.offices.items() if o["holder"]}

    # -- payloads
    def stands(self, op: str, *offices: str, **kw) -> tuple[str, dict]:
        number = self.m.state.office_candidates.get(op, {"number": 0})["number"] + 1
        return STAND, build_candidacy(NET, **{"operator_id": op, "operator_key": self.okey(op), "number": number,
                                              "offices": list(offices), "document_hash": DOCUMENT,
                                              "valid_until": self.height + 50, **kw})

    def says_of(self, cid: str, op: str, code: str | None = None, **kw) -> tuple[str, dict]:
        last = self.m.state.office_candidacies.get(cid, {"votes": {}})["votes"].get(op, {"number": 0})["number"]
        return VOTE, build_candidate_vote(NET, **{"operator_id": op, "operator_key": self.okey(op), "candidacy_id": cid,
                                                  "number": last + 1, "reason_code": code, "evidence_hash": code and PROOF, **kw})

    def against(self, name: str, op: str, code: str | None = "silent", **kw) -> tuple[str, dict]:
        o = self.office(name)
        return AGAINST, build_holder_vote(NET, **{
            "operator_id": op, "operator_key": self.okey(op), "office": name, "since": o["since"],
            "number": o["votes"].get(op, {"number": 0})["number"] + 1, "reason_code": code, "evidence_hash": code and PROOF, **kw})

    def gives_up(self, op: str, **kw) -> tuple[str, dict]:
        name = self.m.office_of(op)
        return LEAVE, build_leave_office(NET, **{"operator_id": op, "operator_key": self.okey(op),
                                                 "since": self.office(name)["since"] if name else None, **kw})

    def absent(self, op: str, until: int, **kw) -> tuple[str, dict]:
        return ABSENCE, build_absence(NET, **{"operator_id": op, "operator_key": self.okey(op), "until": until,
                                              "since": self.office(self.m.office_of(op))["since"], **kw})

    def leaves(self, op: str) -> tuple[str, dict]:
        return "leaveNetwork", build_leave_network(NET, operator_id=op, operator_key=self.okey(op),
                                                   number=self.m.state.operator_presence.get(op, {"number": 0})["number"] + 1)

    def returns(self, op: str) -> tuple[str, dict]:
        return "joinNetwork", build_join_network(NET, operator_id=op, operator_key=self.okey(op),
                                                 number=self.m.state.operator_presence[op]["number"] + 1)

    def finds(self, subject: str, group: str | None) -> None:
        """All validators find who controls this operator."""
        p = build_affiliation_proposal(
            NET, operator_id="op-0", operator_key=self.okeys[0], subject=subject, group=group, evidence_hash=PROOF,
            version=self.m.state.validator_affiliations.get(subject, {}).get("findings", 0) + 1, valid_until=self.until())
        self.ok(("proposeAffiliation", p))
        pid = proposal_id("proposeAffiliation", p["body"])
        self.ok(*[("approveValidatorChange", build_approval(NET, proposal_id=pid, validator_key=k)) for k in self.vkeys[:5]])

    def speaker(self, op: str) -> str | None:
        """A node of its that is active in the next block."""
        return next((nid for nid, rec in self.m.state.nodes.items()
                     if rec.operator_id == op and self.m.node_status(nid, self.height + 1) == "Active"), None)

    def publishes(self, op: str, what: str, name: str | None, **kw) -> tuple[str, dict]:
        """``name``: the office it speaks for."""
        own = self.m.office_of(op)
        node = kw.pop("node_id", None) or self.speaker(op) or self.node_of[op]
        said = {"since": self.office(own)["since"], "number": self.office(own)["said"] + 1} if own else {"since": 1, "number": 1}
        return PUBLISH, build_statement(NET, **{
            "operator_id": op, "operator_key": self.okey(op), "node_id": node, "node_key": key(node), "kind": what, "office": name,
            "document_hash": DOCUMENT, "valid_until": self.height + 11, **said, **kw})

    def reports_on(self, name: str, op: str | None = None, **kw) -> tuple[str, dict]:
        basis = {"report": BASED_ON[name][0], "height": self.height, "hash": PROOF}
        return self.publishes(op or self.holder(name), REPORT, name, **{"basis": basis, **kw})

    def answers(self, sid: str, op: str, agrees: bool = True, **kw) -> tuple[str, dict]:
        said = self.m.state.office_statements.get(sid, {"answers": {}})["answers"]
        last = max((a["number"] for who, a in said.items() if self.m.group_of(who) == self.m.group_of(op)), default=0)
        return ANSWER, build_statement_answer(NET, **{
            "operator_id": op, "operator_key": self.okey(op), "statement_id": sid, "number": last + 1,
            "answer": "agree" if agrees else "disagree", "reasons_hash": None if agrees else PROOF, **kw})

    # -- what takes several blocks
    def stand(self, op: str, *offices: str, **kw) -> str:
        what = self.stands(op, *offices, **kw)
        self.ok(what)
        return candidacy_id(what[1]["body"])

    def accept(self, *cids: str, no: int = 0) -> None:
        """Every member that may says yes, in one block."""
        book = self.m.state.office_candidacies
        self.pass_until(max(book[c]["applied_at"] for c in cids) + NOTICE)
        self.ok(*[self.says_of(c, op) for c in cids
                  for op in self.m.member_voters(book[c]["operator_id"], self.m.counted_members(self.height + 1))])

    def accepted(self, op: str, *offices: str, **kw) -> str:
        cid = self.stand(op, *offices, **kw)
        self.accept(cid)
        return cid

    def wait(self, until) -> None:
        for _ in range(60):
            if until():
                return
            self.ok()
        raise AssertionError("what the test waits for never happens")

    def fill(self, name: str, op: str) -> None:
        self.accepted(op, name)
        self.wait(lambda: self.m.office_of(op) == name)

    def accept_change(self, **to) -> int:
        """A change of the rules that everybody accepts. The height at which it takes effect."""
        cid = self.moves("m-5", **to)
        self.to_vote(cid)
        self.votes(cid, *[op for op in self.keys if self.can(cid, op)])
        self.count(cid)
        assert self.open[cid]["accepted"]
        return self.open[cid]["effective_at"]

    def fill_all(self) -> dict[str, str]:
        """Validators and members, seven at once, each for one office."""
        who = dict(zip(OFFICES, ("m-0", "op-0", "m-1", "op-1", "m-2", "op-2", "m-3")))
        self.accept(*[self.stand(op, name) for name, op in who.items()])
        self.wait(lambda: len(self.holders()) == 7)
        assert self.holders() == who
        return who


@pytest.fixture
def c() -> Presidium:
    return Presidium()


# -- the seven offices (item 1) ---------------------------------------------------------------------------------------------

def test_a_network_starts_with_seven_empty_offices_whose_terms_end_one_after_the_other():
    c = Presidium(nodes=False)
    assert OFFICES == ("research", "operations", "coordination", "security", "knowledge", "innovation", "ethics")
    assert {n: o["ends"] for n, o in c.m.state.offices.items()} == ENDS == dict(zip(OFFICES, range(30, 211, 30)))
    assert not c.holders() and c.m.chair() is None
    c.pass_until(TERM + 5)  # and stays so where nobody stands
    assert not c.holders() and not c.m.state.office_draw


def test_without_a_presidium_there_is_nothing_of_it_and_its_operations_are_refused():
    c = Presidium(on=False)
    assert not any(getattr(c.m.state, f) for f in FIELDS)
    since = {"since": 1}
    for op, p in (c.stands("m-0", RESEARCH), c.says_of("oc-1", "m-1"), c.gives_up("m-0", **since),
                  (ABSENCE, build_absence(NET, operator_id="m-0", operator_key=c.okey("m-0"), since=1, until=99)),
                  (AGAINST, build_holder_vote(NET, operator_id="m-0", operator_key=c.okey("m-0"), office=RESEARCH, since=1, number=1))):
        c.refused(op, p, "has no Presidium")
    assert {f.name for f in ConsensusParams.__dataclass_fields__.values() if "office" in f.name or f.name == "presidium"} == {
        "presidium", "office_term", "office_terms_in_a_row", "office_report_period"}
    assert ConsensusParams().presidium is False


def test_what_a_genesis_may_say():
    good = ConsensusParams(presidium=True)
    check_params(good, 4)
    assert (good.office_term, good.office_report_period, good.office_terms_in_a_row) == (30_000_000, 2_600_000, 2)
    for change, match in (({"presidium": 1}, "true or false"), ({"presidium": None}, "true or false"), ({"office_term": 0}, "office_term"),
                          ({"office_term": 7 * 2_600_000 - 1}, "7 times office_report_period"), ({"office_terms_in_a_row": 0}, "in_a_row"),
                          ({"office_report_period": True}, "office_report_period"),
                          ({"office_term": 84, "office_report_period": 12, "block_interval_ms": 0}, "too short to draw")):
        with pytest.raises(GenesisError, match=match):
            check_params(replace(good, **change), 4)
    check_params(replace(good, office_term=7 * 2_600_000), 4)
    check_params(replace(good, office_term=85, office_report_period=12, block_interval_ms=0), 4)
    check_params(replace(good, presidium=False, office_term=1), 4)  # nothing rests on it then
    with pytest.raises(GenesisError, match="names members"):
        replace(Members().genesis, governance=None, params=good)


# -- check 1: who can do what ---------------------------------------------------------------------------------------------------

def test_a_member_and_a_validators_operator_stand_are_accepted_drawn_and_hold_an_office(c):
    a, b = c.stand("m-0", RESEARCH, ETHICS), c.stand("op-0", OPERATIONS_)
    assert c.m.state.office_candidacies[a] == {"operator_id": "m-0", "offices": [RESEARCH, ETHICS], "applied_at": c.height - 1,
                                              "document_hash": DOCUMENT, "valid_until": c.height + 48, "votes": {}}
    c.accept(a, b)
    draw = c.m.state.office_draw["last"]
    assert (draw["number"], draw["office"], draw["candidates"], draw["listed_at"]) == (1, RESEARCH, {"m-0": a}, c.height)
    c.ok()
    at = c.height
    assert c.m.state.office_draw["last"] | {"drawn_at": at, "winner": a} == c.m.state.office_draw["last"]
    assert c.office(RESEARCH) == {"holder": "m-0", "since": at + 1, "ends": ENDS[RESEARCH], "empty_since": None, "next": None,
                                  "absent_until": None, "votes": {}, "said": 0, "missed": None}
    assert a not in c.m.state.office_candidacies and c.m.state.office_candidates["m-0"] == {"number": 1, "open": None}
    c.ok()
    c.ok()
    assert c.holders() == {RESEARCH: "m-0", OPERATIONS_: "op-0"}


def test_who_can_stand(c):
    c.strangers("x", "y")
    c.run_nodes("x")
    c.refused(*c.stands("x", RESEARCH), "only a member that counts")  # with a node, in neither group
    c.refused(*c.stands("nobody", RESEARCH), "not registered")
    c.refused(*c.stands("m-0"), "one or more of")
    c.refused(*c.stands("m-0", ETHICS, RESEARCH), "in this order")
    c.refused(*c.stands("m-0", ETHICS, ETHICS), "each once")
    c.refused(*c.stands("m-0", "treasury"), "one or more of")
    c.refused(*c.stands("m-0", RESEARCH, document_hash="none"), "document_hash")
    c.refused(*c.stands("m-0", RESEARCH, number=2), "number is 1")
    c.refused(*c.stands("m-0", RESEARCH, valid_until=c.height + 1), "valid_until")
    c.refused(*c.stands("m-0", RESEARCH, valid_until=c.height + 500), "valid_until")
    c.refused(*c.stands("m-0", RESEARCH, operator_key=c.okey("m-1")), "signature")
    c.ok(("exitNode", build_exit_node(NET, node_id=c.node_of["m-1"], operator_id="m-1", operator_key=c.okey("m-1"), version=0)))
    c.refused(*c.stands("m-1", RESEARCH), "runs no active node")
    c.stand("m-0", RESEARCH)
    c.refused(*c.stands("m-0", ETHICS), "a candidate already")
    c.one_owner("m-2", "m-3")
    member = c.counted()
    out = "m-3" if "m-2" in member else "m-2"
    c.refused(*c.stands(out, RESEARCH), "only a member that counts")  # one of an owner's members counts


def test_a_candidacy_ends_by_itself_and_can_be_made_again_or_taken_back(c):
    cid = c.stand("m-0", RESEARCH, valid_until=c.height + 10)
    c.ok(c.gives_up("m-0", candidacy_id=cid))
    assert not c.m.state.office_candidacies and c.m.office_events == [("ended", cid, "taken_back")]
    c.refused(*c.gives_up("m-0", candidacy_id=cid), "no open candidacy")
    again = c.stand("m-0", RESEARCH, valid_until=c.height + 10)
    c.refused(*c.gives_up("m-1", candidacy_id=again), "is not operator m-1's")
    c.refused(*c.gives_up("m-0", candidacy_id=again, since=1), "the other is null")
    c.refused(*c.gives_up("m-0"), "holds no office")
    until = c.m.state.office_candidacies[again]["valid_until"]
    c.pass_until(until - 1)
    assert again in c.m.state.office_candidacies
    c.ok()
    assert c.height == until and not c.m.state.office_candidacies and c.m.office_events == [("ended", again, "expired")]
    c.stand("m-0", RESEARCH)
    assert c.m.state.office_candidates["m-0"]["number"] == 3


def test_the_members_accept_a_candidate_with_more_than_half_of_all_of_them():
    c = Presidium(9)  # eight can vote on a ninth
    cid = c.stand("m-0", RESEARCH)
    c.refused(*c.says_of(cid, "m-1"), "until then there is time to look")
    c.pass_until(c.m.state.office_candidacies[cid]["applied_at"] + NOTICE)
    c.refused(*c.says_of(cid, "m-0"), "never on its own owner")
    c.refused(*c.says_of(cid, "op-0"), "only a member that counts")
    c.refused(*c.says_of("oc-0", "m-1"), "no open candidacy")
    c.refused(*c.says_of(cid, "m-1", "ugly"), "reason_code is one of")
    c.refused(*c.says_of(cid, "m-1", "unfit", evidence_hash=None), "evidence_hash")
    c.refused(*c.says_of(cid, "m-1", number=2), "number is 1")
    c.ok(*[c.says_of(cid, f"m-{i}") for i in (1, 2, 3, 4)])
    tally = c.m.candidate_tally(c.m.state.office_candidacies[cid], c.m.counted_members(c.height))
    assert (tally["yes"], tally["of"], tally["enough"]) == (4, 8, False) and len(tally["not_voted"]) == 4
    c.ok()
    assert not c.m.state.office_draw  # exactly half
    c.ok(c.says_of(cid, "m-5"), c.says_of(cid, "m-1", "undisclosed"))
    c.ok()
    assert not c.m.state.office_draw  # one of them thought again
    c.ok(c.says_of(cid, "m-6"))
    assert c.m.state.office_draw["last"]["candidates"] == {"m-0": cid}
    assert "unfit" in CANDIDATE_CODES and "silent" in HOLDER_CODES


def test_with_an_even_number_of_votes_against_one_more_is_needed_than_half(c):
    """A validators' operator is no member, so all nine vote on it: five are enough, and four aren't."""
    cid = c.stand("op-0", RESEARCH)
    c.pass_until(c.height + NOTICE)
    c.ok(*[c.says_of(cid, f"m-{i}") for i in range(4)])
    c.ok()
    assert not c.m.state.office_draw
    c.ok(c.says_of(cid, "m-4"))
    assert c.m.state.office_draw["last"]["candidates"] == {"op-0": cid}


def test_with_too_few_members_nobody_is_accepted_and_only_the_validators_vote_a_holder_out():
    c = Presidium(6)
    c.fill(RESEARCH, "op-0")
    cid = c.accepted("op-1", OPERATIONS_, ETHICS)
    assert c.m.state.office_draw["last"]["drawn_at"] is None
    c.ok(c.leaving("m-0"), c.leaving("m-1"))  # four are left, and the list is fixed already
    assert c.holder(OPERATIONS_) == "op-1"
    cid = c.stand("op-2", ETHICS)
    c.pass_until(c.height + NOTICE)
    c.ok(*[c.says_of(cid, f"m-{i}") for i in (2, 3, 4, 5)])
    c.ok(*[c.against(OPERATIONS_, f"m-{i}") for i in (2, 3, 4, 5)])
    c.ok()
    assert c.m.state.office_draw["last"]["office"] == OPERATIONS_ and c.holder(OPERATIONS_) == "op-1"
    c.ok(*[c.against(OPERATIONS_, f"op-{i}") for i in (0, 2, 3)])
    assert c.holder(OPERATIONS_) is None and ("left", OPERATIONS_, "op-1", "voted_out") in c.m.office_events


def test_either_group_votes_a_holder_out_with_more_than_half():
    c = Presidium(9)
    c.fill_all()
    own = c.against(RESEARCH, "m-0")
    c.refused(*own, "never on its own owner")
    c.refused(*c.against(RESEARCH, "m-1", "ugly"), "reason_code is one of")
    c.refused(*c.against(RESEARCH, "m-1", None, number=2), "number is 1")
    c.refused(*c.against(RESEARCH, "m-1", since=1), "began at height")
    c.refused(*c.against(RESEARCH, "m-1", office="treasury"), "nobody holds an office")
    c.strangers("x")
    c.refused(*c.against(RESEARCH, "x"), "only a member that counts, or an operator with a validator")
    # Members: eight may vote on m-0. Four are half.
    c.ok(*[c.against(RESEARCH, f"m-{i}") for i in (1, 2, 3, 4)])
    assert c.m.holder_tally(c.office(RESEARCH), c.height)["members"] == {"against": 4, "of": 8, "enough": False}
    c.ok(c.against(RESEARCH, "m-4", None), c.against(RESEARCH, "m-5"))  # one takes it back
    assert c.holder(RESEARCH) == "m-0"
    # The groups aren't added up: three of six validators are half as well.
    c.ok(*[c.against(RESEARCH, f"op-{i}") for i in (0, 1, 2)])
    tally = c.m.holder_tally(c.office(RESEARCH), c.height)
    assert (tally["validators"]["against"], tally["validators"]["of"]) == (30, 60) and c.holder(RESEARCH) == "m-0"
    c.ok(c.against(RESEARCH, "m-4"))
    assert c.holder(RESEARCH) is None and c.office(RESEARCH)["empty_since"] == c.height and not c.office(RESEARCH)["votes"]
    # The holder's own validator isn't counted: three of the five others are more than half.
    before = {f: copy.deepcopy(getattr(c.m.state, f)) for f in ("governance_members", "operator_presence")}
    powers = c.powers()
    c.ok(*[c.against(OPERATIONS_, f"op-{i}") for i in (1, 2)])
    assert c.holder(OPERATIONS_) == "op-0"
    c.ok(c.against(OPERATIONS_, "op-3"))
    assert c.holder(OPERATIONS_) is None
    assert powers == c.powers() and all(getattr(c.m.state, f) == v for f, v in before.items())  # it costs nothing else
    c.fill(OPERATIONS_, "op-0")  # and it can stand again


def test_a_vote_against_a_holder_ends_with_its_term_and_isnt_kept_for_the_next():
    c = Presidium()
    c.fill(ETHICS, "m-0")
    c.ok(*[c.against(ETHICS, f"m-{i}") for i in (1, 2, 3, 4)])
    old = c.against(ETHICS, "m-5")
    c.ok(c.gives_up("m-0"))
    assert c.m.office_events[0] == ("left", ETHICS, "m-0", "gave_up")
    c.fill(ETHICS, "m-0")
    assert not c.office(ETHICS)["votes"]
    c.refused(*old, "began at height")


def test_what_somebody_said_against_a_holder_counts_no_more_once_it_has_left():
    c = Presidium()
    c.fill(ETHICS, "m-0")
    c.ok(*[c.against(ETHICS, f"op-{i}") for i in (1, 2, 3)])
    c.ok(c.leaves("op-1"), c.against(ETHICS, "op-4"))  # its power is there for two more blocks
    assert c.holder(ETHICS) == "m-0"
    c.ok(c.against(ETHICS, "op-5"))
    assert c.holder(ETHICS) is None


def test_the_holder_gives_its_office_up_and_announces_one_absence(c):
    c.fill(ETHICS, "m-0")
    h = c.height + 1
    for until in (h, h + PERIOD + 1, True, None, "9"):
        c.refused(*c.absent("m-0", until), "until must be")
    c.refused(*c.absent("m-0", h + 1, since=1), "began at height")
    c.refused(ABSENCE, build_absence(NET, operator_id="m-1", operator_key=c.okey("m-1"), since=1, until=h + 1), "holds no office")
    c.ok(c.absent("m-0", h + PERIOD))
    assert c.office(ETHICS)["absent_until"] == h + PERIOD
    c.refused(*c.absent("m-0", h + PERIOD), "once a term")
    c.refused(*c.gives_up("m-0", since=1), "began at height")
    c.ok(c.gives_up("m-0"))
    assert c.holder(ETHICS) is None and c.office(ETHICS)["ends"] == ENDS[ETHICS]


# -- the draw (item 5) -------------------------------------------------------------------------------------------------------------

def test_a_later_round_decides_among_the_candidates_of_a_list_that_was_fixed_first():
    c = Presidium()
    c.beacons = False
    cids = {op: c.stand(op, ETHICS) for op in ("m-0", "m-1", "op-0")}
    c.pass_until(c.height + NOTICE)
    c.ok(("beaconRound", c.m.beacon_round("seed")), *[c.says_of(cid, f"m-{i}") for cid in cids.values() for i in range(2, 9)])
    draw = copy.deepcopy(c.m.state.office_draw["last"])
    assert draw["candidates"] == dict(sorted(cids.items())) and draw["listed_at"] == c.height
    c.ok()
    assert c.m.state.office_draw["last"] == draw  # a round of the block that fixed the list is none
    late = c.accepted("m-2", ETHICS)
    c.ok(*[c.says_of(cids["m-0"], f"m-{i}", "other") for i in range(2, 9)])  # and nobody votes on the list any more
    value = c.m.beacon_round("seed")
    c.ok(("beaconRound", value))
    first = rank(value["value"], 1, list(cids))[0]
    assert c.holder(ETHICS) == first and late in c.m.state.office_candidacies
    assert c.m.state.office_draw["last"]["round"]["value"] == value["value"]
    c.ok()
    assert c.m.state.office_draw["last"]["number"] == 1  # the others wait for another office, or the next term


def test_the_draw_is_even():
    from dgi.seats import rank as order

    first = Counter(order(hash_value(str(i)), i, ["/a", "/b", "/c", "/d"])[0] for i in range(4000))
    assert all(900 < n < 1100 for n in first.values())


def test_the_office_that_waited_longest_is_drawn_first_and_one_at_a_time():
    c = Presidium(office_term=5 * TERM)
    who = c.fill_all()
    assert [d["office"] for d in c.drawn] == list(OFFICES)
    c.ok(c.gives_up(who[ETHICS]))
    c.ok(c.gives_up(who[KNOWLEDGE]))
    c.accept(c.stand("m-5", KNOWLEDGE, ETHICS), c.stand("m-6", KNOWLEDGE))
    c.wait(lambda: len(c.holders()) == 7)
    assert [d["office"] for d in c.drawn[-2:]] == [ETHICS, KNOWLEDGE]
    assert c.holder(ETHICS) == "m-5" and c.holder(KNOWLEDGE) == "m-6"


def test_a_candidate_without_a_node_isnt_drawn_and_one_that_left_isnt_either(c):
    c.beacons = False
    a, b = c.stand("m-0", ETHICS), c.stand("m-1", ETHICS)
    c.accept(a, b)
    c.ok(("exitNode", build_exit_node(NET, node_id=c.node_of["m-0"], operator_id="m-0", operator_key=c.okey("m-0"), version=0)),
         c.leaves("m-1"))
    assert b not in c.m.state.office_candidacies
    c.ok(("beaconRound", c.m.beacon_round("seed")))
    assert c.m.state.office_draw["last"]["winner"] is None and c.holder(ETHICS) is None
    assert ("ended", a, "no_node") in c.m.office_events and not c.m.state.office_candidacies
    c.ok()
    assert c.m.state.office_draw["last"]["number"] == 1


@pytest.mark.parametrize("why", ["no member any more", "its owner has an office by now"])
def test_who_may_hold_the_office_no_more_isnt_drawn(why):
    c = Presidium(office_term=5 * TERM)
    c.fill(RESEARCH, "op-0")
    c.ok(c.says("op-0", "acme"))
    c.beacons = False
    cid = c.accepted("m-0", ETHICS)
    assert c.m.state.office_draw["last"]["candidates"] == {"m-0": cid}
    c.ok(c.leaving("m-0") if why.startswith("no") else c.says("m-0", "acme", "op-0"))
    c.ok(("beaconRound", c.m.beacon_round("seed")))
    assert c.m.state.office_draw["last"]["winner"] is None and c.holders() == {RESEARCH: "op-0"}
    assert cid in c.m.state.office_candidacies  # it may be able to again


def test_a_node_that_its_operator_suspended_is_none(c):
    c.ok(("suspendNode", build_suspend(NET, node_id=c.node_of["m-0"], operator_id="m-0", operator_key=c.okey("m-0"),
                                       reason_hash=PROOF, version=0)))
    c.refused(*c.stands("m-0", ETHICS), "runs no active node")


def test_on_a_drand_network_the_draw_waits_for_the_round_that_the_list_named():
    from test_beacon import T0
    from test_beacon import test_beacon as drand_like

    from dgi.beacon import build_round

    tb, c = drand_like(), Presidium(nodes=False)
    m = StateMachine(NET, c.params, (), c.genesis_records(), tb.chain, None, c.genesis.governance)
    c.m, c.beacons, now = m, False, [T0]

    def block(*ops, misbehaviour=(), signers=None):
        h, now[0] = c.height + 1, now[0] + 1000
        ctx = BlockContext(height=h, network_id=NET, block_hash=f"b{h}", last_commit_round=0, time_ms=now[0])
        m.begin_block(ctx)
        out = [m.apply(op, p, Context(ctx, i)) for i, (op, p) in enumerate(ops)]
        m.end_block()
        m.check_indexes()
        return out

    c.block = block
    c.run_nodes("m-0")
    cid = c.accepted("m-0", ETHICS)
    round_ = m.state.beacon_uses["office:office-1"]["namings"][0][2]
    assert tb.chain.due_ms(round_) > now[0] + 10_000
    c.pass_until(c.height + 20)
    assert m.state.office_draw["last"]["drawn_at"] is None and round_ in m.state.beacon_relayable
    c.ok(("beaconRound", build_round(NET, round_, tb.sign(round_))))
    assert m.state.office_draw["last"]["winner"] == cid and c.holder(ETHICS) == "m-0"
    assert not m.state.beacon_uses and not m.state.beacon_wanted and not m.state.drand_rounds
    c.run_nodes("m-1")
    c.accepted("m-1", KNOWLEDGE)
    assert m.state.beacon_uses
    force(m, c.height + 2, presidium=False)
    c.ok()
    c.ok()
    assert not m.state.offices and not m.state.beacon_uses and not m.state.beacon_wanted


# -- check 2: one ticket and one office for each owner ----------------------------------------------------------------------------------

def test_an_owner_has_one_ticket_also_if_the_common_owner_is_declared_later():
    c = Presidium()
    c.beacons = False
    c.ok(c.says("op-0", "acme"), c.says("m-0", None), c.says("m-1", None))
    a, b, other = c.stand("m-0", ETHICS), c.stand("op-0", ETHICS), c.stand("m-2", ETHICS)
    c.pass_until(c.height + NOTICE)
    c.ok(*[c.says_of(cid, f"m-{i}") for cid in (a, b, other) for i in range(3, 9)], c.says("m-0", "acme", "op-0"))
    c.ok()
    assert c.m.group_of("m-0") == c.m.group_of("op-0") == "group/acme"
    assert set(c.m.state.office_draw["last"]["candidates"]) <= {"m-2", "group/acme"}
    c.beacons = True
    c.ok()
    c.ok(*([c.gives_up(c.holder(ETHICS))] if c.holder(ETHICS) == "m-2" else []))
    c.refused(*c.stands("op-0", RESEARCH), "a candidate already") if b in c.m.state.office_candidacies else None


def winners(c: Presidium, runs: int = 2000) -> Counter:
    """Which owner the draw gives the office to, for ``runs`` rounds that could come: by the state machine's own rules."""
    won, eligible = Counter(), c.m.in_a_group(c.height + 1)
    draw = c.m.state.office_draw["last"]
    for i in range(runs):
        for cid in c.m._drawn_order(draw, hash_value(f"round {i}")):
            op = c.m.state.office_candidacies.get(cid, {}).get("operator_id")
            if op and c.m._may_hold(draw["office"], op, eligible, c.height):
                won[c.m.group_of(op)] += 1
                break
    return won


def listed(*ops: str) -> tuple[Presidium, dict[str, str]]:
    """These are on the list for Ethics, in the order in which they stood, and no round has come. The first is ``acme``."""
    c = Presidium(office_term=5 * TERM)
    c.beacons = False
    c.ok(c.says(ops[0], "acme"))
    cids = {}
    for op in ops:
        cids[op] = c.stand(op, ETHICS)
    c.accept(*cids.values())
    assert sorted(c.m.state.office_draw["last"]["candidates"].values()) == sorted(cids.values())
    return c, cids


@pytest.mark.parametrize("a, b, struck", [("op-0", "op-1", "op-1"), ("op-1", "op-0", "op-0"), ("m-0", "m-1", None),
                                          ("m-0", "op-0", "group/acme"), ("op-0", "m-0", "m-0")])
def test_an_owner_keeps_one_ticket_if_it_is_known_to_be_one_after_the_list_was_fixed(a, b, struck):
    c, _ = listed(a, b, "m-5")
    before = c.m.state.office_draw["last"]
    assert "struck" not in before and abs(winners(c)["m-5"] - 667) < 90
    c.ok(c.says(b, "acme", a))
    draw = c.m.state.office_draw["last"]
    assert draw == {**before, "struck": draw["struck"]} and len(draw["struck"]) == 1  # the list stays as it was
    assert struck is None or draw["struck"] == [struck]  # the first, or the one that can still be drawn
    won = winners(c)
    assert set(won) == {"group/acme", "m-5"} and abs(won["m-5"] - 1000) < 100
    c.ok(("beaconRound", c.m.beacon_round("seed")))
    assert c.holder(ETHICS) in (a, b, "m-5") and c.m.state.office_draw["last"]["struck"] == draw["struck"]


def test_it_is_the_same_if_the_validators_find_it_or_in_the_block_of_the_round():
    for found in (True, False):
        c, _ = listed("op-0", "op-1", "m-5")
        order = rank(c.m.beacon_round("seed")["value"], 1, list(c.m.state.office_draw["last"]["candidates"]))
        if found:
            c.finds("op-1", "acme")
            assert c.m.state.office_draw["last"]["struck"] == ["op-1"]
            c.ok(("beaconRound", c.m.beacon_round("seed")))
        else:
            c.ok(("beaconRound", c.m.beacon_round("seed")), c.says("op-1", "acme", "op-0"))
        draw = c.m.state.office_draw["last"]
        assert draw["struck"] == ["op-1"] and draw["winner"] == draw["candidates"][next(w for w in order if w != "op-1")]


@pytest.mark.parametrize("how", ["takes the other back", "is found to stand alone", "leaves the network"])
def test_a_struck_ticket_doesnt_come_back(how):
    """By then its owner can know the round, and that this ticket is the one that would win."""
    c, cids = listed("op-0", "op-1", "m-5")
    c.ok(c.says("op-1", "acme", "op-0"))
    if how == "is found to stand alone":
        c.finds("op-1", None)
        assert c.m.group_of("op-1") == "op-1"
    else:
        c.ok(c.leaves("op-0") if how == "leaves the network" else c.gives_up("op-0", candidacy_id=cids["op-0"]))
    assert c.m.state.office_draw["last"]["struck"] == ["op-1"]
    won = winners(c)
    assert "op-1" not in won and (set(won) == {"m-5"}) == (how != "is found to stand alone")
    assert cids["op-1"] in c.m.state.office_candidacies  # it can be drawn for the next office
    c.ok(("beaconRound", c.m.beacon_round("seed")))
    assert c.holder(ETHICS) != "op-1"


def test_two_owners_on_one_list_and_three_operators_of_one():
    c, _ = listed("op-0", "op-1", "op-2", "op-3", "op-4")
    c.ok(c.says("op-1", "acme", "op-0"), c.says("op-3", "other"))
    c.ok(c.says("op-2", "acme", "op-0"), c.says("op-4", "other", "op-3"))
    assert c.m.state.office_draw["last"]["struck"] == ["op-1", "op-2", "op-4"]
    won = winners(c)
    assert set(won) == {"group/acme", "group/other"} and abs(won["group/acme"] - 1000) < 100


def test_a_struck_ticket_takes_none_from_another_owner():
    c, _ = listed("op-0", "op-1", "op-2")
    c.ok(c.says("op-1", "acme", "op-0"), c.says("op-2", "other"))
    c.finds("op-1", "other")  # it was the other's all along
    assert c.m.group_of("op-1") == c.m.group_of("op-2") == "group/other"
    assert c.m.state.office_draw["last"]["struck"] == ["op-1"] and set(winners(c)) == {"group/acme", "group/other"}


def test_operators_of_one_owner_stand_once_at_a_time():
    c = Presidium()
    c.ok(c.says("op-0", "acme"))
    c.ok(c.says("op-1", "acme", "op-0"))
    c.stand("op-0", ETHICS)
    c.refused(*c.stands("op-1", RESEARCH), "op-0 is a candidate already")


def test_an_owner_with_an_office_gets_no_second_one():
    c = Presidium()
    c.ok(c.says("op-0", "acme"))
    c.ok(c.says("op-1", "acme", "op-0"))
    c.fill(RESEARCH, "op-0")
    c.accepted("op-1", KNOWLEDGE, ETHICS)
    c.pass_until(c.height + 5)
    assert c.holders() == {RESEARCH: "op-0"} and c.m.state.office_draw["last"]["number"] == 1


def test_two_holders_found_to_be_one_owner_keep_the_office_held_longest():
    c = Presidium()
    c.fill(KNOWLEDGE, "op-1")
    c.fill(RESEARCH, "op-0")
    c.ok(c.says("op-0", "acme"))
    c.ok(c.says("op-1", "acme", "op-0"))
    assert c.holders() == {KNOWLEDGE: "op-1"} and ("left", RESEARCH, "op-0", "same_owner") in c.m.office_events


def test_who_is_next_in_an_office_and_is_found_to_hold_one_isnt_next_any_more():
    c = Presidium()
    c.fill(ETHICS, "m-0")
    c.pass_until(ENDS[KNOWLEDGE])
    c.fill(KNOWLEDGE, "op-1")
    c.pass_until(ENDS[ETHICS] - office_lead(c.m.params) - NOTICE - 2)
    c.accepted("op-0", ETHICS)
    c.pass_until(ENDS[ETHICS] - 5)
    assert c.office(ETHICS)["next"] == "op-0"
    c.ok(c.says("op-0", "acme"))
    c.ok(c.says("op-1", "acme", "op-0"))
    assert c.office(ETHICS)["next"] is None
    c.pass_until(ENDS[ETHICS])
    assert c.holder(ETHICS) is None


# -- check 3: terms ----------------------------------------------------------------------------------------------------------------------------

def at_end(c: Presidium, name: str, *ops: str) -> int:
    """These stand for the term after this one, in time. The height at which this one ends."""
    ends = c.office(name)["ends"]
    c.pass_until(ends - office_lead(c.m.params) - NOTICE - 2 - len(ops))
    if ops:
        c.accept(*[c.stand(op, name) for op in ops])
    return ends


def test_the_next_holder_is_drawn_before_the_end_and_takes_the_office_at_the_end():
    c = Presidium()
    c.fill(ETHICS, "m-0")
    ends = at_end(c, ETHICS, "m-1")
    c.pass_until(ends - office_lead(c.m.params) - 1)
    assert c.m.state.office_draw["last"]["number"] == 1 and c.office(ETHICS)["next"] is None
    c.ok()
    assert c.m.state.office_draw["last"]["listed_at"] == ends - office_lead(c.m.params) == c.height
    c.ok()
    assert c.office(ETHICS)["next"] == "m-1" and ("next", ETHICS, "m-1") in c.m.office_events
    c.refused(*c.stands("m-1", ETHICS, number=1), "number is 2")
    c.pass_until(ends - 1)
    assert c.holder(ETHICS) == "m-0"
    c.ok()
    assert c.office(ETHICS)["holder"] == "m-1" and c.office(ETHICS)["since"] == ends + 1 and c.office(ETHICS)["ends"] == ends + TERM
    assert c.m.office_events == [("left", ETHICS, "m-0", "term_over"), ("holds", ETHICS, "m-1")]


def test_who_is_next_isnt_any_more_once_it_gives_up_or_is_in_no_group():
    c = Presidium()
    c.fill(ETHICS, "m-0")
    ends = at_end(c, ETHICS, "m-0")
    c.wait(lambda: c.office(ETHICS)["next"] == "m-0")
    c.ok(c.gives_up("m-0"))  # and so doesn't go on
    assert c.holder(ETHICS) is None and c.office(ETHICS)["next"] is None and c.height < ends
    c = Presidium()
    c.fill(ETHICS, "m-0")
    ends = at_end(c, ETHICS, "m-1")
    c.wait(lambda: c.office(ETHICS)["next"] == "m-1")
    c.ok(c.leaving("m-1"))
    assert c.office(ETHICS)["next"] is None and c.holder(ETHICS) == "m-0"
    c.pass_until(ends)
    assert c.holder(ETHICS) is None


@pytest.mark.parametrize("draws", [False, True])
def test_a_term_ends_at_its_height_whatever_happened_with_the_draw(draws):
    c = Presidium()
    c.fill(ETHICS, "m-0")
    if draws:  # the list is fixed, and no round comes
        ends = at_end(c, ETHICS, "m-1")
        c.beacons = False
    else:
        ends = at_end(c, ETHICS)
    c.pass_until(ends - 1)
    assert c.holder(ETHICS) == "m-0"
    c.ok()
    assert c.holder(ETHICS) is None and c.office(ETHICS)["empty_since"] == ends
    if draws:  # filled late, it ends when it would have
        c.pass_until(ends + 20)
        c.beacons = True
        c.ok()
        assert c.holder(ETHICS) == "m-1" and c.office(ETHICS)["ends"] == ends + TERM


def test_an_office_filled_long_after_its_end_keeps_its_place_in_the_order():
    c = Presidium()
    c.pass_until(ENDS[RESEARCH] + 2 * TERM + 7)
    c.fill(RESEARCH, "m-0")
    assert c.office(RESEARCH)["ends"] == ENDS[RESEARCH] + 3 * TERM
    c.pass_until(ENDS[OPERATIONS_] + 3 * TERM - office_lead(c.m.params) - 5)
    c.fill(OPERATIONS_, "m-1")
    ends = c.office(OPERATIONS_)["ends"]
    assert ends in (ENDS[OPERATIONS_] + 3 * TERM, ENDS[OPERATIONS_] + 4 * TERM)


@pytest.mark.parametrize("before, more", [(1, 0), (0, 1)])
def test_an_office_filled_too_late_for_a_draw_of_the_next_term_is_held_for_that_term_too(before, more):
    c = Presidium()
    lead = office_lead(c.m.params)
    c.beacons = False
    c.pass_until(ENDS[ETHICS] - lead - before - 1 - NOTICE - 2)
    c.accepted("m-0", ETHICS)
    c.pass_until(ENDS[ETHICS] - lead - before - 1)
    c.ok(("beaconRound", c.m.beacon_round("seed")))
    assert c.holder(ETHICS) == "m-0" and c.height == ENDS[ETHICS] - lead - before
    assert c.office(ETHICS)["ends"] == ENDS[ETHICS] + more * TERM


def test_two_terms_in_a_row_and_no_third_until_a_full_term_outside():
    c = Presidium()
    c.fill(ETHICS, "m-0")
    ends = at_end(c, ETHICS, "m-0")
    c.pass_until(ends)
    assert c.holder(ETHICS) == "m-0" and c.office(ETHICS)["since"] == ends + 1
    assert c.m.state.office_served["m-0"] == {"terms": 2, "left": None}
    assert c.m.office_events == [("left", ETHICS, "m-0", "term_over"), ("holds", ETHICS, "m-0")]
    ends = at_end(c, ETHICS, "m-0")
    c.pass_until(ends)
    assert c.holder(ETHICS) is None and c.m.state.office_served["m-0"] == {"terms": 2, "left": ends}
    c.ok(c.gives_up("m-0", candidacy_id=c.m.state.office_candidates["m-0"]["open"]))
    c.accepted("m-0", *OFFICES, valid_until=c.height + 55)
    c.pass_until(c.height + 20)
    assert not c.holders()  # nor any other
    c.pass_until(ends + TERM - 20)
    cid = c.accepted("m-0", ETHICS)
    c.pass_until(ends + TERM - 1)
    assert not c.holders() and cid in c.m.state.office_candidacies
    c.ok()
    c.ok()
    assert c.holder(ETHICS) == "m-0" and c.m.state.office_served["m-0"]["terms"] == 1


def test_the_terms_of_one_owner_are_counted_together():
    c = Presidium(office_terms_in_a_row=1)
    c.ok(c.says("op-0", "acme"))
    c.ok(c.says("op-1", "acme", "op-0"))
    c.fill(RESEARCH, "op-0")
    c.ok(c.gives_up("op-0"))
    c.accepted("op-1", ETHICS)
    c.pass_until(c.height + 5)
    assert not c.holders()


# -- check 4: the chair -----------------------------------------------------------------------------------------------------------------------------

def test_the_chair_is_the_holder_whose_term_ends_next():
    c = Presidium()
    c.pass_until(TERM)
    who = c.fill_all()
    order = []
    while len(c.holders()) > 1 and c.height < 3 * TERM:
        chair = c.m.chair()
        assert c.holder(chair) == who[chair]
        if not order or order[-1] != chair:
            order.append(chair)
        c.ok()
    order.append(c.m.chair())
    assert order == list(OFFICES)[OFFICES.index(order[0]):] + list(OFFICES)[:OFFICES.index(order[0])] and len(order) == 7


def test_the_chair_passes_on_when_it_gives_up_and_back_when_its_office_is_filled_again():
    c = Presidium(office_term=5 * TERM)
    c.fill_all()
    first = c.m.chair()
    c.ok(c.gives_up(c.holder(first)))
    second = c.m.chair()
    assert OFFICES.index(second) == (OFFICES.index(first) + 1) % 7
    c.fill(first, "m-7")
    assert c.m.chair() == first and c.holder(first) == "m-7"


# -- check 5: no longer in a group ---------------------------------------------------------------------------------------------------------------------

def test_a_holder_that_is_in_neither_group_any_more_loses_its_office():
    c = Presidium()
    c.fill(ETHICS, "m-0")
    c.ok(c.leaving("m-0"))
    assert c.holder(ETHICS) is None and ("left", ETHICS, "m-0", "not_in_a_group") in c.m.office_events
    c.fill(ETHICS, "op-0")
    c.ok(c.exits(0))
    since = c.height
    c.wait(lambda: not c.holder(ETHICS))
    assert c.height - since <= 2 and sum(p for k, p in c.powers().items()) > 0


def test_a_holder_that_moves_from_one_group_to_the_other_stays():
    """A member whose owner gets a validator counts as a member no more, and is a validators' operator then."""
    c = Presidium()
    c.fill(ETHICS, "m-0")
    ends = c.office(ETHICS)["ends"]
    state = c.m.state
    record = copy.deepcopy(dict(state.validators[c.vkeys[0].public]))
    k = key("a validator of m-0").public
    state.validators[k] = {**record, "operator_id": "m-0", "address": address_of(k)}
    c.m._block_start_total = c.m._latest_total()
    c.ok()
    assert "m-0" not in c.counted() and c.office(ETHICS)["holder"] == "m-0" and c.office(ETHICS)["ends"] == ends


def test_a_holder_that_leaves_the_network_loses_its_office_and_its_candidacy():
    c = Presidium()
    c.fill(ETHICS, "m-0")
    cid = c.stand("m-1", RESEARCH)
    c.ok(c.leaves("m-0"), c.leaves("m-1"))
    assert c.holder(ETHICS) is None and ("left", ETHICS, "m-0", "left_network") in c.m.office_events
    assert ("ended", cid, "left_network") in c.m.office_events
    c.ok(c.returns("m-0"), c.returns("m-1"))
    assert not c.holders() and not c.m.state.office_candidacies


def test_a_holder_whose_nodes_are_suspended_or_gone_stays():
    c = Presidium()
    c.fill(ETHICS, "m-0")
    c.ok(("suspendNode", build_suspend(NET, node_id=c.node_of["m-0"], operator_id="m-0", operator_key=c.okey("m-0"),
                                       reason_hash=PROOF, version=0)))
    c.ok(("exitNode", build_exit_node(NET, node_id=c.node_of["m-0"], operator_id="m-0", operator_key=c.okey("m-0"), version=1)))
    c.pass_until(c.height + 5)
    assert c.holder(ETHICS) == "m-0"


# -- check 6: on and off by a vote -------------------------------------------------------------------------------------------------------------------------

def test_a_vote_establishes_it_and_another_abolishes_it():
    c = Presidium(on=False)
    at = c.accept_change(presidium=True)
    c.pass_until(at - 1)
    assert not c.m.state.offices
    c.ok(c.stands("m-8", ETHICS))  # it can be stood for in the block in which the rule changes
    assert c.height == at and {n: o["ends"] - at for n, o in c.m.state.offices.items()} == ENDS
    c.ok(c.gives_up("m-8", candidacy_id=c.m.state.office_candidates["m-8"]["open"]))
    c.fill(ETHICS, "m-0")
    at = c.accept_change(presidium=False)
    c.pass_until(at - NOTICE - 6)
    c.beacons = False
    listed = c.accepted("m-1", KNOWLEDGE)
    waiting = c.stand("m-2", RESEARCH)
    draw = c.m.state.office_draw["last"]
    assert c.height < at - 1 and c.holder(ETHICS) == "m-0" and draw["drawn_at"] is None and listed in draw["candidates"].values()
    c.pass_until(at - 1)
    assert c.m.state.offices
    c.ok()
    s = c.m.state
    assert not s.offices and not s.office_candidacies and not s.office_supported and s.office_draw["last"]["drawn_at"] == at
    assert {("left", ETHICS, "m-0", "abolished"), ("ended", listed, "abolished"), ("ended", waiting, "abolished")} == {
        e for e in c.m.office_events if e[0] != "closed"}
    assert not s.office_statements and not s.office_period
    c.refused(*c.stands("m-3", ETHICS), "has no Presidium")
    c.beacons = True
    c.pass_until(at + 60)
    # And once more: seven empty offices, and the terms served are remembered.
    force(c.m, c.height + 1, presidium=True)
    c.ok()
    assert not c.holders() and c.m.state.office_served["m-0"]["terms"] == 1
    c.fill(ETHICS, "m-0")
    assert c.m.state.office_served["m-0"]["terms"] == 2


def test_a_change_that_leaves_no_time_for_the_draws_or_the_reports_is_refused():
    c = Presidium()
    c.refused("proposeRuleChange", c.proposal("m-1", office_term=TERM // 2), "7 times office_report_period")
    c.refused("proposeRuleChange", c.proposal("m-1", office_term=TERM * 3), "at most doubles or halves")
    c.fill(ETHICS, "m-0")
    ends = c.office(ETHICS)["ends"]
    force(c.m, c.height + 1, office_term=TERM * 2)
    c.ok()
    assert c.office(ETHICS)["ends"] == ends  # a term that has begun keeps its end


# -- checks 12 and 13: no power --------------------------------------------------------------------------------------------------------------------------------

def beside(state: RegistryState) -> dict:
    """Everything but the offices, and the ends of candidacies and statements in the schedule."""
    fields = {k: copy.deepcopy(v) for k, v in vars(state).items()
              if k in RegistryState.__dataclass_fields__ and k not in FIELDS}
    fields["schedule"] = {h: rest for h, entries in fields["schedule"].items() if (rest := [e for e in entries if not e[0].startswith("office")])}
    return fields


def says_and_answers(rng: random.Random, c: Presidium) -> list:
    """Statements of every kind by some holders, in the name of their own office or of another, and answers by anybody."""
    ops, everybody = [], list(c.keys)
    for own, op in c.holders().items():
        if op in c.node_of and rng.random() < 0.2:
            name = own if rng.random() < 0.7 else rng.choice(OFFICES)
            ops.append(rng.choice([
                c.reports_on(name, op), c.publishes(op, "joint_report", None),
                c.publishes(op, "call", name, call=CALLS[name][0], to=rng.choice(ADDRESSEES)),
                c.publishes(op, "assessment", name, about={"kind": "node", "id": "node-1"})]))
    for sid in c.m.state.office_statements:
        ops += [c.answers(sid, op, rng.random() < 0.7) for op in rng.sample(everybody, 2)]
    return ops


@pytest.mark.parametrize("seed", range(2))
def test_the_same_operations_do_the_same_with_and_without_seven_hostile_holders(seed):
    """All seven, the chair among them, try whatever they can sign. A second network without a Presidium gets the same
    operations: each is accepted or refused alike, and everything beside the offices is the same."""
    from test_leaving import random_events

    rng, c = random.Random(seed), Presidium(6, n=7)
    talk = random.Random(f"{seed}/talk")
    kept = {f"op-{i}": k for i, k in enumerate(c.vkeys)}
    c.fill_all()
    plain = StateMachine(NET, replace(c.params, presidium=False), (), c.genesis_records(), validator_criteria=c.genesis.validator_criteria,
                         governance=c.genesis.governance)
    done, tried = 0, Counter()

    def follow() -> None:
        nonlocal done
        for ctx, ops in c.blocks[done:]:
            plain.begin_block(ctx)
            for i, (op, p) in enumerate(ops):
                r = plain.apply(op, p, Context(ctx, i))
                if op not in (*OPERATIONS, *STATEMENT_OPERATIONS):
                    tried[op, r.applied] += 1
                    assert (ctx.height, i, r.code, r.log) == (ctx.height, i, *c.results[ctx.height][i])
            plain.end_block()
        done = len(c.blocks)

    follow()
    for step in range(150):
        by = rng.choice([*c.holders().values(), "m-4"])
        extra = [("proposeRuleChange", c.proposal(by, member_term=rng.choice([60_000, 200_000]))),
                 ("standForOffice", c.stands(by, ETHICS)[1])] if rng.random() < 0.3 else []
        extra += [c.change_ballot(cid, by) for cid, x in c.open.items() if rng.random() < 0.5]
        extra += [c.against(n, by) for n in c.holders() if rng.random() < 0.05 and c.m.office_of(by) != n]
        extra += says_and_answers(talk, c)
        c.extra = extra
        random_events(rng, c, kept, step)
        follow()
    mine, theirs = beside(c.m.state), beside(plain.state)
    assert mine["rules_in_force"].pop("presidium") != theirs["rules_in_force"].pop("presidium")
    # Applied operations are chained, so the hashes differ by the offices' own.
    for f in ("head_hash", "signer_sequences"):
        mine.pop(f), theirs.pop(f)
    assert {k for k in mine if mine[k] != theirs[k]} == set()
    assert len({op for op, ok in tried if ok}) > 12 and len(c.m.state.office_served) >= 7


# -- check 15: the operations themselves, and a copy of the state --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("seed", range(3))
def test_a_random_run_keeps_the_rules_and_a_restored_node_goes_on_alike(seed):
    """Standing, votes, giving up, absences, leaving the network and the members, common owners, and the Presidium abolished and
    established. Whoever got an office was accepted by more than half, and held no other."""
    rng, c, twin, since = random.Random(seed), Presidium(8, office_term=140, office_report_period=20), None, 0
    talk = random.Random(f"{seed}/talk")
    said, answered = Counter(), 0
    how, took, chairs, off = Counter(), 0, set(), None
    everybody = list(c.keys)
    for step in range(400):
        s, h, ops = c.m.state, c.height + 1, []
        for op in rng.sample(everybody, 4):
            x, name = rng.random(), c.m.office_of(op)
            if c.m.is_away(op):
                ops.append(c.returns(op))
            elif name and x < 0.03:
                ops.append(c.gives_up(op))
            elif name and x < 0.1:
                ops.append(c.absent(op, h + rng.randrange(1, 20)))
            elif x < 0.6:
                ops.append(c.stands(op, *[o for o in OFFICES if rng.random() < 0.6] or [ETHICS], valid_until=h + rng.randrange(1, 40)))
            elif x < 0.61 and op.startswith("m-"):
                ops.append(c.leaves(op))
            elif x < 0.62 and op.startswith("m-") and not c.m.state.validator_affiliations.get(op, {}).get("group"):
                ops.append(c.says(op, "g", next((o for o in everybody if c.m.group_of(o) == "g"), None)))
            elif op.startswith("m-") and op not in c.held:
                ops.append(("applyMember", c.asks(op)))
        for cid in s.office_candidacies:
            ops += [c.says_of(cid, op, rng.choice([None, None, None, "unfit"])) for op in rng.sample(everybody, 4)]
        for aid in s.member_applications:
            ops += [c.member_ballot(aid, op) for op in rng.sample(c.counted(), min(4, len(c.counted())))]
        for name in c.holders():
            if rng.random() < 0.15 and step % 200 < 150:
                ops += [c.against(name, op, rng.choice(["silent", "silent", None])) for op in rng.sample(everybody, 4)]
        ops += says_and_answers(talk, c)
        c.reports = step % 90 < 60
        if off is None and step >= 180 and len(c.holders()) > 1 or off == step - 40:
            force(c.m, h, presidium=off is not None)
            off = off or step
        c.beacons = rng.random() < 0.7
        listed = s.office_draw.get("last")
        c.block(*ops)
        how.update(e[3] for e in c.m.office_events if e[0] == "left")
        closed = [e[3] for e in c.m.office_events if e[0] == "closed"]
        said.update(x["kind"] for x in closed)
        answered += sum(len(x["answers"]) for x in closed)
        assert len(c.m.state.office_statements) <= 29
        took += sum(e[0] == "holds" for e in c.m.office_events)
        chairs.add(c.m.chair())
        for e in c.m.office_events:
            if e[0] == "listed":
                counted = c.m.counted_members(c.height)
                assert e[1]["candidates"] and len(counted) >= 5
                for cid in e[1]["candidates"].values():
                    x = c.m.state.office_candidacies[cid]
                    voters = [o for o in counted if c.m.group_of(o) != c.m.group_of(x["operator_id"])]
                    assert 2 * sum(x["votes"].get(o, {}).get("vote") == "yes" for o in voters) > len(voters)
            if e[0] == "drawn" and e[1]["winner"]:
                assert e[1]["winner"] in listed["candidates"].values() and e[1]["drawn_at"] > e[1]["listed_at"]
        held = c.holders()
        eligible = c.m.in_a_group(c.height + 1)
        assert set(held.values()) <= eligible and len({c.m.group_of(o) for o in held.values()}) == len(held)
        assert all(r["terms"] <= 2 for r in c.m.state.office_served.values())
        if off == step - 41:  # nothing is forced after this
            twin = c.machine()
            fields = RegistryState.__dataclass_fields__
            twin.restore(RegistryState(**{k: copy.deepcopy(v) for k, v in vars(c.m.state).items() if k in fields}))
            since = len(c.blocks)
    for ctx, ops in c.blocks[since:]:
        twin.begin_block(ctx)
        for i, (op, payload) in enumerate(ops):
            twin.apply(op, payload, Context(ctx, i))
        twin.end_block()
    assert full_root(twin.state.leaves()) == full_root(c.m.state.leaves()) and twin.state.scalars() == c.m.state.scalars()
    assert min(said[k] for k in ("report", "joint_report", "call", "assessment")) >= 5 and answered >= 50, (said, answered)
    assert twin is not None and took > 20 and {"term_over", "gave_up", "voted_out", "left_network", "abolished"} <= set(how), how
    assert chairs >= {*OFFICES, None}

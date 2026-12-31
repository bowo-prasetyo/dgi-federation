"""What the offices of the Presidium say, and who answers (ADR 0018 §3.2, checks 8, 9, 10, 14 and 15 of §6)."""

from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_ledger_gateways import entry, keys_of
from test_ledger_gateways import policy as gateway_policy
from test_offices import ENDS, PERIOD, PROOF, TERM, Presidium
from test_rule_changes import force
from test_validators import NET, key

from dgi import schemas
from dgi.cli import main
from dgi.consensus import OFFICES
from dgi.nodes import BY_VALIDATORS, build_exit_node, build_suspend
from dgi.presidium_report import FOLLOWS, FROM_THE_BLOCKS, presidium
from dgi.registry import Context
from dgi.statements import (
    ABOUT,
    ADDRESSEES,
    ASSESSMENT,
    BASED_ON,
    CALL,
    CALLS,
    JOINT,
    KINDS,
    PUBLISH,
    REPORT,
    statement_id,
)
from dgi.validators import proposal_id
from dgi.work_report import work

RESEARCH, OPERATIONS_, COORDINATION, SECURITY, KNOWLEDGE, INNOVATION, ETHICS = OFFICES
NODE = {"kind": "node", "id": "node-1"}


class Speaking(Presidium):
    """The seven offices are held, each by an owner of its own; ``who`` says by whom."""

    def __init__(self, *args, filled: bool = True, **kw) -> None:
        super().__init__(*args, **kw)
        self.who = self.fill_all() if filled else {}

    @property
    def said(self) -> dict:
        return self.m.state.office_statements

    @property
    def period(self) -> dict:
        return self.m.state.office_period["now"]

    def calls(self, op: str, name: str, **kw) -> tuple[str, dict]:
        return self.publishes(op, CALL, name, **{"call": CALLS[name][0], "to": "members", **kw})

    def assesses(self, op: str, name: str, **kw) -> tuple[str, dict]:
        return self.publishes(op, ASSESSMENT, name, **{"about": NODE, **kw})

    def joint(self, op: str, **kw) -> tuple[str, dict]:
        return self.publishes(op, JOINT, None, **kw)

    def say(self, what: tuple[str, dict]) -> str:
        assert self.height + 1 != self.period["ends"] or not self.reports  # a report of its own would take the number
        self.ok(what)
        return statement_id(what[1]["body"])

    def answer(self, sid: str, *ops: str, agrees: bool = True) -> None:
        self.ok(*[self.answers(sid, op, agrees) for op in ops])

    def next_period(self) -> None:
        """Up to its last block, that one included."""
        self.pass_until(self.period["ends"])

    def suspended(self, op: str, until: int) -> None:
        """By the validators, every node that it has."""
        for nid in [n for n, r in self.m.state.nodes.items() if r.operator_id == op]:
            p = build_suspend(NET, node_id=nid, operator_id="op-0", operator_key=self.okeys[0], reason_hash=PROOF, authority=BY_VALIDATORS,
                              version=self.m.state.nodes[nid].validators_version, until=until, valid_until=self.until())
            self.ok(("suspendNode", p))
            self.approve(proposal_id("suspendNode", p["body"]), 0, 1, 2, 3, 4)

    def shows(self, make=presidium) -> dict:
        """A report over the blocks so far, run again on a machine of its own."""
        def replay(genesis, records):
            m = self.machine()
            yield 0, None, m
            for r in records:
                ctx, ops = r["block"]
                m.begin_block(ctx)
                for i, (op, payload) in enumerate(ops):
                    m.apply(op, payload, Context(ctx, i))
                m.end_block()
                yield ctx.height, None, m

        with pytest.MonkeyPatch.context() as mp:
            for name in ("presidium", "governance", "admissions", "work", "dependency", "incident", "contributions", "treasury"):
                mp.setattr(f"dgi.{name}_report.replay", replay)
            return make(self.genesis, [{"height": b[0].height, "txs": [], "block": b} for b in self.blocks])


@pytest.fixture
def c() -> Speaking:
    return Speaking()


# -- check 8: a statement ---------------------------------------------------------------------------------------------------

def test_a_holder_says_each_kind_of_thing_with_one_of_its_nodes(c):
    c.reports = False
    op, at = c.who[SECURITY], c.height + 1
    report = c.reports_on(SECURITY)
    call = c.calls(op, SECURITY, number=c.office(SECURITY)["said"] + 2, about={"kind": "incident", "id": "i-1"}, to="gateways")
    assessment = c.assesses(op, SECURITY, number=c.office(SECURITY)["said"] + 3)
    c.ok(report, call, assessment)
    ids = [statement_id(p["body"]) for _, p in (report, call, assessment)]
    rest = {"office": SECURITY, "operator_id": op, "published_at": at, "valid_until": at + 10, "answers": {},
            "offices": {SECURITY: {"operator_id": op, "answer": "agree"}}}
    assert [c.said[i] for i in ids] == [{**rest, "kind": REPORT, "to": None}, {**rest, "kind": CALL, "to": "gateways"},
                                        {**rest, "kind": ASSESSMENT, "to": None}]
    assert c.period["reported"] == [SECURITY]
    c.pass_until(at + 9)
    assert set(ids) == set(c.said)
    c.ok()  # the block of valid_until: its time is up
    assert not c.said and {e[:3] for e in c.m.office_events if e[0] == "closed"} == {("closed", i, "time_up") for i in ids}


def test_who_can_publish(c):
    op, other = c.who[ETHICS], c.who[KNOWLEDGE]
    c.refused(*c.calls("m-7", ETHICS), "holds no office")
    c.refused(*c.calls(op, ETHICS, since=c.office(ETHICS)["since"] + 1), "began at height")
    c.refused(*c.calls(op, ETHICS, number=2), "number is 1")
    c.refused(*c.calls(op, ETHICS, operator_key=c.okey(other)), "signature")
    c.refused(*c.calls(op, ETHICS, node_key=key(c.node_of[other])), "node signature")
    c.refused(*c.calls(op, ETHICS, node_id=c.node_of[other]), "active node of its operator")
    c.refused(*c.calls(op, ETHICS, node_id="nobody"), "active node of its operator")
    c.refused(*c.calls(op, ETHICS, node_id=c.node_of[other], node_key=key("x")), "active node of its operator")
    c.ok(("suspendNode", build_suspend(NET, node_id=c.node_of[op], operator_id=op, operator_key=c.okey(op), reason_hash=PROOF, version=0)))
    c.refused(*c.calls(op, ETHICS, node_id=c.node_of[op]), "active node of its operator")
    # Its number counts through its term, and a statement can't be sent again.
    what = c.calls(other, KNOWLEDGE)
    c.ok(what)
    c.refused(*what, "number is 2")
    c.next_period()
    c.pass_until(c.height + 1)
    c.refused(*what, "number is")
    plain = Presidium(on=False)
    plain.node_of["m-0"] = plain.speaker("m-0")
    c.refused(PUBLISH, {**what[1], "more": 1}, "malformed")
    r = plain.m.check(*what, keep=False)
    assert not r.applied and "no Presidium" in r.log


@pytest.mark.parametrize("over, match", [
    ({"kind": "order"}, "kind is one of"), ({"kind": None}, "kind is one of"), ({"kind": ["call"]}, "kind is one of"),
    ({"office": "treasury"}, "office is one of"), ({"office": None}, "office is one of"), ({"office": {}}, "office is one of"),
    ({"document_hash": None}, "document_hash"), ({"document_hash": "x"}, "document_hash"),
    ({"call": "containment"}, "ethics calls for one of"), ({"call": None}, "ethics calls for one of"), ({"to": "everybody"}, "a call is to one of"),
    ({"to": None}, "a call is to one of"), ({"about": {"kind": "node"}}, "about is"), ({"about": {"kind": "person", "id": "x"}}, "about is"),
    ({"about": {"kind": "node", "id": "no id"}}, "about is"), ({"about": {"kind": "node", "id": 1}}, "about is"), ({"about": []}, "about is"),
    ({"basis": {"report": "governance", "height": 1, "hash": PROOF}}, "only a report has a basis"),
    ({"valid_until": None}, "valid_until"), ({"valid_until": True}, "valid_until")])
def test_what_a_call_may_say(c, over, match):
    c.refused(*c.calls(c.who[ETHICS], ETHICS, **over), match)


def test_what_the_other_kinds_may_say(c):
    op, h = c.who[ETHICS], c.height + 1
    good = {"report": "governance", "height": c.height, "hash": PROOF}
    for basis in (None, {}, {**good, "report": "work"}, {**good, "report": None}, {**good, "why": 1}, "governance"):
        c.refused(*c.reports_on(ETHICS, basis=basis), "what it is based on")
    for height in (h, -1, True, "1", None):
        c.refused(*c.reports_on(ETHICS, basis={**good, "height": height}), "up to a height")
    c.refused(*c.reports_on(ETHICS, basis={**good, "hash": "x"}), "the basis")
    c.refused(*c.reports_on(ETHICS, about=NODE), "names nothing else")
    c.refused(*c.reports_on(ETHICS, call="reasons"), "only a call")
    c.refused(*c.reports_on(ETHICS, to="members"), "only a call")
    c.refused(*c.assesses(op, ETHICS, about=None), "names what it is about")
    c.refused(*c.assesses(op, ETHICS, to="members"), "only a call")
    c.refused(*c.joint(c.who[RESEARCH], about=NODE), "names nothing else")
    c.refused(*c.joint(c.who[RESEARCH], office=RESEARCH), "no single office")
    for until in (c.height, h, h + PERIOD + 1):
        c.refused(*c.calls(op, ETHICS, valid_until=until), "valid_until")
    c.ok(c.calls(op, ETHICS, valid_until=h + PERIOD), c.reports_on(ETHICS, valid_until=h + 1, number=2, basis={**good, "height": 0}))


def test_an_office_calls_for_what_is_its_own_and_can_assess_anything(c):
    named = [x for names in CALLS.values() for x in names]
    assert len(named) == len(set(named)) and set(CALLS) == set(BASED_ON) == set(OFFICES)
    for name, op in c.who.items():
        for other in OFFICES:
            if other != name:
                c.refused(*c.calls(op, name, call=CALLS[other][0]), f"{name} calls for one of")
        for i, kind in enumerate(ABOUT):
            assert c.m.check(*c.assesses(op, name, about={"kind": kind, "id": f"x-{i}"}), keep=False).applied
        for call in CALLS[name]:
            for to in ADDRESSEES:
                assert c.m.check(*c.calls(op, name, call=call, to=to), keep=False).applied


def test_the_limits_of_an_office_and_of_all_of_them():
    """One report in a period, and three calls and assessments whose time isn't up: 29 statements at most (item 14)."""
    c = Speaking(office_term=10 * TERM)
    c.next_period()
    c.reports = False
    h, long = c.height, c.height + PERIOD
    for name, op in c.who.items():
        n = c.office(name)["said"]
        c.ok(c.reports_on(name, valid_until=long), c.calls(op, name, number=n + 2, valid_until=h + 9),
             c.assesses(op, name, number=n + 3, valid_until=long), c.calls(op, name, number=n + 4, valid_until=long))
        c.refused(*c.reports_on(name), "one such report in each period")
        c.refused(*c.calls(op, name), "whose time isn't up")
        c.refused(*c.assesses(op, name), "whose time isn't up")
        if c.height == h + 1:
            c.ok(c.joint(c.who[RESEARCH], valid_until=long))
            c.refused(*c.joint(c.who[RESEARCH]), "one such report in each period")
        if c.height == h + 8:
            assert len(c.said) == 29
    c.pass_until(h + 9)
    assert len(c.said) == 22
    c.ok(c.calls(c.who[ETHICS], ETHICS))


def test_a_new_report_replaces_the_last_one(c):
    c.next_period()
    c.pass_until(c.height + 5)
    old = c.say(c.reports_on(SECURITY, valid_until=c.height + PERIOD))
    joint = c.say(c.joint(c.holder(c.m.chair()), valid_until=c.height + PERIOD))
    call = c.say(c.calls(c.who[SECURITY], SECURITY, valid_until=c.height + PERIOD + 1))
    c.pass_until(c.period["ends"] - 1)
    c.refused(*c.reports_on(SECURITY), "one such report")
    c.reports = False
    c.ok()
    new = c.reports_on(SECURITY)
    c.ok(new, c.joint(c.holder(c.m.chair())))
    assert {old, joint}.isdisjoint(c.said) and {call, statement_id(new[1]["body"])} <= set(c.said) and len(c.said) == 3
    assert {(e[1], e[2]) for e in c.m.office_events if e[0] == "closed"} == {(old, "replaced"), (joint, "replaced")}


# -- the chair speaks for others (items 7 and 13) --------------------------------------------------------------------------------

def test_the_chair_speaks_for_an_empty_office_and_for_an_absent_holder_and_nobody_else_does(c):
    chair, op = c.who[RESEARCH], c.who[SECURITY]
    assert c.m.chair() == RESEARCH
    c.refused(*c.calls(op, ETHICS), "only the chair for another")
    c.refused(*c.joint(op), "only the chair")
    c.refused(*c.reports_on(ETHICS, chair), "is there: it speaks for itself")
    c.ok(c.absent(c.who[ETHICS], c.height + 5), c.gives_up(c.who[KNOWLEDGE]))
    c.refused(*c.calls(op, ETHICS), "only the chair for another")
    c.refused(*c.calls(op, KNOWLEDGE), "only the chair for another")
    c.refused(*c.calls(chair, KNOWLEDGE, call="second_look"), "knowledge calls for one of")
    sid = c.say(c.calls(chair, KNOWLEDGE))
    assert (c.said[sid]["office"], c.said[sid]["operator_id"], set(c.said[sid]["offices"])) == (KNOWLEDGE, chair, {RESEARCH})
    c.ok(c.reports_on(ETHICS, chair))
    assert c.period["reported"] == [ETHICS] and c.office(RESEARCH)["said"] == 2 and c.office(ETHICS)["said"] == 0
    c.pass_until(c.office(ETHICS)["absent_until"] - 1)
    assert c.m.check(*c.calls(chair, ETHICS), keep=False).applied
    c.ok()  # the last height of the absence
    c.refused(*c.calls(chair, ETHICS), "is there")
    c.refused(*c.reports_on(ETHICS), "one such report")  # the chair's stands for this period


# -- reports are a duty (item 12) ------------------------------------------------------------------------------------------------------

def test_two_missed_reports_in_a_row_end_the_office_and_one_does_not(c):
    c.next_period()
    assert all(o["missed"] == 0 for o in c.m.state.offices.values() if o["holder"])
    c.reports = False
    first = c.period
    c.ok(*[c.reports_on(n) for n in c.holders() if n not in (SECURITY, ETHICS)])
    c.next_period()
    assert c.height == first["ends"] and c.period == {
        "number": first["number"] + 1, "from": c.height + 1, "ends": c.height + PERIOD, "reported": [], "joint": False}
    assert [e for e in c.m.office_events if e[0] == "missed"] == [("missed", n, c.who[n], 1) for n in (SECURITY, ETHICS)]
    assert c.holder(SECURITY) and c.holder(ETHICS)
    c.pass_until(c.period["ends"] - 1)
    c.ok(*[c.reports_on(n) for n in c.holders() if n != SECURITY])  # in its last block
    assert ("left", SECURITY, c.who[SECURITY], "missed_reports") in c.m.office_events
    assert c.holder(SECURITY) is None and c.office(ETHICS)["missed"] == 0
    c.next_period()
    assert c.holder(ETHICS) and c.office(ETHICS)["missed"] == 1  # two, with one between


def test_who_comes_during_a_period_owes_no_report_for_it_and_who_begins_with_it_does():
    c = Speaking(filled=False)
    c.reports = False
    c.fill(ETHICS, "m-0")
    assert c.period["number"] == 1 and c.office(ETHICS)["since"] > c.period["from"]
    c.next_period()
    assert c.office(ETHICS)["missed"] == 0
    cid = c.accepted("m-1", SECURITY)
    c.beacons = False
    if cid in c.m.state.office_candidacies:
        c.pass_until(c.period["ends"] - 1)
        c.beacons = True
        c.ok()
    c.wait(lambda: c.holder(SECURITY))
    late = c.office(SECURITY)["since"] > c.period["from"]
    c.next_period()
    assert c.office(SECURITY)["missed"] == (0 if late else 1)
    c.next_period()
    assert (c.office(SECURITY)["missed"] or 2) == (1 if late else 2)


def test_who_takes_an_office_with_the_first_block_of_a_period_owes_its_report():
    c = Speaking(filled=False)
    c.reports = False
    c.fill(RESEARCH, "m-0")  # its term ends with the first period
    c.pass_until(ENDS[RESEARCH] - 13)
    c.accepted("m-1", RESEARCH)
    c.wait(lambda: c.office(RESEARCH)["next"])
    c.pass_until(ENDS[RESEARCH])
    assert c.holder(RESEARCH) == "m-1" and c.office(RESEARCH)["since"] == c.period["from"]
    assert c.office(RESEARCH)["missed"] is None  # nothing of the holder before it
    c.next_period()
    assert c.office(RESEARCH)["missed"] == 1


def test_a_second_term_wipes_out_no_missed_report():
    c = Speaking(filled=False, office_report_period=25)  # so that the second term begins in the middle of a period
    c.fill(OPERATIONS_, "m-0")
    c.reports = False
    c.next_period()
    c.pass_until(ENDS[OPERATIONS_] - 13)
    c.accepted("m-0", OPERATIONS_)
    c.wait(lambda: c.office(OPERATIONS_)["next"] == "m-0")
    c.pass_until(ENDS[OPERATIONS_])
    assert c.holder(OPERATIONS_) == "m-0" and c.office(OPERATIONS_)["missed"] == 1
    assert c.office(OPERATIONS_)["since"] > c.period["from"]
    c.next_period()
    assert c.holder(OPERATIONS_) is None and ("left", OPERATIONS_, "m-0", "missed_reports") in c.m.office_events


def test_an_absent_holder_owes_no_report_at_the_end_of_the_period_and_no_missed_one_is_forgiven():
    c = Speaking()
    c.next_period()
    c.reports = False
    c.next_period()
    assert c.office(ETHICS)["missed"] == 1
    c.ok(c.absent(c.who[ETHICS], c.period["ends"]), c.absent(c.who[SECURITY], c.period["ends"] - 1))
    c.next_period()
    assert c.holder(ETHICS) and c.office(ETHICS)["missed"] == 1 and c.holder(SECURITY) is None
    c.next_period()
    assert c.holder(ETHICS) is None


@pytest.mark.parametrize("by, after", [("holder", [1, 0, 1]), ("chair", [1, 0, 1]), ("nobody", [1, 1, None])])
def test_missed_reports_with_one_between_are_not_in_a_row_whoever_gave_it(by, after):
    c = Speaking()
    c.next_period()
    c.reports = False
    op, seen = c.who[ETHICS], []
    for turn in range(3):
        c.ok(*[c.reports_on(n) for n in c.holders() if n != ETHICS])
        if turn == 1 and by == "holder":
            c.ok(c.reports_on(ETHICS))
        elif turn == 1:
            c.ok(c.absent(op, c.period["ends"]))
            if by == "chair":
                chair = c.m.chair()
                c.ok(c.reports_on(ETHICS, c.holder(chair)))
                assert c.office(ETHICS)["missed"] == 0 and c.office(chair)["missed"] == 0
        c.next_period()
        seen.append(c.office(ETHICS)["missed"])
    assert seen == after and c.holder(ETHICS) == (None if by == "nobody" else op)


def test_the_chairs_report_for_another_office_changes_nothing_of_its_own():
    c = Speaking()
    c.next_period()
    c.reports = False
    c.next_period()
    chair = c.m.chair()
    assert c.office(chair)["missed"] == 1
    c.ok(c.gives_up(c.who[ETHICS]), c.reports_on(SECURITY))
    c.ok(c.reports_on(ETHICS, c.holder(chair)))
    assert c.office(chair)["missed"] == 1
    assert c.office(ETHICS)["missed"] is None and c.office(ETHICS)["holder"] is None  # nobody's, so there is nothing to reset


def test_a_holder_whose_nodes_the_validators_all_suspend_owes_no_report():
    c = Speaking()
    c.next_period()
    op, ends = c.who[INNOVATION], c.period["ends"]
    c.run_nodes(op)
    c.suspended(op, ends + 1)
    c.run_nodes(op)
    assert not c.m.is_absent(INNOVATION, c.height + 1)  # one of its three can speak
    gone = c.node_of[op]
    c.ok(("exitNode", build_exit_node(NET, node_id=gone, operator_id=op, operator_key=c.okey(op), version=0)))
    assert c.m.is_absent(INNOVATION, ends)
    c.reports = False
    c.ok(*[c.reports_on(n) for n in c.holders() if n != INNOVATION])
    chair = c.holder(c.m.chair())
    assert c.m.check(*c.calls(chair, INNOVATION), keep=False).applied
    c.next_period()
    assert c.office(INNOVATION)["missed"] == 0


def test_a_holder_that_stopped_its_nodes_itself_or_has_none_owes_its_report():
    c = Speaking()
    c.next_period()
    a, b = c.who[INNOVATION], c.who[ETHICS]
    c.ok(("suspendNode", build_suspend(NET, node_id=c.node_of[a], operator_id=a, operator_key=c.okey(a), reason_hash=PROOF, version=0)),
         ("exitNode", build_exit_node(NET, node_id=c.node_of[b], operator_id=b, operator_key=c.okey(b), version=0)))
    c.next_period()
    assert c.office(INNOVATION)["missed"] == c.office(ETHICS)["missed"] == 1


# -- check 9: answers -----------------------------------------------------------------------------------------------------------------

def test_who_can_answer(c):
    op = c.who[SECURITY]
    sid = c.say(c.calls(op, SECURITY))
    c.strangers("x")
    c.refused(*c.answers(sid, "x"), "validators' operators answer")
    c.refused(*c.answers(sid, op), "its own statement")
    c.refused(*c.answers("os-1", "m-5"), "no open statement")
    c.refused(*c.answers(sid, "m-5", statement_id=None), "no open statement")
    c.refused(*c.answers(sid, "m-5", number=2), "number is 1")
    c.refused(*c.answers(sid, "m-5", operator_key=c.okey("m-6")), "signature")
    for wrong in ("yes", None, ["agree"]):
        c.refused(*c.answers(sid, "m-5", answer=wrong), "answer is one of")
    c.refused(*c.answers(sid, "m-5", False, reasons_hash=None), "reasons_hash")
    c.refused(*c.answers(sid, "m-5", reasons_hash="x"), "reasons_hash")
    c.ok(c.answers(sid, "m-5"), c.answers(sid, "op-5", False), c.answers(sid, "m-6", reasons_hash=PROOF))
    assert c.said[sid]["answers"] == {"m-5": {"number": 1, "answer": "agree"}, "op-5": {"number": 1, "answer": "disagree"},
                                      "m-6": {"number": 1, "answer": "agree"}}
    assert set(c.said[sid]["offices"]) == {SECURITY}  # neither holds an office
    c.ok(c.answers(sid, "m-5", False))
    assert c.said[sid]["answers"]["m-5"] == {"number": 2, "answer": "disagree"}
    c.pass_until(c.said[sid]["valid_until"] - 1)
    late = c.block(c.answers(sid, "m-7"))
    assert "no open statement" in late[0].log


def test_the_gateways_operators_answer_a_call_to_them(c):
    owner = "operator-of-g1"
    c.keys[owner] = keys_of("g1")[0]
    p = gateway_policy(1, okeys=c.okeys, until=c.until(), gateways=[entry("g1")], new=("g1",))
    c.ok(("proposeGatewayPolicy", p))
    c.approve(proposal_id("proposeGatewayPolicy", p["body"]), 0, 1, 2, 3, 4)
    op = c.who[SECURITY]
    c.ok(*[c.calls(op, SECURITY, to=to, number=c.office(SECURITY)["said"] + 1 + i) for i, to in enumerate(ADDRESSEES)])
    by = {s["to"]: sid for sid, s in c.said.items() if s["kind"] == CALL}
    for to in ("members", "validators"):
        c.refused(*c.answers(by[to], owner), "to a call to the gateways")
    c.answer(by["gateways"], owner)
    c.answer(by["gateways"], "m-5")
    c.m.state.gateways["g1"]["stopped_at"] = c.height  # its last gateway
    c.refused(*c.answers(by["gateways"], owner, False), "to a call to the gateways")


def test_four_of_the_seven_offices_make_it_the_presidiums_and_three_do_not(c):
    sid = c.say(c.calls(c.who[SECURITY], SECURITY))
    presidiums = lambda: c.m.of_the_presidium(c.said[sid])
    c.answer(sid, "m-4", "m-5", "m-6", "op-3", "op-4")  # none of them has an office
    c.answer(sid, c.who[RESEARCH], c.who[ETHICS])
    assert not presidiums()
    c.answer(sid, c.who[KNOWLEDGE], agrees=False)
    assert not presidiums()
    c.answer(sid, c.who[KNOWLEDGE])
    assert presidiums()
    c.answer(sid, c.who[ETHICS], agrees=False)
    assert not presidiums() and c.said[sid]["answers"][c.who[ETHICS]]["answer"] == "disagree"


def test_empty_offices_dont_lower_the_number_and_a_new_holder_speaks_for_its_office(c):
    for name in (OPERATIONS_, COORDINATION, INNOVATION):
        c.ok(c.gives_up(c.who[name]))
    sid = c.say(c.calls(c.who[SECURITY], SECURITY, valid_until=c.height + PERIOD))
    c.answer(sid, c.who[RESEARCH], c.who[KNOWLEDGE])
    assert not c.m.of_the_presidium(c.said[sid])  # three of the four that there are
    c.answer(sid, c.who[ETHICS])
    c.ok(c.gives_up(c.who[ETHICS]))
    assert c.m.of_the_presidium(c.said[sid])  # it spoke for its office when it held it
    c.fill(OPERATIONS_, "m-5")
    c.answer(sid, "m-5", agrees=False)
    assert c.m.of_the_presidium(c.said[sid])
    assert {n: a["answer"] for n, a in c.said[sid]["offices"].items()} == {
        SECURITY: "agree", RESEARCH: "agree", KNOWLEDGE: "agree", ETHICS: "agree", OPERATIONS_: "disagree"}
    c.fill(COORDINATION, c.who[ETHICS])  # the same owner, in another office: it still counts once
    c.answer(sid, c.who[ETHICS])
    assert set(c.said[sid]["offices"]) == {SECURITY, RESEARCH, KNOWLEDGE, OPERATIONS_, COORDINATION}
    assert c.m.of_the_presidium(c.said[sid])


def test_a_holder_that_left_and_changes_its_answer_speaks_for_no_office_any_more(c):
    sid = c.say(c.calls(c.who[SECURITY], SECURITY, valid_until=c.height + PERIOD))
    c.answer(sid, c.who[RESEARCH], c.who[KNOWLEDGE], c.who[ETHICS])
    c.ok(c.gives_up(c.who[ETHICS]))
    c.answer(sid, c.who[ETHICS], agrees=False)
    assert set(c.said[sid]["offices"]) == {SECURITY, RESEARCH, KNOWLEDGE} and not c.m.of_the_presidium(c.said[sid])


def test_the_authors_office_can_disagree_once_somebody_else_holds_it(c):
    sid = c.say(c.calls(c.who[SECURITY], SECURITY, valid_until=c.height + PERIOD))
    c.answer(sid, c.who[RESEARCH], c.who[KNOWLEDGE], c.who[ETHICS])
    assert c.m.of_the_presidium(c.said[sid])
    c.ok(c.gives_up(c.who[SECURITY]))
    c.fill(SECURITY, "m-5")
    c.answer(sid, "m-5", agrees=False)
    assert not c.m.of_the_presidium(c.said[sid]) and c.said[sid]["operator_id"] == c.who[SECURITY]


def test_an_owner_answers_once_through_whichever_of_its_operators_and_counts_as_one_office(c):
    sid = c.say(c.calls(c.who[SECURITY], SECURITY, valid_until=c.height + PERIOD))
    c.answer(sid, "op-5", c.who[RESEARCH], c.who[KNOWLEDGE], c.who[ETHICS])
    c.one_owner("op-5", "op-4")
    c.refused(*c.answers(sid, "op-4", number=1), "number is 2")
    c.answer(sid, "op-4", agrees=False)
    assert [a for who, a in c.said[sid]["answers"].items() if who in ("op-5", "op-4")] == [{"number": 2, "answer": "disagree"}]
    # Two holders turn out to be one owner after they agreed.
    c.finds(c.who[RESEARCH], "g")
    assert c.m.of_the_presidium(c.said[sid])
    c.finds(c.who[ETHICS], "g")
    assert len(c.said[sid]["offices"]) == 4 and not c.m.of_the_presidium(c.said[sid])
    c.finds("m-7", "s")
    c.finds(c.who[SECURITY], "s")
    c.refused(*c.answers(sid, "m-7"), "its own statement")


def test_a_statement_stands_when_its_author_has_left_and_ends_with_the_presidium():
    c = Speaking()
    sid = c.say(c.calls(c.who[SECURITY], SECURITY, valid_until=c.height + PERIOD))
    c.ok(c.gives_up(c.who[SECURITY]))
    c.answer(sid, "m-5")
    force(c.m, c.height + 1, presidium=False)
    c.ok()
    assert not c.said and not c.m.state.office_period and ("closed", sid, "abolished") in {e[:3] for e in c.m.office_events if e[0] == "closed"}
    c.refused(*c.answers(sid, "m-6"), "no Presidium")
    c.pass_until(c.height + PERIOD + 2)  # what was scheduled for it finds nothing
    force(c.m, c.height + 1, presidium=True)
    c.ok()
    assert c.period == {"number": 1, "from": c.height + 1, "ends": c.height + PERIOD, "reported": [], "joint": False}


def test_a_new_length_of_the_period_starts_with_the_next_one(c):
    ends = c.period["ends"]
    force(c.m, c.height + 1, office_report_period=PERIOD // 2)
    c.ok()
    assert c.period["ends"] == ends
    c.pass_until(ends)
    assert c.period["ends"] == ends + PERIOD // 2


# -- what the state checks of itself --------------------------------------------------------------------------------------------------------

def test_check_statements_finds_what_cannot_be(c):
    sid = c.say(c.calls(c.who[SECURITY], SECURITY))
    c.m.check_statements()
    s = c.m.state
    for spoil, undo, match in (
            (lambda: s.office_statements[sid].update(valid_until=c.height + 3), lambda: s.office_statements[sid].update(valid_until=c.height + 10),
             "not scheduled"),
            (lambda: s.office_period["now"].update(ends=c.height), lambda: s.office_period["now"].update(ends=c.height + 9), "period"),
            (lambda: s.office_period.pop("now"), lambda: None, "without offices")):
        spoil()
        with pytest.raises(RuntimeError, match=match):
            c.m.check_statements()
        undo()


# -- check 10 and the report -------------------------------------------------------------------------------------------------------------------

def test_the_report_computes_again_what_each_office_names():
    c = Speaking()
    h = c.height
    made = {n: FROM_THE_BLOCKS[BASED_ON[n][0]] for n in OFFICES if n != KNOWLEDGE}
    basis = {n: {"report": BASED_ON[n][0], "height": h, "hash": c.shows(make)["report_hash"]} for n, make in made.items()}
    c.ok(*[c.reports_on(n, basis=b) for n, b in basis.items() if n not in (ETHICS, SECURITY)], c.reports_on(KNOWLEDGE))
    c.ok(c.reports_on(ETHICS, basis={**basis[ETHICS], "height": h - 1}),  # of another height
         c.reports_on(SECURITY, basis={**basis[SECURITY], "hash": PROOF}))
    r = c.shows()
    found = {s["office"]: s["basis_is"] for s in r["statements"]}
    assert found == {RESEARCH: "same", OPERATIONS_: "same", COORDINATION: "same", INNOVATION: "same", KNOWLEDGE: "needs_the_gateways_logs",
                     ETHICS: "differs", SECURITY: "differs"}
    assert len(r["flags"]) == 2 and all("don't give" in f for f in r["flags"])


def test_the_report_shows_who_held_what_who_said_what_and_what_came_of_it():
    c = Speaking()
    c.next_period()
    lost = c.stand("m-8", ETHICS)
    c.pass_until(c.height + 3)
    c.ok(c.says_of(lost, "m-7", "unfit"), c.against(SECURITY, "m-7"))
    op, chair = c.who[COORDINATION], c.m.chair()
    vain = c.say(c.calls(op, COORDINATION, call="reviewers", to="validators"))
    heard = c.say(c.calls(op, COORDINATION, call="candidates"))
    named = c.say(c.calls(op, COORDINATION, call="votes", about={"kind": "candidacy", "id": lost}))
    unseen = c.say(c.calls(c.who[ETHICS], ETHICS))
    joint = c.say(c.joint(c.who[chair]))
    c.ok(c.stands("m-7", RESEARCH), c.says_of(lost, "m-6"), c.answers(vain, "m-5", False))
    c.answer(joint, c.who[ETHICS], c.who[SECURITY], c.who[KNOWLEDGE])
    c.pass_until(max(c.said[s]["valid_until"] for s in (vain, heard, named, unseen)))
    c.ok(c.gives_up("m-7", candidacy_id=c.m.state.office_candidates["m-7"]["open"]))
    c.next_period()
    c.reports = False
    c.next_period()
    r = c.shows()
    by = {s["statement_id"]: s for s in r["statements"]}
    assert by[vain]["followed_by"] == [] and by[vain]["disagrees"] == ["m-5"] and by[vain]["status"] == "time_up"
    assert by[vain]["answers"][0]["reasons_hash"] == PROOF and by[vain]["model"] == c.m.state.nodes[by[vain]["node_id"]].model
    assert [x["operation"] for x in by[heard]["followed_by"]] == ["standForOffice"]
    assert [x["operation"] for x in by[named]["followed_by"]] == ["voteOnCandidate"]  # about this candidate
    assert by[unseen]["followed_by"] is None  # the ledger doesn't show reasons
    assert by[joint]["of_the_presidium"] and not by[vain]["of_the_presidium"] and len(by[joint]["offices"]) == 4
    assert [f for f in r["flags"] if f.startswith("call")] == [
        f"call {vain} of coordination for reviewers: nothing of it happened until its time was up"]
    assert sum("missed the report" in f for f in r["flags"]) == sum(len(t["missed"]) for t in r["terms"]) >= 5
    assert {(t["office"], t["operator_id"]) for t in r["terms"]} >= set(c.who.items())
    ethics = r["offices"][ETHICS]
    assert ethics["operator_id"] == c.who[ETHICS] and ethics["missed"] == 1 and list(ethics["nodes"]) == [c.node_of[c.who[ETHICS]]]
    assert next(t for t in r["terms"] if t["office"] == SECURITY)["votes"][0]["reason_code"] == "silent"
    mine = next(x for x in r["candidacies"] if x["candidacy_id"] == lost)
    assert [v["vote"] for v in mine["votes"]] == ["no", "yes"] and mine["count"]["yes"] == 1
    assert len(r["draws"]) == 7 and all(d["winner"] for d in r["draws"]) and r["chairs"][-1]["office"] == r["chair"] == c.m.chair()
    held = c.holders()
    assert r["with_a_validator"] == [n for n in OFFICES if held.get(n, "").startswith("op-")]
    assert r["empty"] == [n for n in OFFICES if n not in held] and r["share_a_provider"] == {}
    assert c.shows()["report_hash"] == r["report_hash"]


def test_what_happens_once_the_time_of_a_call_is_up_does_not_follow_it(c):
    late, just = (c.calls(c.who[COORDINATION], COORDINATION, call="candidates", number=c.office(COORDINATION)["said"] + 1 + i,
                          valid_until=c.height + 4 + i) for i in range(2))
    c.ok(late, just)
    c.pass_until(c.height + 2)
    c.ok(c.stands("m-7", RESEARCH))  # in the block in which the time of the first one is up
    assert [s["followed_by"] for s in c.shows()["statements"] if s["kind"] == CALL] == [[], [{"height": c.height, "operation": "standForOffice"}]]


def test_a_call_about_one_thing_is_not_followed_by_what_is_done_about_another(c):
    c.next_period()
    here = c.stand("m-7", RESEARCH)
    c.pass_until(c.height + 3)
    for what in (here, "oc-another"):
        c.ok(c.calls(c.who[COORDINATION], COORDINATION, call="votes", about={"kind": "candidacy", "id": what}))
    c.ok(c.says_of(here, "m-6"))
    r = c.shows()
    assert [len(s["followed_by"]) for s in r["statements"] if s["kind"] == CALL] == [1, 0]
    assert not [f for f in r["flags"] if f.startswith("call")]  # there is still time


def test_the_report_shows_holders_that_share_a_provider(c):
    from dgi.validators import build_affiliation

    for op, host in ((c.who[RESEARCH], "one.example"), (c.who[ETHICS], "one.example"), (c.who[SECURITY], "two.example")):
        c.ok(("declareAffiliation", build_affiliation(
            NET, operator_id=op, operator_key=c.okey(op), group=None,
            version=c.m.state.validator_affiliations.get(op, {"version": 0})["version"] + 1, dependencies={"hosting": [host]})))
    assert c.shows()["share_a_provider"] == {"hosting": {"one.example": [RESEARCH, ETHICS]}}


def test_the_work_report_shows_every_workflow_also_one_that_left_the_state(monkeypatch):
    from test_role_assignment import ROOT
    from test_workflow import scripted_fed

    from dgi.config import load_config
    from dgi.tasks import load_tasks

    tasks = load_tasks(ROOT / "benchmarks" / "phase1-smoke.jsonl")
    general = next(t for t in tasks if t.task_id == "general-001")
    fed, _ = scripted_fed(load_config(ROOT / "configs" / "genesis-mock.toml"), tasks, hyp="Mercury", der="Venus")
    fed.workflow.run(general)
    m = fed.registry.machine
    monkeypatch.setattr("dgi.work_report.replay", lambda genesis, blocks: iter([(m.state.height, None, m)]))
    genesis = SimpleNamespace(chain_id=fed.registry.network_id)
    [wid] = m.state.workflows
    r = work(genesis, [])
    assert r["workflows"][0]["status"] == "disputed" and r["flags"] == [f"workflow {wid} is disputed"]
    # One that still runs, one that ended without a synthesis, and the first has left the state.
    first = m.state.workflows[wid]
    for name, ended in (("wf-open", None), ("wf-over", 9)):
        m.state.workflows[name] = replace(first, workflow_id=name, syntheses=[], ended_at=ended)
    m.archive[wid] = {"workflow": m.state.workflows.pop(wid)}
    r = work(genesis, [])
    assert {w["workflow_id"]: w["status"] for w in r["workflows"]} == {wid: "disputed", "wf-open": "open", "wf-over": "without_status"}
    assert r["count"] == {"disputed": 1, "open": 1, "without_status": 1} and len(r["flags"]) == 1


def test_every_call_has_something_that_follows_it_and_those_are_operations():
    assert set(FOLLOWS) == {x for names in CALLS.values() for x in names}
    assert {op for ops in FOLLOWS.values() for op in ops or ()} <= set(schemas.operation_names())
    assert set(FROM_THE_BLOCKS) | {"availability"} == {x for names in BASED_ON.values() for x in names}


def test_the_schemas_name_what_the_rules_name():
    body = schemas.operation_schema(PUBLISH)["properties"]["body"]["properties"]
    assert body["kind"]["enum"] == list(KINDS) and body["office"]["enum"] == [*OFFICES, None] and body["to"]["enum"] == [*ADDRESSEES, None]
    assert set(body["call"]["enum"]) == {*(x for v in CALLS.values() for x in v), None}
    assert body["about"]["anyOf"][0]["properties"]["kind"]["enum"] == list(ABOUT)
    assert set(body["basis"]["anyOf"][0]["properties"]["report"]["enum"]) == {x for v in BASED_ON.values() for x in v}


@pytest.mark.parametrize("name", ["presidium", "work"])
def test_the_commands_print_their_reports(name, tmp_path, capsys):
    from test_role_assignment import ROOT

    from dgi.config import build_federation, load_config
    from dgi.tasks import load_tasks

    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    fed = build_federation(cfg, tasks := load_tasks(ROOT / "benchmarks" / "phase1-smoke.jsonl")[:1], state_dir=tmp_path)
    fed.workflow.run(tasks[0])
    capsys.readouterr()
    assert main([name, "--state-dir", str(tmp_path), "--network-id", cfg.network_id]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["report_hash"] and out["flags"] == []
    if name == "work":
        [row] = out["workflows"]
        assert row["status"] == fed.workflow.registry.workflow(row["workflow_id"]).syntheses[-1]["record"]["status"] and out["count"] == {row["status"]: 1} and row["ended_at"]
    else:
        assert out["offices"] == {} and out["statements"] == []



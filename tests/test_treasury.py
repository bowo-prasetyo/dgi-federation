"""The coin and the treasury (ADR 0019 §3.2, checks 2, 3, 4, 11, 12, 14 and 15 of §6)."""

from __future__ import annotations

import copy
import json
import random
from dataclasses import fields, replace

import pytest
from branches import Group
from test_leaving import leave
from test_retirement import pass_to, small
from test_rule_changes import (
    ALL_M,
    ALL_V,
    DOC,
    TIMES,
    WHY,
    Voting,
    alike,
    copy_of,
    force,
    go_on,
    govern,
)
from test_settlement import cfg, expression_task, flows, number_task  # noqa: F401
from test_statements import Speaking
from test_validators import NET

from dgi import branching
from dgi.canonical import hash_value
from dgi.cli import main
from dgi.config import build_federation
from dgi.consensus import (
    MAX_COINS,
    ConsensusParams,
    Genesis,
    GenesisError,
    Governance,
    Validator,
    private_key,
    public_bytes,
)
from dgi.membership import APPLY
from dgi.membership import VOTE as MEMBER_VOTE
from dgi.orderer import encode_operation
from dgi.registry import RegistryError, StateMachine
from dgi.rule_changes import PROPOSE as PROPOSE_CHANGE
from dgi.simnet import SimulatedNetwork
from dgi.treasury import (
    COUNT,
    EFFECT,
    FIELDS,
    MAX_PAYMENTS,
    PROPOSE,
    PURPOSES,
    VOTE,
    build_grant,
    build_grant_vote,
    coins_go_along,
    coins_of,
    grant_id,
)
from dgi.treasury_report import treasury
from dgi.validators import (
    build_affiliation,
    build_affiliation_proposal,
    build_approval,
    proposal_id,
)

SUPPLY, PERIOD = 1_000_000, 60
N, V, W = (TIMES[f"setting_{x}"] for x in ("notice", "voting", "wait"))
PRICES = {"coin_role_price": 100, "coin_fee": 60}
COIN = {"coin": True, "coin_supply": SUPPLY, "coin_period": PERIOD, **PRICES}
NO_COIN = dict.fromkeys(("coin_supply", "coin_role_price", "coin_fee"), 0) | {"coin": False}


class Coins(Voting):
    """Six validators of equal power, six members, a coin, and ``a`` to ``d``, whose owners are known."""

    def __init__(self, declared: tuple[str, ...] = ("a", "b", "c", "d"), **kw) -> None:
        super().__init__(**{**COIN, **kw})
        if declared:
            self.ok(*[(APPLY, self.asks(op)) for op in declared])

    shows = Speaking.shows

    @property
    def t(self) -> dict:
        return self.m.state.treasury["now"]

    @property
    def held_coins(self) -> dict:
        return dict(self.m.state.accounts.items())

    @property
    def grants(self) -> dict:
        return self.m.state.treasury_grants

    def grant(self, by: str = "m-0", number: int | None = None, purpose: str = "software", **pays) -> dict:
        number = self.m.state.treasury_proposers.get(by, {"number": 0})["number"] + 1 if number is None else number
        return build_grant(NET, operator_id=by, operator_key=self.okey(by), number=number, purpose=purpose,
                           payments={k.replace("_", "-"): v for k, v in pays.items()}, document_hash=DOC)

    def asks_for(self, by: str = "m-0", **pays) -> str:
        payload = self.grant(by, **pays)
        self.ok((PROPOSE, payload))
        return grant_id(payload["body"])

    def grant_ballot(self, gid: str, op: str, vote: str = "yes", number: int | None = None, **kw) -> tuple[str, dict]:
        g = self.grants[gid]
        last = max(g[b].get(op, {"number": 0})["number"] for b in ("votes", "stops"))
        kw = {**(WHY if vote in ("no", "stop") else {}), **kw}
        return VOTE, build_grant_vote(NET, operator_id=op, operator_key=self.okey(op), grant_id=gid, vote=vote,
                                      number=last + 1 if number is None else number, **kw)

    def grant_votes(self, gid: str, *ops: str, vote: str = "yes") -> None:
        if self.height < self.grants[gid]["opens"]:
            self.pass_until(self.grants[gid]["opens"])
        self.ok(*[self.grant_ballot(gid, op, vote) for op in ops])

    def counted_on(self, gid: str) -> tuple:
        self.pass_until(self.grants[gid]["closes"] + 1)
        return self.m.treasury_events[0]

    def agrees(self, gid: str) -> int:
        """The height at which it pays."""
        paid = {p["operator_id"] for p in self.grants[gid]["payments"]}
        self.grant_votes(gid, *ALL_V[:4], *[op for op in ALL_M if op in self.held and op not in paid][:4])
        assert self.counted_on(gid)[0] == "accepted" and self.grants[gid]["accepted"]
        return self.grants[gid]["effective_at"]

    def pays(self, by: str = "m-0", **pays) -> str:
        gid = self.asks_for(by, **pays)
        self.pass_until(self.agrees(gid))
        assert self.last() == ("paid", gid, None)
        return gid

    def finds(self, *subjects: str, group: str) -> None:
        """All validators find that these operators have one owner."""
        for subject in subjects:
            p = build_affiliation_proposal(NET, operator_id="op-0", operator_key=self.okeys[0], subject=subject, group=group,
                                           evidence_hash=DOC, version=1, valid_until=self.until())
            self.ok(("proposeAffiliation", p))
            self.ok(*[("approveValidatorChange", build_approval(NET, proposal_id=proposal_id("proposeAffiliation", p["body"]),
                                                                validator_key=k)) for k in self.vkeys[:5]])

    def last(self) -> tuple:
        return self.m.treasury_events[-1]

    def next_period(self) -> None:
        self.pass_until(self.t["ends"] + 1)

    def resigned(self, op: str, payload: dict, by: str) -> dict:
        return {**payload, "operator_signature": self.okey(by).sign(NET, op, payload["body"])}


@pytest.fixture
def c() -> Coins:
    return Coins()


# -- the start (items 4 and 5) ------------------------------------------------------------------------------------------------------

def test_at_the_start_all_coins_are_in_the_treasury():
    c = Coins(declared=())
    assert c.t == {"balance": SUPPLY, "new": 0, "period": 1, "from": 1, "ends": PERIOD, "start": SUPPLY, "granted": 0, "fees": 0}
    assert c.held_coins == {} and coins_of(c.m.state) == SUPPLY
    c.pass_until(PERIOD)
    assert c.t["period"] == 1
    c.ok()
    assert (c.t["period"], c.t["from"], c.t["ends"], c.t["balance"]) == (2, PERIOD + 1, 2 * PERIOD, SUPPLY)


@pytest.mark.parametrize("wrong, match", [
    ({"coin": 1}, "coin must be true or false"), ({"coin_supply": 0}, "says how many coins"), ({"coin_supply": -1}, "whole numbers"),
    ({"coin_supply": True}, "whole numbers"), ({"coin_supply": 5.0}, "whole numbers"), ({"coin_supply": MAX_COINS + 1}, "says how many coins"),
    ({"coin": False}, "are 0 where there is no coin"), ({**NO_COIN, "coin_new": 1}, "are 0 where"),
    ({**NO_COIN, "coin_fee": 1}, "are 0 where"), ({**NO_COIN, "coin_role_price": 1}, "are 0 where"),
    ({"coin_role_price": 0}, "what a role and a workflow cost"), ({"coin_fee": 0}, "what a role and a workflow cost"),
    ({"coin_fee": True}, "whole numbers"), ({"coin_role_price": SUPPLY + 1}, "what a role and a workflow cost"),
    ({"coin_new": -1}, "whole numbers"), ({"coin_new": SUPPLY // 600 + 1}, "coin_new is at most 1666"), ({"coin_period": 0}, "positive integer")])
def test_a_genesis_names_the_amounts_or_has_no_coin(wrong, match):
    genesis = Voting(**COIN).genesis
    with pytest.raises(GenesisError, match=match):
        replace(genesis, params=replace(genesis.params, **wrong))


def test_what_a_genesis_may_say():
    genesis = Voting(**COIN).genesis
    for ok in ({"coin_supply": 1, "coin_role_price": 1, "coin_fee": 1}, {"coin_supply": MAX_COINS}, {"coin_new": SUPPLY // 600},
               {"coin_supply": 600, "coin_new": 1}, {"coin_role_price": SUPPLY, "coin_fee": SUPPLY}):
        replace(genesis, params=replace(genesis.params, **ok))
    with pytest.raises(GenesisError, match="a genesis with a coin names members"):
        replace(genesis, governance=None)
    assert not ConsensusParams().coin and ConsensusParams().coin_supply == ConsensusParams().coin_new == 0


def test_where_there_is_no_coin_nothing_of_it_is_there():
    c = Coins(**NO_COIN)
    c.refused(PROPOSE, c.grant(a=1), "this network has no coin")
    c.refused(VOTE, build_grant_vote(NET, operator_id="m-0", operator_key=c.okey("m-0"), grant_id="tg-1", number=1, vote="yes"), "has no coin")
    c.pass_until(2 * PERIOD)
    assert not any(getattr(c.m.state, f) for f in FIELDS)
    r = c.shows(treasury)
    assert r["coin"] is False and r["coins"] is None and r["this_period"] is None and r["periods"] == r["accounts"] == r["grants"] == []


# -- check 3: a grant -------------------------------------------------------------------------------------------------------------------

def test_a_grant_is_looked_at_voted_on_waits_and_is_paid(c):
    c.ok(c.says("m-1", None))
    began = c.height + 1
    gid = c.asks_for(a=700, m_1=300)
    assert {k: c.grants[gid][k] for k in ("opens", "closes", "effective_at", "accepted", "purpose")} == {
        "opens": began + N, "closes": began + N + V, "effective_at": began + N + V + W + 1, "accepted": False, "purpose": "software"}
    c.refused(*c.grant_ballot(gid, "m-2"), "there is time to look")
    c.pass_until(began + N - 1)
    c.refused(*c.grant_ballot(gid, "m-2"), "there is time to look")
    at = c.agrees(gid)
    assert at == began + N + V + W + 1 and c.last()[2]["validators"]["yes"] == 40
    c.pass_until(at - 1)
    assert c.t["balance"] == SUPPLY and not c.held_coins
    c.ok()
    assert c.last() == ("paid", gid, None) and not c.grants and c.held_coins == {"a": 700, "m-1": 300}
    assert (c.t["balance"], c.t["granted"], c.t["start"]) == (SUPPLY - 1000, 1000, SUPPLY)
    c.pays("m-2", a=1)
    assert c.held_coins == {"a": 701, "m-1": 300} and coins_of(c.m.state) == SUPPLY
    assert c.m.state.treasury_proposers["m-0"] == {"number": 1, "open": None}


@pytest.mark.parametrize("v, m, enough", [(4, 4, True), (3, 6, False), (6, 3, False), (3, 3, False), (6, 0, False), (0, 6, False)])
def test_exactly_half_of_a_group_is_not_enough(c, v, m, enough):
    gid = c.asks_for(a=5)
    c.grant_votes(gid, *ALL_V[:v], *ALL_M[:m])
    how, _, tally = c.counted_on(gid)
    assert how == ("accepted" if enough else "refused") and (gid in c.grants) == enough
    assert (tally["validators"]["yes"], tally["validators"]["of"], tally["members"]["yes"], tally["members"]["of"]) == (10 * v, 60, m, 6)
    assert tally["members"]["not_voted"] == sorted(ALL_M[m:])
    if not enough:
        c.pass_until(c.height + W + 2)
        assert not c.held_coins and c.m.state.treasury_proposers["m-0"]["open"] is None


def test_an_owner_that_would_be_paid_cannot_say_yes_and_is_counted(c):
    c.ok(c.says("m-1", None))
    c.ok((APPLY, c.asks("x")))
    c.one_owner("op-1", "x")  # x is of the same owner as a validator
    gid = c.asks_for("m-1", m_1=5, x=5)
    c.pass_until(c.grants[gid]["opens"])
    for op in ("m-1", "op-1"):
        c.refused(*c.grant_ballot(gid, op), "can't say yes to it")
    c.ok(*[c.grant_ballot(gid, op, "no") for op in ("m-1", "op-1")])  # its own doubts are heard
    c.ok(*[c.grant_ballot(gid, op, "abstain") for op in ("m-1", "op-1")])
    c.ok(*[c.grant_ballot(gid, op) for op in ("m-2", "m-3", "m-4", "op-2", "op-3", "op-4", "op-5")])
    how, _, tally = c.counted_on(gid)  # 3 of 6 members, though 3 of the 5 others would be more than half
    assert how == "refused" and tally["members"] == {"yes": 3, "no": 0, "abstain": 1, "of": 6, "enough": False, "would_be_paid": ["m-1"],
                                                     "not_voted": ["m-0", "m-5"]}
    assert tally["validators"]["enough"] and tally["validators"]["would_be_paid"] == ["op-1"]


def test_naming_its_opponents_gives_a_proposal_no_majority(c):
    """Two members of six want it. If owners that would be paid weren't counted, they would win with two of three."""
    c.ok(*[c.says(op, None) for op in ("m-3", "m-4", "m-5", "op-3", "op-4", "op-5")])
    gid = c.asks_for("m-0", a=90_000, m_3=1, m_4=1, m_5=1, op_3=1, op_4=1, op_5=1)
    c.grant_votes(gid, "m-0", "m-1", "op-0", "op-1")
    c.grant_votes(gid, "m-3", "m-4", "m-5", "op-3", "op-4", "op-5", vote="no")
    how, _, tally = c.counted_on(gid)
    assert how == "refused" and [tally[g]["enough"] for g in tally] == [False, False]
    # Nor does it take away their say in the wait.
    d = Coins()
    d.ok(*[d.says(op, None) for op in ("m-4", "m-5")])
    gid = d.asks_for("m-0", a=90_000, m_4=1, m_5=1)
    d.agrees(gid)
    d.grant_votes(gid, "m-2", "m-3", "m-4", vote="stop")
    assert gid in d.grants
    d.grant_votes(gid, "m-5", vote="stop")
    assert d.last()[:2] == ("stopped", gid) and d.last()[2]["members"] == {"stop": 4, "of": 6, "enough": True}


def test_a_yes_of_an_owner_found_out_later_counts_for_nothing(c):
    gid = c.asks_for(a=5)
    c.grant_votes(gid, *ALL_V[:4], *ALL_M[:4])
    c.finds("m-0", "a", group="acme")
    how, _, tally = c.counted_on(gid)
    assert how == "refused" and tally["members"]["yes"] == 3 and tally["members"]["would_be_paid"] == ["m-0"]


def test_who_leaves_during_the_vote_said_nothing(c):
    gid = c.asks_for(a=5)
    c.grant_votes(gid, *ALL_V[:4], *ALL_M[:4])
    c.pass_until(c.grants[gid]["closes"] - 1)
    c.ok(leave(c, "op-0", c.okey("op-0")))  # its validator still has its power in the next block
    how, _, tally = c.counted_on(gid)
    assert how == "refused" and tally["validators"]["yes"] == 30 and tally["validators"]["of"] in (50, 60) and "op-0" in tally["validators"]["not_voted"]


def test_the_last_vote_counts_and_a_no_gives_a_reason(c):
    gid = c.asks_for(a=5)
    c.grant_votes(gid, *ALL_V[:4], *ALL_M[:4])
    c.refused(*c.grant_ballot(gid, "m-0", number=1), "number is 2")
    c.refused(*c.grant_ballot(gid, "m-0", "no", reason_code="because"), "reason_code is one of")
    c.refused(*c.grant_ballot(gid, "m-0", "no", evidence_hash="x"), "evidence_hash is the hash")
    c.refused(*c.grant_ballot(gid, "m-0", "yes", **WHY), "only no and stop give a reason")
    c.refused(*c.grant_ballot(gid, "m-0", "abstain", evidence_hash=DOC), "only no and stop give a reason")
    for wrong in ("stop", "keep", "maybe", None, ["yes"]):
        c.refused(*c.grant_ballot(gid, "m-0", wrong), "a vote is yes, no or abstain")
    c.refused(*c.grant_ballot(gid, "a"), "takes part")
    ballot = c.grant_ballot(gid, "m-1")[1]
    for wrong in ("tg-1", None, [gid]):
        c.refused(VOTE, c.resigned(VOTE, {**ballot, "body": {**ballot["body"], "grant_id": wrong}}, "m-1"), "no open grant")
    c.refused(VOTE, {**ballot, "operator_signature": c.grant_ballot(gid, "m-2")[1]["operator_signature"]}, "invalid operator signature")
    c.grant_votes(gid, "m-0", vote="no")
    assert c.counted_on(gid)[0] == "refused"


def test_who_became_a_member_later_has_no_say(c):
    gid = c.asks_for(a=5)
    aid = c.open_application("n")
    c.say(aid, 0, 1, 2, 3)
    assert "n" in c.held and gid in c.grants
    c.refused(*c.grant_ballot(gid, "n"), "takes part")


def test_too_few_of_those_who_were_members_decide_nothing():
    c = Coins()
    gid = c.asks_for(a=5)
    c.grant_votes(gid, *ALL_V, *ALL_M)
    c.ok(c.leaving("m-4"), c.leaving("m-5"))
    c.refused(PROPOSE, c.grant("m-1", a=1), "fewer than min_members")
    how, _, tally = c.counted_on(gid)
    assert how == "refused" and tally["members"]["yes"] == tally["members"]["of"] == 4
    d = Coins()  # with one more it is enough
    gid = d.asks_for(a=5)
    d.grant_votes(gid, *ALL_V, *ALL_M)
    d.ok(d.leaving("m-5"))
    assert d.counted_on(gid)[0] == "accepted"


def test_what_a_proposal_needs(c):
    def refused(match: str, by: str = "m-0", **body) -> None:
        payload = c.grant(by, a=5)
        c.refused(PROPOSE, c.resigned(PROPOSE, {**payload, "body": {**payload["body"], **body}}, by), match)

    pay = {"operator_id": "a", "amount": 5}
    for wrong in ([], {}, None, "a", [pay] * (MAX_PAYMENTS + 1)):
        refused("a grant pays 1 to 16 operators", payments=wrong)
    for wrong in (1, {"operator_id": "a"}, {**pay, "why": 1}, {**pay, "operator_id": ["a"]}, {**pay, "operator_id": None}):
        refused("a payment is", payments=[wrong])
    for wrong in (0, -5, True, "5", None):
        refused("an amount is a positive integer", payments=[{**pay, "amount": wrong}])
    refused("each named once", payments=[pay, pay])
    refused("in the order of their operators", payments=[{**pay, "operator_id": "b"}, pay])
    refused("operator nobody is not registered", payments=[{**pay, "operator_id": "nobody"}])
    refused("nobody has said who owns operator m-5", payments=[{**pay, "operator_id": "m-5"}])
    for wrong in ("everything", None, ["software"]):
        refused("purpose is one of", purpose=wrong)
    refused("document_hash is the hash", document_hash="x")
    for wrong in (0, 2, True, "1"):
        refused("number is 1", number=wrong)
    refused("takes part", by="a")
    c.refused(PROPOSE, c.grant("nobody", a=1), "operator nobody is not registered")
    payload = c.grant(a=5)
    c.refused(PROPOSE, {**payload, "operator_signature": c.grant("m-1", a=5)["operator_signature"]}, "invalid operator signature")
    c.refused(PROPOSE, {**payload, "why": 1}, "malformed")
    sixteen = [f"p-{i:02}" for i in range(16)]
    for part in (sixteen[:8], sixteen[8:]):
        c.ok(*[(APPLY, c.asks(op)) for op in part])
    c.pays(**dict.fromkeys(sixteen, 2))
    assert sum(c.held_coins.values()) == 32 and len(c.held_coins) == 16
    for i, purpose in enumerate(PURPOSES):
        c.ok((PROPOSE, c.grant(ALL_M[i], purpose=purpose, a=1)))


def test_an_owner_has_one_grant_open_until_its_count(c):
    gid = c.asks_for("op-5", a=5)
    c.refused(PROPOSE, c.grant("op-5", b=5), "an owner has one at a time")
    c.asks_for("m-1", a=5)  # others may, and the same
    c.agrees(gid)
    second = c.asks_for("op-5", b=5)
    assert len(c.grants) == 2
    c.pass_until(c.grants[gid]["effective_at"])
    assert c.held_coins == {"a": 5} and c.m.state.treasury_proposers["op-5"] == {"number": 2, "open": second}


def test_grants_of_one_owner_through_two_operators():
    c = Coins(setting_notice=9, rule_notice=9)
    c.asks_for("m-1", a=5)
    c.finds("m-1", "op-5", group="one")
    c.refused(PROPOSE, c.grant("op-5", a=5), "operator m-1 has grant")


# -- at most a tenth in one period (item 9) -------------------------------------------------------------------------------------------------

def test_a_period_pays_at_most_a_tenth(c):
    c.refused(PROPOSE, c.grant(a=SUPPLY // 10 - 4, b=5), "is more than a tenth of what the treasury held when it began: 100000")
    first, second = c.asks_for("m-0", a=60_000), c.asks_for("m-1", b=40_001)
    third = c.asks_for("m-2", c=40_000)
    for gid in (first, second, third):
        c.grant_votes(gid, *ALL_V[:4], *ALL_M[:4])
    c.pass_until(c.grants[third]["closes"] + 1)
    assert all(g["accepted"] for g in c.grants.values())  # each alone is within the limit
    c.pass_until(c.grants[first]["effective_at"])
    assert c.last() == ("paid", first, None)
    c.ok()
    assert c.last()[:2] == ("invalid", second) and "40001, after 60000 in this period" in c.last()[2]
    c.ok()
    assert c.last() == ("paid", third, None) and c.t["granted"] == 100_000 and c.held_coins == {"a": 60_000, "c": 40_000}
    c.refused(PROPOSE, c.grant(a=SUPPLY // 10 + 1), "more than a tenth")
    c.next_period()  # the tenth is of what it held then
    assert c.t["granted"] == 0 and c.t["start"] == c.t["balance"] == 900_000 and c.m.grant_limit() == 90_000
    c.refused(PROPOSE, c.grant(a=90_001), "more than a tenth")
    c.pays("m-3", a=90_000)
    assert c.t["balance"] == 810_000 and coins_of(c.m.state) == SUPPLY


def test_what_was_within_the_tenth_when_it_was_proposed_may_not_be_later(c):
    c.pays(a=100_000)
    c.pass_until(c.t["ends"] - N - 1)
    late = c.asks_for("m-1", a=95_000)
    c.pass_until(c.t["ends"] + 1)
    c.grant_votes(late, *ALL_V[:4], *ALL_M[:4])
    c.pass_until(c.grants[late]["closes"] + 1)
    assert [e[:2] for e in c.m.treasury_events] == [("accepted", late), ("invalid", late)] and "95000, after 0" in c.last()[2]
    assert late not in c.grants and c.m.state.treasury_proposers["m-1"]["open"] is None
    c.pass_until(c.height + W + 2)
    assert c.held_coins == {"a": 100_000}


def test_a_grant_that_is_due_when_a_period_begins_belongs_to_it(c):
    c.pays(a=100_000)
    c.pass_until(c.t["ends"] - N - V - W - 1)
    gid = c.asks_for("m-1", a=90_000)
    assert c.agrees(gid) == c.t["ends"] + 1
    c.next_period()
    assert c.held_coins == {"a": 190_000} and c.t["granted"] == 90_000 and c.t["start"] == 900_000


def test_a_check_made_before_a_period_began_is_made_again(c):
    c.pays(a=100_000)
    c.pass_until(c.t["ends"])
    payload = c.grant("m-1", a=95_000)
    assert c.m.check(PROPOSE, payload).applied  # as the state is before the block
    assert not c.block((PROPOSE, payload))[0].applied


# -- a stop during the wait ----------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("group", [ALL_V, ALL_M])
def test_more_than_half_of_one_group_stops_an_accepted_grant(group):
    c = Coins(setting_wait=12, rule_wait=12)
    gid = c.asks_for(a=5)
    c.agrees(gid)
    c.refused(*c.grant_ballot(gid, "m-0"), "stop or keep")
    c.refused(*c.grant_ballot(gid, group[0], "stop", reason_code=None), "reason_code is one of")
    c.grant_votes(gid, *group[:3], vote="stop")
    assert gid in c.grants
    c.grant_votes(gid, group[0], vote="keep")
    c.grant_votes(gid, group[3], vote="stop")
    assert gid in c.grants  # three again
    c.grant_votes(gid, group[0], vote="stop")
    assert c.last()[:2] == ("stopped", gid) and gid not in c.grants and not c.m.state.treasury_grants_objected
    c.pass_until(c.height + 14)
    assert not c.held_coins and c.t["balance"] == SUPPLY


# -- check 4: the coin by a vote, and new coins ---------------------------------------------------------------------------------------------------------

def test_a_vote_introduces_the_coin_and_none_abolishes_it():
    c = Coins(**NO_COIN)

    def refused(match: str, **to) -> None:
        c.refused(PROPOSE_CHANGE, c.proposal("m-1", **to), match)

    refused("says how many coins", coin=True)
    refused("are 0 where there is no coin", coin_supply=SUPPLY)
    refused("are 0 where there is no coin", coin_new=1)
    refused("coin_new is at most", coin=True, coin_supply=SUPPLY, **PRICES, coin_new=SUPPLY // 600 + 1)
    refused("is a whole number", coin=True, coin_supply=-5, **PRICES)
    refused("is a whole number", coin=True, coin_supply=True, **PRICES)
    refused("true or false", coin=1, coin_supply=SUPPLY, **PRICES)
    at = c.accept(c.moves(coin=True, coin_supply=SUPPLY, **PRICES))
    c.pass_until(at - 1)
    assert not c.m.state.treasury
    c.ok()
    assert c.t == {"balance": SUPPLY, "new": 0, "period": 1, "from": at, "ends": at + PERIOD - 1, "start": SUPPLY, "granted": 0, "fees": 0}
    for to in ({"coin": False, "coin_supply": 0}, {"coin": False}, {"coin_supply": SUPPLY + 1}, {"coin_supply": 1}, {"coin_supply": 0}):
        refused("a coin can't be abolished", **to)
    c.pays(a=5)
    assert c.held_coins == {"a": 5}


def test_two_votes_cannot_both_introduce_it():
    c = Coins(**NO_COIN)
    first, second = c.moves("m-0", coin=True, coin_supply=SUPPLY, **PRICES), c.moves("m-1", coin=True, coin_supply=5, coin_role_price=1, coin_fee=1)
    c.accept(first)
    c.pass_until(c.height + 2)
    assert c.open[first]["accepted"] and second not in c.open
    c.pass_until(c.open[first]["effective_at"])
    assert c.t["balance"] == SUPPLY


def test_the_coin_begins_while_work_is_under_way(mock_config, tasks):
    fed = build_federation(mock_config, tasks[:3])
    machine, reg = small(fed), fed.registry
    govern(machine, coin_period=20)
    fed.workflow.run(tasks[0])
    at = reg.height + 5
    force(machine, at, coin=True, coin_supply=SUPPLY, **PRICES)
    wf = reg.workflow(fed.workflow.run(tasks[1]).workflow_id)
    assert wf.height < at < wf.ended_at and machine.params.coin and machine.state.treasury["now"]["balance"] == SUPPLY
    assert machine.state.treasury["now"]["from"] == at
    assert not machine.state.accounts and not machine.state.coins_locked  # what was registered before costs nothing, and pays nobody
    with pytest.raises(RegistryError, match="it costs 360, and operator operator-1 has 0"):
        fed.workflow.run(tasks[2])
    pass_to(fed, reg.height + 40)
    machine.check_indexes()
    assert coins_of(machine.state) == SUPPLY and not machine.state.accounts


def test_new_coins_come_by_a_vote_and_go_to_the_treasury():
    c = Coins()
    c.refused(PROPOSE_CHANGE, c.proposal(coin_new=1667), "coin_new is at most 1666")
    at = c.makes(coin_new=1666)
    assert at > c.t["from"] and c.t["new"] == 0  # from the next period on
    start = c.t["period"]
    for i in range(1, 13):
        c.next_period()
        assert c.t["new"] == 1666 * i and c.t["balance"] == c.t["start"] == SUPPLY + 1666 * i and coins_of(c.m.state) == SUPPLY + 1666 * i
        assert c.last() == ("period", None, 1666)
    assert c.t["period"] == start + 12 and c.t["new"] * 50 <= SUPPLY
    c.makes("m-1", coin_new=0)  # neither doubled nor halved: it has a limit of its own
    before = c.t["new"]
    c.next_period()
    assert c.t["new"] == before


def test_there_are_never_more_coins_than_a_number_can_hold():
    c = Coins(coin_supply=MAX_COINS - 7, coin_new=5)
    c.next_period()
    assert coins_of(c.m.state) == MAX_COINS - 2
    for _ in range(2):
        c.next_period()
        assert coins_of(c.m.state) == MAX_COINS and c.t["new"] == 7


# -- nobody can take coins from an account (item 10), nor by leaving ---------------------------------------------------------------------------------------

def test_an_operator_that_leaves_keeps_its_balance_and_its_open_grant_ends(c):
    c.pays(a=5)
    gid, other = c.asks_for("m-0", b=5), c.asks_for("m-1", a=5)
    c.ok(leave(c, "m-0", c.okey("m-0")), leave(c, "a", c.okey("a")))
    assert c.last()[:2] == ("withdrawn", gid) and gid not in c.grants and c.held_coins == {"a": 5}
    c.refused(PROPOSE, c.grant("m-2", a=1), "operator a left the network")
    c.refused(PROPOSE, c.grant("m-0", b=1), "takes part")
    c.grant_votes(other, *ALL_V[:4], "m-1", "m-2", "m-3")
    c.pass_until(c.grants[other]["effective_at"])
    assert c.held_coins == {"a": 10}  # it was decided, and nobody can stop it by leaving
    # An accepted one is no longer its proposer's.
    gid = c.asks_for("m-1", b=5)
    c.grant_votes(gid, *ALL_V[:4], *ALL_M[1:4])
    c.counted_on(gid)
    c.ok(leave(c, "m-1", c.okey("m-1")))
    c.pass_until(c.grants[gid]["effective_at"])
    assert c.held_coins == {"a": 10, "b": 5}


# -- check 2: what must never be is found -------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("spoil, match", [
    (lambda s: s.accounts.__setitem__("a", 6), "1000001 coins, and 1000000 were made"),
    (lambda s: s.treasury["now"].__setitem__("new", 1), "1000000 coins, and 1000001 were made"),
    (lambda s: (s.accounts.__setitem__("b", 0)), "nobody's"),
    (lambda s: (s.accounts.__setitem__("b", -5), s.accounts.__setitem__("a", 10)), "nobody's"),
    (lambda s: (s.accounts.__setitem__("nobody", 1), s.accounts.__setitem__("a", 4)), "nobody's"),
    (lambda s: (s.accounts.__setitem__("a", SUPPLY + 1), s.treasury["now"].__setitem__("balance", -1)), "nobody's"),
    (lambda s: s.treasury["now"].__setitem__("granted", 100_001), "more than a tenth"),
    (lambda s: s.treasury["now"].__setitem__("ends", s.height - 1), "period of the treasury"),
    (lambda s: s.treasury["now"].__setitem__("from", s.height + 2), "period of the treasury"),
    (lambda s: [s.schedule.pop(at) for at, e in list(s.schedule.items()) if e[0][0] == COUNT], "not scheduled"),
    (lambda s: s.treasury_proposers["m-1"].__setitem__("open", None), "treasury_proposers differs"),
    (lambda s: s.treasury_grants_objected.__setitem__("tg-1", None), "treasury_grants_objected"),
])
def test_a_wrong_state_is_found(spoil, match):
    c = Coins()
    c.pays(a=5)
    c.asks_for("m-1", b=5)
    c.m.check_treasury()
    spoil(c.m.state)
    with pytest.raises(RuntimeError, match=match):
        c.m.check_indexes()


def test_a_proposer_that_is_away_is_found(c):
    c.asks_for(a=5)
    c.m.state.operator_presence["m-0"] = {"number": 1, "away_since": 1}
    del c.m.state.governance_members["m-0"]
    with pytest.raises(RuntimeError, match="operator m-0 is away, and takes part"):
        c.m.check_presence()


def test_a_wrong_waiting_grant_is_found():
    c = Coins()
    gid = c.asks_for(a=5)
    c.agrees(gid)
    c.grant_votes(gid, "m-0", vote="stop")
    c.m.check_treasury()
    del c.m.state.treasury_grants_objected[gid]
    with pytest.raises(RuntimeError, match="treasury_grants_objected"):
        c.m.check_treasury()
    c.m.state.treasury_grants_objected[gid] = None
    c.m._unschedule(c.grants[gid]["effective_at"], EFFECT, gid)
    c.m._schedule(c.grants[gid]["effective_at"], COUNT, gid)
    with pytest.raises(RuntimeError, match="not scheduled"):
        c.m.check_treasury()
    d = Coins(**NO_COIN)
    d.m.state.accounts["a"] = 1
    with pytest.raises(RuntimeError, match="the network has none"):
        d.m.check_treasury()


# -- check 11: a balance gives no power ----------------------------------------------------------------------------------------------------------------------------

def rich(machine: StateMachine, op: str) -> None:
    """All coins are this operator's."""
    s = machine.state
    s.accounts, s.treasury["now"] = {op: coins_of(s)}, {**s.treasury["now"], "balance": 0}


def but_coins(state) -> dict:
    return {f.name: json.loads(json.dumps(getattr(state, f.name), default=lambda o: getattr(o, "__dict__", str(o))))
            for f in fields(state) if f.name not in FIELDS and f.name != "head_hash"}


@pytest.mark.parametrize("seed", range(3))
def test_all_coins_at_one_owner_change_no_vote_and_no_admission(seed):
    """A random run of applications, votes, rule changes, removals and leavings, then once more with all coins at ``m-0``."""
    rng, c, applied = random.Random(seed), Coins(m=8, term=90), set()
    results = [["applied"] * 4]
    for _ in range(140):
        s, h, ops = c.m.state, c.height + 1, []
        counted = c.m.counted_members(h)
        for op in rng.sample([f"m-{i}" for i in range(8)] + [f"n-{i}" for i in range(4)], 4):
            if op in c.held and rng.random() < 0.5:
                ops.append(c.renewal(op))
            elif op not in c.held and rng.random() < 0.6:
                ops.append((APPLY, c.asks(op)))
        for aid in s.member_applications:
            ops += [c.member_ballot(aid, op) for op in rng.sample(counted, min(3, len(counted)))]
        if rng.random() < 0.3 and counted:
            ops.append((PROPOSE_CHANGE, c.proposal(rng.choice(counted), workflow_retention=rng.randrange(5000, 20000))))
        if rng.random() < 0.05 and counted:
            ops.append(("proposeMemberRemoval", c.removal(rng.choice(counted), by=rng.choice(counted))))
        for cid, x in dict(s.rule_changes.items()).items():
            if not x["accepted"] and h > x["opens"]:
                can = [op for g in c.m.electorate(h, x["proposed_at"]).values() for op in g]
                ops += [c.change_ballot(cid, op, rng.choice(["yes"] * 9 + ["no"])) for op in rng.sample(can, min(6, len(can)))]
        found = c.block(*ops)
        applied |= {op for (op, _), r in zip(ops, found) if r.applied}
        results.append([(r.code, r.log) for r in found])
    assert {APPLY, MEMBER_VOTE, PROPOSE_CHANGE, "voteOnRuleChange", "renewMembership"} <= applied and len(c.m.state.rules_in_force["workflow_retention"]) > 1
    twin = Coins(declared=(), m=8, term=90)
    rich(twin.m, "m-0")
    again = [[(r.code, r.log) for r in twin.block(*copy.deepcopy(ops), misbehaviour=ctx.misbehaviour, signers=ctx.signers)] for ctx, ops in c.blocks]
    assert again[1:] == results[1:] and but_coins(twin.m.state) == but_coins(c.m.state)
    assert twin.m.state.accounts["m-0"] == SUPPLY and not c.held_coins


def test_all_coins_at_one_owner_change_no_draw(mock_config, tasks):
    def run(owner: str | None):
        fed = build_federation(mock_config, tasks[:6])
        govern(fed.registry.machine, **COIN)
        fed.registry.machine._init_treasury()
        s = fed.registry.state
        if owner is not None:
            rich(fed.registry.machine, max(s.operators))
        else:
            s.treasury["now"]["balance"] -= 10_000
        payer = s.requester_operators[fed.requester.requester_id]  # both can pay for their work
        assert payer != max(s.operators)
        s.accounts[max(s.operators)] = s.accounts.get(max(s.operators), 10_000) - 10_000
        s.accounts = {op: n for op, n in {**s.accounts, payer: 10_000}.items() if n}
        return [fed.workflow.run(t).status for t in tasks[:6]], fed.registry
    (one, a), (other, b) = run(None), run("rich")
    assert one == other and a.state.head_hash == b.state.head_hash and but_coins(a.state) == but_coins(b.state)
    assert max(b.state.accounts.values()) > SUPPLY * 9 // 10 and a.state.treasury["now"]["balance"] >= SUPPLY - 10_000


def test_the_guard_of_the_suite_sees_a_rule_that_reads_a_balance(c, monkeypatch):
    real = StateMachine.member_tally
    monkeypatch.setattr(StateMachine, "member_tally", lambda self, app, counted, h: self.state.accounts.get("m-0") or real(self, app, counted, h))
    aid = c.open_application("n")
    with pytest.raises(AssertionError, match="a balance decides nothing but whether its owner can pay"):
        c.say(aid, 0, 1)


# -- check 12: a branch ----------------------------------------------------------------------------------------------------------------------------------------------------

class Ancestor:
    """A simulated network of four validators and five members with a coin, on which a grant has been paid and others are open."""

    def __init__(self, **params) -> None:
        self.group = Group("anc")
        g = self.group
        self.params = ConsensusParams(vote_extensions=True, max_operator_power_permille=330, setting_notice=2, setting_voting=2, setting_wait=2,
                                      rule_notice=3, rule_voting=3, rule_wait=3, **{**COIN, "coin_period": 12, "coin_new": 100, **params})
        validators = tuple(Validator(public_bytes(private_key(s)), 10) for s in g.seeds)
        self.genesis = Genesis("ancestor", validators, self.params, validator_operators=tuple(
            (v.public_key.hex(), o, g.keys[o].public) for v, o in zip(validators, g.validators)),
            governance=Governance(tuple((o, g.keys[o].public) for o in g.members), DOC, DOC))
        self.net = SimulatedNetwork("ancestor", given=self.genesis, seeds=g.seeds)
        self.numbers: dict[str, int] = {}

    @property
    def state(self):
        return self.net.validators[1].app.machine.state

    def send(self, *ops: tuple[str, dict]) -> None:
        for op, payload in ops:
            found = self.net.submit(encode_operation(self.genesis.chain_id, op, payload))
            assert all(r.applied for r in found), found[0].log
        self.net.step()

    def until(self, height: int) -> None:
        while self.net.height < height:
            self.net.step()

    def asks_for(self, by: str, vote: bool = True, **pays: int) -> str:
        k, name = self.group.keys, self.genesis.chain_id
        self.numbers[by] = self.numbers.get(by, 0) + 1
        payload = build_grant(name, operator_id=by, operator_key=k[by], number=self.numbers[by], purpose="research", document_hash=DOC,
                              payments={o.replace("_", "-"): a for o, a in pays.items()})
        self.send((PROPOSE, payload))
        gid = grant_id(payload["body"])
        self.until(self.state.treasury_grants[gid]["opens"])
        if vote:
            self.send(*[(VOTE, build_grant_vote(name, operator_id=o, operator_key=k[o], grant_id=gid, number=1, vote="yes"))
                        for o in [*self.group.validators[1:], *self.group.members[:4]]])
        return gid


@pytest.fixture(scope="module")
def ancestor() -> Ancestor:
    a = Ancestor()
    a.send(*[("declareAffiliation", build_affiliation("ancestor", operator_id=o, operator_key=a.group.keys[o], group=None, version=1))
             for o in ("anc-0", "anc-8")])
    gid = a.asks_for("anc-4", anc_8=700, anc_0=300)
    a.until(a.state.treasury_grants[gid]["effective_at"])
    assert dict(a.state.accounts.items()) == {"anc-0": 300, "anc-8": 700}
    a.until(30)
    a.asks_for("anc-5", anc_8=7)  # one is accepted or under its vote where the branch starts
    a.net.step()
    a.net.step()
    return a


def test_a_branch_takes_every_coin_as_it_is(ancestor):
    a = ancestor
    copy_ = branching.read_copy(a.genesis, a.net.validators[1].store, a.net.height - 1)
    old = copy_.state
    before = coins_of(old)
    assert before == SUPPLY + 200 and old.treasury_grants and old.treasury["now"]["period"] == 3
    group = Group("b")
    genesis = group.genesis(copy_, params={**copy_params(), "coin_period": 9})
    assert genesis.params.coin and genesis.params.coin_supply == before and genesis.params.coin_new == 100
    net = group.network(genesis)
    s = net.validators[0].app.machine.state
    assert dict(s.accounts.items()) == {"anc-0": 300, "anc-8": 700} and coins_of(s) == before
    first = genesis.start + 1
    assert s.treasury["now"] == {"balance": before - 1000, "new": 0, "period": 1, "from": first, "ends": first + 8, "start": before - 1000, "granted": 0, "fees": 0}
    assert not s.treasury_grants and not s.treasury_proposers and not any(k in (COUNT, EFFECT) for e in s.schedule.values() for k, *_ in e)
    told = branching.goes_along(genesis, copy_)
    assert told["goes_along"]["coins"] == before and told["goes_along"]["accounts"] == 2 and told["ends"]["treasury_grants"] == 1
    for _ in range(12):
        net.step()
    s = net.validators[0].app.machine.state
    assert coins_of(s) == before + 100 and s.treasury["now"]["period"] == 2 and s.accounts["anc-8"] == 700  # who is away keeps it
    # A grant signed for the ancestor is worth nothing here (item 18).
    payload = build_grant("ancestor", operator_id="b-4", operator_key=group.keys["b-4"], number=1, purpose="research", document_hash=DOC,
                          payments={"anc-8": 1})
    r = net.validators[0].app.machine.check(PROPOSE, payload, keep=False)
    assert not r.applied and "network" in r.log


def copy_params() -> dict:
    from branches import PARAMS
    return dict(PARAMS)


def test_a_branch_without_a_coin_has_it_for_nobody(ancestor):
    a = ancestor
    copy_ = branching.read_copy(a.genesis, a.net.validators[1].store, a.net.height - 1)
    group = Group("c")
    genesis = group.genesis(copy_, params={**copy_params(), "coin": False})
    assert (genesis.params.coin, genesis.params.coin_supply, genesis.params.coin_new) == (False, 0, 0)
    net = group.network(genesis)
    net.step()
    assert not any(getattr(net.validators[0].app.machine.state, f) for f in FIELDS)
    assert branching.goes_along(genesis, copy_)["goes_along"]["coins"] == 0
    for supply in (coins_of(copy_.state) - 1, SUPPLY, 1_000_000_000):
        with pytest.raises(GenesisError, match="a branch takes all coins as they are, or has none"):
            branching.plan(copy_, group.choices(params={**copy_params(), "coin_supply": supply}))
    # Nor can its first state have other balances: each node makes it itself, from the ancestor's.
    state = copy_.state
    state.accounts["b-4"] = 5
    with pytest.raises(GenesisError, match="a branch takes all coins"):
        coins_go_along(replace(genesis.params, coin=True, coin_supply=coins_of(copy_.state), **PRICES), state)


def test_a_branch_of_a_network_without_a_coin_can_have_one():
    a = Ancestor(**NO_COIN, coin_new=0)
    a.until(3)
    copy_ = branching.read_copy(a.genesis, a.net.validators[1].store, 2)
    group = Group("d")
    genesis = group.genesis(copy_, params={**copy_params(), "coin": True, "coin_supply": 77, "coin_role_price": 1, "coin_fee": 1})
    s = group.network(genesis).validators[0].app.machine.state
    assert s.treasury["now"]["balance"] == 77 and not s.accounts
    with pytest.raises(GenesisError, match="says how many coins"):
        branching.plan(copy_, group.choices(params={**copy_params(), "coin": True, **PRICES}))


# -- replay, snapshots and long runs ----------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("seed", range(3))
def test_a_random_run_loses_no_coin(seed):
    """Grants, votes and stops, with every payment counted again by hand. A copy taken on the way goes on alike."""
    rng, c = random.Random(seed), Coins(coin_new=1000, coin_period=25)
    paid, period, counts, twin, since = {}, {}, {}, None, 0
    for step in range(400):
        h, ops = c.height + 1, []
        if rng.random() < 0.4:
            who = rng.sample("abcd", rng.choice([1, 2, 3]))
            ops.append((PROPOSE, c.grant(rng.choice([*ALL_M, *ALL_V]), **{op: rng.randrange(1, 60_000) for op in who})))
        waiting = dict(c.grants.items())
        for gid, g in waiting.items():
            for op in rng.sample([*ALL_M, *ALL_V], 5):
                if g["accepted"]:
                    ops.append(c.grant_ballot(gid, op, "stop" if hash_value(gid) < "sha256:5" else "keep"))
                elif h > g["opens"]:
                    ops.append(c.grant_ballot(gid, op, rng.choice(["yes"] * 12 + ["no", "abstain"])))
        c.block(*ops)
        for how, gid, _ in c.m.treasury_events:
            if how == "proposed":
                continue
            counts[how] = counts.get(how, 0) + 1
            if how == "paid":
                for p in waiting[gid]["payments"]:
                    paid[p["operator_id"]] = paid.get(p["operator_id"], 0) + p["amount"]
                    period[c.t["period"]] = period.get(c.t["period"], 0) + p["amount"]
        assert c.held_coins == paid and c.t["balance"] == SUPPLY + c.t["new"] - sum(paid.values())
        assert c.t["granted"] == period.get(c.t["period"], 0) <= c.t["start"] / 10
        if step == 200:
            twin, since = copy_of(c), len(c.blocks)
    assert min(counts.get(k, 0) for k in ("paid", "refused", "stopped", "invalid", "accepted")) > 0, counts
    assert alike(go_on(twin, c.blocks[since:]), c.m) and alike(go_on(c.machine(), c.blocks), c.m)
    r = c.shows(treasury)
    for how in ("paid", "refused", "stopped", "invalid"):
        assert sum(g["status"] == how for g in r["grants"]) == counts[how]
    assert {a["operator_id"]: a["balance"] for a in r["accounts"]} == paid
    assert all(sum(x["amount"] for x in a["received"]) == a["balance"] for a in r["accounts"])
    assert [p["granted"] for p in r["periods"]] == [period.get(p["period"], 0) for p in r["periods"]] and len(r["periods"]) == c.t["period"]


# -- the report -------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_the_report_shows_every_coin_and_every_grant(c):
    c.ok(c.says("a", "of-a"))
    first = c.asks_for(a=700, b=300)
    r = c.shows(treasury)
    assert r["network_id"] == NET and r["coins"] == {"all": SUPPLY, "at_the_start": SUPPLY, "new": 0, "treasury": SUPPLY, "accounts": 0,
                                                 "locked_for_work": 0, "fees_to_share": 0}
    [row] = r["grants"]
    assert (row["status"], row["count"], row["amount"], row["purpose"], row["proposer"]) == ("notice", None, 1000, "software", "m-0")
    c.grant_votes(first, *ALL_V[:4], *ALL_M[:3])
    c.grant_votes(first, "m-5", vote="no")
    [row] = c.shows(treasury)["grants"]
    assert row["status"] == "voting" and row["count"]["members"]["yes"] == 3 and row["count"]["members"]["not_voted"] == ["m-3", "m-4"]
    assert row["votes"][-1] == {"operator_id": "m-5", "height": c.height, "vote": "no", **WHY}
    c.grant_votes(first, "m-3")
    at = c.grants[first]["effective_at"]
    c.counted_on(first)
    r = c.shows(treasury)
    assert r["grants"][0]["status"] == "waiting" and r["flags"] == [f"grant {first} is accepted, and pays at height {at} unless it is stopped"]
    assert r["grants"][0]["stop_count"]["members"] == {"stop": 0, "of": 6, "enough": False} and r["grants"][0]["count"]["members"]["yes"] == 4
    c.pass_until(at)
    second = c.asks_for(c=5)
    c.counted_on(second)
    third = c.asks_for("m-1", d=5)
    c.agrees(third)
    c.grant_votes(third, *ALL_M[:4], vote="stop")
    fourth = c.asks_for("m-2", d=6)
    c.ok(leave(c, "m-2", c.okey("m-2")), leave(c, "b", c.okey("b")))
    r = c.shows(treasury)
    assert not r["flags"] and [(g["grant_id"], g["status"]) for g in r["grants"]] == [
        (first, "paid"), (second, "refused"), (third, "stopped"), (fourth, "withdrawn")]
    assert r["grants"][2]["stop_count"]["members"]["stop"] == 4 and "left the network" in r["grants"][3]["why"] and r["grants"][0]["ended_at"] == at
    assert r["grants"][1]["count"]["members"]["yes"] == 0
    assert r["accounts"] == [
        {"operator_id": "a", "owner": "group/of-a", "balance": 700, "left_the_network": False, "received": [{"height": at, "grant_id": first, "amount": 700}], "moved": None,
         "key_replaced_at": []},
        {"operator_id": "b", "owner": "b", "balance": 300, "left_the_network": True, "received": [{"height": at, "grant_id": first, "amount": 300}], "moved": None,
         "key_replaced_at": []}]
    assert r["transfers"] == [] and r["coins_can_be_passed_on"] is False
    assert r["this_period"] == {"from": 1, "ends": PERIOD, "granted": 1000, "grants_at_most": SUPPLY // 10, "blocks_signed": {}} and r["periods"][0]["granted"] == 1000
    assert r["report_hash"] == hash_value({k: v for k, v in r.items() if k != "report_hash"})


def test_the_command_reads_a_ledger(mock_config, tasks, tmp_path, capsys):
    fed = build_federation(mock_config, tasks[:1], state_dir=tmp_path)
    fed.workflow.run(tasks[0])
    capsys.readouterr()
    assert main(["treasury", "--state-dir", str(tmp_path), "--network-id", mock_config.network_id]) == 0
    assert json.loads(capsys.readouterr().out)["coin"] is False

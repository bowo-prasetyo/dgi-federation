"""Operators that have or had a key in common count as one owner in every rule on votes, members, validators and offices, and not for
work or gateways (ADR 0019 §17)."""

from __future__ import annotations

import copy

import pytest
from test_containment import WHY
from test_gateway import OKEYS, REASON, VKEYS, World
from test_ledger_gateways import policy
from test_members import APPLY, REMOVE, Members
from test_offices import ETHICS, KNOWLEDGE, RESEARCH, Presidium
from test_operator_keys import NEW, NEWER, replaces, twins
from test_rule_changes import PROPOSE as PROPOSE_RULE
from test_rule_changes import Voting
from test_seats import Seats
from test_statements import Speaking
from test_treasury import PROPOSE, Coins
from test_validators import NET, key

from dgi.affiliations import owner_of
from dgi.incidents import build_contain, build_stop
from dgi.membership import HAS_VALIDATOR, SAME_OWNER
from dgi.nodes import BY_VALIDATORS, build_revoke, build_suspend
from dgi.registry import RegistryState
from dgi.statetree import TrackedDict
from dgi.validators import (
    build_affiliation,
    build_affiliation_proposal,
    build_power_proposal,
    build_removal_proposal,
    proposal_id,
)


def had_one_key(c, *ops: str) -> None:
    """As in a state that the release before left: what is refused now had been let in."""
    c.m.state.former_operator_keys[key("once of " + " and ".join(ops)).public] = dict.fromkeys(ops, 1)


# -- who is one owner -------------------------------------------------------------------------------------------------------------

def test_an_owner_is_all_that_a_group_or_a_key_links():
    c = Members(7)
    assert c.m.group_of("m-1") == "m-1"
    had_one_key(c, "m-1", "m-2")
    had_one_key(c, "m-2", "m-3")
    assert {c.m.group_of(f"m-{i}") for i in (1, 2, 3)} == {"m-1"} and c.m.group_of("m-4") == "m-4"
    c.one_owner("m-3", "m-4")  # through a group, and on to who had a key in common with somebody in it
    had_one_key(c, "m-4", "m-5")
    assert {c.m.group_of(f"m-{i}") for i in (1, 2, 3, 4, 5)} == {"group/of-m-3"} and c.m.group_of("m-6") == "m-6"
    assert c.m.of_owner("group/of-m-3", c.held) == [f"m-{i}" for i in (1, 2, 3, 4, 5)]
    had_one_key(c, "m-5", "a")  # whatever comes first in the alphabet, it is the same for all of them
    assert {c.m.group_of(op) for op in ("a", "m-1", "m-3", "m-4", "m-5")} == {"a"}
    # Work and gateways go by the group alone.
    assert [owner_of(c.m.state, f"m-{i}") for i in (1, 2, 3, 4)] == ["m-1", "m-2", "group/of-m-3", "group/of-m-3"]


def test_what_is_kept_of_shared_keys_is_never_out_of_date():
    c = Members(7)
    assert c.m.group_of("m-2") == "m-2"
    c.m.state.operators["m-2"] = c.okey("m-1").public
    assert c.m.group_of("m-2") == "m-1"
    del c.m.state.operators["m-2"]
    assert c.m.group_of("m-2") == "m-2"
    had_one_key(c, "m-2", "m-3")
    assert c.m.group_of("m-3") == "m-2"
    # Another state's, with as many changes as this one: either of the two, and both.
    for name, now in (("former_operator_keys", {"x": {"m-5": 1, "m-6": 1}}), ("operators", {"m-3": "one", "m-4": "one"})):
        assert c.m.group_of("m-0") == "m-0"
        noted, other = getattr(c.m.state, name).noted, RegistryState()
        setattr(other, name, now)
        getattr(other, name).noted = noted
        object.__setattr__(c.m.state, name, getattr(other, name))
        assert isinstance(getattr(c.m.state, name), TrackedDict)
        assert c.m.group_of("m-6") == "m-5" and (c.m.group_of("m-4") == "m-3") == (name == "operators")


def test_a_deep_copy_of_a_state_is_asked_like_the_state():
    """Its collections are plain dicts, which don't say when they change."""
    c = Members(7)
    had_one_key(c, "m-1", "m-2")
    c.m.state = copy.deepcopy(c.m.state)
    assert not isinstance(c.m.state.operators, TrackedDict)
    assert c.m.group_of("m-2") == "m-1" and c.m.group_of("m-3") == "m-3"
    had_one_key(c, "m-2", "m-3")
    assert c.m.group_of("m-3") == "m-1"
    c.m.state.operators["m-4"] = c.okey("m-5").public
    assert c.m.group_of("m-5") == "m-4"


# -- members ----------------------------------------------------------------------------------------------------------------------

def test_two_members_that_the_release_before_let_in_count_once():
    """The owner's example: A and B had one key, A replaced it, and B became a member too."""
    c = Voting(m=7, term=1000)
    twins(c, "twin", of="m-1")
    replaces(c, "m-1")
    replaces(c, "twin", NEWER)
    c.m._admit_member("twin", c.height)
    c.ok()
    standing = c.m.member_standing(c.height)
    assert standing["m-1"] is None and standing["twin"] == SAME_OWNER and len(c.counted()) == 7 and len(c.held) == 8
    payload = c.removal("m-1")
    c.ok((REMOVE, payload))
    rid = next(iter(c.m.state.member_removals))
    assert c.m.removal_tally(c.m.state.member_removals[rid], c.counted())["of"] == 6
    c.refused(*c.member_ballot(rid, "twin"), "only a member that counts")
    c.refused(REMOVE, c.removal("twin", by="m-1"), "its own owner")
    c.ok(c.leaving("m-1"))  # then the other one counts
    assert c.m.member_standing(c.height + 1)["twin"] is None and len(c.counted()) == 7


def test_who_is_too_few_is_counted_by_owner():
    c = Voting(m=5, term=1000, min_members=5)
    assert not c.m.too_few(c.counted())
    had_one_key(c, "m-1", "m-2")
    assert c.m.too_few(c.counted())
    c.refused(REMOVE, c.removal("m-3"), "4 members count, fewer than min_members")


@pytest.mark.parametrize("replaced", [False, True])
def test_a_member_rests_while_an_operator_that_shared_its_key_has_a_validator(replaced):
    c = Voting(term=1000, max_operator_power_permille=330)
    twins(c, "twin", of="m-1")
    if replaced:
        replaces(c, "m-1", NEW)
        replaces(c, "twin", NEWER)
    assert c.m.member_standing(c.height + 1)["m-1"] is None
    c.admit("twin", c.okey("twin"), key("twin's validator"), voters=(0, 1, 2, 3, 4, 5))
    assert c.m.member_standing(c.height + 1)["m-1"] == HAS_VALIDATOR and len(c.counted()) == 5


def test_the_report_counts_the_validators_owners_the_same_way():
    c = Voting(term=1000, max_operator_power_permille=330)
    twins(c, "twin", of="op-1")
    c.admit("twin", c.okey("twin"), key("twin's validator"), voters=(0, 2, 3, 4, 5))
    c.refused(APPLY, c.asks("twin"), "same key")
    count = c.report()["count"]
    assert count["validator_owners"] == 6 and len(c.powers()) == 7


def test_nobody_votes_on_a_newcomer_of_its_own_owner():
    c = Members(7)
    aid = c.open("new")
    c.say(aid, 1)
    had_one_key(c, "m-2", "new")
    c.refused(*c.member_ballot(aid, "m-2"), "never on its own owner")
    c.say(aid, 0, 3)
    assert "new" not in c.held  # 3 of 6
    c.m.state.former_operator_keys.clear()
    had_one_key(c, "m-1", "new")  # its yes from before counts no more, and it is a member's owner
    c.say(aid, 4, 5, 6)
    assert "new" not in c.held


def test_the_group_that_an_application_declares_brings_its_shared_keys_along():
    c = Voting(m=7)
    c.strangers("a")
    c.ok(c.says("a", "of-a"))
    had_one_key(c, "a", "m-1")
    c.refused(APPLY, c.asks("b", "of-a", "a"), "operator m-1 is a member")
    assert not c.m._declaring
    c.ok((APPLY, c.asks("b")))


# -- the rules, and the treasury ----------------------------------------------------------------------------------------------------

def test_reviews_and_proposals_of_rules_are_counted_by_owner():
    c = Voting(m=7)
    cid = c.moves("m-0", min_members=4)
    c.ok(c.review(cid, "m-1"), c.review(cid, "op-1"))
    had_one_key(c, "m-0", "op-2")
    c.refused(*c.review(cid, "op-2"), "its own owner proposes")
    c.refused(PROPOSE_RULE, c.proposal("op-2", min_members=4), "operator m-0 has change")
    had_one_key(c, "m-1", "op-1")
    c.pass_until(c.open[cid]["opens"] + 1)
    assert cid not in c.open  # two reviews by one owner are one


def test_nobody_says_yes_to_a_grant_that_pays_its_own_owner():
    c = Coins()
    twins(c, "twin", of="m-1")
    c.ok(c.says("twin", None))
    gid = c.asks_for("m-0", twin=500)
    c.pass_until(c.grants[gid]["opens"])
    c.refused(*c.grant_ballot(gid, "m-1"), "would pay the owner of operator m-1")
    c.grant_votes(gid, "m-1", vote="no")
    c.grant_votes(gid, "m-2")
    had_one_key(c, "m-2", "twin")
    tally = c.m.grant_tally(c.grants[gid], c.height + 1)["members"]
    assert (tally["yes"], tally["no"], tally["would_be_paid"]) == (0, 1, ["m-1"])  # m-2 rests behind m-1 now
    c = Coins()
    gid = c.asks_for("m-0", a=5)
    had_one_key(c, "op-5", "m-0")
    c.refused(PROPOSE, c.grant("op-5", a=5), "operator m-0 has grant")


# -- validators -----------------------------------------------------------------------------------------------------------------------

def test_applications_votes_and_seats_are_by_owner():
    c = Seats()
    okey = c.okey["new"] = c.new_operator("new")
    c.okey["b"] = c.new_operator("b")
    had_one_key(c, "new", "op-1")
    c.refused("applyValidator", c.application("new", okey, key("vkey-new")), "its owner has a seat")
    assert c.m.seats_of(c.m.group_of("new")) == ["1"]
    assert set(c.m.voters("new", c.height + 1)) == {c.vkeys[i].public for i in (0, 2, 3)}
    c.ask("a")
    had_one_key(c, "a", "b")
    c.refused("applyValidator", c.application("b", c.okey["b"], key("vkey-b")), "operator a has an application open")


def test_the_terms_of_operators_that_shared_a_key_are_counted_together():
    c = Seats()
    c.ok()
    alone = c.m.terms_in_a_row("op-3", c.height)
    assert alone and not c.m.terms_in_a_row("new", c.height)
    had_one_key(c, "new", "op-3")
    assert c.m.terms_in_a_row("new", c.height) == alone


def test_an_owner_that_had_two_seats_keeps_one_when_a_term_is_over():
    c = Seats()
    c.ok()
    had_one_key(c, "op-0", "op-1")
    c.m.check_indexes()
    assert c.m.seats_of("op-0") == ["0", "1"]
    first = c.seat(0)["ends"]
    c.accepted("op-0", valid_until=c.height + 60)  # for another term, which it can't have while it holds the other seat too
    new = c.accepted("new", valid_until=c.height + 60)
    c.pass_until(first)
    c.settle()
    assert c.m.state.validator_draw["candidates"] == {"new": new} and c.holder(0) == "new"
    assert c.m.seats_of("op-0") == ["1"]
    again = c.accepted("op-1")
    c.pass_until(c.seat(1)["ends"])
    c.settle()
    assert c.m.state.validator_draw["candidates"] == {"op-0": again} and c.holder(1) == "op-1"


def test_the_power_of_operators_that_shared_a_key_is_one_owners():
    c = Voting(max_operator_power_permille=300)
    vkey = key("twin's validator")
    ask = lambda: c.application("twin", c.okey("twin"), vkey, power=10)
    assert not c.m._would_break(vkey.public, "twin", 10)
    had_one_key(c, "twin", "op-1", "op-2")
    c.refused("applyValidator", ask(), "above max_operator_power_permille")


def proposals(w: World, i: int) -> dict[str, dict]:
    """One of each kind that validators' operators open, by ``val-op-<i>``."""
    h, who = w.registry.height, {"operator_id": f"val-op-{i}", "operator_key": OKEYS[i]}
    node, grant = w.role("hypothesis")
    who["valid_until"] = h + 20
    target = VKEYS[3].public
    on = {"validator_key": target, "last_change": w.registry.machine.state.validators[target]["last_change"]}
    named = {"nodes": {node: 0}, "roles": ["hypothesis"], "authority": BY_VALIDATORS, "until": h + 30}
    return {
        "proposeValidatorPower": build_power_proposal(w.net, power=11, **on, **who),
        "proposeValidatorRemoval": build_removal_proposal(w.net, action="remove", reason_code="other", evidence_hash=REASON, **on, **who),
        "proposeAffiliation": build_affiliation_proposal(w.net, subject="val-op-3", group="g3", version=1, evidence_hash=REASON, **who),
        "suspendNode": build_suspend(w.net, node_id=node, reason_hash=REASON, version=0, authority=BY_VALIDATORS, until=h + 30, **who),
        "revokeCapability": build_revoke(w.net, workflow_id=w.wid, grant_id=grant, reason_hash=REASON, **who),
        "containNodes": build_contain(w.net, open_work=True, **named, **WHY, **who),
        "stopWorkflow": build_stop(w.net, workflow_id=w.wid, **WHY, **who),
        "proposeGatewayPolicy": policy(1, "g9", new=("g9",), net=w.net, proposer=i, until=h + 20, operator="val-op-{}")}


@pytest.mark.parametrize("by", ["key", "group"])
def test_an_owner_has_one_validators_proposal_open_of_whatever_kind(monkeypatch, by):
    """The owner's example: A and B have one owner and an active validator each, and A has a proposal open (§18)."""
    w = World(monkeypatch)
    m = w.registry.machine

    def answers(i: int) -> dict[str, str]:
        """Which are refused because one is open. With four validators, some would be for what they do to the set."""
        logs = {op: m.check(op, p, keep=False).log for op, p in proposals(w, i).items()}
        assert all("has proposal" in log or "power" in log for log in logs.values() if log), logs
        return {op: log for op, log in logs.items() if "has proposal" in log}

    w.registry._append("proposeAffiliation", proposals(w, 0)["proposeAffiliation"])
    assert set(answers(0)) == set(proposals(w, 0)) and answers(1) == {}
    if by == "key":
        m.state.former_operator_keys[key("once theirs").public] = {"val-op-0": 1, "val-op-1": 1}
    else:
        for i, member in ((0, None), (1, ("val-op-0", OKEYS[0]))):
            w.registry._append("declareAffiliation", build_affiliation(w.net, operator_id=f"val-op-{i}", operator_key=OKEYS[i], group="g",
                                                                       version=1, member=member))
    refused = answers(1)
    assert set(refused) == set(proposals(w, 1))
    assert all("operator val-op-0 has proposal" in log and "an owner has one at a time" in log for log in refused.values())
    assert answers(2) == {}  # it keeps nobody else from theirs


def test_two_proposals_that_one_owner_has_open_already_both_go_on():
    c = Voting(term=1000)

    def finding(i: int, about: int) -> tuple[str, dict]:
        return "proposeAffiliation", build_affiliation_proposal(NET, operator_id=f"op-{i}", operator_key=c.okeys[i], subject=f"op-{about}",
                                                                group="x", evidence_hash=REASON, version=1, valid_until=c.height + 9)
    first, second = finding(1, 3), finding(2, 4)
    c.ok(first, second)
    had_one_key(c, "op-1", "op-2")
    c.approve(proposal_id(first[0], first[1]["body"]), 0, 1, 2, 3, 4)
    assert c.m.state.validator_affiliations["op-3"]["group"] == "x" and len(c.m.state.validator_proposals) == 1
    c.refused(*finding(1, 5), "operator op-2 has proposal")
    c.pass_until(second[1]["body"]["valid_until"] + 1)
    assert not c.m.state.validator_proposals
    c.ok(finding(2, 5))


# -- offices ------------------------------------------------------------------------------------------------------------------------

def test_two_offices_that_one_owner_got_under_the_release_before_become_one():
    """The state is taken as it is, from a snapshot too, and the next block puts it right."""
    c = Presidium()
    c.fill(KNOWLEDGE, "op-1")
    c.fill(RESEARCH, "op-0")
    had_one_key(c, "op-0", "op-1")
    c.m.check_indexes()
    c.ok()
    assert c.holders() == {KNOWLEDGE: "op-1"} and ("left", RESEARCH, "op-0", "same_owner") in c.m.office_events


def test_candidates_and_their_terms_are_by_owner():
    c = Presidium(office_terms_in_a_row=1)
    c.fill(RESEARCH, "op-0")
    cid = c.stand("op-1", ETHICS)
    had_one_key(c, "op-0", "op-1")
    had_one_key(c, "op-2", "op-1")
    c.refused(*c.stands("op-2", KNOWLEDGE), "operator op-1 is a candidate already")
    c.accept(cid)
    c.pass_until(c.height + 5)
    assert c.holders() == {RESEARCH: "op-0"}  # an owner has one office
    c.ok(c.gives_up("op-0"))
    c.pass_until(c.height + 5)
    assert not c.holders() and c.m.office_terms("op-1", c.height) == 1


def test_nobody_votes_against_a_holder_of_its_own_owner():
    c = Presidium()
    c.fill(RESEARCH, "op-0")
    had_one_key(c, "op-0", "op-1")
    c.refused(*c.against(RESEARCH, "op-1"), "own owner")


def test_a_statement_has_one_answer_of_an_owner():
    c = Speaking()
    sid = c.say(c.calls(c.who[ETHICS], ETHICS))
    c.answer(sid, "op-4")
    had_one_key(c, "op-4", "op-5")
    c.answer(sid, "op-5", agrees=False)
    assert "op-4" not in c.said[sid]["answers"] and c.said[sid]["answers"]["op-5"]["answer"] == "disagree"

"""Seats, terms and the draw (ADR 0015 §3.2, checks 4 and 10 to 15 of §6)."""

from __future__ import annotations

import copy
import random
from collections import Counter
from dataclasses import replace

import pytest
from test_admissions import (
    PROOF,
    addresses,
    rec_change,
    record,
    removal,
    replayed,
    signed,
)
from test_validators import CRITERIA, NET, NOTICE, TRIAL, Chain, key

from dgi.admission import (
    APPLY,
    WITHDRAW,
    application_id,
    build_withdrawal_of_application,
)
from dgi.canonical import hash_value
from dgi.consensus import ConsensusParams, GenesisError, genesis_validators
from dgi.registry import BlockContext, StateMachine
from dgi.seats import rank
from dgi.state import RegistryState
from dgi.validators import (
    address_of,
    build_affiliation,
    build_affiliation_proposal,
    build_approval,
    build_exit,
    build_power_proposal,
    build_rotation,
    latest_power,
    power_at,
    proposal_id,
)

TERM = 200


class Seats(Chain):
    """A chain with terms. Every block checks what has to hold at every height, and keeps itself for a replay."""

    def __init__(self, n: int = 4, seats: int | None = None, term: int = TERM, power: int = 10, **params) -> None:
        self.blocks: list = []
        self.beacons = True
        super().__init__(n, power, ConsensusParams(validator_seats=seats or n, validator_term=term, block_interval_ms=0,
                                                   **params))
        self.keys = {k.public: k for k in self.vkeys}
        self.okey = {f"op-{i}": k for i, k in enumerate(self.okeys)}
        self.exempt = False  # an exit, a suspension or a removal may change more than a third

    def genesis_records(self):
        return genesis_validators(self.genesis)

    def block(self, *ops, misbehaviour=(), signers=None):
        draw = self.m.state.validator_draw
        if self.beacons and draw is not None and draw["drawn_at"] is None:
            ops = (*ops, ("beaconRound", self.m.beacon_round("seed")))
        h = self.height + 1
        assert h < 1200, "what the test waits for never happens"
        self.blocks.append((BlockContext(height=h, network_id=NET, block_hash=f"b{h}", last_commit_round=0,
                                         misbehaviour=misbehaviour, signers=signers), copy.deepcopy(ops)))
        before = self.by_operator()
        out = super().block(*ops, misbehaviour=misbehaviour, signers=signers)
        after = self.by_operator()
        d, apps = self.m.state.validator_draw, self.m.state.validator_applications
        if d is not None and d["drawn_at"] is None:
            owners = [self.m.group_of(apps[a]["operator_id"]) for who, a in d["candidates"].items()
                      if a in apps and who not in d.get("struck", ())]
            assert len(owners) == len(set(owners))
        moved = sum(abs(p - before.get(k, 0)) for k, p in after.items())
        assert self.exempt or 3 * moved <= sum(before.values()), (h, moved)
        keys = [k for k, _ in self.m.validator_updates]
        assert len(keys) == len(set(keys)) and sum(after.values()) > 0
        return out

    def by_operator(self) -> Counter:
        """A rotation moves power within one operator, and changes nothing (ADR 0007 §34.3 item 5)."""
        out: Counter = Counter()
        for r in self.m.state.validators.values():
            out[r["operator_id"]] += latest_power(r)
        return out

    def seat(self, i: int) -> dict:
        return self.m.state.validator_seats[str(i)]

    def holder(self, i: int) -> str | None:
        k = self.seat(i)["holder"]
        return None if k is None else self.m.state.validators[k]["operator_id"]

    def ask(self, op: str, vkey=None, **kw) -> str:
        okey = self.okey.setdefault(op, key(f"okey-{op}"))
        held = next((k for i in range(len(self.m.state.validator_seats)) if self.holder(i) == op
                     for k in [self.seat(i)["holder"]]), None)
        vkey = vkey or (self.keys[held] if held else key(f"vkey-{op}-{self.height}"))
        self.keys[vkey.public] = vkey
        kw.setdefault("valid_until", self.height + 60)
        return self.apply(op, okey, vkey, **kw)

    def say_yes(self, *aids: str) -> None:
        """Every validator that may, votes yes, in one block."""
        self.pass_until(max(self.m.state.validator_applications[a]["applied_at"] for a in aids) + NOTICE)
        self.ok(*[self.ballot(a, self.keys[k]) for a in aids if a in self.m.state.validator_applications
                  for k in self.m.voters(self.m.state.validator_applications[a]["operator_id"], self.height + 1)])

    def accepted(self, op: str, **kw) -> str:
        aid = self.ask(op, **kw)
        self.say_yes(aid)
        return aid

    def leave(self, op: str) -> None:
        k = next(self.seat(i)["holder"] for i in range(len(self.m.state.validator_seats)) if self.holder(i) == op)
        self.exempt = True
        self.ok(("exitValidator", build_exit(NET, operator_id=op, operator_key=self.okey[op], validator_key=k,
                                             last_change=self.m.state.validators[k]["last_change"])))
        self.exempt = False

    def quiet(self) -> bool:
        """No seat is changing."""
        draw = self.m.state.validator_draw
        return all(s["incoming"] is None for s in self.m.state.validator_seats.values()) \
            and (draw is None or draw["drawn_at"] is not None)

    def settle(self) -> None:
        self.ok()
        while not self.quiet():
            self.ok()

    def report(self) -> dict:
        return replayed(self, self.blocks)


# -- the genesis (items 10 and 11) ---------------------------------------------------------------------------------------

def test_the_terms_of_the_first_validators_end_one_after_the_other():
    c = Seats()
    assert [c.seat(i)["ends"] for i in range(4)] == [50, 100, 150, 200]
    assert [c.holder(i) for i in range(4)] == ["op-0", "op-1", "op-2", "op-3"]
    c = Seats(4, seats=10)  # a small start: the others are empty, and those there are spread over the term
    assert [i for i in range(10) if c.holder(i)] == [0, 2, 5, 7] and c.seat(1)["empty_since"] == 0
    assert c.m.state.validator_seat_power == 10


@pytest.mark.parametrize("params, match", [
    ({"validator_seats": 3}, "at least 4"), ({"validator_seats": 4, "validator_term": 0}, "sets validator_term"),
    ({"validator_seats": 0}, "at least 4"), ({"validator_seats": -4}, "0 for none"), ({"validator_term": True}, "0 for none"),
    ({"validator_term": 4 * (TRIAL + 12) - 1}, "too short"), ({"min_validator_operators": 5}, "at least 4"),
    ({"max_operator_power_permille": 249}, "one seat"), ({"validator_terms_in_a_row": 0}, "positive integer"),
    ({"block_interval_ms": 100}, "too short")])
def test_a_genesis_whose_terms_cannot_work_is_refused(params, match):
    good = Seats().genesis
    replace(good, params=replace(good.params, validator_term=4 * (TRIAL + 12)))
    with pytest.raises(GenesisError, match=match):
        replace(good, params=replace(good.params, **params))


def test_a_genesis_with_terms_has_equal_validators_on_operators_of_their_own():
    good = Seats().genesis
    v, ops = good.validators, good.validator_operators
    for change, match in (({"validators": (*v[:3], replace(v[3], power=11))}, "the same power"),
                          ({"validators": tuple(replace(x, power=9) for x in v)}, "at least 10"),
                          ({"validator_operators": (*ops[:3], (ops[3][0], *ops[0][1:]))}, "one seat at most"),
                          ({"validator_operators": ()}, "names its validators' operators"),
                          ({"validator_criteria": None}, "names its validator_criteria")):
        with pytest.raises(GenesisError, match=match):
            replace(good, **change)
    with pytest.raises(GenesisError, match="no more validators than seats"):
        Seats(5, seats=4)


def test_the_block_size_has_to_leave_room_for_one_on_trial():
    from dgi.consensus import check_params, reports_bound

    p = Seats(vote_extensions=True).params
    need = p.g_max * p.max_deadline_operation_bytes + reports_bound(p, 5)
    check_params(replace(p, max_block_bytes=need), 4)
    with pytest.raises(GenesisError, match="block size"):
        check_params(replace(p, max_block_bytes=need - 1), 4)


def test_without_terms_there_are_no_seats():
    c = Chain()
    s = c.m.state
    assert (s.validator_seats, s.validator_served, s.validator_draw, s.validator_seat_power) == ({}, {}, None, 0)
    from test_admissions import Recorded

    c = Recorded()
    c.ok()
    assert not {"seats", "draws", "flags"} & set(replayed(c, c.blocks))


# -- applying (items 10, 12) ------------------------------------------------------------------------------------------------

def test_every_seat_has_the_same_power_and_an_owner_has_one():
    c = Seats()
    new = key("new")
    c.refused(APPLY, c.application("new", new, key("nv"), 9), "every seat has power 10")
    c.refused("proposeValidatorPower", build_power_proposal(
        NET, operator_id="op-0", operator_key=c.okeys[0], validator_key=c.vkeys[0].public, power=11, last_change=0,
        valid_until=c.until()), "all seats have the same power")
    c.refused(APPLY, c.application("op-0", c.okeys[0], key("nv")), "applies for another term with that validator's key")
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id="op-0", operator_key=c.okeys[0], group="g", version=1)))
    joins = build_affiliation(NET, operator_id="new", operator_key=new, group="g", version=1, member=("op-0", c.okeys[0]))
    c.refused(APPLY, c.application("new", new, key("nv"), affiliation=joins), "its owner has a seat")
    c.refused(APPLY, c.application("new", new, c.vkeys[1]), "used before")
    mine = c.application("op-0", c.okeys[0], c.vkeys[0])
    c.refused(APPLY, {**mine, "validator_signature": signed(mine, c.okeys[0], key("x"))["validator_signature"]},
              "proof of possession")
    c.ok((APPLY, mine))
    c.refused(APPLY, c.application("op-0", c.okeys[0], c.vkeys[0]), "has an application open")


def test_more_than_half_accept_and_exactly_half_do_not():
    c = Seats(4, seats=5)
    aid = c.ask("new")
    c.pass_until(c.height + NOTICE)
    c.vote(aid, 0, 1)  # 20 of 40
    c.ok()
    assert c.m.state.validator_draw is None
    assert c.report()["applications"][0]["count"]["enough"] is False
    c.vote(aid, 2)
    assert list(c.m.state.validator_draw["candidates"].values()) == [aid]
    assert c.report()["applications"][0]["count"]["enough"] is True


# -- check 12: the change itself ------------------------------------------------------------------------------------------------

def test_the_old_holder_keeps_its_power_until_the_new_one_has_passed_and_has_its_own():
    c = Seats()
    aid = c.accepted("new")
    assert c.m.state.validator_draw is None  # nothing is up
    c.pass_until(50)
    old, seen = c.vkeys[0].public, []
    assert c.m.state.validator_draw["seat"] == "0" and c.m.state.validator_draw["listed_at"] == 50
    while c.holder(0) != "new":
        c.ok()
        new = c.seat(0)["incoming"] or c.seat(0)["holder"]
        recs = c.m.state.validators
        seen.append((power_at(recs[old], c.height), power_at(recs[new], c.height) if new in recs else 0))
    c.ok(), c.ok()
    seen += [(power_at(recs[old], h), power_at(recs[new], h)) for h in (c.height - 1, c.height)]
    assert list(dict.fromkeys(seen)) == [(10, 0), (10, 1), (10, 10), (0, 10)]
    rec = c.m.state.validators[new]
    assert rec["trial"]["application_id"] == aid and rec["trial"]["result"] == "passed"
    assert c.m.state.validators[old]["status"] == "exited" and c.seat(0)["ends"] == 250
    assert c.m.state.validator_served["op-0"]["left"] == c.height - 2


def test_a_failed_trial_leaves_the_old_holder_and_another_is_drawn():
    c = Seats()
    c.pass_until(45)
    c.say_yes(*[c.ask(op) for op in ("a", "b", "c")])
    c.pass_until(50)
    there, tried = addresses(*c.vkeys), []
    while len(tried) < 3 or c.m.state.validator_on_trial is not None:
        c.block(signers=there)  # nobody new signs
        if (k := c.m.state.validator_on_trial) and k not in tried:
            tried.append(k)
        assert c.power(c.vkeys[0], c.height + 2) == 10
    assert {c.m.state.validators[k]["operator_id"] for k in tried} == {"a", "b", "c"}
    assert all(c.m.state.validators[k]["trial"]["result"] == "failed" for k in tried)
    assert c.holder(0) == "op-0" and c.quiet()
    r = c.report()
    assert r["seats"][0]["overdue_since"] == 50 and not r["seats"][0]["changing"]
    assert r["flags"] == ["seat 0 is overdue since height 50, and op-0 still has it"]
    assert [d["number"] for d in r["draws"]] == [1, 2, 3] and [len(d["candidates"]) for d in r["draws"]] == [3, 2, 1]


# -- check 10: every seat, once a term --------------------------------------------------------------------------------------------------

def test_every_seat_comes_up_once_in_every_term_also_after_delays():
    c = Seats()
    ups: dict[int, list[int]] = {i: [] for i in range(4)}
    n = 0
    while c.height < 4 * TERM:
        before = {i: c.seat(i)["ends"] for i in range(4)}
        if not c.m.state.validator_applications and c.height % 100 > 60:  # often late: nobody asks for a while
            c.accepted(f"n{n}")
            n += 1
        else:
            c.ok()
        for i in range(4):
            if c.seat(i)["ends"] != before[i]:
                ups[i].append(before[i])
    for i in range(4):  # the same phase in every term
        assert ups[i] == [(i + 1) * 50 + TERM * k for k in range(len(ups[i]))] and len(ups[i]) >= 3
    late = [r["applied_at"] for r in c.report()["applications"]]
    assert len(late) == n


def test_a_seat_filled_after_a_whole_term_has_gone_by_keeps_its_place_in_the_order():
    c = Seats()
    c.pass_until(50 + TERM + 10)
    c.accepted("new")
    c.settle()
    assert c.holder(0) == "new" and c.seat(0)["ends"] == 50 + 2 * TERM
    assert c.m.state.validator_served["new"]["terms"] == 1


def test_the_longest_overdue_goes_first():
    c = Seats()
    c.pass_until(110)
    c.say_yes(c.ask("a"), c.ask("b"))
    assert c.m.state.validator_draw["seat"] == "0"
    c.settle()
    c.settle()
    assert {c.holder(0), c.holder(1)} == {"a", "b"}


# -- check 11: the draw ----------------------------------------------------------------------------------------------------------------------------

def test_the_list_is_fixed_before_the_round_and_anyone_can_draw_again():
    c = Seats()
    c.pass_until(45)
    c.beacons = False
    aids = [c.ask(op) for op in ("a", "b", "c")]
    c.say_yes(*aids[:2])
    c.pass_until(50)
    c.ok(("beaconRound", c.m.beacon_round("seed")))
    draw = c.m.state.validator_draw
    if draw["listed_at"] == c.height:  # a round in the block that fixes the list is not its round
        assert draw["drawn_at"] is None
    first = c.m.state.validator_draw["listed_at"]
    c = Seats()
    c.beacons = False
    aids = [c.ask(op) for op in ("a", "b", "c")]
    c.say_yes(*aids[:2])
    c.pass_until(49)
    c.ok(("beaconRound", c.m.beacon_round("seed")))
    draw = c.m.state.validator_draw
    assert draw["listed_at"] == 50 >= first - 50 and draw["drawn_at"] is None and set(draw["candidates"]) == {"a", "b"}
    c.say_yes(aids[2])  # too late for this one
    c.vote(aids[0], 0, 1, 2, reason_code="other")  # so is this: the votes counted when the list was fixed
    assert c.m.state.validator_draw == draw
    c.ok(("beaconRound", c.m.beacon_round("seed")))
    done = c.m.state.validator_draw
    assert done["drawn_at"] == done["round"]["height"] == c.height > draw["listed_at"]
    order = rank(done["round"]["value"], done["number"], ["b", "a"])
    assert done["winner"] == draw["candidates"][order[0]]
    assert c.report()["draws"] == [done]


def test_a_candidate_that_withdraws_or_joins_a_holder_is_passed_over():
    for how in ("withdraws", "joins"):
        c = Seats()
        c.beacons = False
        c.say_yes(c.ask("a"), c.ask("b"))
        c.pass_until(50)
        draw = c.m.state.validator_draw
        value = c.m.beacon_round("seed")["value"]
        first, second = rank(value, 1, ["a", "b"])
        if how == "withdraws":
            c.ok((WITHDRAW, build_withdrawal_of_application(NET, operator_id=first, operator_key=c.okey[first],
                                                            application_id=draw["candidates"][first])))
        else:
            c.ok(("declareAffiliation", build_affiliation(NET, operator_id="op-1", operator_key=c.okeys[1], group="g",
                                                          version=1)))
            c.ok(("declareAffiliation", build_affiliation(NET, operator_id=first, operator_key=c.okey[first], group="g",
                                                          version=2, member=("op-1", c.okeys[1]))))
        c.ok(("beaconRound", c.m.beacon_round("seed")))
        assert c.m.state.validator_draw["winner"] == draw["candidates"][second]


def test_if_no_candidate_is_left_the_next_block_lists_again():
    c = Seats()
    c.beacons = False
    aid = c.accepted("a")
    c.pass_until(50)
    c.ok((WITHDRAW, build_withdrawal_of_application(NET, operator_id="a", operator_key=c.okey["a"], application_id=aid)))
    c.ok(("beaconRound", c.m.beacon_round("seed")))
    done = c.m.state.validator_draw
    assert done["winner"] is None and c.holder(0) == "op-0"
    c.accepted("b")
    assert c.m.state.validator_draw["number"] == 2 and c.m.state.validator_draw["drawn_at"] is None


def test_each_owner_is_drawn_equally_often_however_many_operators_it_has():
    owners = [f"o{i}" for i in range(5)]
    n = 4000
    won = Counter(rank(f"{i:064x}", i, owners)[0] for i in range(n))
    assert all(abs(won[o] - n / 5) < 5 * (n * 0.2 * 0.8) ** 0.5 for o in owners)
    # Two operators that turn out to have one owner have one ticket, and the first application is it.
    c = Seats()
    a, b = c.ask("a"), c.ask("b")
    third = c.ask("c")
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id="a", operator_key=c.okey["a"], group="g", version=2)))
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id="b", operator_key=c.okey["b"], group="g", version=2,
                                                  member=("a", c.okey["a"]))))
    c.say_yes(a, b, third)
    c.pass_until(50)
    assert c.m.state.validator_draw["candidates"] == {"c": third, "group/g": a}


def finds(c: Seats, subject: str, group: str | None) -> None:
    """The validators find who controls this operator."""
    p = build_affiliation_proposal(NET, operator_id="op-0", operator_key=c.okey["op-0"], subject=subject, group=group,
                                   evidence_hash=PROOF, version=1, valid_until=c.height + 30)
    c.ok(("proposeAffiliation", p))
    pid = proposal_id("proposeAffiliation", p["body"])
    c.ok(*[("approveValidatorChange", build_approval(NET, proposal_id=pid, validator_key=k)) for k in c.vkeys[:3]])


def test_an_owner_keeps_one_ticket_if_it_is_known_to_be_one_after_the_list_was_fixed():
    """ADR 0015 §13. A ticket that was struck doesn't come back once its owner can know the round."""
    for how in ("declared", "same block", "found", "withdraws", "alone"):
        c = Seats()
        c.beacons = False
        ids = {op: c.ask(op) for op in ("b", "a", "c")}
        c.say_yes(*ids.values())
        c.pass_until(51)
        before = c.m.state.validator_draw
        assert before["candidates"] == dict(sorted(ids.items())) and "struck" not in before
        c.ok(("declareAffiliation", build_affiliation(NET, operator_id="a", operator_key=c.okey["a"], group="g", version=2)))
        joins = ("declareAffiliation", build_affiliation(NET, operator_id="b", operator_key=c.okey["b"], group="g", version=2,
                                                         member=("a", c.okey["a"])))
        round_ = ("beaconRound", c.m.beacon_round("seed"))
        order = rank(round_[1]["value"], before["number"], list(before["candidates"]))
        if how == "same block":
            c.ok(round_, joins)
        elif how == "found":
            finds(c, "b", "g")
        else:
            c.ok(joins)
        assert c.m.state.validator_draw["struck"] == ["a"]  # "b" applied first
        if how != "same block":
            assert {**before, "struck": ["a"]} == c.m.state.validator_draw
            won = Counter(next(iter(c.m._drawn_order(c.m.state.validator_draw, hash_value(str(i))))) for i in range(2000))
            assert set(won) == {ids["b"], ids["c"]} and abs(won[ids["b"]] - 1000) < 100
            if how == "withdraws":
                c.ok((WITHDRAW, build_withdrawal_of_application(NET, operator_id="b", operator_key=c.okey["b"], application_id=ids["b"])))
            if how == "alone":
                finds(c, "a", None)
                assert c.m.group_of("a") == "a"
            c.ok(round_)
        left = [w for w in order if w != "a" and (w, how) != ("b", "withdraws")]
        assert c.m.state.validator_draw["winner"] == ids[left[0]], how


def test_a_holder_that_stands_again_keeps_its_ticket_beside_a_newcomer_of_its_owner_that_applied_first():
    """The newcomer can't take the seat of its own owner, so its ticket would be worth nothing."""
    c = Seats()
    c.beacons = False
    c.pass_until(20)
    ids = {op: c.ask(op) for op in ("b", "op-0")}
    c.say_yes(*ids.values())
    c.pass_until(51)
    assert c.m.state.validator_draw["candidates"] == ids and c.m.state.validator_draw["seat"] == "0"
    finds(c, "b", "g")
    finds(c, "op-0", "g")
    assert c.m.state.validator_draw["struck"] == ["b"]
    c.ok(("beaconRound", c.m.beacon_round("seed")))
    assert c.m.state.validator_draw["winner"] == ids["op-0"] and c.holder(0) == "op-0"


# -- check 13: two terms in a row -----------------------------------------------------------------------------------------------------------------------------

def renew(c: Seats, i: int) -> None:
    """The holder of seat ``i`` asks for the next term, and is the only one to."""
    op = c.holder(i)
    c.pass_until(max(c.height, c.seat(i)["ends"] - 20))
    c.accepted(op)
    c.pass_until(max(c.height, c.seat(i)["ends"]))
    c.settle()


def test_two_terms_in_a_row_then_out_for_one():
    c = Seats()
    ends = c.seat(1)["ends"]
    assert c.m.terms_in_a_row("op-1", c.height) == 1  # half a term counts
    power, key_ = c.m.validator_set(c.height + 1), c.seat(1)["holder"]
    renew(c, 1)
    assert c.holder(1) == "op-1" and c.seat(1) == {"holder": key_, "incoming": None, "ends": ends + TERM, "empty_since": None}
    assert c.m.terms_in_a_row("op-1", c.height) == 2 and c.m.validator_set(c.height + 2) == power  # and no trial
    row = c.report()["applications"][0]
    assert row["renewal"] is True and row["status"] == "renewed" and row["trial"] is None
    renew(c, 1)  # accepted, but it can't be a candidate: it stays only because nobody else is
    assert c.seat(1)["ends"] == ends + TERM and c.holder(1) == "op-1" and c.quiet()
    n = 0
    while c.holder(1) == "op-1":  # those that have waited longer go first
        c.accepted(f"new-{n}")
        c.settle()
        n += 1
    left = c.m.state.validator_served["op-1"]["left"]
    c.pass_until(c.seat(2)["ends"] + 1 if c.seat(2)["ends"] > c.height else c.height)
    c.accepted("op-1")
    c.ok()
    assert c.quiet() and c.m.state.validator_on_trial is None  # still out, though other seats are up
    while c.height < left + TERM:
        if not c.m.state.validator_applicants["op-1"]["open"]:
            c.accepted("op-1")
        else:
            c.ok()
        assert c.height >= left + TERM or "op-1" not in {c.holder(i) for i in range(4)}
        assert c.height >= left + TERM or c.m.state.validator_on_trial is None
    if not c.m.state.validator_applicants["op-1"]["open"]:
        c.accepted("op-1")
    c.settle()
    assert "op-1" in {c.holder(i) for i in range(4)} and c.m.terms_in_a_row("op-1", c.height) == 1


def test_leaving_early_a_new_key_or_another_operator_of_the_group_does_not_start_the_count_again():
    c = Seats(4, seats=5)  # one is empty
    c.pass_until(3)
    old = c.vkeys[2]
    c.ok(("rotateValidatorKey", build_rotation(NET, operator_id="op-2", operator_key=c.okeys[2], validator_key=old.public,
                                               new_key=key("rotated"), last_change=0)))
    c.keys[key("rotated").public] = key("rotated")
    where = next(i for i in range(5) if c.holder(i) == "op-2")
    assert c.seat(where)["holder"] == key("rotated").public and c.m.terms_in_a_row("op-2", c.height) == 1
    renew(c, where)
    assert c.m.terms_in_a_row("op-2", c.height) == 2
    c.leave("op-2")
    assert c.holder(where) is None and c.seat(where)["empty_since"] == c.height
    assert c.m.terms_in_a_row("op-2", c.height) == 2
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id="op-2", operator_key=c.okeys[2], group="g", version=2)))
    twin = key("okey-twin")
    c.accepted("twin", affiliation=build_affiliation(NET, operator_id="twin", operator_key=twin, group="g", version=1,
                                                     member=("op-2", c.okeys[2])))
    c.ok(), c.ok()
    assert c.quiet() and c.m.state.validator_on_trial is None
    c.accepted("other")
    c.settle()
    assert "other" in {c.holder(i) for i in range(5)}


def test_a_rotation_carries_an_application_for_another_term():
    c = Seats()
    c.pass_until(80)
    aid = c.accepted("op-1")
    c.ok(("rotateValidatorKey", build_rotation(NET, operator_id="op-1", operator_key=c.okeys[1],
                                               validator_key=c.vkeys[1].public, new_key=key("r"), last_change=0)))
    assert c.m.state.validator_applications[aid]["validator_key"] == key("r").public
    c.pass_until(100)
    c.settle()
    assert c.seat(1)["holder"] == key("r").public and c.seat(1)["ends"] == 100 + TERM


def test_less_than_half_a_term_does_not_count_as_one():
    c = Seats()
    assert [c.m.terms_in_a_row(f"op-{i}", 1) for i in range(4)] == [0, 1, 1, 1]
    c = Seats(4, seats=5)
    c.pass_until(60)
    empty = next(i for i in range(5) if c.holder(i) is None)
    c.accepted("new")
    c.settle()
    i = next(i for i in range(5) if c.holder(i) == "new")
    assert i == empty and c.m.terms_in_a_row("new", c.height) == (2 * (c.seat(i)["ends"] - c.height) >= TERM)


# -- check 14: nobody else ------------------------------------------------------------------------------------------------------------------------------------------

def test_with_no_candidate_the_holder_stays_and_the_change_follows_once_there_is_one(tmp_path):
    c = Seats()
    c.pass_until(80)
    r = c.report()
    assert c.holder(0) == "op-0" and c.power(c.vkeys[0], c.height) == 10
    assert r["seats"][0]["overdue_since"] == 50 and r["seats"][1]["overdue_since"] is None and len(r["flags"]) == 1
    assert r["genesis_operators"] == {"at_first": 4, "still_there": ["op-0", "op-1", "op-2", "op-3"]}
    aid = c.ask("new")
    c.pass_until(c.height + NOTICE)
    c.vote(aid, 0, reason_code="other")
    c.vote(aid, 1, 2, 3)
    assert c.report()["never_accepted_a_newcomer"] == ["op-0"]
    assert c.m.state.validator_draw["seat"] == "0" and c.report()["flags"] == []  # it is changing
    c.settle()
    r = c.report()
    assert c.holder(0) == "new" and r["flags"] == [] and r["genesis_operators"]["still_there"] == ["op-1", "op-2", "op-3"]


# -- check 15: leaving at every point -----------------------------------------------------------------------------------------------------------------------------------------

def upto(c: Seats, point: str) -> None:
    c.pass_until(35)
    c.say_yes(c.ask("a"), c.ask("b"))
    c.beacons = point != "listed"
    c.pass_until(c.seat(0)["ends"])
    if point == "listed":
        return
    while not {"trial": lambda: c.m.state.validator_on_trial is not None,
               "passed": lambda: c.seat(0)["incoming"] and c.m.state.validator_on_trial is None,
               "done": lambda: c.holder(0) in ("a", "b")}[point]():
        c.ok()


@pytest.mark.parametrize("point", ["listed", "trial", "passed", "done"])
@pytest.mark.parametrize("who", ["old", "new", "third"])
@pytest.mark.parametrize("how", ["exit", "evidence", "removal"])
def test_whoever_leaves_whenever_the_seats_are_filled_and_the_chain_goes_on(point, who, how):
    c = Seats(5)
    upto(c, point)
    seat = c.seat(0)
    k = {"old": c.vkeys[0].public, "new": seat["incoming"] or seat["holder"], "third": c.vkeys[3].public}[who]
    rec = c.m.state.validators[k]
    if rec["status"] == "exited":
        k, rec = c.vkeys[1].public, c.m.state.validators[c.vkeys[1].public]
    op = rec["operator_id"]
    c.exempt = True
    if how == "exit":
        c.ok(("exitValidator", build_exit(NET, operator_id=op, operator_key=c.okey[op], validator_key=k,
                                          last_change=rec["last_change"])))
    elif how == "evidence":
        c.block(misbehaviour=(address_of(k),))
    else:
        by = next(i for i in (1, 2, 4) if c.vkeys[i].public != k)
        c.vkeys.append(c.keys[k])
        gone = removal(c, len(c.vkeys) - 1, by=by, valid_until=c.height + 20)
        c.vkeys.pop()
        c.ok(("proposeValidatorRemoval", gone))
        from dgi.validators import build_approval
        pid = proposal_id("proposeValidatorRemoval", gone["body"])
        if pid in c.m.state.validator_proposals:
            c.ok(*[("approveValidatorChange", build_approval(NET, proposal_id=pid, validator_key=c.keys[v]))
                   for v in [v for v, r in c.m.state.validators.items() if r["status"] == "active" and power_at(r, c.height + 1)]])
    c.exempt = False
    c.beacons = True
    for _ in range(3):
        c.settle()
    assert c.m.state.validators[k]["status"] in (("suspended", "exited") if how == "evidence" else ("exited",))
    assert c.quiet() and all(latest_power(c.m.state.validators[s["holder"]]) == 10
                             for s in c.m.state.validator_seats.values() if s["holder"])
    # Whoever is still accepted fills what is free. Then the rest is filled by others.
    waiting = {a["operator_id"] for a in c.m.state.validator_applications.values()}
    free = [i for i in range(5) if c.holder(i) is None]
    assert not (waiting and free)
    for n in range(len(free)):
        c.accepted(f"later-{n}")
        c.settle()
    assert all(c.holder(i) for i in range(5))
    assert sum(latest_power(r) for r in c.m.state.validators.values()) == 50


def test_a_network_that_is_down_to_one_validator_fills_up_again():
    c = Seats()
    c.leave("op-0"), c.leave("op-1"), c.leave("op-2")
    c.refused("exitValidator", build_exit(NET, operator_id="op-3", operator_key=c.okeys[3],
                                          validator_key=c.vkeys[3].public, last_change=0), "the last validator")
    for op in ("a", "b", "c"):
        c.accepted(op)
        c.settle()  # its power grows by a third of the whole at most in a block, which every block checks
    assert {c.holder(i) for i in range(4)} == {"op-3", "a", "b", "c"}
    assert [p for _, p in sorted((v.address, v.power) for v in c.m.validator_set(c.height + 2).validators)] == [10] * 4


def test_a_suspended_validator_comes_back_only_while_a_seat_is_free():
    c = Seats(5)
    c.exempt = True
    c.block(misbehaviour=addresses(c.vkeys[4]))
    c.exempt = False
    assert c.holder(4) is None and record(c, c.vkeys[4])["status"] == "suspended"
    back = removal(c, 4, "reinstate", valid_until=c.height + 30)
    c.ok(("proposeValidatorRemoval", back))
    c.approve(proposal_id("proposeValidatorRemoval", back["body"]), 0, 1, 2)
    assert c.holder(4) == "op-4" and record(c, c.vkeys[4])["status"] == "active" and c.seat(4)["ends"] == TERM
    assert c.m.terms_in_a_row("op-4", c.height) == 1  # the same term
    c.settle()
    assert c.power(c.vkeys[4], c.height + 2) == 10
    # Somebody else is drawn for it first.
    c.exempt = True
    c.block(misbehaviour=addresses(c.vkeys[4]))
    c.exempt = False
    back = removal(c, 4, "reinstate", valid_until=c.height + 40)
    c.ok(("proposeValidatorRemoval", back))
    c.beacons = False
    c.accepted("new")
    assert c.m.state.validator_draw["seat"] == "4"
    c.refused("proposeValidatorRemoval", removal(c, 4, "reinstate", by=1), "no seat is free")
    c.approve(proposal_id("proposeValidatorRemoval", back["body"]), 0, 1, 2)  # carried, and there is no room
    assert record(c, c.vkeys[4])["status"] == "suspended"
    c.beacons = True
    c.settle()
    assert c.holder(4) == "new"
    c.refused("proposeValidatorRemoval", removal(c, 4, "reinstate", by=1), "no seat is free")
    c.leave("new")
    c.accepted("op-4", vkey=key("fresh"))
    c.settle()
    assert c.holder(4) == "op-4"
    c.refused("proposeValidatorRemoval", removal(c, 4, "reinstate", by=1), "has a seat already")


def test_a_suspended_validator_that_has_served_its_terms_does_not_come_back_for_a_third():
    c = Seats(5, term=150)
    renew(c, 4)
    assert c.m.terms_in_a_row("op-4", c.height) == 2
    c.pass_until(c.seat(4)["ends"] - 3)
    c.exempt = True
    c.block(misbehaviour=addresses(c.vkeys[4]))
    c.exempt = False
    assert c.m.check("proposeValidatorRemoval", removal(c, 4, "reinstate"), keep=False).applied  # its term isn't over
    c.ok(), c.ok()
    c.refused("proposeValidatorRemoval", removal(c, 4, "reinstate"), "served its terms in a row")


def test_a_trial_passed_by_an_owner_that_has_another_seat_by_now_is_for_nothing():
    c = Seats()
    upto(c, "trial")
    k = c.seat(0)["incoming"]
    op = c.m.state.validators[k]["operator_id"]
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id="op-2", operator_key=c.okeys[2], group="g", version=1)))
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id=op, operator_key=c.okey[op], group="g", version=2,
                                                  member=("op-2", c.okeys[2]))))
    while c.m.state.validators[k]["trial"]["result"] is None:
        c.ok()
    assert c.m.state.validators[k]["trial"]["result"] == "rules" and c.holder(0) == "op-0"


# -- two things at once, and exact limits ------------------------------------------------------------------------------------------------------------------------

def test_the_counts_end_at_the_exact_height():
    c = Seats(5)
    served = {"terms": 2, "left": 7, "ends": 90}
    c.m.state.validator_served["x"] = served
    assert c.m.terms_in_a_row("x", 7 + TERM - 1) == 2 and c.m.terms_in_a_row("x", 7 + TERM) == 0
    assert c.m._next_end({"ends": 50}, 49) == 50 and c.m._next_end({"ends": 50}, 50) == 50 + TERM
    c.exempt = True
    c.block(misbehaviour=addresses(c.vkeys[4]))
    k = c.vkeys[4].public
    c.m.state.validator_served["op-4"] = {"terms": 2, "left": 1, "ends": 90}
    assert c.m._seat_to_return_to(k, 89) == ("4", None) and c.m._seat_to_return_to(k, 90)[0] is None


def test_three_of_five_are_enough():
    c = Seats(5, seats=6)
    aid = c.ask("new")
    c.pass_until(c.height + NOTICE)
    c.vote(aid, 0, 1, 2)  # more than half, and less than two thirds
    assert c.m.state.validator_draw is not None


def test_an_owner_that_came_to_have_two_seats_keeps_neither_for_another_term():
    c = Seats()
    c.pass_until(80)
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id="op-1", operator_key=c.okeys[1], group="g", version=1)))
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id="op-2", operator_key=c.okeys[2], group="g", version=1,
                                                  member=("op-1", c.okeys[1]))))
    c.accepted("op-1")
    c.pass_until(110)
    assert c.m.state.validator_draw is None and c.seat(1)["ends"] == 100
    assert c.m.seats_of("group/g") == ["1", "2"]


def test_the_new_holder_may_change_its_key_before_the_old_one_has_left():
    c = Seats()
    c.pass_until(35)
    upto(c, "passed")
    k = c.seat(0)["incoming"]
    op, last = c.m.state.validators[k]["operator_id"], c.m.state.validators[k]["last_change"]
    c.ok(("rotateValidatorKey", build_rotation(NET, operator_id=op, operator_key=c.okey[op], validator_key=k,
                                               new_key=key("r"), last_change=last)))
    c.settle()
    assert c.seat(0)["holder"] == key("r").public and c.power(key("r"), c.height + 2) == 10


def suspend(c: Seats, *who: int) -> None:
    c.exempt = True
    c.block(misbehaviour=addresses(*[c.vkeys[i] for i in who]))
    c.exempt = False


def test_a_seat_that_somebody_is_on_trial_for_is_not_free():
    c = Seats(5)
    suspend(c, 4)
    c.accepted("new")
    while c.m.state.validator_on_trial is None:
        c.ok()
    assert c.seat(4)["holder"] is None and c.seat(4)["incoming"] is not None
    c.refused("proposeValidatorRemoval", removal(c, 4, "reinstate"), "no seat is free")


def test_a_suspended_validator_comes_back_to_the_seat_whose_end_is_nearest():
    c = Seats(6)
    suspend(c, 4)
    c.leave("op-1")
    back = removal(c, 4, "reinstate", by=0, valid_until=c.height + 30)
    c.ok(("proposeValidatorRemoval", back))
    c.approve(proposal_id("proposeValidatorRemoval", back["body"]), 0, 2, 3)
    assert c.holder(4) == "op-4" and c.holder(1) is None


def exit_of(c: Seats, i: int) -> tuple[str, dict]:
    return "exitValidator", build_exit(NET, operator_id=f"op-{i}", operator_key=c.okeys[i], validator_key=c.vkeys[i].public,
                                       last_change=record(c, c.vkeys[i])["last_change"])


def test_power_that_comes_back_in_the_block_of_an_exit_comes_in_parts():
    from dgi.validators import build_approval

    c = Seats(5)
    suspend(c, 4)
    back = removal(c, 4, "reinstate", valid_until=c.height + 30)
    c.ok(("proposeValidatorRemoval", back))
    pid = proposal_id("proposeValidatorRemoval", back["body"])
    c.approve(pid, 0, 1)
    # 10 of 40 leave, and 13 may change: the block itself checks that no more do.
    c.ok(("approveValidatorChange", build_approval(NET, proposal_id=pid, validator_key=c.vkeys[2])), exit_of(c, 3))
    assert latest_power(record(c, c.vkeys[4])) in (0, 3)
    c.settle()
    c.ok()
    assert latest_power(record(c, c.vkeys[4])) == 10


def test_the_old_holder_leaves_in_parts_if_the_block_changes_more():
    c = Seats()
    c.pass_until(35)
    upto(c, "passed")
    new = c.seat(0)["incoming"]
    while latest_power(c.m.state.validators[new]) < 10:
        c.ok()
    c.ok(exit_of(c, 3))  # 10 of 50 leave, and 16 may change
    old = record(c, c.vkeys[0])
    assert latest_power(old) == 4 and old["status"] == "active" and c.seat(0)["holder"] == c.vkeys[0].public
    c.ok()
    old = record(c, c.vkeys[0])  # a block may put a new record in its place
    assert latest_power(old) == 0 and old["status"] == "exited" and c.seat(0)["holder"] == new


def test_no_trial_starts_in_a_block_that_has_changed_its_third():
    c = Seats()
    c.beacons = False
    c.accepted("new")
    c.pass_until(50)
    c.exempt = True
    c.ok(("beaconRound", c.m.beacon_round("seed")), exit_of(c, 2), exit_of(c, 3))
    c.exempt = False
    assert c.m.state.validator_draw["drawn_at"] is None and c.m.state.validator_on_trial is None
    c.ok()  # the same round, a block later
    assert c.m.state.validator_draw["round"]["height"] == c.height - 1 and c.m.state.validator_on_trial is not None


def test_a_holder_that_was_not_drawn_takes_its_application_with_it():
    for name in ("a", "b", "c", "d", "e", "f"):
        c = Seats()
        c.pass_until(35)
        c.say_yes(c.ask(name), c.ask("op-0"))
        c.pass_until(50)
        c.settle()
        if c.holder(0) == name:
            break
    assert c.holder(0) == name and not c.m.state.validator_applications
    row = next(r for r in c.report()["applications"] if r["operator_id"] == "op-0")
    assert row["status"] == "left"


def test_the_report_at_the_height_a_term_ends_and_during_a_trial():
    c = Seats()
    c.pass_until(49)
    assert c.report()["flags"] == []
    c.ok()
    assert c.report()["seats"][0]["overdue_since"] == 50 and len(c.report()["flags"]) == 1
    c.accepted("new")
    while c.m.state.validator_on_trial is None:
        c.ok()
    r = c.report()
    assert r["seats"][0]["changing"] and r["flags"] == []


def test_a_yes_to_a_holder_is_not_one_to_a_newcomer():
    c = Seats()
    c.pass_until(5)
    c.accepted("op-1")
    aid = c.ask("new")
    c.pass_until(c.height + NOTICE)
    c.vote(aid, 0, reason_code="other")
    c.vote(aid, 1, 2, 3)
    assert c.report()["never_accepted_a_newcomer"] == ["op-0"]


# -- both steps, on a random run -----------------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("seed", range(4))
def test_whatever_happens_the_rules_hold_and_a_restored_state_goes_on_alike(seed):
    """Random applications, votes, exits and evidence. ``check_indexes`` and the full app hash run after every block."""
    from dgi.statetree import full_root

    rng = random.Random(seed)
    c = Seats(5, seats=6, term=150)
    n, twin = 0, None
    while c.height < 500:
        x = rng.random()
        here = [op for i in range(6) if (op := c.holder(i))]
        if x < 0.12:
            op = rng.choice([f"n{n}", *here])
            n += 1
            if not (c.m.state.validator_applicants.get(op) or {}).get("open"):
                c.ask(op)
        elif x < 0.3 and (ready := [a for a, app in c.m.state.validator_applications.items()
                                    if c.height >= app["applied_at"] + NOTICE and app["valid_until"] > c.height + 1]):
            c.say_yes(rng.choice(ready))
        elif x < 0.32 and len(here) > 3:
            c.leave(rng.choice(here))
        elif x < 0.34 and len(here) > 3:
            c.exempt = True
            c.block(misbehaviour=(address_of(rng.choice(sorted(k for k, r in c.m.state.validators.items()
                                                               if r["status"] == "active"))),))
            c.exempt = False
        else:
            present = [k for k, r in c.m.state.validators.items() if rng.random() < 0.8]
            c.block(signers=tuple(address_of(k) for k in present))
        for op in here:
            assert c.m.terms_in_a_row(op, c.height) <= 2
        owners = Counter(op for i in range(6) if (op := c.holder(i)))
        assert not owners or max(owners.values()) == 1
        if c.height >= 250 and twin is None:
            fields = RegistryState.__dataclass_fields__
            twin = StateMachine(NET, c.params, (), c.genesis_records(), validator_criteria=CRITERIA)
            twin.restore(RegistryState(**{k: copy.deepcopy(v) for k, v in vars(c.m.state).items() if k in fields}))
            since = len(c.blocks)
    from dgi.registry import Context

    for ctx, ops in c.blocks[since:]:
        twin.begin_block(ctx)
        for i, (op, payload) in enumerate(ops):
            twin.apply(op, payload, Context(ctx, i))
        twin.end_block()
    assert full_root(twin.state.leaves()) == full_root(c.m.state.leaves()) and twin.state.scalars() == c.m.state.scalars()
    assert c.m.state.validator_draws > 5 and PROOF and rec_change and application_id


# -- the report (item 16) ---------------------------------------------------------------------------------------------------------------------------------------

def test_the_report_says_what_became_of_an_application_for_another_term():
    c = Seats()
    c.pass_until(90)
    c.accepted("op-1")  # drawn at 100, for its own seat: seat 0, longer overdue, isn't for it
    c.accepted("op-2")  # seat 2 is up at 150, and its holder leaves before
    c.accepted("op-3", valid_until=c.height + 20)  # and this one runs out
    c.pass_until(100)
    c.settle()
    c.leave("op-2")
    c.pass_until(130)
    r = c.report()
    assert {a["operator_id"]: (a["status"], a["renewal"]) for a in r["applications"]} == {
        "op-1": ("renewed", True), "op-2": ("left", True), "op-3": ("expired", True)}
    assert r["never_accepted_a_newcomer"] == []  # nobody new asked
    assert r["seats"][2]["empty_since"] is not None and r["seats"][2]["operator_id"] is None
    assert r["flags"] == ["seat 0 is overdue since height 50, and op-0 still has it"]


# -- on a drand network --------------------------------------------------------------------------------------------------------------------------------------

def test_on_a_drand_network_the_list_names_a_round_that_is_not_out_yet():
    """The draw waits for the round that it named once the list was fixed, as a workflow's draw does (ADR 0009)."""
    from test_beacon import T0
    from test_beacon import test_beacon as drand_like

    from dgi.beacon import build_round

    tb = drand_like()
    good = Seats()
    genesis = replace(good.genesis, beacon=tb.chain)
    m = StateMachine(NET, genesis.params, (), genesis_validators(genesis), tb.chain, CRITERIA)
    c = Seats()
    c.m, c.beacons, now = m, False, [T0]

    def block(*ops, misbehaviour=(), signers=None):
        h, now[0] = c.height + 1, now[0] + 1000
        ctx = BlockContext(height=h, network_id=NET, block_hash=f"b{h}", last_commit_round=0,
                           misbehaviour=misbehaviour, signers=signers, time_ms=now[0])
        m.begin_block(ctx)
        from dgi.registry import Context

        out = [m.apply(op, p, Context(ctx, i)) for i, (op, p) in enumerate(ops)]
        m.end_block()
        m.check_indexes()
        return out

    c.block = block
    c.pass_until(45)
    aid = c.accepted("a")
    c.pass_until(50)
    draw = m.state.validator_draw
    use = m.state.beacon_uses["seat:seat-1"]
    round_ = use["namings"][0][2]
    assert draw["listed_at"] == 50 == use["namings"][0][0] and tb.chain.due_ms(round_) > now[0] + 10_000
    c.ok()
    c.ok()
    assert m.state.validator_draw == draw and round_ in m.state.beacon_relayable  # any relayer brings it
    c.pass_until(70)
    assert m.state.validator_draw == draw
    c.ok(("beaconRound", build_round(NET, round_, tb.sign(round_))))
    done = m.state.validator_draw
    assert done["winner"] == aid and done["round"]["round"] == round_ and done["drawn_at"] == c.height
    assert not m.state.beacon_uses and not m.state.beacon_wanted and not m.state.drand_rounds
    assert c.seat(0)["incoming"] is not None

"""A recovery keeps the changes of the validators made in the last block (ADR 0007 §45.4, checks 2 to 5 and 7).

CometBFT is modelled by what it keeps: the set of each height, made from the updates that the application returned. A
recovery empties that, and leaves it with one answer for the next two heights. ``test_cometbft_recovery_validators.py``
runs the same on real nodes.
"""

from __future__ import annotations

import pytest
from test_admissions import addresses
from test_seats import Seats, exit_of
from test_validators import NET, Chain, key

from dgi.registry import INCLUSION_REPORTS, BlockContext, Context
from dgi.statetree import full_root
from dgi.validators import (
    UPDATE_DELAY,
    build_power_proposal,
    build_rotation,
    latest_power,
    power_at,
    proposal_id,
)

CERTIFICATE = {"recovery": 1}  # what the state machine reads of one: the application has checked the rest


def powers(vset) -> dict[bytes, int]:
    return {v.public_key: v.power for v in vset.validators}


class Engine:
    """What CometBFT keeps of the validators. It is compared with the ledger after every block."""

    def __init__(self, chain) -> None:
        self.c, self.m = chain, chain.m
        self.recovering, self.begin, self.end = False, self.m.begin_block, self.m.end_block
        self.m.begin_block, self.m.end_block = self.begin_block, self.end_block
        self.start()

    def start(self) -> None:
        """An empty store: the answer to ``InitChain`` is the set of both of the next heights."""
        h, answer = self.m.state.height, powers(self.m.validator_set(self.m.state.height + UPDATE_DELAY))
        self.sets = {h + 1: answer, h + 2: answer}

    def recover(self) -> None:
        self.start()
        self.recovering = True

    def begin_block(self, ctx, reports=None) -> None:
        if not self.recovering:
            return self.begin(ctx, reports)
        self.recovering = False
        self.begin(ctx, "")
        assert self.m.apply(INCLUSION_REPORTS, CERTIFICATE, Context(ctx, 0)).applied

    def end_block(self) -> None:
        self.end()
        h, after = self.m.state.height, dict(self.sets[self.m.state.height + 1])
        after |= dict(self.m.validator_updates)
        self.sets[h + 2] = {k: p for k, p in after.items() if p}
        for at in (h, h + 1, h + 2):
            assert self.sets[at] == powers(self.m.validator_set(at)), (h, at)


def pending(m) -> bool:
    """The last block changed the validators."""
    return any(r["powers"][-1][0] == m.state.height + UPDATE_DELAY for r in m.state.validators.values())


@pytest.mark.parametrize("stop", range(48, 68))
def test_a_recovery_at_any_height_of_a_seats_change_keeps_both_sides_alike(stop):
    c = Seats()
    e = Engine(c)
    c.pass_until(35)
    c.say_yes(c.ask("a"), c.ask("b"))
    c.pass_until(stop)
    e.recover()
    c.pass_until(stop + 1)
    e.recover()  # and once more, with what that block changed (check 4)
    c.pass_until(90)
    assert c.holder(0) in ("a", "b") and c.quiet()
    assert powers(c.m.validator_set(c.height)) == e.sets[c.height] and len(e.sets[c.height]) == 4


def test_the_heights_above_include_every_kind_of_block_that_changes_a_seat():
    c = Seats()
    c.pass_until(35)
    c.say_yes(c.ask("a"), c.ask("b"))
    c.pass_until(47)
    seen = []
    while c.height < 67:
        c.ok()
        if pending(c.m):
            seen.append(c.height)
    assert len(seen) == 3 and 48 <= seen[0] and seen[1] + 1 == seen[2]  # on trial; full power, and then the old one out


def test_an_exit_and_a_double_sign_in_the_last_block():
    for how in ("exit", "evidence"):
        c = Chain(5)
        e = Engine(c)
        c.pass_until(4)
        if how == "exit":
            c.ok(exit_of(c, 2))
        else:
            c.block(misbehaviour=addresses(c.vkeys[2]))
        assert pending(c.m) and c.power(c.vkeys[2], c.height + 1) == 10
        e.recover()
        c.ok()
        assert c.power(c.vkeys[2], c.height) == 0 and len(e.sets[c.height]) == 4
        c.pass_until(12)


def test_of_two_changes_for_one_validator_the_last_counts():
    c = Chain(5)
    e = Engine(c)
    c.ok(("proposeValidatorPower", body := build_power_proposal(
        NET, operator_id="op-0", operator_key=c.okeys[0], validator_key=c.vkeys[4].public, power=12, last_change=0,
        valid_until=c.until())))
    c.approve(proposal_id("proposeValidatorPower", body["body"]), 0, 1, 2, 3)
    assert latest_power(c.m.state.validators[c.vkeys[4].public]) == 12 and pending(c.m)
    c.ok(exit_of(c, 4))
    h = c.height
    assert (c.power(c.vkeys[4], h), c.power(c.vkeys[4], h + 1), c.power(c.vkeys[4], h + 2)) == (10, 12, 0)
    e.recover()
    c.ok()
    assert c.power(c.vkeys[4], h) == 10 and c.power(c.vkeys[4], h + 1) == 0
    c.pass_until(h + 8)


def test_a_change_in_the_first_block_after_a_recovery_takes_two_heights_as_always():
    c = Chain(6)
    e = Engine(c)
    c.ok(exit_of(c, 5))
    e.recover()
    c.ok(exit_of(c, 4))
    h = c.height
    assert c.power(c.vkeys[5], h) == 0
    assert (c.power(c.vkeys[4], h + 1), c.power(c.vkeys[4], h + 2)) == (10, 0)


def test_a_recovery_without_a_change_in_the_last_block_leaves_the_state_alone():
    roots = []
    for recovers in (False, True):
        c = Chain(5)
        e = Engine(c)
        c.ok(exit_of(c, 2))
        c.ok()  # a block after it: CometBFT was told in time
        if recovers:
            e.recover()
        c.ok()
        roots.append((full_root(c.m.state.leaves()), c.m.state.scalars()))
    assert roots[0] == roots[1]


@pytest.mark.parametrize("verdict, position, payload", [
    ("it does not verify", 0, CERTIFICATE), (None, 0, CERTIFICATE), ("", 1, CERTIFICATE), ("", 0, {"height": 1})])
def test_only_a_certificate_that_passes_and_comes_first_moves_anything(verdict, position, payload):
    c = Chain(5)
    c.ok(exit_of(c, 2))
    before = c.m.state.validators[c.vkeys[2].public]
    ctx = BlockContext(height=2, network_id=NET, block_hash="b2", last_commit_round=0)
    c.m.begin_block(ctx, reports=verdict)
    result = c.m.apply(INCLUSION_REPORTS, payload, Context(ctx, position))
    assert result.applied == ("recovery" not in payload)
    c.m.end_block()
    assert c.m.state.validators[c.vkeys[2].public] == before and power_at(before, 2) == 10


def test_a_new_key_votes_in_the_first_block_and_no_check_made_before_it_is_used():
    """Whether a validator has power now can change with the recovery. So one that had checked an operation before it,
    and one that hadn't, check it alike in the first block."""
    c = Seats(5)
    Engine(c)
    aid = c.ask("new")
    c.pass_until(c.height + 2)
    c.ok(("rotateValidatorKey", build_rotation(NET, operator_id="op-1", operator_key=c.okeys[1],
                                               validator_key=c.vkeys[1].public, new_key=key("r"), last_change=0)))
    early, other = c.ballot(aid, key("r")), c.ballot(aid, c.vkeys[2])
    assert not c.m.check(*early).applied and c.m.check(*other).applied and c.m._checked
    ctx = BlockContext(height=c.height + 1, network_id=NET, block_hash="b", last_commit_round=0)
    c.m.begin_block.__self__.recovering = True
    c.m.begin_block(ctx)
    assert not c.m._checked
    assert all(c.m.apply(*op, Context(ctx, i)).applied for i, op in enumerate((early, other), 1))

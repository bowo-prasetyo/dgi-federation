"""Passing coins on (ADR 0019 §3.4 item 15, checks 9, 11, 12 and 14 of §6)."""

from __future__ import annotations

import random
from dataclasses import replace

import pytest
from branches import Group
from test_leaving import leave
from test_rule_changes import ALL_M, ALL_V, NET
from test_treasury import NO_COIN, PRICES, SUPPLY, Ancestor, Coins, copy_of, copy_params

from dgi import branching
from dgi.consensus import ConsensusParams, GenesisError, check_coin
from dgi.rule_changes import PROPOSE
from dgi.transfers import TRANSFER, build_transfer
from dgi.treasury import coins_of
from dgi.treasury_report import treasury


class Passing(Coins):
    """``a`` has 1,000 and ``b`` has 10."""

    def __init__(self, **kw) -> None:
        super().__init__(**{"coin_transfers": True, **kw})
        self.start = {"a": 1000, "b": 10}
        self.gives(**self.start)

    def gives(self, **to: int) -> None:
        for op, n in to.items():
            self.m.state.accounts[op] = n
            self.t["balance"] -= n

    def sends(self, op: str, to: str, amount: int, number: int | None = None, by: str | None = None, net: str = NET) -> tuple[str, dict]:
        number = self.m.state.coins_sent.get(op, 0) + 1 if number is None else number
        return TRANSFER, build_transfer(net, operator_id=op, operator_key=self.okey(by or op), to=to, amount=amount, number=number)


def test_coins_go_from_one_operator_to_another():
    c = Passing()
    c.ok(c.sends("a", "b", 300))
    assert c.held_coins == {"a": 700, "b": 310} and dict(c.m.state.coins_sent) == {"a": 1}
    c.ok(c.sends("a", "c", 700), c.sends("b", "a", 1))
    assert c.held_coins == {"a": 1, "b": 309, "c": 700} and coins_of(c.m.state) == SUPPLY
    # To the last one, and on in the same block. An empty account isn't there.
    c.ok(c.sends("c", "d", 700), ("transferCoins", build_transfer(NET, operator_id="d", operator_key=c.okey("d"), to="m-1", amount=700, number=1)))
    assert c.held_coins == {"a": 1, "b": 309, "m-1": 700}


def test_what_a_transfer_needs():
    c = Passing()
    c.refused(*c.sends("a", "a", 1), "to another one")
    for nobody in ("nobody", 5, None, ["b"]):
        c.refused(*c.sends("a", nobody, 1), "is not registered")
    for amount in (0, -1, True, "1", None, [1]):
        c.refused(*c.sends("a", "b", amount), "an amount is a positive integer")
    c.refused(*c.sends("a", "b", 1001), "operator a has 1000, not 1001")
    c.refused(*c.sends("c", "b", 1), "operator c has 0, not 1")
    for number in (0, 2, True, "1"):
        c.refused(*c.sends("a", "b", 1, number=number), "number is 1")
    c.refused(*c.sends("a", "b", 1, by="b"), "invalid operator signature")
    c.refused(*c.sends("a", "b", 1, net="another"), "network")
    c.refused(*c.sends("nobody", "b", 1), "not registered")
    c.ok(leave(c, "b", c.okey("b")))
    c.refused(*c.sends("a", "b", 1), "operator b left the network")
    c.refused(*c.sends("b", "a", 1), "operator b left the network")
    assert c.held_coins == {"a": 1000, "b": 10}


def test_a_transfer_counts_once_and_only_what_is_there_goes():
    c = Passing()
    first = c.sends("a", "b", 600)
    second = c.sends("a", "c", 600, number=2)
    c.refused(*second, "number is 1")
    results = c.block(first, first, second)
    assert [r.applied for r in results] == [True, False, False] and "has 400, not 600" in results[2].log
    c.refused(*first, "number is 2")
    assert c.held_coins == {"a": 400, "b": 610}


def test_two_signed_with_one_number_send_one():
    c = Passing()
    results = c.block(c.sends("a", "b", 1), c.sends("a", "c", 1))
    assert [r.applied for r in results] == [True, False]


def test_they_are_off_until_both_groups_switch_them_on():
    c = Passing(coin_transfers=False)
    assert not ConsensusParams().coin_transfers
    c.refused(*c.sends("a", "b", 1), "coin_transfers is off")
    c.makes(coin_transfers=True)
    c.ok(c.sends("a", "b", 1))
    c.makes(coin_transfers=False)  # unlike the coin itself, this can be ended
    c.refused(*c.sends("a", "b", 1), "coin_transfers is off")
    assert c.held_coins == {"a": 999, "b": 11}


def test_without_a_coin_there_is_nothing_to_pass_on():
    c = Coins(**NO_COIN)
    c.refused(TRANSFER, build_transfer(NET, operator_id="a", operator_key=c.okey("a"), to="b", amount=1, number=1), "has no coin")
    c.refused(PROPOSE, c.proposal(coin_transfers=True), "no coin to pass on")
    c.ok((PROPOSE, c.proposal(coin=True, coin_supply=1000, coin_role_price=1, coin_fee=1, coin_transfers=True)))  # both at once
    for wrong, match in (({"coin_transfers": True}, "no coin to pass on"), ({"coin_transfers": 1}, "true or false")):
        with pytest.raises(GenesisError, match=match):
            check_coin(replace(ConsensusParams(), **wrong))


def test_what_is_locked_for_work_can_not_be_sent():
    c = Passing()
    c.m.state.accounts["a"] = 400
    c.m.state.coins_locked["wf"] = {"operator_id": "a", "price": 200, "roles": 3, "settled": []}
    assert coins_of(c.m.state) == SUPPLY
    with pytest.raises(Exception, match="has 400, not 401"):
        c.m._validate(*c.sends("a", "b", 401))


def test_a_vote_is_no_stronger_with_coins_that_were_sent():
    """Whoever is paid by a grant can't say yes. One to whom a coin was sent can: the ledger doesn't know what for (§15.4)."""
    c = Passing()
    c.ok(c.sends("a", "m-1", 900))
    gid = c.asks_for("m-0", a=5)
    c.grant_votes(gid, "m-1", "m-2")
    assert c.m.grant_tally(c.grants[gid], c.height + 1)["members"]["yes"] == 2


# -- the report -------------------------------------------------------------------------------------------------------------------------------

def test_the_report_shows_every_transfer():
    c = Coins(coin_transfers=True)
    c.pays(a=700, b=300)
    send = Passing.sends
    c.ok(send(c, "a", "c", 700))
    c.ok(send(c, "c", "b", 200))
    from test_operator_keys import replaces
    replaces(c, "c")
    r = c.shows(treasury)
    assert r["coins_can_be_passed_on"] and r["transfers"] == [
        {"height": c.height - 2, "from": "a", "to": "c", "amount": 700, "number": 1},
        {"height": c.height - 1, "from": "c", "to": "b", "amount": 200, "number": 1}]
    rows = {a["operator_id"]: a for a in r["accounts"]}
    assert {op: a["balance"] for op, a in rows.items()} == {"a": 0, "b": 500, "c": 500}
    for op, a in rows.items():
        assert a["balance"] == sum(p["amount"] for p in a["received"]) + sum(a["moved"].values()), op
    assert (rows["c"]["moved"]["from_others"], rows["c"]["moved"]["to_others"]) == (700, -200)
    assert rows["c"]["key_replaced_at"] == [c.height] and rows["a"]["key_replaced_at"] == []


# -- a branch ---------------------------------------------------------------------------------------------------------------------------------

def test_a_branch_keeps_the_rule_and_a_transfer_of_one_network_is_none_in_the_other():
    a = Ancestor(coin_transfers=True)
    a.until(4)
    copy_ = branching.read_copy(a.genesis, a.net.validators[1].store, 3)
    group = Group("t")
    genesis = group.genesis(copy_, params=copy_params())
    assert genesis.params.coin_transfers
    m = group.network(genesis).validators[0].app.machine
    payload = build_transfer("ancestor", operator_id="t-4", operator_key=group.keys["t-4"], to="t-5", amount=1, number=1)
    r = m.check(TRANSFER, payload, keep=False)
    assert not r.applied and "network" in r.log
    genesis = Group("u").genesis(copy_, params={**copy_params(), "coin": False})
    assert not genesis.params.coin_transfers


# -- a long run -------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("seed", range(3))
def test_a_random_run_loses_no_coin(seed):
    """Transfers, many of them for more than there is, with every balance counted again by hand."""
    rng, c = random.Random(seed), Passing(coin_new=1000, coin_period=25, **PRICES)
    ops, held, sent = ["a", "b", "c", "d", *ALL_M[:2], *ALL_V[:2]], dict(c.start), {}
    refused, twin, since = 0, None, 0
    for step in range(200):
        made = []
        for _ in range(rng.randrange(5)):
            op, to = rng.sample(ops, 2)
            made.append((op, to, rng.randrange(1, 500), sent.get(op, 0) + rng.choice([1, 1, 1, 2])))
        results = c.block(*[c.sends(op, to, n, number=k) for op, to, n, k in made])
        for (op, to, n, k), r in zip(made, results):
            fits = k == sent.get(op, 0) + 1 and held.get(op, 0) >= n
            assert r.applied == fits, r.log
            refused += not fits
            if fits:
                sent[op], held[op], held[to] = k, held[op] - n, held.get(to, 0) + n
        held = {op: n for op, n in held.items() if n}
        assert c.held_coins == held and dict(c.m.state.coins_sent) == sent
        if step == 60:
            twin, since = copy_of(c), len(c.blocks)
    assert refused > 20 and sum(sent.values()) > 50
    from test_treasury import alike, go_on
    assert alike(go_on(twin, c.blocks[since:]), c.m)

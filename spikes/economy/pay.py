"""Ways to pay for work, and what each is worth to somebody who cheats (ADR 0019 §2.2 to §2.4).

    python spikes/economy/pay.py

A model, not the protocol. All amounts are in units of what one role costs an honest node. A role pays PRICE, a workflow has
three roles, and a fee of FEE comes on top. The first table is arithmetic, nothing in it is drawn.

1. What cheating is worth, for a node or a requester that owns ``share`` of all roles drawn.
2. Where the coins end up, in a closed network of 40 owners over 60 periods: how much of the wanted work can still be paid.
3. What it costs to fill the cap on open roles.
"""

from __future__ import annotations

import random
from statistics import mean

PRICE, FEE, ROLES, SOLVERS = 1.5, 1.5, 3, 2
G_MAX = 1000


def cheating() -> None:
    """Per workflow, or per role. A false key makes both right solvers fail; the reviewer is paid in any case."""
    print("| Way | a workflow asked of oneself, 1/6 of the roles | the same, 1/2 | a false answer key: the requester saves | "
          "and an honest solver loses | a node that answers nonsense, with a check | the same, without one |")
    print("|---|---|---|---|---|---|---|")
    lazy = 1.0  # what a node saves that does no work, and is paid all the same
    unpaid = -(PRICE - 1)  # what it misses if only right answers are paid: an honest node's profit
    for way, asks, saves, loses, with_check in (
            ("new coins for each workflow", lambda s: ROLES * s * PRICE, 0, 0, lazy),
            ("the requester pays what is delivered", lambda s: -(ROLES * (1 - s) * PRICE + FEE), 0, 0, lazy),
            ("the requester pays what is right, and keeps the rest", lambda s: -(ROLES * (1 - s) * PRICE + FEE), SOLVERS * PRICE,
             PRICE, unpaid),
            ("the requester always pays; what is wrong goes to the treasury", lambda s: -(ROLES * (1 - s) * PRICE + FEE), 0, PRICE,
             unpaid)):
        print(f"| {way} | {asks(1 / 6):+.2f} | {asks(1 / 2):+.2f} | {saves:.2f} | {loses:.2f} | {with_check:+.2f} | {lazy:+.2f} |")


def circulation(new: float, grants: bool, sell: float, seed: int, periods: int = 60) -> tuple[float, float, float, float]:
    """10 owners only ask (ten workflows in a period), 20 mostly work (one), 10 do both (four). Each starts with 60.

    ``new``: coins made in a period, half for 7 validators among those that work, half for the treasury. ``grants``: the treasury
    gives what it has, evenly, to those that ask. ``sell``: the part of what it has over its start that a worker sells to those
    that ask, for something outside the network."""
    rng = random.Random(seed)
    wants = [10] * 10 + [1] * 20 + [4] * 10
    has, treasury, workers = [60.0] * 40, 0.0, range(10, 40)
    paid = []
    for _ in range(periods):
        treasury += new / 2
        for i in range(10, 17):
            has[i] += new / 14
        if grants:
            for i in range(10):
                has[i] += treasury / 10
            treasury = 0.0
        for i in range(10, 30):
            sold = max(0.0, has[i] - 60) * sell
            has[i] -= sold
            for j in range(10):
                has[j] += sold / 10
        asks = [i for i, n in enumerate(wants) for _ in range(n)]
        rng.shuffle(asks)
        done = 0
        for i in asks:
            if has[i] >= ROLES * PRICE + FEE:
                has[i] -= ROLES * PRICE + FEE
                treasury += FEE
                for j in rng.sample(workers, ROLES):
                    has[j] += PRICE
                done += 1
        paid.append(done / len(asks))
    return mean(paid[:5]), mean(paid[-10:]), sum(has[10:30]) / (sum(has) + treasury), (sum(has) + treasury) / 2400


def fee_at(open_roles: int, rising: bool) -> float:
    """Rising: it doubles with each eighth of the cap above half of it."""
    if not rising or open_roles < G_MAX // 2:
        return FEE
    return FEE * 2 ** (1 + (open_roles - G_MAX // 2) * 8 // G_MAX)


def filling(rising: bool) -> float:
    """In workflows at the usual price, with none of the roles going to nodes of one's own."""
    cost = sum(ROLES * PRICE + fee_at(n, rising) for n in range(0, G_MAX - ROLES + 1, ROLES))
    return cost / (ROLES * PRICE + FEE)


def main() -> None:
    cheating()
    print("\n| Coins | wanted work that is paid, first 5 periods | last 10 of 60 | held by the 20 that mostly work | all coins, start = 1 |")
    print("|---|---|---|---|---|")
    for name, *how in (("a fixed number, fees stay in the treasury", 0, False, 0.0), ("fees given out again", 0, True, 0.0),
                       ("fees given out again, 120 new ones in a period", 120, True, 0.0),
                       ("fees given out again, 480 new ones in a period", 480, True, 0.0),
                       ("fees given out again, and workers sell half of what they gain", 0, True, 0.5)):
        got = [mean(x) for x in zip(*(circulation(*how, seed) for seed in range(20)))]
        print(f"| {name} | {got[0]:.0%} | {got[1]:.0%} | {got[2]:.0%} | {got[3]:.1f} |")
    print(f"\nFilling the cap of {G_MAX} open roles once costs as much as {filling(False):.0f} workflows with a fixed fee, "
          f"{filling(True):.0f} with one that rises.")


if __name__ == "__main__":
    main()

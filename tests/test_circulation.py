"""Where the coins end up with the build's own rules (ADR 0019 §2.3, check 16 of §6).

    PYTHONPATH=src:tests python tests/test_circulation.py

prints the table of §15.3. Grants with their votes, the start of a period, the price, the fee, the validators' share and transfers are
the state machine's own. Only the work is left out: who asks and which nodes are drawn is made up, as in ``spikes/economy/pay.py``, and
every role is done well.
"""

from __future__ import annotations

import random
from types import SimpleNamespace

from test_treasury import ALL_V, NET, Coins

from dgi.selection import ROLES
from dgi.transfers import TRANSFER, build_transfer
from dgi.treasury import coins_of

PRICE, FEE, LENGTH = 100, 100, 20
COST = len(ROLES) * PRICE + FEE
SUPPLY = 400 * COST  # as in the model: enough for two and a half periods of what is wanted
ASK, BOTH = [f"q-{i}" for i in range(10)], [f"b-{i}" for i in range(10)]
WORK = [*ALL_V, *(f"w-{i}" for i in range(14))]
WANTS = dict.fromkeys(ASK, 10) | dict.fromkeys(WORK, 1) | dict.fromkeys(BOTH, 4)  # workflows in a period
KEEP = 3 * COST  # what a worker doesn't pass on


class Town(Coins):
    """40 owners, each with one operator. Six of those that work have a validator."""

    def __init__(self, seed: int, grants: bool, sell: float, **kw) -> None:
        self.asked: list[str] = []
        super().__init__(declared=(*ASK, *BOTH, *(w for w in WORK if w not in ALL_V)), coin_supply=SUPPLY, coin_period=LENGTH, coin_role_price=PRICE,
                         coin_fee=FEE, coin_transfers=sell > 0, term=100_000, **kw)
        self.rng, self.grants_on, self.sell, self.works = random.Random(seed), grants, sell, 0
        self.m.state.requester_operators.update({op: op for op in WANTS})
        self.signers = tuple(rec["address"] for rec in self.m.state.validators.values())

    def block(self, *ops, misbehaviour=(), signers=None):
        end = self.m.end_block

        def works_and_ends() -> None:
            for op in self.asked:
                self.work(op)
            self.asked = []
            end()

        self.m.end_block = works_and_ends
        try:
            return super().block(*ops, misbehaviour=misbehaviour, signers=getattr(self, "signers", None))
        finally:
            self.m.end_block = end

    def work(self, op: str) -> None:
        """One workflow from its registration to its end, if its requester can pay for it."""
        self.works += 1
        body = {"workflow_id": f"wf-{self.works}", "requester_id": op, "requirements": {}, "pay_at_most": COST}
        try:
            cost = self.m._check_payment(body)
        except ValueError:
            self.unpaid += 1
            return
        self.m._lock_payment(body, cost)
        does = dict(zip(ROLES, self.rng.sample([*WORK, *BOTH], len(ROLES))))
        wf = SimpleNamespace(workflow_id=body["workflow_id"], checks=None, contributed=dict.fromkeys(ROLES, self.height),
                             holder=lambda role: {"operator_id": does[role]})
        for role in ROLES:
            self.m._role_delivered(wf, role)
        self.m._work_ended(wf)
        self.paid += 1

    def one_period(self) -> float:
        """How much of what is wanted is paid for."""
        self.paid = self.unpaid = 0
        if self.grants_on:  # as much as the rules allow, evenly to those that only ask
            each = self.m.grant_limit() // len(ASK)
            if each:
                self.pays(**dict.fromkeys(ASK, each))
        if self.sell:
            gives = {w: int((self.held_coins.get(w, 0) - KEEP) * self.sell) for w in WORK}
            self.ok(*[(TRANSFER, build_transfer(NET, operator_id=w, operator_key=self.okey(w), to=self.rng.choice(ASK), amount=n,
                                                number=self.m.state.coins_sent.get(w, 0) + 1)) for w, n in gives.items() if n > 0])
        self.asked = [op for op, n in WANTS.items() for _ in range(n)]
        self.rng.shuffle(self.asked)
        self.ok()
        self.next_period()
        assert coins_of(self.m.state) == SUPPLY and not self.m.state.coins_locked
        return self.paid / (self.paid + self.unpaid)

    def runs(self, periods: int, last: int) -> tuple[float, float, float]:
        """What was paid in the first five periods and in the last ones, and the part of all coins that those that work have."""
        self.next_period()
        paid = [self.one_period() for _ in range(periods)]
        return sum(paid[:5]) / 5, sum(paid[-last:]) / last, sum(self.held_coins.get(w, 0) for w in WORK) / SUPPLY


WAYS = {"nothing is given": (False, 0), "grants": (True, 0), "grants, and transfers": (True, 0.5)}


def test_with_transfers_the_coins_go_round_and_without_them_they_pile_up():
    grants, passed_on = (Town(1, *WAYS[w]).runs(25, 5) for w in ("grants", "grants, and transfers"))
    assert grants[1] < passed_on[1] / 2 and grants[2] > passed_on[2], (grants, passed_on)
    assert Town(1, *WAYS["nothing is given"]).runs(5, 5)[0] == 0  # all coins are in the treasury, and stay there


if __name__ == "__main__":
    print("| Way | first 5 periods | last 10 of 60 | held by the twenty that mostly work |\n|---|---|---|---|")
    for name, how in WAYS.items():
        got = [sum(x) / 3 for x in zip(*(Town(seed, *how).runs(60, 10) for seed in range(3)))]
        print(f"| {name} | " + " | ".join(f"{x:.0%}" for x in got) + " |", flush=True)

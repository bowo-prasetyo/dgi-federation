"""The build's own seats, votes, trials and draws, driven as the model in ``simulate.py`` is (ADR 0015 §6 check 17).

    python spikes/validator_terms/build.py [runs] [seed]

Hostile and honest validators vote as there, and a real ``StateMachine`` counts the votes, fixes the lists, draws from its
beacon rounds, holds the trials and moves the power. To be fast enough, the applications and votes are put into its
state directly, as the operations' commits would: their signatures and checks are the tests' business. Each result is
set beside the model's for the same rule, more than half, with how many standard errors apart they are.
"""

import random
import sys
from multiprocessing import Pool

from simulate import CANDIDATES, IN_A_ROW, TERMS
from simulate import run as model

from dgi.consensus import ConsensusParams, Genesis, Validator, consensus_key_text, genesis_validators
from dgi.keys import KeyPair
from dgi.registry import BlockContext, Context, StateMachine

NET, SPACE = "terms", 13  # the blocks from one seat's end to the next: the least that the genesis's rules allow
CASES = [(7, 2, 0.2, True), (7, 2, 0.2, False), (7, 3, 0.05, False), (7, 3, 0.2, True), (7, 3, 0.2, False), (7, 4, 0.0, True),
         (13, 4, 0.2, False), (13, 5, 0.2, True)]


class Run:
    def __init__(self, n, hostile, mistake, shared, rng):
        self.n, self.mistake, self.shared, self.rng = n, mistake, shared, rng
        who = [True] * hostile + [False] * (n - hostile)
        rng.shuffle(who)
        self.bad = {f"op-{i}": bad for i, bad in enumerate(who)}
        vals = tuple(Validator(rng.randbytes(32), 10) for _ in who)
        params = ConsensusParams(validator_seats=n, validator_term=n * SPACE, validator_terms_in_a_row=IN_A_ROW,
                                 validator_trial=1, block_interval_ms=0)
        genesis = Genesis(NET, vals, params, validator_operators=tuple(
            (v.public_key.hex(), f"op-{i}", KeyPair.generate().public) for i, v in enumerate(vals)),
                          validator_criteria="sha256:" + "0" * 64)
        self.m = StateMachine(NET, params, (), genesis_validators(genesis))
        self.count = 0

    def block(self, *ops):
        h = self.m.state.height + 1
        ctx = BlockContext(height=h, network_id=NET, block_hash=f"b{h}", last_commit_round=0)
        self.m.begin_block(ctx)
        for i, (op, payload) in enumerate(ops):
            assert self.m.apply(op, payload, Context(ctx, i)).code == 0
        self.m.end_block()

    def apply(self, op, key, bad, together):
        s, aid = self.m.state, f"va-{self.count}"
        self.count += 1
        votes = {}
        for k in self.m.voters(op, s.height + 1):
            voter_bad = self.bad[s.validators[k]["operator_id"]]
            fooled = not voter_bad and bad and (together if together is not None else self.rng.random() < self.mistake)
            votes[k] = {"number": 1, "vote": "yes" if voter_bad == bad or fooled else "no"}
        s.validator_applications[aid] = {"operator_id": op, "validator_key": key, "power": 10, "applied_at": s.height,
                                         "criteria_hash": "", "disclosure_hash": "", "valid_until": 10**6,
                                         "answers": 0, "votes": votes}
        s.validator_applying[key] = aid
        s.validator_applicants[op] = {"number": 1, "open": aid}
        if any(v["vote"] == "yes" for v in votes.values()):
            s.validator_supported[aid] = None

    def turn(self, seat):
        """The seat is up at the end of the next block: six newcomers and its holder apply."""
        s = self.m.state
        for bad in [False] * CANDIDATES + [True] * CANDIDATES:
            op = f"new-{self.count}"
            self.bad[op] = bad
            self.apply(op, consensus_key_text(self.rng.randbytes(32)), bad,
                       self.rng.random() < self.mistake if self.shared else None)
        key = s.validator_seats[str(seat)]["holder"]
        self.apply(s.validators[key]["operator_id"], key, self.bad[s.validators[key]["operator_id"]],
                   False if self.shared else None)
        self.block()
        self.block(("beaconRound", self.m.beacon_round(self.seed)))
        while any(x["incoming"] is not None for x in s.validator_seats.values()):
            self.block()
        for aid in list(s.validator_applications):  # everybody applies anew for the next seat
            self.m._end_application(aid)

    def go(self):
        self.seed = str(self.rng.random())
        s = self.m.state
        for now in range(1, TERMS * self.n + 1):
            while s.height < now * SPACE - 1:
                self.block()
            self.turn((now - 1) % self.n)
        self.m.check_seats()
        held = [self.bad[s.validators[x["holder"]]["operator_id"]] for x in s.validator_seats.values()]
        return 3 * sum(held) > 2 * self.n


def one(job):
    case, seed = job
    return Run(*case, random.Random(seed)).go()


def modelled(job):
    case, seed = job
    return model("majority", *case, random.Random(seed))[0]


if __name__ == "__main__":
    runs, seed = (int(x) for x in (*sys.argv[1:], "200", "1")[:2]) if len(sys.argv) != 2 else (int(sys.argv[1]), 1)
    print("| Seats | Hostile at first | Mistakes | The build | The model | Standard errors apart |\n|---|---|---|---|---|---|")
    with Pool() as pool:
        for case in CASES:
            got = sum(pool.imap_unordered(one, [(case, f"{seed}/{case}/{i}") for i in range(runs)])) / runs
            want = sum(pool.imap_unordered(modelled, [(case, f"{seed}/{case}/{i}") for i in range(4000)], 100)) / 4000
            p = (got * runs + want * 4000) / (runs + 4000)
            error = (p * (1 - p) * (1 / runs + 1 / 4000)) ** 0.5
            n, bad, mistake, shared = case
            kind = "none" if not mistake else f"{mistake:.0%}, {'all at once' if shared else 'each for itself'}"
            print(f"| {n} | {bad} | {kind} | {got:.0%} | {want:.0%} | {abs(got - want) / error if error else 0:.1f} |", flush=True)

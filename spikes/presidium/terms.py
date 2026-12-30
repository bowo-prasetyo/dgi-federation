"""Who holds the seven offices over five terms, by the rules that were built (ADR 0018 §6 check 7).

    PYTHONPATH=src python spikes/presidium/terms.py

As in ``selection.py``, there are 24 members and 7 validators, and hostile ones always vote, for the hostile candidates and
against the others. Honest ones vote with the chance shown, and one in five is wrong about a candidate, each for itself. Ten
honest owners stand, and every hostile one does. But here the state machine of ``src/dgi`` runs the network, with signed
operations: candidacies, votes, draws, terms one after the other, and two in a row at most. Whoever isn't drawn stands again
once its candidacy has ended. Hostile validators vote against every honest holder; no honest one votes against anybody.
When somebody stands again, the voters either think anew, or keep their opinion of it.

- hostile: the hostile holders, on average, of seven
- majority: the part of the time in which they hold at least four offices
- empty: the offices without a holder, on average
- more than two: how often an owner held an office for more than two terms in a row, which must be never
"""

from __future__ import annotations

import hashlib
import random
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

from dgi.consensus import ConsensusParams, Governance
from dgi.keys import KeyPair
from dgi.offices import (
    build_candidacy,
    build_candidate_vote,
    build_holder_vote,
    candidacy_id,
)
from dgi.registry import BlockContext, Context, StateMachine

NET, HASH = "terms", "sha256:" + "0" * 64
MEMBERS, VALIDATORS, HONEST, WRONG, TERM, TERMS, RUNS = 24, 7, 10, 0.2, 210, 5, 10
SCENES = ((0, 0, .6), (0, 0, .9), (2, 8, .5), (2, 8, .7), (2, 8, .9), (4, 8, .9), (2, 13, .9))
KEYS = {f"{g}-{i}": KeyPair.from_seed(hashlib.sha256(f"{g}-{i}".encode()).digest()) for g, n in (("m", MEMBERS), ("v", VALIDATORS))
        for i in range(n)}


def machine() -> StateMachine:
    params = ConsensusParams(presidium=True, office_term=TERM, office_report_period=TERM // 7, block_interval_ms=0,
                             application_notice=1, application_life=60, member_term=10**6)
    m = StateMachine(NET, params, (), tuple((hashlib.sha256(op.encode()).digest(), 10, op, KEYS[op].public)
                                            for op in KEYS if op[0] == "v"),
                     governance=Governance(tuple((op, KEYS[op].public) for op in KEYS if op[0] == "m"), HASH, HASH))
    return m


def run(scene: tuple[int, int, float], keeps: bool, seed: int) -> tuple[float, float, float, int]:
    bad_v, bad_m, turnout = scene
    rng, m = random.Random(f"{scene}/{seed}"), machine()
    m._has_a_node = lambda op, height: True  # everybody runs one
    m.is_absent = lambda name, height: True  # and nobody loses an office for a missed report (item 12), as if all were in time
    bad = {*(f"v-{i}" for i in range(bad_v)), *(f"m-{i}" for i in range(bad_m))}
    stand = [*rng.sample(sorted(set(KEYS) - bad), HONEST), *sorted(bad)]
    opinions: dict[tuple[str, str], bool] = {}  # is this voter wrong about this candidate?
    waiting: list[str] = []  # candidacies to be voted on in the next block but one
    hostile = majority = empty = heights = 0
    rows: Counter = Counter()
    for h in range(1, TERM * TERMS + 1):
        s, ops = m.state, []
        for cid in [c for c in waiting if c in s.office_candidacies and s.office_candidacies[c]["applied_at"] + 1 < h]:
            waiting.remove(cid)
            who = s.office_candidacies[cid]["operator_id"]
            for op in [o for o in KEYS if o[0] == "m" and o != who]:
                if op in bad:
                    yes = who in bad
                elif rng.random() < turnout:
                    wrong = rng.random() < WRONG
                    if keeps:
                        wrong = opinions.setdefault((op, who), wrong)
                    yes = (who in bad) == wrong
                else:
                    continue
                ops.append(("voteOnCandidate", build_candidate_vote(
                    NET, operator_id=op, operator_key=KEYS[op], candidacy_id=cid, number=1,
                    **({} if yes else {"reason_code": "unfit", "evidence_hash": HASH}))))
        for op in stand:
            known = s.office_candidates.get(op, {"number": 0, "open": None})
            if known["open"] is None and not m.offices_of(op) and m.office_terms(op, h) < 2:
                p = build_candidacy(NET, operator_id=op, operator_key=KEYS[op], number=known["number"] + 1, offices=list(s.offices),
                                    document_hash=HASH, valid_until=h + 60)
                ops.append(("standForOffice", p))
                waiting.append(candidacy_id(p["body"]))
        for name, o in s.offices.items():
            if o["holder"] and o["holder"] not in bad:
                ops += [("voteOnHolder", build_holder_vote(NET, operator_id=op, operator_key=KEYS[op], office=name, since=o["since"],
                                                           number=1, reason_code="other", evidence_hash=HASH))
                        for op in bad if op[0] == "v" and op not in o["votes"]]
        ops.append(("beaconRound", m.beacon_round(f"{scene}/{seed}")))
        ctx = BlockContext(height=h, network_id=NET, block_hash="b", last_commit_round=0)
        m.begin_block(ctx)
        for i, (op, p) in enumerate(ops):
            r = m.apply(op, p, Context(ctx, i))
            assert r.applied, r.log
        m.end_block()
        if h > TERM:  # from the second term on, when the start is over
            held = [o["holder"] for o in m.state.offices.values()]
            n = sum(op in bad for op in held if op)
            hostile, majority, empty, heights = hostile + n, majority + (n >= 4), empty + held.count(None), heights + 1
        rows.update(r["terms"] > 2 for r in m.state.office_served.values())
    return hostile / heights, majority / heights, empty / heights, rows[True]


def main() -> None:
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else RUNS
    print("| Hostile validators | Hostile members | Honest who vote | a new opinion each time: hostile / majority / empty | "
          "the same opinion: hostile / majority / empty | more than two |")
    print("|---|---|---|---|---|---|")
    with ProcessPoolExecutor() as pool:
        jobs = [(scene, [[pool.submit(run, scene, keeps, i) for i in range(runs)] for keeps in (False, True)])
                for scene in SCENES]
        for (v, m, t), made in jobs:
            cells, more = [], 0
            for way in made:
                got = list(zip(*(j.result() for j in way)))
                a, b, c = (sum(x) / runs for x in got[:3])
                cells.append(f"{a:.1f} / {b:.0%} / {c:.1f}")
                more += sum(got[3])
            print(f"| {v} of 7 | {m} of 24 | {t:.0%} | {' | '.join(cells)} | {more} |", flush=True)


if __name__ == "__main__":
    main()

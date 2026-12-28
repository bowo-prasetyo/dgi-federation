"""Who ends up with the validators' seats under three rules for vetting candidates (ADR 0015 §2.2).

    python spikes/validator_terms/simulate.py

A model, not the protocol: N equal seats, each up once a term, in turn. Hostile validators accept every hostile
candidate and refuse every honest one. Honest validators do the reverse, but accept a hostile candidate by mistake
with some probability: each for itself, or all at once, as when the same false evidence is shown to all. One of those
who were accepted is drawn. If nobody was, whoever holds the seat stays, and its term has run out. A run lasts 20 terms.

Under "lapsed no", once a validator's own term has run out, its yes counts and its no or silence doesn't.
"Captured": hostile validators hold more than two thirds of the seats at the end.
"""

import random
from multiprocessing import Pool

RULES = {"two thirds": lambda yes, base, all_: 3 * yes > 2 * base,
         "lapsed no": lambda yes, base, all_: 3 * yes > 2 * base and 2 * yes > all_,
         "majority": lambda yes, base, all_: 2 * yes > base}
RUNS, TERMS, IN_A_ROW, CANDIDATES = 1000, 20, 2, 3


def accepted(rule, hostile, seats, now, own, together, mistake, rng):
    yes = base = all_ = 0
    for i, (bad, end, _) in enumerate(seats):
        if i == own:  # nobody votes on itself
            continue
        fooled = not bad and hostile and (together if together is not None else rng.random() < mistake)
        says_yes = bad == hostile or fooled
        yes, all_ = yes + says_yes, all_ + 1
        base += says_yes if rule == "lapsed no" and end <= now else 1  # a "no" after one's own term doesn't count
    return RULES[rule](yes, base, all_)


def run(rule, n, hostile, mistake, shared, rng):
    who = [True] * hostile + [False] * (n - hostile)
    rng.shuffle(who)
    seats = [(bad, i + 1, 1) for i, bad in enumerate(who)]
    newcomers = 0
    for now in range(1, TERMS * n + 1):
        end, i = min((s[1], i) for i, s in enumerate(seats))
        if end > now:
            continue
        pool = []
        for bad in [False] * CANDIDATES + [True] * CANDIDATES:
            together = rng.random() < mistake if shared else None
            if accepted(rule, bad, seats, now, None, together, mistake, rng):
                pool.append((bad, now + n, 1))
        bad, _, terms = seats[i]
        if terms < IN_A_ROW and accepted(rule, bad, seats, now, i, False if shared else None, mistake, rng):
            pool.append((bad, now + n, terms + 1))
        if pool:
            seats[i] = rng.choice(pool)
            newcomers += seats[i][2] == 1
    held = sum(s[0] for s in seats)
    return 3 * held > 2 * n, newcomers == 0


def row(case):
    out = []
    for rule in RULES:
        rng = random.Random(15)
        results = [run(rule, *case, rng) for _ in range(RUNS)]
        out.append(tuple(sum(r[k] for r in results) / RUNS for k in (0, 1)))
    return case, out


if __name__ == "__main__":
    cases = [(n, bad, mistake, shared) for n, bad in ((7, 2), (7, 3), (13, 4), (13, 5))
             for mistake, shared in ((0.0, True), (0.05, True), (0.2, True), (0.05, False), (0.2, False))]
    cases += [(7, 4, 0.0, True), (13, 7, 0.0, True)]
    print("| Seats | Hostile at first | Mistakes | " + " | ".join(f"{r}: captured / never a newcomer" for r in RULES) + " |")
    print("|---" * (3 + len(RULES)) + "|")
    with Pool() as pool:
        for (n, bad, mistake, shared), out in pool.imap(row, cases):
            kind = "none" if not mistake else f"{mistake:.0%}, {'all at once' if shared else 'each for itself'}"
            print(f"| {n} | {bad} | {kind} | " + " | ".join(f"{a:.0%} / {b:.0%}" for a, b in out) + " |")

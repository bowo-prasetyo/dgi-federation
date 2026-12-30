"""Who gets the seven offices under five ways to choose them (ADR 0018 §2.2).

    python spikes/presidium/selection.py

A model, not the protocol: 24 members and 7 validators, each with one vote. Hostile ones always vote, for the hostile
candidates and against the others. Honest ones vote with the chance shown, and one in five is wrong about a candidate,
each for itself. Ten honest owners stand, and every hostile one does. All seven offices are filled at once.

- most votes: everybody has seven votes, both groups together, and the seven with the most votes are in
- drawn from all: no vote
- members, then drawn: more than half of all members accept a candidate, and seven are drawn from those accepted
- both, then drawn: more than half of all members and more than half of all validators
- members, no objection, then drawn: more than half of all members, unless more than half of all validators say no

"Majority": hostile owners hold at least four offices. "Empty": offices that nobody was accepted for.
"""

import random

WAYS = ("most votes", "drawn from all", "members, then drawn", "both, then drawn",
        "members, no objection, then drawn")
RUNS, OFFICES, MEMBERS, VALIDATORS, HONEST, WRONG = 4000, 7, 24, 7, 10, 0.2


def votes(hostile: bool, bad: int, size: int, turnout: float, rng: random.Random) -> tuple[int, int]:
    """How many of a group say yes and no to a candidate."""
    yes, no = bad * hostile, bad * (not hostile)
    for _ in range(size - bad):
        if rng.random() < turnout:
            right = rng.random() >= WRONG
            yes, no = yes + (right != hostile), no + (right == hostile)
    return yes, no


def chosen(way: str, bad_v: int, bad_m: int, turnout: float, rng: random.Random) -> list[bool]:
    stand = [False] * HONEST + [True] * (bad_v + bad_m)
    if way == "drawn from all":
        return rng.sample(stand, OFFICES)
    got = [(c, *votes(c, bad_m, MEMBERS, turnout, rng), *votes(c, bad_v, VALIDATORS, turnout, rng)) for c in stand]
    if way == "most votes":
        return [c for _, _, c in sorted(((m + v, rng.random(), c) for c, m, _, v, _ in got), reverse=True)[:OFFICES]]
    enough = {WAYS[2]: lambda v, no: True, WAYS[3]: lambda v, no: 2 * v > VALIDATORS, WAYS[4]: lambda v, no: 2 * no <= VALIDATORS}[way]
    accepted = [c for c, m, _, v, no in got if 2 * m > MEMBERS and enough(v, no)]
    return rng.sample(accepted, min(OFFICES, len(accepted)))


def main() -> None:
    print("| Hostile validators | Hostile members | Honest who vote | " + " | ".join(f"{w}: hostile / majority / empty" for w in WAYS) + " |")
    print("|---" * (3 + len(WAYS)) + "|")
    for v, m, t in ((0, 0, .6), (0, 0, .9), (2, 8, .5), (2, 8, .7), (2, 8, .9), (4, 8, .9), (3, 11, .9), (2, 13, .9), (4, 13, .9)):
        cells = []
        for way in WAYS:
            rng = random.Random(18)
            got = [chosen(way, v, m, t, rng) for _ in range(RUNS)]
            cells.append(f"{sum(map(sum, got)) / RUNS:.1f} / {sum(sum(g) >= 4 for g in got) / RUNS:.0%} / "
                         f"{sum(OFFICES - len(g) for g in got) / RUNS:.1f}")
        print(f"| {v} of 7 | {m} of 24 | {t:.0%} | " + " | ".join(cells) + " |")


if __name__ == "__main__":
    main()

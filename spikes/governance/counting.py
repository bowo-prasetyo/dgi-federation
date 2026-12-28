"""How ways of counting votes behave when some voters are hostile, some don't vote and some are wrong (ADR 0016 §4).

Exact sums, no simulation. ``n`` voters with one vote each, ``bad`` of them hostile. A hostile one always votes, for a
harmful change and against a good one. An honest one votes with probability ``turnout``, and is wrong with probability
``wrong``, each for itself. Run: ``python spikes/governance/counting.py``
"""

from __future__ import annotations

from collections.abc import Callable
from math import comb

Rule = Callable[[int, int, int], bool]  # yes, no, all who may vote

RULES: dict[str, Rule] = {
    "2/3 of votes, half must vote": lambda yes, no, n: 2 * (yes + no) > n and 3 * yes > 2 * (yes + no),
    "more than 1/2 of all": lambda yes, no, n: 2 * yes > n,
    "more than 2/3 of all": lambda yes, no, n: 3 * yes > 2 * n,
}


def passes(rule: Rule, n: int, bad: int, turnout: float, wrong: float, harmful: bool) -> float:
    """The probability that the change is accepted."""
    good, total = n - bad, 0.0
    p = turnout * (wrong if harmful else 1 - wrong)  # an honest yes
    q = turnout - p  # an honest no
    for yes in range(good + 1):
        for no in range(good - yes + 1):
            silent = good - yes - no
            weight = comb(good, yes) * comb(good - yes, no) * p**yes * q**no * (1 - turnout) ** silent
            if rule(yes + bad * harmful, no + bad * (not harmful), n):
                total += weight
    return total


def main() -> None:
    print("One group of 24 voters. The chance that a change is accepted:\n")
    print("| Hostile | Honest who vote | Wrong | " + " | ".join(f"{r}: harmful / good" for r in RULES) + " |")
    print("|---|---|---|" + "---|" * len(RULES))
    for bad, turnout, wrong in ((0, 0.6, 0.1), (0, 0.9, 0.1), (5, 0.4, 0.1), (5, 0.9, 0.1), (8, 0.3, 0.1), (8, 0.6, 0.1),
                                (8, 0.9, 0.1), (12, 0.9, 0.1), (13, 0.9, 0.1), (17, 0.9, 0.1)):
        cells = [f"{passes(r, 24, bad, turnout, wrong, True):.0%} / {passes(r, 24, bad, turnout, wrong, False):.0%}"
                 for r in RULES.values()]
        print(f"| {bad} of 24 | {turnout:.0%} | {wrong:.0%} | " + " | ".join(cells) + " |")

    print("\nA harmful change with one group and with two. 7 validators, all voting, and 24 members of whom 90% vote; 20% wrong:\n")
    print("| Hostile validators | Hostile members | Kind | Validators alone | Members alone | Both |")
    print("|---|---|---|---|---|---|")
    for kind, rule in (("setting", RULES["more than 1/2 of all"]), ("rule", RULES["more than 2/3 of all"])):
        for v, m in ((0, 0), (2, 8), (3, 11), (4, 8), (5, 8), (2, 17), (5, 17)):
            a, b = passes(rule, 7, v, 1.0, 0.2, True), passes(rule, 24, m, 0.9, 0.2, True)
            print(f"| {v} of 7 | {m} of 24 | {kind} | {a:.1%} | {b:.1%} | {a * b:.1%} |")
    print("\nA good change, 10% wrong, with nobody hostile and with some:\n")
    print("| Hostile validators | Hostile members | Members who vote | Setting | Rule |")
    print("|---|---|---|---|---|")
    for v, m, t in ((0, 0, 0.6), (0, 0, 0.8), (0, 0, 0.95), (1, 3, 0.95), (2, 5, 0.95), (3, 8, 0.95)):
        r = [passes(rule, 7, v, 1.0, 0.1, False) * passes(rule, 24, m, t, 0.1, False)
             for rule in (RULES["more than 1/2 of all"], RULES["more than 2/3 of all"])]
        print(f"| {v} of 7 | {m} of 24 | {t:.0%} | {r[0]:.0%} | {r[1]:.0%} |")


if __name__ == "__main__":
    main()

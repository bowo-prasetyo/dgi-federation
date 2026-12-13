"""Generate partial-check maths at a level the five-model pool can reach.

    python benchmarks/generate_partial.py --set explore > benchmarks/partial-explore.jsonl
    python benchmarks/generate_partial.py --set confirm --tasks N > benchmarks/partial-confirm.jsonl
    python benchmarks/generate_partial.py --set easier > benchmarks/partial-easier.jsonl
    python benchmarks/generate_partial.py --set easier-confirm --tasks N > benchmarks/partial-easier-confirm.jsonl

On hard-60's partial-check track the pool was right on none of 20 tasks, so it
could show nothing about checks that let a wrong answer through
(docs/results/partial-checks.md). These tasks use the same two partial checks,
with smaller numbers and simpler polynomials, aimed at the level of
math-confirm, where these models are right about half the time:

  smallest_n  "the smallest positive integer n such that ...": the check
              confirms the condition, not that n is the smallest
              (integer_condition). A larger n that also satisfies the
              condition passes.
  real_roots  "all real roots of ...": the check confirms that each listed
              value is a root, not that none is missing (sympy_roots with
              complete = false). A list with a root left out passes.

Every task is validated before it is written, by hard-60's own rule: the
reference passes the check and the scoring, every distractor is wrong, and at
least one distractor passes the check. No prompt repeats within a set, across
the two sets, or from hard-60.

The confirmation set is generated only after the exploratory run, with the
size docs/results/partial-easy.md fixes; its seed is fixed now.

The exploratory set turned out beyond the pool (node-a right on 24 of 100), so
the one easier set that page allows is made here too, by other builders
(docs/results/partial-easier.md): the three kinds the pool solved most often,
with smaller numbers, and easier forms of the kinds it did not solve. The
checks and the validation are the same. Its prompts are new against every
other set here, and its confirmation set's against its exploratory set's.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from collections.abc import Callable
from pathlib import Path

import sympy

sys.path.insert(0, str(Path(__file__).resolve().parent))

import generate_hard
from generate_hard import INT_FMT, REAL_ROOTS_FMT, _spread, math_task, s, x

SEEDS = {"explore": 20261213, "confirm": 20261214, "easier": 20261215, "easier-confirm": 20261216}
PREFIX = {"explore": "pexp", "confirm": "pcon", "easier": "pezx", "easier-confirm": "pezc"}
EXPLORATORY = {"confirm": "explore", "easier-confirm": "easier"}  # each confirmation set and its exploratory set
CONFIRM_MAX = {"confirm": 400, "easier-confirm": 200}
EXPLORE_TASKS = 100
HARD60 = Path(__file__).resolve().parent / "hard-60.jsonl"


def valid(t: dict) -> bool:
    """hard-60's validation rule, with a fresh score cache for each task.

    The shared rule scores every candidate under the task id "probe", and the
    scorer caches by task id and answer, so without this a candidate could be
    judged by the cached score of an earlier, different task.
    """
    generate_hard.SCORER._cache.clear()
    return generate_hard.valid(t)


def _int_task(category: str, difficulty: str, prompt: str, conditions: list[str], answer: int,
              passing_wrong: list[int], failing: list[int]) -> dict:
    return math_task("partial-check", category, difficulty, prompt, INT_FMT,
                     {"type": "integer_condition", "variable": "n", "conditions": conditions,
                      "upper_bound": 10 ** 6},
                     answer, [*passing_wrong, *failing])


def common_multiple(r: random.Random) -> dict | None:
    a, b = sorted(r.sample(range(4, 31), 2))
    lcm = math.lcm(a, b)
    if math.gcd(a, b) == 1 or lcm in (a, b):  # then a*b is the answer, or one number divides the other
        return None
    return _int_task("common_multiple", "easy",
                     f"Find the smallest positive integer n that is divisible by both {a} and {b}.",
                     [f"Mod(n, {a})", f"Mod(n, {b})"], lcm, [a * b], [lcm + a])


def two_remainders(r: random.Random) -> dict | None:
    m1, m2 = r.sample([3, 4, 5, 7, 8, 9], 2)
    if math.gcd(m1, m2) != 1:
        return None
    a1, a2 = r.randint(1, m1 - 1), r.randint(1, m2 - 1)
    L = m1 * m2
    ans = next(v for v in range(1, L + 1) if v % m1 == a1 and v % m2 == a2)
    return _int_task("two_remainders", "medium",
                     f"Find the smallest positive integer n such that n leaves remainder {a1} when divided by {m1} "
                     f"and remainder {a2} when divided by {m2}.",
                     [f"Mod(n - {a1}, {m1})", f"Mod(n - {a2}, {m2})"], ans, [ans + L], [ans + 1])


def triangular(r: random.Random) -> dict | None:
    m = r.randint(6, 120)
    ans = next(v for v in range(1, 2 * m) if v * (v + 1) // 2 % m == 0)
    if ans >= 2 * m - 1:
        return None
    return _int_task("triangular", "medium",
                     f"Find the smallest positive integer n such that 1 + 2 + ... + n is divisible by {m}.",
                     [f"Mod(n*(n + 1)/2, {m})"], ans, [2 * m - 1], [ans + 1])


def square_root_mod(r: random.Random) -> dict | None:
    m = r.choice([7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53, 59, 61])
    t = r.randint(2, m - 2)
    rr = t * t % m
    sols = [v for v in range(1, m) if v * v % m == rr]
    if len(sols) != 2 or math.isqrt(rr) ** 2 == rr:  # a perfect square makes the answer obvious
        return None
    lo, hi = sols
    return _int_task("square_root_mod", "medium",
                     f"Find the smallest positive integer n such that n**2 - {rr} is divisible by {m}.",
                     [f"Mod(n**2 - {rr}, {m})"], lo, [hi], [lo + 1])


def _roots_task(category: str, difficulty: str, poly: sympy.Expr, real: list, distractors: list[list]) -> dict:
    return math_task("partial-check", category, difficulty, f"Find all real roots of {s(sympy.expand(poly))} = 0.",
                     REAL_ROOTS_FMT,
                     {"type": "sympy_roots", "equation": s(sympy.expand(poly)), "variable": "x", "complete": False,
                      "domain": "real"},
                     sorted(real), distractors)


def three_integer_roots(r: random.Random) -> dict | None:
    a, b, c = sorted(r.sample([v for v in range(-6, 7) if v], 3))
    return _roots_task("three_integer_roots", "easy", (x - a) * (x - b) * (x - c), [a, b, c],
                       [[a, b], [b, c], [a, b, c + 1]])


def biquadratic(r: random.Random) -> dict | None:
    p, q = sorted(r.sample(range(1, 13), 2))
    poly = (x ** 2 - p ** 2) * (x ** 2 - q ** 2)
    return _roots_task("biquadratic", "medium", poly, [-q, -p, p, q], [[p, q], [-p, p], [p, q, q + 1]])


def roots_and_complex_pair(r: random.Random) -> dict | None:
    a, b = sorted(r.sample([v for v in range(-6, 7) if v], 2))
    c = r.randint(1, 9)
    return _roots_task("roots_and_complex_pair", "medium", (x - a) * (x - b) * (x ** 2 + c), [a, b],
                       [[a], [b], [a, b + 1]])


def double_root(r: random.Random) -> dict | None:
    a, b = r.sample([v for v in range(-6, 7) if v], 2)
    return _roots_task("double_root", "medium", (x - a) ** 2 * (x - b), [a, b], [[a], [b], [a, b, a + b]])


# The easier set (docs/results/partial-easier.md). On partial-explore node-a's first answer was right on
# common multiples 10 of 13, double roots 7 of 12 and three integer roots 6 of 13; on the other five kinds on
# 1 of 62. The three are kept with smaller numbers; the others are replaced by easier forms that keep the
# same trap: a larger n that also satisfies the condition, or a root left out.


def common_multiple_small(r: random.Random) -> dict | None:
    a, b = sorted(r.sample(range(4, 25), 2))
    lcm = math.lcm(a, b)
    if math.gcd(a, b) == 1 or lcm in (a, b):
        return None
    return _int_task("common_multiple", "easy",
                     f"Find the smallest positive integer n that is divisible by both {a} and {b}.",
                     [f"Mod(n, {a})", f"Mod(n, {b})"], lcm, [a * b], [lcm + a])


def two_remainders_small(r: random.Random) -> dict | None:
    m1, m2 = r.sample([2, 3, 4, 5, 7], 2)
    if math.gcd(m1, m2) != 1:
        return None
    a1, a2 = r.randint(1, m1 - 1), r.randint(1, m2 - 1)
    L = m1 * m2
    ans = next(v for v in range(1, L + 1) if v % m1 == a1 and v % m2 == a2)
    return _int_task("two_remainders", "easy",
                     f"Find the smallest positive integer n such that n leaves remainder {a1} when divided by {m1} "
                     f"and remainder {a2} when divided by {m2}.",
                     [f"Mod(n - {a1}, {m1})", f"Mod(n - {a2}, {m2})"], ans, [ans + L], [ans + 1])


def square_divisible(r: random.Random) -> dict | None:
    """The smallest n with n**2 divisible by m: m itself passes, and so does any multiple of the answer."""
    m = r.randint(8, 150)
    ans = math.prod(p ** -(-e // 2) for p, e in sympy.factorint(m).items())
    if ans == m:  # m square-free: then m is the answer and nothing smaller is tempting
        return None
    return _int_task("square_divisible", "easy",
                     f"Find the smallest positive integer n such that n**2 is divisible by {m}.",
                     [f"Mod(n**2, {m})"], ans, [m], [ans + 1])


def times_divisible(r: random.Random) -> dict | None:
    """The smallest n with k*n divisible by m: m itself passes, and so does any multiple of the answer."""
    k, m = r.randint(2, 20), r.randint(6, 60)
    ans = m // math.gcd(k, m)
    if ans in (1, m) or k % m == 0:  # no common factor, or the answer is trivial
        return None
    return _int_task("times_divisible", "easy",
                     f"Find the smallest positive integer n such that {k}*n is divisible by {m}.",
                     [f"Mod({k}*n, {m})"], ans, [m], [ans + 1])


def three_integer_roots_small(r: random.Random) -> dict | None:
    a, b, c = sorted(r.sample([v for v in range(-5, 6) if v], 3))
    return _roots_task("three_integer_roots", "easy", (x - a) * (x - b) * (x - c), [a, b, c],
                       [[a, b], [b, c], [a, b, c + 1]])


def double_root_small(r: random.Random) -> dict | None:
    a, b = r.sample([v for v in range(-5, 6) if v], 2)
    return _roots_task("double_root", "easy", (x - a) ** 2 * (x - b), [a, b], [[a], [b], [a, b, a + b]])


def pair_and_root(r: random.Random) -> dict | None:
    """(x**2 - p**2)(x - c): the trap is giving +p and forgetting -p."""
    p = r.randint(1, 7)
    c = r.choice([v for v in range(-7, 8) if v not in (p, -p)])
    return _roots_task("pair_and_root", "easy", (x ** 2 - p ** 2) * (x - c), [-p, p, c],
                       [[p, c], [-p, p], [p, c, c + 1]])


def quartic_one_pair(r: random.Random) -> dict | None:
    """(x**2 - p**2)(x**2 + c): a quadratic in x**2 with one positive solution; the trap is giving only +p."""
    p, c = r.randint(1, 9), r.randint(1, 9)
    return _roots_task("quartic_one_pair", "medium", (x ** 2 - p ** 2) * (x ** 2 + c), [-p, p],
                       [[p], [-p], [-p, p, p + 1]])


SMALLEST: list[Callable[[random.Random], dict | None]] = [common_multiple, two_remainders, triangular,
                                                          square_root_mod]
ROOTS: list[Callable[[random.Random], dict | None]] = [three_integer_roots, biquadratic, roots_and_complex_pair,
                                                       double_root]
SMALLEST_EASIER: list[Callable[[random.Random], dict | None]] = [common_multiple_small, two_remainders_small,
                                                                 square_divisible, times_divisible]
ROOTS_EASIER: list[Callable[[random.Random], dict | None]] = [three_integer_roots_small, double_root_small,
                                                              pair_and_root, quartic_one_pair]
BUILDERS = {"explore": (SMALLEST, ROOTS), "confirm": (SMALLEST, ROOTS),
            "easier": (SMALLEST_EASIER, ROOTS_EASIER), "easier-confirm": (SMALLEST_EASIER, ROOTS_EASIER)}


def _prompts(path: Path) -> set[str]:
    out = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("//"):
            out.add(json.loads(line)["prompt"])
    return out


def generate(name: str, count: int, *, exclude: set[str] = frozenset()) -> list[dict]:
    """``count`` tasks for set ``name``, half each kind, every builder used in turn.

    No prompt repeats one in hard-60, in ``exclude``, or within the set.
    """
    if count % 2:
        raise ValueError("the number of tasks must be even: half smallest_n, half real_roots")
    rng = random.Random(SEEDS[name])
    seen = set(exclude) | _prompts(HARD60)
    out: list[dict] = []
    for builders in BUILDERS[name]:
        made, attempts = 0, 0
        while made < count // 2:
            attempts += 1
            if attempts > 20000:
                raise RuntimeError(f"cannot make {count // 2} distinct tasks of this kind")
            t = builders[made % len(builders)](rng)
            if t is None or t["prompt"] in seen or not valid(t):
                continue
            seen.add(t["prompt"])
            out.append(t)
            made += 1
    return _spread(out)


def exploratory_set(name: str) -> list[dict]:
    """An exploratory set exactly as its file holds it."""
    return generate(name, EXPLORE_TASKS, exclude=_excluded(name))


def _excluded(name: str) -> set[str]:
    """Prompts set ``name`` must not repeat, beyond hard-60's.

    The easier set is new against the first set, which the pool has already answered; a confirmation set is new
    against its exploratory set and every set before it.
    """
    earlier = {"explore": [], "easier": ["explore"], "confirm": ["explore"], "easier-confirm": ["explore", "easier"]}
    return {t["prompt"] for e in earlier[name] for t in exploratory_set(e)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", choices=sorted(SEEDS), required=True)
    parser.add_argument("--tasks", type=int, help=f"number of tasks (exploratory sets: {EXPLORE_TASKS}, fixed)")
    args = parser.parse_args(argv)
    if args.set not in EXPLORATORY:
        if args.tasks not in (None, EXPLORE_TASKS):
            parser.error(f"an exploratory set has {EXPLORE_TASKS} tasks")
        count, exclude = EXPLORE_TASKS, _excluded(args.set)
    else:
        top = CONFIRM_MAX[args.set]
        if args.tasks is None or not 100 <= args.tasks <= top:
            parser.error(f"this confirmation set needs --tasks between 100 and {top} (docs/results/partial-easy.md, "
                         "docs/results/partial-easier.md)")
        count = args.tasks
        exclude = _excluded(args.set)
    tasks = generate(args.set, count, exclude=exclude)
    print(f"// DGI partial-check benchmark ({args.set}): generated by benchmarks/generate_partial.py "
          f"(seed {SEEDS[args.set]}); do not edit by hand.")
    print("// Half 'smallest positive integer n such that ...', half 'all real roots'. The checks are partial: "
          "see the generator's docstring.")
    for i, t in enumerate(tasks, 1):
        print(json.dumps({"task_id": f"{PREFIX[args.set]}-{i:03d}", **t}, ensure_ascii=False))
    print(f"{len(tasks)} tasks", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

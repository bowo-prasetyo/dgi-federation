"""Generate partial-check maths at a level the five-model pool can reach.

    python benchmarks/generate_partial.py --set explore > benchmarks/partial-explore.jsonl
    python benchmarks/generate_partial.py --set confirm --tasks N > benchmarks/partial-confirm.jsonl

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

SEEDS = {"explore": 20261213, "confirm": 20261214}
PREFIX = {"explore": "pexp", "confirm": "pcon"}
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


SMALLEST: list[Callable[[random.Random], dict | None]] = [common_multiple, two_remainders, triangular,
                                                          square_root_mod]
ROOTS: list[Callable[[random.Random], dict | None]] = [three_integer_roots, biquadratic, roots_and_complex_pair,
                                                       double_root]


def _prompts(path: Path) -> set[str]:
    out = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("//"):
            out.add(json.loads(line)["prompt"])
    return out


def generate(name: str, count: int, *, exclude: set[str] = frozenset()) -> list[dict]:
    """``count`` tasks for set ``name``, half each kind, every builder used in turn."""
    if count % 2:
        raise ValueError("the number of tasks must be even: half smallest_n, half real_roots")
    rng = random.Random(SEEDS[name])
    seen = set(exclude) | _prompts(HARD60)
    out: list[dict] = []
    for builders in (SMALLEST, ROOTS):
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", choices=sorted(SEEDS), required=True)
    parser.add_argument("--tasks", type=int, help=f"number of tasks (explore: {EXPLORE_TASKS}, fixed)")
    args = parser.parse_args(argv)
    if args.set == "explore":
        if args.tasks not in (None, EXPLORE_TASKS):
            parser.error(f"the exploratory set has {EXPLORE_TASKS} tasks")
        count, exclude = EXPLORE_TASKS, set()
    else:
        if args.tasks is None or not 100 <= args.tasks <= 400:
            parser.error("the confirmation set needs --tasks between 100 and 400 (docs/results/partial-easy.md)")
        count = args.tasks
        exclude = {t["prompt"] for t in generate("explore", EXPLORE_TASKS)}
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

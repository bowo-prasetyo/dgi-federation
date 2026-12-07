"""Generate the hard benchmark: harder tasks, and tasks whose checks can be fooled.

    python benchmarks/generate_hard.py > benchmarks/hard-60.jsonl

On math-120 a single 8B model was right on 118-119 of 120 tasks and every check
was complete, so a second model had nothing to add: whatever passed the check
was right. This benchmark is built to show where a federation can matter, in
three tracks of 20 tasks each (written interleaved, so a partial run still
covers all three):

  complete-check  harder maths whose check decides correctness
                  (antiderivatives, closed-form sums, quartic and cubic roots)
  partial-check   maths whose check confirms a necessary condition only:
                  "smallest n such that ..." (the condition is checked, not
                  minimality) and "all real roots" (each listed value must be
                  a root; missing roots are not detected)
  code            programs checked by a few visible tests, scored by hidden
                  edge-case tests (needs allow_code_execution)

In the partial-check and code tracks "verified" and "correct" can differ: a
plausible wrong answer passes the check. Every task is validated before it is
written: the reference passes the check and the hidden scoring; on the
partial-check and code tracks at least one mock distractor passes the check but
is wrong (so the mock evaluation exercises that gap); every other distractor
fails the check.
"""

from __future__ import annotations

import json
import math
import random
import sys
from pathlib import Path
from typing import Any, Callable, Iterator

import sympy
from sympy import atan, cos, exp, log, sin, sqrt

sys.path.insert(0, str(Path(__file__).resolve().parent))

from code_tasks_hard import CODE_TASKS  # noqa: E402
from dgi.eval.metrics import Scorer  # noqa: E402
from dgi.tasks import Task  # noqa: E402
from dgi.verification import check  # noqa: E402
from dgi.verification.math_sympy import safe_parse  # noqa: E402

x, k, n = sympy.symbols("x k n")
SEED = 20261207

ANTI_FMT = "A single SymPy-style expression in x, without the constant of integration."
SUM_FMT = "A single closed-form SymPy-style expression in n (no Sum, no '...')."
ROOTS_FMT = "A bracketed list of all complex roots, exact (radicals allowed), e.g. [1, -2, sqrt(3)*I]."
REAL_ROOTS_FMT = "A bracketed list of all distinct real roots, exact (radicals allowed), e.g. [1, -sqrt(2)]."
INT_FMT = "A single positive integer, digits only."
CODE_FMT = "Complete Python source for a module named solution.py."


def s(e: Any) -> str:
    return str(e)


def nz(rng: random.Random, lo: int, hi: int) -> int:
    while True:
        v = rng.randint(lo, hi)
        if v:
            return v


def math_task(track: str, category: str, difficulty: str, prompt: str, fmt: str, verifier: dict, answer: Any,
              distractors: list[Any]) -> dict:
    return {"kind": "math", "track": track, "category": category, "difficulty": difficulty, "prompt": prompt,
            "answer_format": fmt, "verifier": verifier, "reference": {"answer": s(answer)},
            "mock": {"correct": s(answer), "distractors": [s(d) for d in distractors]}}


# ---------------------------------------------------------------------------
# Track 1: complete checks, harder maths
# ---------------------------------------------------------------------------

ANTI_TEMPLATES: list[Callable[[random.Random], Any]] = [
    lambda r: (nz(r, 1, 3) * x + nz(r, -4, 4)) / ((x - nz(r, -3, 3)) ** 2 * (x ** 2 + r.randint(1, 4))),
    lambda r: x * exp(nz(r, -2, 2) * x) * cos(r.randint(2, 4) * x),
    lambda r: x ** r.randint(1, 3) * log(x) ** 2,
    lambda r: sin(r.randint(1, 3) * x) ** 3 * cos(r.randint(1, 3) * x) ** 2,
    lambda r: x * atan(r.randint(2, 4) * x),
    lambda r: x ** 2 * exp(nz(r, -2, 2) * x) * sin(r.randint(1, 3) * x),
    lambda r: 1 / (x ** 3 + r.randint(1, 3) ** 3),
    lambda r: x ** 3 / sqrt(x ** 2 + r.randint(1, 5)),
]


def antiderivative(rng: random.Random, i: int) -> dict | None:
    f = ANTI_TEMPLATES[i % len(ANTI_TEMPLATES)](rng)
    F = sympy.integrate(f, x)
    if F.has(sympy.Integral, sympy.Piecewise, sympy.Ei, sympy.erf, sympy.RootSum) or len(s(F)) > 300:
        return None
    return math_task("complete-check", "antiderivative", "hard", f"Find an antiderivative of {s(f)} with respect to x.",
                     ANTI_FMT, {"type": "sympy_antiderivative", "integrand": s(f), "variable": "x"},
                     F, [-F, F + x, 2 * F])


SUM_TEMPLATES: list[Callable[[random.Random], Any]] = [
    lambda r: k ** 3 + nz(r, -4, 4) * k,
    lambda r: k * (k + r.randint(1, 4)) * (k + r.randint(1, 4)),
    lambda r: k * r.randint(2, 3) ** k,
    lambda r: (r.randint(2, 3) * k - 1) ** 2,
    lambda r: 1 / (k * (k + 1) * (k + 2)) * r.randint(1, 6),
    lambda r: k ** 2 * 2 ** k,
]


def closed_sum(rng: random.Random, i: int) -> dict | None:
    f = SUM_TEMPLATES[i % len(SUM_TEMPLATES)](rng)
    S = sympy.simplify(sympy.summation(f, (k, 1, n)))
    if S.has(sympy.Sum, sympy.Piecewise, sympy.harmonic, sympy.polygamma) or len(s(S)) > 200:
        return None
    off_by_one = sympy.simplify(S.subs(n, n - 1))   # forgot the last term
    plus_zero = sympy.simplify(S + f.subs(k, 0)) if f.subs(k, 0).is_finite and f.subs(k, 0) != 0 else S + 1
    return math_task("complete-check", "closed_sum", "hard",
                     f"Find a closed form for the sum of {s(f)} for k from 1 to n.", SUM_FMT,
                     {"type": "sympy_equivalent", "expression": s(S)}, S, [off_by_one, plus_zero])


def _quartic_biquadratic(r: random.Random):
    a, b = r.sample([2, 3, 5, 6, 7], 2)
    # roots ±sqrt(a) ± sqrt(b)
    return sympy.expand(x ** 4 - 2 * (a + b) * x ** 2 + (a - b) ** 2)


def _cubic_complex_pair(r: random.Random):
    p, q = nz(r, -4, 4), r.randint(1, 3)
    b = nz(r, -3, 3)
    c = b * b + r.randint(1, 6)  # discriminant b^2 - 4c < 0
    return sympy.expand((q * x - p) * (x ** 2 + b * x + c))


def _quartic_two_quadratics(r: random.Random):
    b, c = nz(r, -3, 3), r.randint(-6, -1)   # real irrational pair
    d = nz(r, -2, 2)
    e = d * d + r.randint(1, 4)              # complex pair
    return sympy.expand((x ** 2 + b * x + c) * (x ** 2 + d * x + e))


ROOT_TEMPLATES = [_quartic_biquadratic, _cubic_complex_pair, _quartic_two_quadratics]


def hard_roots(rng: random.Random, i: int) -> dict | None:
    poly = ROOT_TEMPLATES[i % len(ROOT_TEMPLATES)](rng)
    roots = sympy.solve(poly, x)
    if len(roots) != sympy.degree(poly, x) or any(len(s(rt)) > 60 for rt in roots):
        return None
    real = [rt for rt in roots if rt.is_real]
    distractors = [roots[:-1], [-rt for rt in roots] if poly.subs(x, -x).expand() != poly else roots[:-2]]
    if real and len(real) < len(roots):
        distractors.append(real)
    return math_task("complete-check", "roots", "hard", f"Find all roots of {s(poly)} = 0.", ROOTS_FMT,
                     {"type": "sympy_roots", "equation": s(poly), "variable": "x"}, roots, distractors)


# ---------------------------------------------------------------------------
# Track 2: partial checks (the check can pass a wrong answer)
# ---------------------------------------------------------------------------

def _int_task(category: str, difficulty: str, prompt: str, conditions: list[str], answer: int,
              passing_wrong: list[int], failing: list[int], upper_bound: int) -> dict:
    return math_task("partial-check", category, difficulty, prompt, INT_FMT,
                     {"type": "integer_condition", "variable": "n", "conditions": conditions,
                      "upper_bound": upper_bound},
                     answer, [*passing_wrong, *failing])


def crt(r: random.Random) -> dict | None:
    mods = r.sample([4, 5, 7, 9, 11, 13], 3)
    res = [r.randint(1, m - 1) for m in mods]
    L = math.lcm(*mods)
    ans = next(v for v in range(1, L + 1) if all(v % m == a for m, a in zip(mods, res)))
    text = ", ".join(f"n leaves remainder {a} when divided by {m}" for m, a in zip(mods, res))
    return _int_task("smallest_n", "medium", f"Find the smallest positive integer n such that {text}.",
                     [f"Mod(n - {a}, {m})" for m, a in zip(mods, res)], ans, [ans + L], [ans + 1, L - ans], 10 ** 6)


def mult_order(r: random.Random) -> dict | None:
    p = r.choice([13, 29, 31, 37, 41, 43, 61, 71, 73, 97, 101, 103])
    a = r.randint(2, 12)
    order = sympy.n_order(a, p)
    if order == p - 1 or order < 4:
        return None
    return _int_task("smallest_n", "hard",
                     f"Find the smallest positive integer n such that {a}**n - 1 is divisible by {p}.",
                     [f"Mod({a}**n - 1, {p})"], order, [p - 1], [order + 1, order - 1], 10 ** 4)


def kempner(r: random.Random) -> dict | None:
    m = r.choice([2, 3, 5]) ** r.randint(3, 6) * r.choice([1, 3, 7, 11])
    ans = next(v for v in range(1, 10 ** 4) if math.factorial(v) % m == 0)
    if ans >= m or ans < 6 or m > 5000:
        return None
    return _int_task("smallest_n", "hard",
                     f"Find the smallest positive integer n such that n! (n factorial) is divisible by {m}.",
                     [f"Mod(factorial(n), {m})"], ans, [m], [ans - 1], 5000)


def triangular(r: random.Random) -> dict | None:
    m = r.choice([12, 18, 20, 28, 30, 44, 45, 52, 63, 66, 68, 76, 84, 90, 99])
    ans = next(v for v in range(1, 2 * m + 1) if v * (v + 1) // 2 % m == 0)
    if ans >= 2 * m - 1:
        return None
    return _int_task("smallest_n", "medium",
                     f"Find the smallest positive integer n such that 1 + 2 + ... + n is divisible by {m}.",
                     [f"Mod(n*(n + 1)/2, {m})"], ans, [2 * m - 1], [ans + 1], 10 ** 6)


def square_root_mod(r: random.Random) -> dict | None:
    m = r.choice([7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47])
    t = r.randint(2, m - 2)
    rr = t * t % m
    sols = [v for v in range(1, m) if v * v % m == rr]
    if len(sols) != 2 or math.isqrt(rr) ** 2 == rr:  # a perfect square makes the answer obvious
        return None
    lo, hi = sols
    return _int_task("smallest_n", "medium",
                     f"Find the smallest positive integer n such that n**2 - {rr} is divisible by {m}.",
                     [f"Mod(n**2 - {rr}, {m})"], lo, [hi], [lo + 1], 10 ** 6)


SMALLEST = [crt, mult_order, kempner, triangular, square_root_mod]


def smallest_n(rng: random.Random, i: int) -> dict | None:
    return SMALLEST[i % len(SMALLEST)](rng)


def real_roots_partial(rng: random.Random, i: int) -> dict | None:
    double = nz(rng, -4, 4)
    irr = rng.choice([2, 3, 5, 6, 7])
    p, q = nz(rng, -5, 5), rng.randint(2, 4)
    if math.gcd(abs(p), q) != 1:
        return None
    c = rng.randint(1, 5)
    factors = [(x - double) ** 2, x ** 2 - irr, q * x - p]
    if i % 2:
        factors.append(x ** 2 + c)  # complex pair: not real roots
    poly = sympy.expand(sympy.Mul(*factors))
    real = [double, sqrt(irr), -sqrt(irr), sympy.Rational(p, q)]
    if len(set(real)) != 4:
        return None
    missing_double = real[1:]
    missing_pair = [double, sympy.Rational(p, q)]
    with_complex = real + [sqrt(c) * sympy.I] if i % 2 else real + [double + 1]
    return math_task("partial-check", "real_roots", "hard" if i % 2 else "medium",
                     f"Find all real roots of {s(poly)} = 0.", REAL_ROOTS_FMT,
                     {"type": "sympy_roots", "equation": s(poly), "variable": "x", "complete": False,
                      "domain": "real"},
                     real, [missing_double, missing_pair, with_complex])


# ---------------------------------------------------------------------------
# Track 3: code with hidden tests
# ---------------------------------------------------------------------------

def code_tasks() -> list[dict]:
    out = []
    for t in CODE_TASKS:
        hidden = t["visible"] + "\n" + t["hidden"]
        out.append({"kind": "code", "track": "code", "category": t["category"], "difficulty": t["difficulty"],
                    "prompt": t["prompt"], "answer_format": CODE_FMT,
                    "verifier": {"type": "pytest", "module": "solution", "tests": t["visible"]},
                    "reference": {"hidden_tests": hidden},
                    "mock": {"correct": t["reference"], "distractors": [t["plausible"], t["broken"]]}})
    return out


# ---------------------------------------------------------------------------

def make(builder: Callable[[random.Random, int], dict | None], count: int, rng: random.Random) -> list[dict]:
    made: list[dict] = []
    seen: set[str] = set()
    attempts = 0
    while len(made) < count:
        attempts += 1
        if attempts > 2000:
            raise RuntimeError(f"cannot make enough tasks with {builder.__name__}")
        t = builder(rng, len(made))
        if t is None or t["prompt"] in seen or not valid(t):
            continue
        seen.add(t["prompt"])
        made.append(t)
    return made


SCORER = Scorer(allow_code_execution=True)


def valid(t: dict, *, code: bool = False) -> bool:
    """Reference passes check and scoring; distractors are wrong; partial tracks fool the check at least once."""
    v = t["verifier"]
    task_obj = Task.from_dict({"task_id": "probe", **t})
    if not code:
        try:
            for text in [t["reference"]["answer"], *(v[key] for key in ("integrand", "equation", "expression")
                                                     if key in v), *v.get("conditions", [])]:
                safe_parse(text)
        except Exception:
            return False
    ref = t["mock"]["correct"]
    if check(task_obj, ref, allow_code_execution=True).outcome != "passed" or SCORER.is_correct(task_obj, ref) is not True:
        return False
    ds = t["mock"]["distractors"]
    if len(set(ds)) != len(ds) or ref in ds:
        return False
    fooled = 0
    for d in ds:
        if SCORER.is_correct(task_obj, d) is not False:
            return False  # a distractor must be wrong
        if check(task_obj, d, allow_code_execution=True).outcome == "passed":
            fooled += 1
    return fooled >= 1 if t["track"] != "complete-check" else fooled == 0


def generate() -> list[dict]:
    rng = random.Random(SEED)
    complete = make(antiderivative, 8, rng) + make(closed_sum, 6, rng) + make(hard_roots, 6, rng)
    partial = make(smallest_n, 10, rng) + make(real_roots_partial, 10, rng)
    code = code_tasks()
    bad = [t["category"] for t in code if not valid(t, code=True)]
    if bad:
        raise RuntimeError(f"invalid code tasks: {bad}")
    if not (len(complete) == len(partial) == len(code) == 20):
        raise RuntimeError("each track must have 20 tasks")
    # Interleave the tracks (and categories within them) so a partial run is balanced.
    complete, partial = _spread(complete), _spread(partial)
    return [t for trio in zip(complete, partial, code) for t in trio]


def _spread(tasks: list[dict]) -> list[dict]:
    groups: dict[str, list[dict]] = {}
    for t in tasks:
        groups.setdefault(t["category"], []).append(t)
    out: list[dict] = []
    while any(groups.values()):
        for g in groups.values():
            if g:
                out.append(g.pop(0))
    return out


def main() -> int:
    tasks = generate()
    print("// DGI hard benchmark: generated by benchmarks/generate_hard.py "
          f"(seed {SEED}); do not edit by hand.")
    print("// Tracks: complete-check, partial-check, code (20 each). See the generator's docstring.")
    counters: dict[str, int] = {}
    for t in tasks:
        counters[t["category"]] = counters.get(t["category"], 0) + 1
        print(json.dumps({"task_id": f"{t['category']}-{counters[t['category']]:03d}", **t}, ensure_ascii=False))
    print(f"{len(tasks)} tasks", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

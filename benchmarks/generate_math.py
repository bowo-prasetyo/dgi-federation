"""Generate a maths benchmark whose answers SymPy can check.

    python benchmarks/generate_math.py > benchmarks/math-120.jsonl

The output is deterministic (fixed seed). Every task is validated before it is
written: the reference answer must pass the task's own verifier, and every
mock distractor must fail it. Categories and difficulties are recorded so the
evaluation report can break results down by them.

Categories (difficulty easy / medium / hard within each):
  antiderivative     checked by differentiating the answer
  roots              every root substituted, completeness via solveset
  derivative         symbolic equivalence with the true derivative
  definite_integral  symbolic equivalence with the exact value
  limit              symbolic equivalence with the exact value
  expansion          equivalence, and the answer must be fully expanded
"""

from __future__ import annotations

import json
import random
import sys
from typing import Any, Callable, Iterator

import sympy
from sympy import Rational, cos, exp, log, oo, pi, sin, sqrt, atan, tan

from dgi.tasks import Task
from dgi.verification import check
from dgi.verification.math_sympy import safe_parse

x = sympy.Symbol("x")
SEED = 20261205

ANTI_FMT = "A single SymPy-style expression in x, without the constant of integration."
ROOTS_FMT = "A bracketed list of all complex roots, e.g. [1, -2]."
EXPR_FMT = "A single SymPy-style expression in x."
VALUE_FMT = "An exact value as a SymPy-style expression, e.g. pi/4 or log(2)/2 (not a decimal)."
POLY_FMT = "A single fully expanded polynomial in x."


def s(e: Any) -> str:
    return str(e)


def nz(rng: random.Random, lo: int, hi: int) -> int:
    """A random non-zero integer in [lo, hi]."""
    while True:
        v = rng.randint(lo, hi)
        if v:
            return v


def task(category: str, difficulty: str, prompt: str, fmt: str, verifier: dict, answer: Any,
         distractors: list[Any]) -> dict:
    return {"kind": "math", "category": category, "difficulty": difficulty, "prompt": prompt,
            "answer_format": fmt, "verifier": verifier, "reference": {"answer": s(answer)},
            "mock": {"correct": s(answer), "distractors": [s(d) for d in distractors]}}


# ---------------------------------------------------------------------------
# Templates: each takes an rng and returns one task dict (or None to retry)
# ---------------------------------------------------------------------------

def antiderivative(difficulty: str, f: Any) -> dict | None:
    F = sympy.integrate(f, x)
    if F.has(sympy.Integral) or F.has(sympy.Piecewise) or F.has(sympy.Ei) or F.has(sympy.erf):
        return None
    return task("antiderivative", difficulty, f"Find an antiderivative of {s(f)} with respect to x.", ANTI_FMT,
                {"type": "sympy_antiderivative", "integrand": s(f), "variable": "x"},
                F, [-F, sympy.diff(f, x), F * 2])


ANTI: dict[str, list[Callable[[random.Random], Any]]] = {
    "easy": [
        lambda r: nz(r, 1, 6) * x ** r.randint(2, 5) + nz(r, -5, 5) * x + r.randint(-5, 5),
        lambda r: nz(r, 1, 5) * sin(r.randint(2, 5) * x),
        lambda r: nz(r, 1, 5) * cos(r.randint(2, 5) * x),
        lambda r: nz(r, 1, 4) * exp(r.choice([-3, -2, 2, 3]) * x),
        lambda r: nz(r, 1, 6) / x + nz(r, 1, 4) * x,
    ],
    "medium": [
        lambda r: x ** r.randint(1, 2) * exp(r.choice([-2, -1, 2, 3]) * x),
        lambda r: x * sin(r.randint(2, 4) * x),
        lambda r: x * cos(r.randint(2, 4) * x),
        lambda r: x ** r.randint(1, 3) * log(x),
        lambda r: x * exp(r.randint(1, 3) * x ** 2),
        lambda r: 1 / (x ** 2 + r.randint(2, 9) ** 2),
        lambda r: sin(r.randint(1, 3) * x) ** 2,
    ],
    "hard": [
        lambda r: _partial_fraction(r),
        lambda r: exp(r.randint(1, 3) * x) * sin(r.randint(1, 3) * x),
        lambda r: x ** 2 * cos(r.randint(1, 3) * x),
        lambda r: log(x) ** 2,
        lambda r: x * atan(x),
        lambda r: 1 / (x ** 2 + 2 * r.randint(1, 4) * x + r.randint(1, 4) ** 2 + r.randint(1, 9)),
        lambda r: sin(x) ** 3,
    ],
}


def _partial_fraction(r: random.Random) -> Any:
    a, b = r.sample([-4, -3, -2, -1, 1, 2, 3, 4], 2)
    return (nz(r, -3, 3) * x + r.randint(-5, 5)) / ((x - a) * (x - b))


def roots(difficulty: str, poly: Any) -> dict | None:
    poly = sympy.expand(poly)
    sols = sympy.solveset(poly, x, domain=sympy.S.Complexes)
    if not isinstance(sols, sympy.FiniteSet) or len(sols) < 2:
        return None
    rs = sorted(sols, key=sympy.default_sort_key)
    return task("roots", difficulty, f"Find all complex roots of {s(poly)} = 0.", ROOTS_FMT,
                {"type": "sympy_roots", "equation": s(poly), "variable": "x"},
                rs, [rs[:-1], [2 * v for v in rs], [v + 1 for v in rs]])


def _quad_irrational(r: random.Random) -> Any:
    while True:
        b, c = r.randint(-6, 6), r.randint(-9, 9)
        d = b * b - 4 * c
        if d > 0 and sympy.sqrt(d).is_irrational:
            return x ** 2 + b * x + c


def _quad_complex(r: random.Random) -> Any:
    while True:
        b, c = r.randint(-6, 6), r.randint(1, 20)
        if b * b - 4 * c < 0:
            return x ** 2 + b * x + c


ROOTS: dict[str, list[Callable[[random.Random], Any]]] = {
    "easy": [
        lambda r: (lambda a, b: (x - a) * (x - b))(*r.sample(range(-9, 10), 2)),
        lambda r: x ** 2 - r.randint(2, 12) ** 2,
        lambda r: x ** 2 + r.randint(1, 10) ** 2,
    ],
    "medium": [
        lambda r: (r.randint(2, 5) * x - nz(r, -7, 7)) * (x - r.randint(-6, 6)),
        _quad_irrational,
        _quad_complex,
        lambda r: x * (x - nz(r, -6, 6)) * (x - nz(r, -6, 6)),
    ],
    "hard": [
        lambda r: (x - nz(r, -5, 5)) * _quad_complex(r),
        lambda r: (x - nz(r, -5, 5)) * _quad_irrational(r),
        lambda r: (lambda a, b: (x ** 2 - a * a) * (x ** 2 - b * b))(*r.sample(range(1, 7), 2)),
        lambda r: (lambda a, b: (x ** 2 + a * a) * (x ** 2 - b * b))(r.randint(1, 5), r.randint(1, 5)),
        lambda r: x ** 3 - r.randint(2, 5) ** 3,
        lambda r: x ** 4 - r.randint(2, 4) ** 4,
    ],
}


def derivative(difficulty: str, f: Any) -> dict | None:
    d = sympy.diff(f, x)
    return task("derivative", difficulty, f"Differentiate {s(f)} with respect to x.", EXPR_FMT,
                {"type": "sympy_equivalent", "expression": s(d)}, d, [d + 1, 2 * d, f])


DERIV: dict[str, list[Callable[[random.Random], Any]]] = {
    "easy": [
        lambda r: nz(r, 1, 7) * x ** r.randint(3, 7) - nz(r, 1, 9) * x ** 2 + r.randint(-9, 9) * x,
        lambda r: nz(r, 1, 5) * sin(r.randint(2, 6) * x),
        lambda r: nz(r, 1, 5) * exp(r.randint(2, 6) * x),
    ],
    "medium": [
        lambda r: x ** r.randint(2, 4) * exp(r.choice([-3, -2, 2, 3]) * x),
        lambda r: sin(r.randint(1, 3) * x ** 2 + r.randint(1, 5)),
        lambda r: (x ** 2 + r.randint(1, 9)) / (x - r.randint(1, 5)),
        lambda r: x * log(r.randint(2, 5) * x),
    ],
    "hard": [
        lambda r: x ** x,
        lambda r: log(sin(r.randint(1, 3) * x)),
        lambda r: sqrt(x ** 2 + r.randint(1, 9)) * exp(-x),
        lambda r: atan(x / r.randint(2, 6)),
        lambda r: exp(x) * cos(r.randint(2, 4) * x) / x,
    ],
}


def definite(difficulty: str, f: Any, a: Any, b: Any) -> dict | None:
    v = sympy.simplify(sympy.integrate(f, (x, a, b)))
    if v == 0 or v.has(sympy.Integral) or not v.is_finite:
        return None
    return task("definite_integral", difficulty,
                f"Compute the definite integral of {s(f)} with respect to x from x = {s(a)} to x = {s(b)}.",
                VALUE_FMT, {"type": "sympy_equivalent", "expression": s(v)}, v, [v + 1, 2 * v, -v])


DEFINITE: dict[str, list[Callable[[random.Random], tuple]]] = {
    "easy": [
        lambda r: (x ** r.randint(2, 6), 0, 1),
        lambda r: (nz(r, 1, 5) * x + r.randint(1, 5), 0, r.randint(2, 4)),
        lambda r: (sin(x), 0, pi),
        lambda r: (exp(x), 0, r.randint(1, 3)),
    ],
    "medium": [
        lambda r: (1 / (1 + x ** 2), 0, 1),
        lambda r: (x * exp(x), 0, 1),
        lambda r: (log(x), 1, sympy.E),
        lambda r: (x / (x ** 2 + 1), 0, r.randint(1, 3)),
        lambda r: (sqrt(x), 0, r.choice([1, 4, 9])),
    ],
    "hard": [
        lambda r: (x * sin(x), 0, pi),
        lambda r: (sin(x) ** 2, 0, pi / 2),
        lambda r: (x ** 2 * exp(-x), 0, 1),
        lambda r: (1 / (x ** 2 + r.randint(2, 5) * x + 6), 0, 1),
        lambda r: (x * log(x), 1, 2),
    ],
}


def limit(difficulty: str, f: Any, point: Any, right: bool = False) -> dict | None:
    v = sympy.limit(f, x, point, "+" if right else "+-")
    if not v.is_finite or v.has(sympy.AccumBounds):
        return None
    where = "infinity" if point == oo else f"{s(point)}" + (" from the right" if right else "")
    return task("limit", difficulty, f"Compute the limit of {s(f)} as x approaches {where}.", VALUE_FMT,
                {"type": "sympy_equivalent", "expression": s(v)}, v, [v + 1, 2 * v if v != 0 else 1, -v if v != 0 else 2])


LIMITS: dict[str, list[Callable[[random.Random], tuple]]] = {
    "easy": [
        lambda r: (sin(r.randint(2, 7) * x) / x, 0),
        lambda r: (lambda a: ((x ** 2 - a * a) / (x - a), a))(r.randint(1, 6)),
        lambda r: ((nz(r, 1, 6) * x ** 2 + r.randint(1, 9)) / (nz(r, 1, 6) * x ** 2 - r.randint(1, 9)), oo),
    ],
    "medium": [
        lambda r: ((exp(r.randint(2, 5) * x) - 1) / x, 0),
        lambda r: ((1 - cos(r.randint(1, 4) * x)) / x ** 2, 0),
        lambda r: (tan(r.randint(1, 5) * x) / sin(r.randint(1, 5) * x), 0),
    ],
    "hard": [
        lambda r: ((1 + Rational(r.randint(1, 4)) / x) ** x, oo),
        lambda r: (lambda a: ((sqrt(x + a * a) - a) / x, 0))(r.randint(1, 4)),
        lambda r: (x * log(x), 0, True),
        lambda r: ((x - sin(x)) / x ** 3, 0),
        lambda r: (x * (sqrt(x ** 2 + r.randint(1, 6)) - x), oo),
    ],
}


def expansion(difficulty: str, e: Any) -> dict | None:
    poly = sympy.expand(e)
    if poly == e:
        return None
    return task("expansion", difficulty, f"Expand {s(e)} into a polynomial.", POLY_FMT,
                {"type": "sympy_equivalent", "expression": s(e), "form": "expanded"},
                poly, [e, poly + 1, poly - x])


EXPAND: dict[str, list[Callable[[random.Random], Any]]] = {
    "easy": [
        lambda r: (x + nz(r, -5, 5)) * (x + nz(r, -5, 5)),
        lambda r: (x + nz(r, -4, 4)) ** 2,
    ],
    "medium": [
        lambda r: (nz(r, 2, 4) * x + nz(r, -5, 5)) ** 3,
        lambda r: (x + nz(r, -3, 3)) * (x ** 2 + nz(r, -4, 4) * x + nz(r, -5, 5)),
    ],
    "hard": [
        lambda r: (x ** 2 + nz(r, -3, 3) * x + nz(r, -3, 3)) ** 2 * (x - nz(r, -3, 3)),
        lambda r: (nz(r, 1, 3) * x - nz(r, 1, 3)) ** 5,
    ],
}


# ---------------------------------------------------------------------------

PLAN = [  # category, builder, templates, tasks per difficulty
    ("antiderivative", antiderivative, ANTI, 10, False),
    ("roots", roots, ROOTS, 10, False),
    ("derivative", derivative, DERIV, 7, False),
    ("definite_integral", definite, DEFINITE, 5, True),
    ("limit", limit, LIMITS, 5, True),
    ("expansion", expansion, EXPAND, 3, False),
]


def generate() -> Iterator[dict]:
    rng = random.Random(SEED)
    for category, build, templates, per_level, unpack in PLAN:
        for difficulty in ("easy", "medium", "hard"):
            made: list[dict] = []
            seen: set[str] = set()
            attempts = 0
            while len(made) < per_level:
                attempts += 1
                if attempts > 500:
                    raise RuntimeError(f"cannot make enough {difficulty} {category} tasks")
                tpl = templates[difficulty][attempts % len(templates[difficulty])]
                args = tpl(rng)
                t = build(difficulty, *args) if unpack else build(difficulty, args)
                if t is None or t["prompt"] in seen or not valid(t):
                    continue
                seen.add(t["prompt"])
                made.append(t)
            yield from made


def valid(t: dict) -> bool:
    """Reference passes its verifier, every distractor fails, everything parses safely."""
    v = t["verifier"]
    try:
        for text in [t["reference"]["answer"], *t["mock"]["distractors"],
                     *(v[k] for k in ("integrand", "equation", "expression") if k in v)]:
            safe_parse(text)
    except Exception:
        return False
    task_obj = Task.from_dict({"task_id": "probe", **t})
    if check(task_obj, t["reference"]["answer"], allow_code_execution=False).outcome != "passed":
        return False
    if len(set(t["mock"]["distractors"])) != len(t["mock"]["distractors"]):
        return False
    return all(check(task_obj, d, allow_code_execution=False).outcome == "failed" for d in t["mock"]["distractors"])


def main() -> int:
    tasks = list(generate())
    print("// DGI maths benchmark: generated by benchmarks/generate_math.py "
          f"(seed {SEED}); do not edit by hand.")
    print("// Every reference answer passes its own verifier and every mock distractor fails it.")
    counters: dict[str, int] = {}
    for t in tasks:
        counters[t["category"]] = counters.get(t["category"], 0) + 1
        out = {"task_id": f"{t['category']}-{counters[t['category']]:03d}", **t}
        print(json.dumps(out, ensure_ascii=False))
    print(f"{len(tasks)} tasks", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

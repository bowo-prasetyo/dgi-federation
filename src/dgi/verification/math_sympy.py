"""Symbolic-computation verification adapter (spec §4.5: mathematics).

SymPy's parser evaluates Python, so model output is **never** passed to it
unchecked. Candidate expressions must use a small character set and only
allow-listed identifiers before they reach the parser.
"""

from __future__ import annotations

import re

import sympy
from sympy.parsing.sympy_parser import (
    convert_xor,
    implicit_multiplication_application,
    parse_expr,
    standard_transformations,
)

from .base import CheckResult

MAX_LEN = 400
_ALLOWED_CHARS = re.compile(r"^[0-9A-Za-z_+\-*/^().,\[\] ]*$")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
_FUNCTIONS = {
    "sin": sympy.sin, "cos": sympy.cos, "tan": sympy.tan, "exp": sympy.exp, "log": sympy.log,
    "ln": sympy.log, "sqrt": sympy.sqrt, "asin": sympy.asin, "acos": sympy.acos, "atan": sympy.atan,
    "sinh": sympy.sinh, "cosh": sympy.cosh, "tanh": sympy.tanh, "Abs": sympy.Abs, "abs": sympy.Abs,
}
_CONSTANTS = {"pi": sympy.pi, "E": sympy.E, "I": sympy.I, "oo": sympy.oo}
_SYMBOLS = {name: sympy.Symbol(name) for name in ("x", "y", "z", "t", "n", "a", "b", "c", "C")}
_NAMESPACE = {**_FUNCTIONS, **_CONSTANTS, **_SYMBOLS}
_TRANSFORMS = standard_transformations + (implicit_multiplication_application, convert_xor)


class UnsafeExpression(ValueError):
    pass


def safe_parse(text: str):
    """Parse a math expression or a bracketed list of expressions, safely."""
    text = text.strip()
    if text.startswith("$") and text.endswith("$"):
        text = text.strip("$").strip()
    if len(text) > MAX_LEN:
        raise UnsafeExpression("expression too long")
    if not _ALLOWED_CHARS.match(text):
        raise UnsafeExpression("expression contains disallowed characters")
    if "__" in text:
        raise UnsafeExpression("double underscore not allowed")
    for ident in _IDENT.findall(text):
        if ident not in _NAMESPACE:
            raise UnsafeExpression(f"identifier {ident!r} not allowed")
    try:
        return parse_expr(text, local_dict=dict(_NAMESPACE), global_dict={"__builtins__": {}, **_sympy_core()},
                          transformations=_TRANSFORMS, evaluate=True)
    except Exception as e:  # SymPy raises many exception types on malformed input
        raise UnsafeExpression(f"could not parse: {e}") from e


def _sympy_core() -> dict:
    # Names the SymPy parser itself emits during transformation.
    return {"Integer": sympy.Integer, "Float": sympy.Float, "Rational": sympy.Rational, "Symbol": sympy.Symbol}


def _is_zero(expr) -> bool:
    try:
        return sympy.simplify(expr) == 0
    except Exception:
        return False


def _as_list(value) -> list:
    if isinstance(value, (list, tuple, sympy.Tuple)):
        return list(value)
    return [value]


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

def check_antiderivative(answer: str, integrand: str, variable: str = "x") -> CheckResult:
    method = "sympy:differentiate-and-compare"
    try:
        f, F = safe_parse(integrand), safe_parse(answer)
    except UnsafeExpression as e:
        return CheckResult("failed", method, f"unparseable answer: {e}", complete=True)
    x = _SYMBOLS.get(variable) or sympy.Symbol(variable)
    ok = _is_zero(sympy.diff(F, x) - f)
    return CheckResult("passed" if ok else "failed", method,
                       "d/dx(answer) equals integrand" if ok else "d/dx(answer) differs from integrand", complete=True)


def check_roots(answer: str, equation: str, variable: str = "x") -> CheckResult:
    """Every candidate must satisfy ``equation = 0`` and the set must be complete (over C)."""
    method = "sympy:substitute-and-solveset"
    try:
        expr = safe_parse(equation)
        candidates = _as_list(safe_parse(answer))
    except UnsafeExpression as e:
        return CheckResult("failed", method, f"unparseable answer: {e}", complete=True)
    x = _SYMBOLS.get(variable) or sympy.Symbol(variable)
    for c in candidates:
        if not _is_zero(expr.subs(x, c)):
            return CheckResult("failed", method, f"{c} is not a root", complete=True)
    true_roots = sympy.solveset(expr, x, domain=sympy.S.Complexes)
    if not isinstance(true_roots, sympy.FiniteSet):
        return CheckResult("error", method, "root set is not finite; completeness cannot be checked")
    cand_set = sympy.FiniteSet(*[sympy.nsimplify(c) for c in candidates])
    missing = [r for r in true_roots if not any(_is_zero(r - c) for c in cand_set)]
    if missing:
        return CheckResult("failed", method, f"missing roots: {missing}", complete=True)
    return CheckResult("passed", method, "all candidates are roots and the set is complete", complete=True)


def check_equivalent(answer: str, expression: str) -> CheckResult:
    method = "sympy:symbolic-equivalence"
    try:
        a, e = safe_parse(answer), safe_parse(expression)
    except UnsafeExpression as err:
        return CheckResult("failed", method, f"unparseable answer: {err}", complete=True)
    ok = _is_zero(a - e)
    return CheckResult("passed" if ok else "failed", method,
                       "answer is symbolically equivalent" if ok else "answer is not equivalent", complete=True)


# ---------------------------------------------------------------------------
# Equivalence between two candidate answers (used for agreement, not truth)
# ---------------------------------------------------------------------------

def answers_equivalent(a: str, b: str, *, up_to_constant: bool = False, as_set: bool = False, variable: str = "x") -> bool | None:
    try:
        ea, eb = safe_parse(a), safe_parse(b)
    except UnsafeExpression:
        return None
    if as_set:
        la, lb = _as_list(ea), _as_list(eb)
        return all(any(_is_zero(p - q) for q in lb) for p in la) and all(any(_is_zero(p - q) for p in la) for q in lb)
    diff = ea - eb
    if up_to_constant:
        x = _SYMBOLS.get(variable) or sympy.Symbol(variable)
        return _is_zero(sympy.diff(diff, x))
    return _is_zero(diff)

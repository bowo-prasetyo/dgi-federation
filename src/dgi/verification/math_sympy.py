"""Symbolic-computation verification adapter (spec §4.5: mathematics).

SymPy's parser evaluates Python, so model output is **never** passed to it
unchecked. Candidate expressions must use a small character set and only
allow-listed identifiers before they reach the parser.

Models write the same mathematics in several notations (``7i``, ``i√43``,
``\\frac{1}{2}``, ``["5i", "-5i"]``). :func:`normalize_notation` rewrites
those into SymPy syntax first, so a correct answer is not failed for how it
is written. It only rewrites text: its output still has to pass the same
character and identifier allow-lists, so it cannot widen what reaches the
parser.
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
    # Common alternative spellings, so a correct answer is not failed for notation.
    "arcsin": sympy.asin, "arccos": sympy.acos, "arctan": sympy.atan,
    # Used by integer-condition checks; harmless in an answer.
    "Mod": sympy.Mod, "factorial": sympy.factorial,
}
_CONSTANTS = {
    "pi": sympy.pi, "E": sympy.E, "I": sympy.I, "oo": sympy.oo,
    # Conventional spellings: i for the imaginary unit, e for Euler's number.
    # Neither is a variable in any task, and both used to be rejected outright.
    "i": sympy.I, "e": sympy.E,
}
_SYMBOLS = {name: sympy.Symbol(name) for name in ("x", "y", "z", "t", "n", "a", "b", "c", "C")}
_NAMESPACE = {**_FUNCTIONS, **_CONSTANTS, **_SYMBOLS}
# convert_xor first, so "sin^2(x)" is read as sin(x)**2 by function exponentiation.
_TRANSFORMS = standard_transformations + (convert_xor, implicit_multiplication_application)


class UnsafeExpression(ValueError):
    pass


# ---------------------------------------------------------------------------
# Notation
# ---------------------------------------------------------------------------

_LATEX_NAMES = ("arcsin", "arccos", "arctan", "sinh", "cosh", "tanh", "sin", "cos", "tan", "exp", "log",
                "ln", "sqrt", "pi", "infty")
_LATEX_NAME = re.compile(r"\\(" + "|".join(_LATEX_NAMES) + r")(?![A-Za-z])")
_LATEX_DROP = (r"\left", r"\right", r"\,", r"\;", r"\!")
_UNICODE = {"π": "pi", "·": "*", "×": "*", "−": "-", "∞": "oo", "²": "**2", "³": "**3"}
_MAX_LATEX_DEPTH = 20


def _brace_group(s: str, i: int) -> tuple[str, int]:
    """The text inside the {...} group that opens at s[i], and the index after it."""
    if s[i:i + 1] != "{":
        raise UnsafeExpression("malformed LaTeX: expected '{'")
    depth = 0
    for j in range(i, len(s)):
        if s[j] == "{":
            depth += 1
        elif s[j] == "}":
            depth -= 1
            if depth == 0:
                return s[i + 1:j], j + 1
    raise UnsafeExpression("malformed LaTeX: unbalanced braces")


def _from_latex(s: str, depth: int = 0) -> str:
    """Rewrite the small part of LaTeX that final answers use: fractions, roots, names."""
    if depth > _MAX_LATEX_DEPTH:
        raise UnsafeExpression("LaTeX nested too deeply")
    out: list[str] = []
    i = 0
    while i < len(s):
        if s.startswith(r"\frac", i) or s.startswith(r"\dfrac", i):
            i += 5 if s.startswith(r"\frac", i) else 6
            num, i = _brace_group(s, i)
            den, i = _brace_group(s, i)
            out.append(f"(({_from_latex(num, depth + 1)})/({_from_latex(den, depth + 1)}))")
        elif s.startswith(r"\sqrt", i) and s[i + 5:i + 6] == "{":
            arg, i = _brace_group(s, i + 5)
            out.append(f"sqrt({_from_latex(arg, depth + 1)})")
        elif s.startswith(r"\cdot", i) or s.startswith(r"\times", i):
            out.append("*")
            i += 5 if s.startswith(r"\cdot", i) else 6
        elif m := _LATEX_NAME.match(s, i):
            out.append("oo" if m.group(1) == "infty" else m.group(1))
            i = m.end()
        else:
            out.append(s[i])  # anything else is left for the allow-lists to judge
            i += 1
    return "".join(out)


def normalize_notation(text: str) -> str:
    """Rewrite common ways of writing an answer into the syntax the parser reads.

    Examples: ``7i`` → imaginary 7 (via the ``i`` constant), ``i√43`` →
    ``i*sqrt(43)``, ``\\frac{1}{2}\\arctan(x)`` → ``((1)/(2))arctan(x)``,
    ``["5i", "-5i"]`` → ``[5i, -5i]``, ``e^{-x}`` → ``e^(-x)``. Nothing is
    evaluated here; the result is checked by :func:`safe_parse` as usual.
    """
    t = text.strip()
    if len(t) > 2 and t[0] == "$" and t[-1] == "$":
        t = t.strip("$").strip()
    for a, b in _UNICODE.items():
        t = t.replace(a, b)
    t = t.replace('"', "").replace("'", "")  # list items written as strings
    if "\\" in t:
        for token in _LATEX_DROP:
            t = t.replace(token, "")
        t = _from_latex(t)
    t = t.replace("{", "(").replace("}", ")")
    t = re.sub(r"(?<=[\w)])\s*√", "*√", t)                       # i√47 -> i*√47
    t = re.sub(r"√\s*(\d+(?:\.\d+)?|[A-Za-z_]\w*)", r"sqrt(\1)", t)  # √47 -> sqrt(47)
    t = re.sub(r"√\s*\(", "sqrt(", t)                              # √(x+1) -> sqrt(x+1)
    return t


def safe_parse(text: str):
    """Parse a math expression or a bracketed list of expressions, safely."""
    text = prepare(text)
    try:
        return parse_expr(text, local_dict=dict(_NAMESPACE), global_dict={"__builtins__": {}, **_sympy_core()},
                          transformations=_TRANSFORMS, evaluate=True)
    except Exception as e:  # SymPy raises many exception types on malformed input
        raise UnsafeExpression(f"could not parse: {e}") from e


def prepare(text: str) -> str:
    """The text :func:`safe_parse` hands to the parser: the notation rewritten, and every
    allow-list passed. Raises :class:`UnsafeExpression` where ``safe_parse`` refuses before
    parsing. The bounded comparison (:mod:`dgi.verification.bounded`) starts from it too."""
    if len(text) > MAX_LEN:
        raise UnsafeExpression("expression too long")
    text = normalize_notation(text)
    if len(text) > 2 * MAX_LEN:  # rewriting can lengthen an answer a little, never a lot
        raise UnsafeExpression("expression too long")
    if not _ALLOWED_CHARS.match(text):
        raise UnsafeExpression("expression contains disallowed characters")
    if "__" in text:
        raise UnsafeExpression("double underscore not allowed")
    for ident in _IDENT.findall(text):
        if ident not in _NAMESPACE:
            raise UnsafeExpression(f"identifier {ident!r} not allowed")
    return text


def _sympy_core() -> dict:
    # Names the SymPy parser itself emits during transformation.
    return {"Integer": sympy.Integer, "Float": sympy.Float, "Rational": sympy.Rational, "Symbol": sympy.Symbol}


def _is_zero(expr) -> bool:
    try:
        return sympy.simplify(expr) == 0
    except Exception:
        return False


def _drop_log_abs(expr):
    """Rewrite log(|u|) as log(u).

    Both have derivative u'/u, so for antiderivatives they are interchangeable.
    SymPy treats symbols as complex and cannot simplify d/dx log(|u|) on its
    own, which would fail the common and correct answer ``log(abs(x))``.
    """
    return expr.replace(lambda e: isinstance(e, sympy.log) and isinstance(e.args[0], sympy.Abs),
                        lambda e: sympy.log(e.args[0].args[0]))


FORMS = ("expanded",)


def has_form(expr, form: str) -> bool:
    """Whether a parsed answer is written in the requested form.

    ``expanded``: no products of sums or powers of sums left (so restating
    the question, e.g. ``(x + 1)**3`` for "expand (x + 1)**3", does not pass).
    """
    if not isinstance(expr, sympy.Expr):
        return False
    if form == "expanded":
        return sympy.expand(expr) == expr
    raise ValueError(f"unknown form {form!r}")


def _flatten(value) -> list:
    """The values in a possibly nested list. Models sometimes wrap a list in
    another one (``[[2, -3]]``) or write a tuple inside it; that is notation."""
    if isinstance(value, (list, tuple, sympy.Tuple)):
        return [v for item in value for v in _flatten(item)]
    return [value]


def _value(v):
    if not isinstance(v, sympy.Expr):
        raise UnsafeExpression(f"{v} is not a mathematical value")
    return v


def _as_list(value) -> list:
    """The answer as a list of values; nested lists are flattened."""
    return [_value(v) for v in _flatten(value)]


def _scalar(value):
    """The answer as one value. A one-element list (``[x**2]``) is read as its
    element; a list of several values is not one answer."""
    values = _flatten(value)
    if len(values) != 1:
        raise UnsafeExpression(f"expected a single expression, got a list of {len(values)}")
    return _value(values[0])


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

def check_antiderivative(answer: str, integrand: str, variable: str = "x") -> CheckResult:
    method = "sympy:differentiate-and-compare"
    try:
        f, F = safe_parse(integrand), _scalar(safe_parse(answer))
    except UnsafeExpression as e:
        return CheckResult("failed", method, f"unparseable answer: {e}", complete=True)
    x = _SYMBOLS.get(variable) or sympy.Symbol(variable)
    ok = _is_zero(sympy.diff(_drop_log_abs(F), x) - f)
    return CheckResult("passed" if ok else "failed", method,
                       "d/dx(answer) equals integrand" if ok else "d/dx(answer) differs from integrand", complete=True)


def check_roots(answer: str, equation: str, variable: str = "x", *, complete: bool = True,
                domain: str = "complex") -> CheckResult:
    """Every candidate must satisfy ``equation = 0``.

    With ``complete`` (the default) the set must also contain every root, so the
    check decides correctness. With ``complete=False`` it only confirms that each
    listed value is a root: a list that misses roots still passes. That is a
    deliberately *partial* check, the kind many real verifiers are, used by the
    hard benchmark to measure what happens when "verified" and "correct" differ.
    ``domain="real"`` asks for the real roots only.
    """
    method = "sympy:substitute-and-solveset" if complete else "sympy:substitute-only"
    try:
        expr = safe_parse(equation)
        candidates = _as_list(safe_parse(answer))
    except UnsafeExpression as e:
        return CheckResult("failed", method, f"unparseable answer: {e}", complete=complete)
    x = _SYMBOLS.get(variable) or sympy.Symbol(variable)
    if not candidates:
        return CheckResult("failed", method, "no roots given", complete=complete)
    for c in candidates:
        if not _is_zero(expr.subs(x, c)):
            return CheckResult("failed", method, f"{c} is not a root", complete=complete)
        if domain == "real" and not _is_zero(sympy.im(c)):
            return CheckResult("failed", method, f"{c} is not real", complete=complete)
    if not complete:
        return CheckResult("passed", method, "every candidate is a root (completeness not checked)", complete=False)
    space = sympy.S.Reals if domain == "real" else sympy.S.Complexes
    true_roots = sympy.solveset(expr, x, domain=space)
    if not isinstance(true_roots, sympy.FiniteSet):
        return CheckResult("error", method, "root set is not finite; completeness cannot be checked")
    cand_set = sympy.FiniteSet(*[sympy.nsimplify(c) for c in candidates])
    missing = [r for r in true_roots if not any(_is_zero(r - c) for c in cand_set)]
    if missing:
        return CheckResult("failed", method, f"missing roots: {missing}", complete=True)
    return CheckResult("passed", method, "all candidates are roots and the set is complete", complete=True)


_POSITIVE_INTEGER = re.compile(r"^\s*\+?([0-9]{1,12})\s*$")


def check_integer_condition(answer: str, conditions: list[str], variable: str = "n",
                            upper_bound: int = 10**6) -> CheckResult:
    """The answer must be a positive integer for which every condition expression is 0.

    For a question such as "the smallest positive n with ...", this confirms
    the property but **not** minimality, so it is a partial check: a larger n
    with the same property also passes. Answers must be plain digits within
    ``upper_bound``, so a model cannot make the check evaluate a huge number.
    """
    method = "sympy:integer-conditions"
    m = _POSITIVE_INTEGER.match(str(answer).strip().strip("$"))
    if not m:
        return CheckResult("failed", method, "answer is not a positive integer")
    value = int(m.group(1))
    if not 0 < value <= upper_bound:
        return CheckResult("failed", method, f"answer is outside 1..{upper_bound}")
    n = _SYMBOLS.get(variable) or sympy.Symbol(variable)
    for cond in conditions:
        if sympy.simplify(safe_parse(cond).subs(n, value)) != 0:
            return CheckResult("failed", method, f"condition {cond} is not 0 for {variable} = {value}")
    return CheckResult("passed", method, "every condition holds (minimality not checked)", complete=False)


def check_equivalent(answer: str, expression: str, form: str | None = None) -> CheckResult:
    method = "sympy:symbolic-equivalence"
    try:
        a, e = _scalar(safe_parse(answer)), safe_parse(expression)
    except UnsafeExpression as err:
        return CheckResult("failed", method, f"unparseable answer: {err}", complete=True)
    if form and not has_form(a, form):
        return CheckResult("failed", method, f"answer is not in {form} form", complete=True)
    ok = _is_zero(a - e)
    return CheckResult("passed" if ok else "failed", method,
                       "answer is symbolically equivalent" if ok else "answer is not equivalent", complete=True)


# ---------------------------------------------------------------------------
# Equivalence between two candidate answers (used for agreement, not truth)
# ---------------------------------------------------------------------------

def answers_equivalent(a: str, b: str, *, up_to_constant: bool = False, as_set: bool = False, variable: str = "x") -> bool | None:
    try:
        ea, eb = safe_parse(a), safe_parse(b)
        if as_set:
            la, lb = _as_list(ea), _as_list(eb)
        else:
            ea, eb = _scalar(ea), _scalar(eb)
    except UnsafeExpression:
        return None
    if as_set:
        return all(any(_is_zero(p - q) for q in lb) for p in la) and all(any(_is_zero(p - q) for p in la) for q in lb)
    if up_to_constant:
        ea, eb = _drop_log_abs(ea), _drop_log_abs(eb)
    diff = ea - eb
    if up_to_constant:
        x = _SYMBOLS.get(variable) or sympy.Symbol(variable)
        return _is_zero(sympy.diff(diff, x))
    return _is_zero(diff)

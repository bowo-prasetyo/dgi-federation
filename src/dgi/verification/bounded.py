"""The bounded comparison the state machine runs (ADR 0007 §7.3, §11.5, §11.5.1).

Today's checks (:func:`dgi.verification.check`) call sympy's parser, which evaluates while it
parses, and ``simplify`` and ``solveset``, none of which has a bound on its running time. Inside
consensus every validator must reach the same result in bounded work, so the state machine runs
this instead:

* **Input limits before parsing.** The text passes the same notation rewriting and allow-lists as
  :func:`~dgi.verification.math_sympy.safe_parse` (:func:`~dgi.verification.math_sympy.prepare`).
  Its own parser builds a tree and evaluates nothing; integer literals above
  ``MAX_LITERAL_DIGITS`` digits, exponents above ``MAX_EXPONENT``, trees above ``MAX_NODES``
  nodes or nested deeper than ``MAX_DEPTH`` stop the comparison.
* **No call without a bound.** It calls no sympy function at all.
* **A step counter.** Each multiplication is charged the product of its operands' bit lengths,
  each addition or comparison their sum (§11.5.1 item 7). At ``STEP_LIMIT`` it stops, at the same
  step on every validator.
* **Exact arithmetic.** Values are pairs of integers, an unreduced numerator and denominator, with
  no floating point and no gcd. Values without variables are compared exactly; expressions with
  variables by the identity test of §11.5.1, which needs a beacon round.

What it covers is §11.5.1 item 1: integer literals, the variables of ``safe_parse``, ``+``, ``-``,
``*``, ``/``, and integer literal exponents. Anything else, and anything it stops on, is **not
covered**: :func:`recompute` returns None and the check falls back to checker attestations
(§11.5 item 2). Where it does cover a check it returns exactly what today's check returns
(outcome, method, detail, completeness), so a recomputed outcome is the outcome the runner records.
It reads nothing ambiguous: an implicit product (``2x``), a decimal, a list or a function is not
covered, rather than read in a way that might differ from sympy's.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

from .base import CheckResult
from .math_sympy import _SYMBOLS, UnsafeExpression, prepare

MAX_LITERAL_DIGITS = 40
MAX_EXPONENT = 64
MAX_NODES = 512
MAX_DEPTH = 64
MAX_DEGREE = 2 ** 10  # D above this is not covered (§11.5.1 item 2)
STEP_LIMIT = 10 ** 8  # bit operations, as §11.5.1 item 7 charges them
AGREE_STEP_LIMIT = 10 ** 7  # for whether two answers agree: an operation asks up to three times (§47)
MAX_ROOTS = 32  # the values in one answer whose agreement is worked out
POINTS = 2  # t (§11.5.1 item 3)
DOMAIN_BITS = 64  # |S| = 2^64
IDENTITY_TEST_DOMAIN = "dgi-identity-test-v2"
VARIABLES = tuple(_SYMBOLS)  # x y z t n a b c C: k <= 9

EXACT = "exact"
IDENTITY_TEST = "identity_test"


class NotCovered(Exception):
    """The comparison does not cover this input, or stopped on it: the check is attested."""


class NeedsBeacon(NotCovered):
    """The comparison has variables, so it needs the identity test, and no beacon round was given."""


class Exhausted(NotCovered):
    """The step counter reached its limit. ``steps`` is the count when it stopped."""

    def __init__(self, steps: int) -> None:
        super().__init__(f"stopped at step {steps} of {STEP_LIMIT}")
        self.steps = steps


class Bad(NotCovered):
    """A division or negative power met a zero value: the point is bad (§11.5.1 item 4)."""


# ---------------------------------------------------------------------------
# Parsing: a tree, nothing evaluated
# ---------------------------------------------------------------------------

_TOKEN = re.compile(r"\s*(?:(?P<int>[0-9]+)|(?P<name>[A-Za-z_][A-Za-z_0-9]*)|(?P<op>\*\*|[-+*/^()])|(?P<other>\S))")

# Nodes: ("int", n) | ("var", name) | ("neg", a) | ("add"|"sub"|"mul"|"div", a, b) | ("pow", a, m)
Node = tuple


def _tokens(text: str) -> list[tuple[str, str]]:
    out = []
    pos = 0
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if m is None:  # only trailing whitespace is left
            break
        pos = m.end()
        kind = m.lastgroup
        value = m.group(kind)
        if kind == "other":
            raise NotCovered(f"{value!r} is not covered")
        if kind == "op" and value == "^":
            value = "**"  # convert_xor, as safe_parse reads it
        out.append((kind, value))
    return out


class _Parser:
    """Python's grammar for these tokens, which is how sympy's parser reads them:
    ``expr := term (('+'|'-') term)*``, ``term := factor (('*'|'/') factor)*``,
    ``factor := ('+'|'-') factor | power``, ``power := atom ['**' factor]``,
    ``atom := INT | VAR | '(' expr ')'``. Two atoms side by side (an implicit product) are not covered."""

    def __init__(self, tokens: list[tuple[str, str]]) -> None:
        self.tokens, self.i, self.nodes = tokens, 0, 0

    def peek(self) -> tuple[str, str] | None:
        return self.tokens[self.i] if self.i < len(self.tokens) else None

    def take(self, value: str) -> bool:
        t = self.peek()
        if t is not None and t[0] == "op" and t[1] == value:
            self.i += 1
            return True
        return False

    def node(self, *parts: Any) -> Node:
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise NotCovered(f"more than {MAX_NODES} nodes")
        return tuple(parts)

    def parse(self) -> Node:
        tree = self.expr(0)
        if self.peek() is not None:
            raise NotCovered("not covered: an implicit product, or text after the expression")
        return tree

    def expr(self, depth: int) -> Node:
        if depth > MAX_DEPTH:
            raise NotCovered(f"nested deeper than {MAX_DEPTH}")
        a = self.term(depth)
        while True:
            if self.take("+"):
                a = self.node("add", a, self.term(depth))
            elif self.take("-"):
                a = self.node("sub", a, self.term(depth))
            else:
                return a

    def term(self, depth: int) -> Node:
        a = self.factor(depth)
        while True:
            if self.take("*"):
                a = self.node("mul", a, self.factor(depth))
            elif self.take("/"):
                a = self.node("div", a, self.factor(depth))
            else:
                return a

    def factor(self, depth: int) -> Node:
        if depth > MAX_DEPTH:
            raise NotCovered(f"nested deeper than {MAX_DEPTH}")
        if self.take("+"):
            return self.factor(depth + 1)
        if self.take("-"):
            return self.node("neg", self.factor(depth + 1))
        return self.power(depth)

    def power(self, depth: int) -> Node:
        base = self.atom(depth)
        if not self.take("**"):
            return base
        exponent = self.factor(depth + 1)
        m = _literal_exponent(exponent)
        return self.node("pow", base, m)

    def atom(self, depth: int) -> Node:
        t = self.peek()
        if t is None:
            raise NotCovered("the expression ends early")
        self.i += 1
        kind, value = t
        if kind == "int":
            if len(value) > MAX_LITERAL_DIGITS or (len(value) > 1 and value[0] == "0"):
                raise NotCovered("an integer literal too long, or written with a leading zero")
            return self.node("int", int(value))
        if kind == "name":
            if value not in VARIABLES:
                raise NotCovered(f"{value!r} is a function or a constant: not covered")
            return self.node("var", value)
        if value == "(":
            inner = self.expr(depth + 1)
            if not self.take(")"):
                raise NotCovered("unbalanced parentheses")
            return inner
        raise NotCovered(f"{value!r} where a value was expected")


def _literal_exponent(node: Node) -> int:
    """An exponent must be an integer literal, with or without a sign, |m| <= MAX_EXPONENT."""
    sign = 1
    while node[0] == "neg":
        sign, node = -sign, node[1]
    if node[0] != "int" or node[1] > MAX_EXPONENT:
        raise NotCovered("an exponent that is not an integer literal of at most 64: not covered")
    return sign * node[1]


def parse(text: str) -> Node:
    """The tree of ``text``. Raises :class:`UnsafeExpression` where ``safe_parse`` refuses the text
    before parsing (so today's check fails it), and :class:`NotCovered` where this parser does not
    cover it (so the check is attested)."""
    return _Parser(_tokens(prepare(text))).parse()


def variables(node: Node) -> set[str]:
    if node[0] == "var":
        return {node[1]}
    if node[0] == "int":
        return set()
    if node[0] == "pow":
        return variables(node[1])
    return set().union(*(variables(c) for c in node[1:]))


def degree(node: Node) -> tuple[int, int]:
    """(n, d): bounds on the total degree of the numerator and the denominator, written as a
    fraction of polynomials without cancelling anything (§11.5.1 item 2)."""
    kind = node[0]
    if kind == "int":
        return 0, 0
    if kind == "var":
        return 1, 0
    if kind == "neg":
        return degree(node[1])
    if kind == "pow":
        n, d = degree(node[1])
        m = node[2]
        return (m * n, m * d) if m >= 0 else (-m * d, -m * n)
    (na, da), (nb, db) = degree(node[1]), degree(node[2])
    if kind in ("add", "sub"):
        return max(na + db, nb + da), da + db
    if kind == "mul":
        return na + nb, da + db
    return na + db, da + nb  # div


def degree_bound(f: Node, g: Node) -> int:
    """D, the bound on the total degree of P = N_f D_g - N_g D_f."""
    (nf, df), (ng, dg) = degree(f), degree(g)
    return max(nf + dg, ng + df)


# ---------------------------------------------------------------------------
# Exact evaluation, with a step counter
# ---------------------------------------------------------------------------

class Steps:
    """Counts work as §11.5.1 item 7 charges it, and stops before a charge would pass the limit."""

    def __init__(self, limit: int = STEP_LIMIT) -> None:
        self.limit, self.count = limit, 0

    def charge(self, n: int) -> None:
        if self.count + n > self.limit:
            raise Exhausted(self.count)
        self.count += n

    def mul(self, a: int, b: int) -> int:
        self.charge(max(1, a.bit_length()) * max(1, b.bit_length()))
        return a * b

    def add(self, a: int, b: int) -> int:
        self.charge(max(1, a.bit_length() + b.bit_length()))
        return a + b

    def equal(self, a: int, b: int) -> bool:
        self.charge(max(1, a.bit_length() + b.bit_length()))
        return a == b

    def power(self, a: int, m: int) -> int:
        result, base = 1, a
        while m:
            if m & 1:
                result = self.mul(result, base)
            m >>= 1
            if m:
                base = self.mul(base, base)
        return result


def evaluate(node: Node, point: dict[str, int], steps: Steps) -> tuple[int, int]:
    """The value of ``node`` at ``point`` as an unreduced (numerator, denominator). Raises
    :class:`Bad` if a division or a negative power meets a zero value."""
    kind = node[0]
    if kind == "int":
        return node[1], 1
    if kind == "var":
        return point[node[1]], 1
    if kind == "neg":
        n, d = evaluate(node[1], point, steps)
        return -n, d
    if kind == "pow":
        n, d = evaluate(node[1], point, steps)
        m = node[2]
        if m < 0:
            if n == 0:
                raise Bad("a negative power of zero")
            n, d, m = d, n, -m
        return steps.power(n, m), steps.power(d, m)
    a, b = evaluate(node[1], point, steps), evaluate(node[2], point, steps)
    if kind in ("add", "sub"):
        right = steps.mul(b[0], a[1])
        return steps.add(steps.mul(a[0], b[1]), right if kind == "add" else -right), steps.mul(a[1], b[1])
    if kind == "mul":
        return steps.mul(a[0], b[0]), steps.mul(a[1], b[1])
    if b[0] == 0:  # div
        raise Bad("a division by zero")
    return steps.mul(a[0], b[1]), steps.mul(a[1], b[0])


def same_value(a: tuple[int, int], b: tuple[int, int], steps: Steps) -> bool:
    return steps.equal(steps.mul(a[0], b[1]), steps.mul(b[0], a[1]))


# ---------------------------------------------------------------------------
# The identity test (§11.5.1)
# ---------------------------------------------------------------------------

def _field(value: str) -> bytes:
    raw = value.encode("utf-8")
    return len(raw).to_bytes(8, "big") + raw


def coordinate(network_id: str, workflow_id: str, round_value: str, j: int, variable: str,
               domain_bits: int = DOMAIN_BITS) -> int:
    """Coordinate ``variable`` of point ``j``: the first ``domain_bits`` bits of SHA-256 over the
    length-prefixed fields (§11.5.1 item 3). The salt is not among them (Revision 2)."""
    digest = hashlib.sha256(b"".join(_field(v) for v in (IDENTITY_TEST_DOMAIN, network_id, workflow_id,
                                                            round_value, str(j), variable))).digest()
    return int.from_bytes(digest, "big") >> (256 - domain_bits)


@dataclass(frozen=True)
class Beacon:
    """The beacon round r* an identity test draws its points from (§11.5.1 item 3)."""

    network_id: str
    workflow_id: str
    round_value: str
    domain_bits: int = DOMAIN_BITS


@dataclass(frozen=True)
class Comparison:
    """``equal``: whether f and g are the same rational function. ``method``: ``exact`` (no error
    possible) or ``identity_test`` (equal, with log2 eps = points * (log2 D - domain_bits))."""

    equal: bool
    method: str
    degree_bound: int = 0
    points: int = 0
    domain_bits: int = DOMAIN_BITS
    steps: int = 0


def compare(f: Node, g: Node, *, beacon: Beacon | None, points: int = POINTS,
            steps: Steps | None = None) -> Comparison:
    """Whether f and g are the same rational function. Raises :class:`NotCovered` where the
    comparison does not decide: a bad point, D above ``MAX_DEGREE``, the step limit, or variables
    with no beacon round to draw points from (§11.5.1 item 9)."""
    steps = steps or Steps()
    names = sorted(variables(f) | variables(g))
    if not names:  # k = 0: plain exact rational arithmetic (§11.5.1 item 5)
        equal = same_value(evaluate(f, {}, steps), evaluate(g, {}, steps), steps)
        return Comparison(equal, EXACT, steps=steps.count)
    D = degree_bound(f, g)
    if D > MAX_DEGREE:
        raise NotCovered(f"degree bound {D} above {MAX_DEGREE}")
    if beacon is None:
        raise NeedsBeacon("expressions with variables need the identity test, which needs a beacon round")
    values = []
    for j in range(points):  # every point first: a bad one means no decision, never a replacement
        point = {v: coordinate(beacon.network_id, beacon.workflow_id, beacon.round_value, j, v, beacon.domain_bits)
                 for v in names}
        values.append((evaluate(f, point, steps), evaluate(g, point, steps)))
    for a, b in values:
        if not same_value(a, b, steps):
            return Comparison(False, EXACT, steps=steps.count)  # P is not zero: a proof
    if D == 0:  # P is a constant, and it is zero
        return Comparison(True, EXACT, steps=steps.count)
    return Comparison(True, IDENTITY_TEST, degree_bound=D, points=points, domain_bits=beacon.domain_bits,
                      steps=steps.count)


def log2_epsilon(degree_bound: int, points: int, domain_bits: int = DOMAIN_BITS, candidates: int = 1) -> float:
    """The error bound of an ``identity_test`` equality: log2 eps = t (log2 D - 64), plus log2 k when its
    round had k candidates (ADR 0009 Amendment 1: the bound is k eps). For reports, outside consensus:
    the state stores D, t and k, never this float."""
    import math
    return math.log2(candidates) + points * (math.log2(degree_bound) - domain_bits)


# ---------------------------------------------------------------------------
# Whether two answers agree (§47)
# ---------------------------------------------------------------------------

AGREE_TYPES = ("sympy_equivalent", "integer_condition", "sympy_antiderivative", "sympy_roots")


# Spaces that say nothing: at either side of an operator, a comma or a bracket's inside. Others stay: ``1 2`` is not ``12``.
_SPACE = re.compile(r"(?<![\w.)\]])\s+|\s+(?![\w.(\[])")


def _unlisted(text: str) -> str:
    """``text`` without the brackets around all of it: a list of one value is read as that value."""
    text = text.strip()
    while len(text) > 1 and text[0] == "[" and text[-1] == "]":
        text = text[1:-1].strip()
    return text


def _tree(text: str) -> Node:
    return _Parser(_tokens(text)).parse()


def _roots(text: str, steps: Steps) -> list[tuple[int, int]]:
    parts = _unlisted(text).split(",")
    if len(parts) > MAX_ROOTS:
        raise NotCovered(f"more than {MAX_ROOTS} values")
    trees = [_tree(part) for part in parts]
    if any(variables(tree) for tree in trees):
        raise NotCovered("a value with variables")
    return [evaluate(tree, {}, steps) for tree in trees]


def agree(vtype: str, a: str, b: str, *, beacon: Beacon | None = None) -> bool | None:
    """Whether two answers to a task of type ``vtype`` say the same, in bounded work; None where that isn't decided.

    Two answers with the same text, once both are rewritten in one notation, agree. Otherwise formulas are compared as
    :func:`compare` does, lists of roots as sets of exact values, and antiderivatives can only be found equal: two that
    differ may still differ by a constant. This is what the state machine works out of texts that nodes wrote, so nothing
    here may call sympy (ADR 0007 §47)."""
    if vtype not in AGREE_TYPES:
        return None
    steps = Steps(AGREE_STEP_LIMIT)
    try:
        a, b = (_unlisted(_SPACE.sub("", prepare(t))) for t in (a, b))
        if not a or not b:
            return None
        if a == b:
            return True
        if vtype == "sympy_roots":
            one, other = _roots(a, steps), _roots(b, steps)
            return all(any(same_value(x, y, steps) for y in ys) for xs, ys in ((one, other), (other, one)) for x in xs)
        equal = compare(_tree(a), _tree(b), beacon=beacon, steps=steps).equal
    except (UnsafeExpression, NotCovered):
        return None
    return equal or (None if vtype == "sympy_antiderivative" else False)


# ---------------------------------------------------------------------------
# Recomputing a check
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Recomputed:
    """A check outcome the state machine settled itself: what today's check returns, and how it was
    reached."""

    result: CheckResult
    method: str  # exact | identity_test
    degree_bound: int = 0
    points: int = 0

    def settlement(self) -> dict[str, Any]:
        out: dict[str, Any] = {"settled_by": "recomputed", "method": self.method}
        if self.method == IDENTITY_TEST:
            out.update(degree_bound=self.degree_bound, points=self.points)
        return out


def recompute(verifier: dict[str, Any], answer: Any, *, beacon: Beacon | None = None,
              identity_test: bool = True, steps: Steps | None = None,
              raise_needs_beacon: bool = False) -> Recomputed | None:
    """The outcome today's ``check`` gives ``answer`` under ``verifier``, where the bounded comparison
    covers it; None where the check falls back to attestation (§11.5 item 2).

    ``identity_test``: whether an ``identity_test`` equality may settle the check. Under
    ``high_stakes`` it may not (§11.5 item 5): an equality found that way is attested instead,
    while a difference, a proof, still settles it.

    ``raise_needs_beacon``: raise :class:`NeedsBeacon` where the comparison needs the identity test and
    ``beacon`` is None, instead of leaving the check to attestation (a drand network then waits for
    its round, ADR 0009 §3 item 6).
    """
    vtype = verifier.get("type", "none")
    if vtype == "none":
        return None  # derived from the answers, not recomputed (§6.3)
    if answer is None or (isinstance(answer, str) and not answer.strip()):
        return Recomputed(CheckResult("failed", f"{vtype}", "no answer produced"), EXACT)
    if not isinstance(answer, str):
        return None  # today's check reads str() of it, or fails on it: attested
    steps = steps or Steps()
    try:
        # The requester wrote the checks, so nothing about their shape is known. This runs at the end of a block, where
        # an error stops every validator: what is not as it should be is left to the checkers (§47).
        if vtype == "sympy_equivalent":
            if not isinstance(verifier.get("expression"), str):
                return None
            return _equivalent(verifier, answer, beacon, identity_test, steps)
        if vtype == "integer_condition":
            return _integer_condition(verifier, answer, steps)
    except NeedsBeacon:
        if raise_needs_beacon:
            raise
        return None
    except NotCovered:
        return None
    return None  # an antiderivative, roots, or executed tests: not covered


def _equivalent(verifier: dict[str, Any], answer: str, beacon: Beacon | None, identity_test: bool,
                steps: Steps) -> Recomputed | None:
    method = "sympy:symbolic-equivalence"
    form = verifier.get("form")
    if form is not None and form not in ("", "expanded"):
        return None
    try:
        f = parse(answer)
    except UnsafeExpression as err:  # safe_parse refuses it before parsing: today's check fails it
        return Recomputed(CheckResult("failed", method, f"unparseable answer: {err}", complete=True), EXACT)
    try:
        g = parse(verifier["expression"])
    except UnsafeExpression:
        return None
    if form and (variables(f) or variables(g)):
        return None  # a form of an expression with variables is not covered; a number is in every form
    result = compare(f, g, beacon=beacon, steps=steps)
    if result.method == IDENTITY_TEST and not identity_test:
        return None
    detail = "answer is symbolically equivalent" if result.equal else "answer is not equivalent"
    return Recomputed(CheckResult("passed" if result.equal else "failed", method, detail, complete=True),
                      result.method, result.degree_bound, result.points)


_POSITIVE_INTEGER = re.compile(r"^\s*\+?([0-9]{1,12})\s*$")


def _integer_condition(verifier: dict[str, Any], answer: str, steps: Steps) -> Recomputed | None:
    method = "sympy:integer-conditions"
    m = _POSITIVE_INTEGER.match(answer.strip().strip("$"))
    if not m:
        return Recomputed(CheckResult("failed", method, "answer is not a positive integer"), EXACT)
    value, upper = int(m.group(1)), verifier.get("upper_bound", 10 ** 6)
    if not isinstance(upper, int) or isinstance(upper, bool):
        return None
    if not 0 < value <= upper:
        return Recomputed(CheckResult("failed", method, f"answer is outside 1..{upper}"), EXACT)
    variable = verifier.get("variable", "n")
    if not isinstance(variable, str):
        return None
    conditions = verifier.get("conditions")
    if not isinstance(conditions, list) or not all(isinstance(c, str) for c in conditions):
        return None
    for cond in conditions:
        try:
            tree = parse(cond)
        except UnsafeExpression:
            return None
        if variables(tree) - {variable}:
            return None
        n, _ = evaluate(tree, {variable: value}, steps)
        if n != 0:
            return Recomputed(CheckResult("failed", method, f"condition {cond} is not 0 for {variable} = {value}"),
                              EXACT)
    return Recomputed(CheckResult("passed", method, "every condition holds (minimality not checked)"), EXACT)

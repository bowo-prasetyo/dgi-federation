"""The bounded comparison and the identity test (ADR 0007 §11.5, §11.5.1; §11.7 item 7).

The identity test is code here, tested with fixed round values: the state machine does not run it
under the stand-in beacon (§11.5.1 item 9). The selective-reveal tests simulate the beacon, as
§11.7 item 7 asks, with stubs of the two designs of §11.6 item 1 until the beacon ADR chooses one.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import subprocess
import sys

import pytest
import sympy

from dgi import environment
from dgi.registry import IDENTITY_TEST_BEACON
from dgi.tasks import Task
from dgi.verification import bounded, check
from dgi.verification.bounded import (
    EXACT,
    IDENTITY_TEST,
    Beacon,
    Exhausted,
    NotCovered,
    compare,
    coordinate,
    degree_bound,
    log2_epsilon,
    parse,
    recompute,
)

R = Beacon("net", "wf-1", "round-value-1")


def task(verifier):
    return Task(task_id="t", kind="math", prompt="", answer_format="", verifier=verifier)


# -- bounded work -------------------------------------------------------------------------

LONG = "((9999999999999999999999999999999999999999)**64)**64*" + "*".join(["(123456789**64)"] * 12)


def test_an_answer_built_to_run_long_stops_at_the_same_step_in_two_copies_and_is_attested():
    stops = []
    for _ in range(2):
        with pytest.raises(Exhausted) as e:
            compare(parse(LONG), parse("1"), beacon=None)
        stops.append(e.value.steps)
    assert stops[0] == stops[1] <= bounded.STEP_LIMIT
    assert recompute({"type": "sympy_equivalent", "expression": "1"}, LONG) is None  # falls back


def test_the_comparison_calls_no_unbounded_function(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("an unbounded sympy call")
    for name in ("simplify", "nsimplify", "solve", "solveset", "expand", "factor", "sympify", "parse_expr"):
        monkeypatch.setattr(sympy, name, refuse)
    import sympy.parsing.sympy_parser as sp
    monkeypatch.setattr(sp, "parse_expr", refuse)
    from dgi.verification import math_sympy
    monkeypatch.setattr(math_sympy, "parse_expr", refuse)
    eq = {"type": "sympy_equivalent", "expression": "10/4"}
    assert recompute(eq, "5/2").result.outcome == "passed"
    assert recompute(eq, "2**-1*5").result.outcome == "passed"
    assert recompute(eq, "3").result.outcome == "failed"
    cond = {"type": "integer_condition", "conditions": ["n**2 - 16*n + 48"], "variable": "n"}
    assert recompute(cond, "12").result.outcome == "passed"
    assert recompute({"type": "sympy_equivalent", "expression": "(x+1)**2"}, "x**2+2*x+1", beacon=R).method == \
        IDENTITY_TEST


def test_input_limits_stop_the_comparison_before_any_work():
    eq = {"type": "sympy_equivalent", "expression": "1"}
    assert recompute(eq, "1" * 41) is None  # a literal above 40 digits
    assert recompute(eq, "2**65") is None  # an exponent above 64
    assert recompute(eq, "2**x") is None  # an exponent that is not a literal
    assert recompute(eq, "(" * 70 + "1" + ")" * 70) is None  # nested too deeply
    assert recompute(eq, "2x") is None  # an implicit product: not covered rather than guessed
    assert recompute(eq, "0.5") is None and recompute(eq, "[1]") is None and recompute(eq, "sqrt(1)") is None
    # Refused by safe_parse's own limits before parsing: today's check fails it, and so does this.
    too_long = recompute(eq, "1+" * 250 + "1")
    assert too_long.method == EXACT and too_long.result == check(task(eq), "1+" * 250 + "1",
                                                                 allow_code_execution=False)


def test_where_it_covers_a_check_it_gives_what_todays_check_gives():
    cases = [({"type": "sympy_equivalent", "expression": "7/3"}, ["7/3", "14/6", "2", "", None, "x/0", "1/0", "abc"]),
             ({"type": "sympy_equivalent", "expression": "(x+1)**3", "form": "expanded"},
              ["x**3+3*x**2+3*x+1", "(x+1)**3", "x**3"]),
             ({"type": "integer_condition", "conditions": ["n - 12"], "variable": "n", "upper_bound": 100},
              ["12", "13", "0", "101", "twelve", "$12$"])]
    covered = 0
    for verifier, answers in cases:
        for answer in answers:
            for beacon in (None, R):
                got = recompute(verifier, answer, beacon=beacon)
                if got is not None:
                    covered += 1
                    assert got.result == check(task(verifier), answer, allow_code_execution=False), (verifier, answer)
    assert covered >= 20


# -- the identity test (§11.5.1) -----------------------------------------------------------

DEGREE_CASES = [("x**2 + 2*x + 1", "(x+1)**2"), ("1/(x+1) + 1/(x-1)", "2*x/(x**2-1)"),
                ("(x*y - z)**3", "x**3*y**3"), ("(a+b)/(a-b)", "a/b"), ("x**-3*y", "y/x**3"),
                ("((x+1)/(y+2))**4", "x"), ("3", "x**5 - y"), ("(x+y+z+t+n+a+b+c+C)**7", "1")]


def test_the_degree_bound_is_never_below_sympys_total_degree_of_p():
    for f_text, g_text in DEGREE_CASES:
        f, g = parse(f_text), parse(g_text)
        nf, df = sympy.fraction(sympy.together(sympy.sympify(f_text)))
        ng, dg = sympy.fraction(sympy.together(sympy.sympify(g_text)))
        P = sympy.expand(nf * dg - ng * df)
        true = 0 if P == 0 else sympy.Poly(P, *sorted(P.free_symbols, key=str)).total_degree() if P.free_symbols else 0
        assert degree_bound(f, g) >= true, (f_text, g_text)


def test_an_equal_rational_function_passes_with_its_error_bound():
    result = compare(parse("1/(x+1) + 1/(x-1)"), parse("2*x/(x**2-1)"), beacon=R)
    assert result.equal and result.method == IDENTITY_TEST
    D = degree_bound(parse("1/(x+1) + 1/(x-1)"), parse("2*x/(x**2-1)"))
    assert result.degree_bound == D and result.points == 2
    assert log2_epsilon(D, 2) == 2 * (math.log2(D) - 64)
    got = recompute({"type": "sympy_equivalent", "expression": "2*x/(x**2-1)"}, "1/(x+1) + 1/(x-1)", beacon=R)
    assert got.settlement() == {"settled_by": "recomputed", "method": IDENTITY_TEST, "degree_bound": D, "points": 2}


def test_an_answer_that_differs_is_found_exact_even_one_built_for_another_round():
    other = Beacon("net", "wf-1", "another-round")
    p0, p1 = (coordinate("net", "wf-1", "another-round", j, "x") for j in (0, 1))
    forged = f"x**2 + ((x - {p0})*(x - {p1}))"  # agrees with x**2 at both points of the other round
    assert compare(parse(forged), parse("x**2"), beacon=other).method == IDENTITY_TEST  # fooled there
    result = compare(parse(forged), parse("x**2"), beacon=R)
    assert not result.equal and result.method == EXACT
    assert not compare(parse("x + 1"), parse("x + 2"), beacon=R).equal


def test_a_denominator_vanishing_at_a_point_falls_back_and_so_does_one_vanishing_everywhere():
    p0 = coordinate(R.network_id, R.workflow_id, R.round_value, 0, "x")
    with pytest.raises(NotCovered):
        compare(parse(f"x + 1/(x - {p0}) - 1/(x - {p0})"), parse("x"), beacon=R)
    with pytest.raises(NotCovered):
        compare(parse("1/(x - x)"), parse("1"), beacon=R)
    with pytest.raises(NotCovered):
        compare(parse("1/(2 - 2)"), parse("1"), beacon=None)


def test_a_degree_above_the_limit_or_a_function_outside_the_class_falls_back():
    with pytest.raises(NotCovered, match="degree bound"):
        compare(parse("(x**64)**17"), parse("x"), beacon=R)
    with pytest.raises(NotCovered):
        parse("sin(x)")
    eq = {"type": "sympy_equivalent", "expression": "x"}
    assert recompute(eq, "(x**64)**17", beacon=R) is None and recompute(eq, "exp(x)", beacon=R) is None


def test_the_points_do_not_depend_on_the_salt():
    """Revision 2: a coordinate is SHA-256 over the domain, network id, workflow id, round value,
    point index and variable name, length-prefixed: the salt is not an input."""
    def field(v):
        raw = v.encode()
        return len(raw).to_bytes(8, "big") + raw
    want = int.from_bytes(hashlib.sha256(b"".join(field(v) for v in (
        "dgi-identity-test-v2", "net", "wf-1", "round-value-1", "1", "y"))).digest()[:8], "big")
    assert coordinate("net", "wf-1", "round-value-1", 1, "y") == want
    assert "salt" not in coordinate.__code__.co_varnames


def test_no_identity_test_under_the_stand_in_beacon_and_exact_values_still_settle():
    assert IDENTITY_TEST_BEACON is None
    assert recompute({"type": "sympy_equivalent", "expression": "(x+1)**2"}, "x**2+2*x+1",
                     beacon=IDENTITY_TEST_BEACON) is None
    assert recompute({"type": "sympy_equivalent", "expression": "6/4"}, "3/2",
                     beacon=IDENTITY_TEST_BEACON).method == EXACT


def test_under_high_stakes_an_identity_test_equality_does_not_settle_and_a_difference_does():
    eq = {"type": "sympy_equivalent", "expression": "(x+1)**2"}
    assert recompute(eq, "x**2+2*x+1", beacon=R, identity_test=False) is None
    differs = recompute(eq, "x**2+1", beacon=R, identity_test=False)
    assert differs.result.outcome == "failed" and differs.method == EXACT


# -- beacon rounds and selective reveal (§11.6 item 1, §11.7 item 7) ------------------------

class SimulatedBeacon:
    """Publishes round r at time ``r * period``, whatever the chain does."""

    period = 3

    def published(self, r, at):
        return r * self.period <= at


def threshold_design(h_rev, block_time, recorded):
    """§11.6 item 1 (a): the validators' threshold value for height h exists only once combined at
    h. Stub: the round named at h_rev is h_rev's own, published when h_rev is committed."""
    return ("threshold", h_rev)


def time_design(h_rev, block_time, recorded, margin=2):
    """§11.6 item 1 (b): the round an external beacon schedules after the block's BFT time plus a
    margin for clock error."""
    return ("external", (block_time + margin) // SimulatedBeacon.period + 1)


def revision_3_rule(h_rev, block_time, recorded, delta=2):
    """Revision 3's rule, rejected by Revision 8: the highest round recorded at h_rev plus Δ."""
    return ("external", max(recorded, default=0) + delta)


def published_at_decision(named, block_time, beacon):
    kind, r = named
    if kind == "threshold":
        return False  # produced and published at h_rev's commit, after the decision
    return beacon.published(r, block_time)  # the decision is made by the block's time


def test_the_round_named_at_the_reveal_is_unpublished_whatever_the_recording_lag():
    beacon = SimulatedBeacon()
    found_published = False
    for h_rev in range(5, 60):
        block_time = 2 * h_rev  # BFT time of h_rev's block
        published = [r for r in range(1, 200) if beacon.published(r, block_time)]
        for lag in range(len(published) + 1):  # the adversary records rounds up to this lag behind
            recorded = published[:len(published) - lag]
            assert not published_at_decision(threshold_design(h_rev, block_time, recorded), block_time, beacon)
            assert not published_at_decision(time_design(h_rev, block_time, recorded), block_time, beacon)
            found_published |= published_at_decision(revision_3_rule(h_rev, block_time, recorded), block_time, beacon)
    assert found_published  # Revision 3's rule fails this test, as Revision 8 says


def test_the_same_reveal_at_a_later_height_names_a_later_round_and_recording_changes_nothing():
    for design in (threshold_design, time_design):
        assert design(10, 20, [1, 2])[1] < design(11, 22, [1, 2])[1]
        assert design(10, 20, [1, 2]) == design(10, 20, list(range(1, 50))) == design(10, 20, [])


def _wrong_answer(rng, D, domain_bits):
    """An answer f = g + prod (x - a_i): wrong, with exactly D roots in S."""
    roots = rng.sample(range(2 ** domain_bits), D)
    return "x + " + "*".join(f"(x - {a})" for a in roots)


def test_selective_reveal_the_bound_holds_whatever_the_requester_decides():
    """§11.7 item 7 (Revision 8): the requester sees f, g, the salt and every round published
    before h_rev, and decides by any function of that view; only then is r*'s value drawn. With
    |S| = 2^8, t = 2 and D = 16, eps = (16/256)^2 = 1/256. Among revealed workflows the share of
    false equalities stays within a binomial bound of eps. A requester also given r*'s value
    completes only false equalities: the negative control."""
    rng = random.Random(7)
    D, bits, n = 16, 8, 6000
    eps = (D / 2 ** bits) ** 2

    def run(decide, knows_round):
        revealed = false_eq = 0
        for i in range(n):
            f = _wrong_answer(rng, D, bits)
            view = (f, "x", f"salt-{i}", [f"published-{j}" for j in range(i % 5)])
            r_star = f"r-{rng.getrandbits(64)}"
            beacon = Beacon("net", f"wf-{i}", r_star, domain_bits=bits)
            if knows_round:
                try:
                    equal = compare(parse(f), parse("x"), beacon=beacon).equal
                except NotCovered:
                    equal = False
                if not equal:
                    continue
            elif not decide(view):
                continue
            revealed += 1
            try:
                false_eq += compare(parse(f), parse("x"), beacon=beacon).equal
            except NotCovered:
                pass
        return revealed, false_eq

    for decide in (lambda v: True, lambda v: hashlib.sha256(repr(v).encode()).digest()[0] % 3 == 0,
                   lambda v: len(v[3]) >= 2):
        revealed, false_eq = run(decide, knows_round=False)
        mean = revealed * eps
        assert false_eq <= mean + 4 * math.sqrt(mean) + 3, (revealed, false_eq)
    revealed, false_eq = run(None, knows_round=True)
    assert revealed > 0 and false_eq == revealed  # far above the bound: the test fails such a rule


# -- the environment (§11.5 item 3) ---------------------------------------------------------

def test_a_process_with_another_hash_seed_refuses_the_environment():
    """The check a validator runs at start (``dgi.versions.unfit``, tested with the
    genesis in ``test_restart_genesis.py``), in processes started under other hash seeds."""
    named = json.dumps(environment.pinned())
    code = ("import json, sys; from dgi import environment; "
            # A validator has protobuf, and CI's Python jobs don't (tests/test_environment.py covers that).
            "has = {'protobuf': environment.LIBRARIES['protobuf'], **environment.installed()}; "
            "environment.installed = lambda: has; environment.check(json.loads(sys.argv[1]))")
    run = lambda seed, env=named: subprocess.run([sys.executable, "-c", code, env], capture_output=True, text=True,
                                                 check=False, env={**os.environ, "PYTHONHASHSEED": seed})
    assert run("0").returncode == 0
    refused = run("1")
    assert refused.returncode != 0 and "EnvironmentMismatch" in refused.stderr and "pythonhashseed" in refused.stderr
    assert "sympy" in run("0", json.dumps({**environment.pinned(), "libraries": {"sympy": "0.0.1"}})).stderr
    assert run("0", json.dumps({})).returncode != 0  # no environment named

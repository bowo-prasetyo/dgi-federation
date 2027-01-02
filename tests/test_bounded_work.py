"""Nothing that others write can stop a validator, by how long it takes to work out or by its shape (ADR 0007 §47).

Each case here stopped every validator, or held it up for good, before that fix. The state machine compared answers with sympy,
which works out ``9**9**9**9`` for ever; it read a number's exact value whatever its exponent; it failed at the end of a block on
checks that lacked a field; and it compared each item of a list with each other.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from test_settlement import Flow, cfg, expression_task, number_task  # noqa: F401

from dgi import acceptance, schemas
from dgi.operations import read_contribution
from dgi.registry import RegistryError, StateMachine, Unforeseen
from dgi.tasks import Task
from dgi.verification import agreement, bounded, math_sympy
from dgi.verification.bounded import Beacon
from dgi.workflow import synthesize

NUMBER = {"type": "none", "answer_type": "number"}
FOR_EVER = ("9**9**9**9", "factorial(99999999)", "((9**64)**64)**64", "sin(x+y+z+t)**12*cos(x*y*z+t)**9*tan(a*b+c)**8",
            "(" * 300, "+".join(["(x+1)**64"] * 30), r"\frac{" * 60)


@pytest.fixture
def no_sympy(monkeypatch):
    def fails(*args, **kwargs):
        raise AssertionError("the state machine called sympy")
    for name in ("safe_parse", "answers_equivalent", "parse_expr"):
        monkeypatch.setattr(math_sympy, name, fails)


def soon(what, *args, **kwargs):
    """Far more time than it takes, and far less than any of these took."""
    start = time.perf_counter()
    out = what(*args, **kwargs)
    assert time.perf_counter() - start < 5
    return out


# -- whether two answers agree ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("vtype", bounded.AGREE_TYPES)
@pytest.mark.parametrize("text", FOR_EVER)
def test_no_answer_makes_a_comparison_run_for_ever(no_sympy, vtype, text):
    assert soon(agreement, {"type": vtype, "variable": "x"}, text, "1") is not True
    assert soon(agreement, {"type": vtype, "variable": "x"}, "1", text) is not True


@pytest.mark.parametrize("text", ["1e100000000", "1e-100000000", "1e" + "9" * 190, "2.5E+1001"])
def test_a_number_with_a_huge_exponent_is_no_number(text):
    assert soon(agreement, NUMBER, text, "5") is None and soon(agreement, {**NUMBER, "answer_type": "year"}, text, "5") is None
    assert agreement(NUMBER, "1e1000", "10e999") is True and agreement(NUMBER, "1e3", "1,000") is True


@pytest.mark.parametrize("vtype, a, b, agree", [
    ("sympy_equivalent", "1/2", "2/4", True), ("sympy_equivalent", "1/2", "1/3", False), ("sympy_equivalent", "[1]", "$1$", True),
    ("sympy_equivalent", "[1, 2]", "1", None), ("sympy_equivalent", "sin(x)", " sin(x)", True),
    ("sympy_equivalent", "sin(x)", "cos(x)", None),
    ("sympy_equivalent", "x * sin( x )+1", "x*sin(x) + 1", True), ("sympy_equivalent", "1 2", "12", None), ("sympy_equivalent", "", "", None),
    ("sympy_equivalent", "x + 1", "1 + x", None),  # it has variables, and there is no round
    ("integer_condition", "96", "48", False), ("integer_condition", "+96", "96", True),
    ("sympy_roots", "[2, 3]", "[[3, 2]]", True), ("sympy_roots", "[2, 3]", "[2]", False), ("sympy_roots", "[2, 2]", "2", True),
    ("sympy_roots", "[sqrt(2)]", "[2]", None), ("sympy_roots", "[x]", "[2]", None), ("sympy_roots", "[1/0]", "[2]", None),
    ("sympy_roots", str(list(range(40))), "[2]", None), ("sympy_antiderivative", "x**2/2", "x^2/2", None),
    ("sympy_antiderivative", "3", "4", None), ("sympy_antiderivative", "6/2", "3", True), ("pytest", "a", "a", None),
])
def test_what_the_state_machine_says_of_two_answers(no_sympy, vtype, a, b, agree):
    assert agreement({"type": vtype, "variable": "x"}, a, b) is agree and agreement({"type": vtype, "variable": "x"}, b, a) is agree


def test_formulas_with_variables_are_compared_with_the_workflows_round(no_sympy):
    spec, round_ = {"type": "sympy_equivalent"}, Beacon("net", "wf-1", "ab" * 32)
    assert agreement(spec, "(x + 1)**2", "x**2 + 2*x + 1", beacon=round_) is True
    assert agreement(spec, "(x + 1)**2", "x**2 + 2*x", beacon=round_) is False
    assert agreement({"type": "sympy_antiderivative"}, "x**2/2", "x**2/2 + 1", beacon=round_) is None  # it may be the constant


@pytest.mark.parametrize("spec", [{"type": "none", "answer_type": 5}, {"type": "none", "answer_type": "choice", "choices": [1]},
                                  {"type": "none", "answer_type": "nothing"}])
def test_a_comparison_that_means_nothing_decides_nothing(spec):
    assert agreement(spec, "A", "A") is None


@pytest.mark.parametrize("vtype, a, b", [("sympy_roots", "[sqrt(2)]", "[-sqrt(2)]"), ("sympy_equivalent", "x", "y")])
def test_two_answers_that_passed_a_partial_check_support_nothing_if_they_may_differ(vtype, a, b):
    from dgi.verification import CheckResult

    passed = CheckResult("passed", "m", complete=False)

    def record(check, kind=vtype):
        return synthesize(Task("t-1", "math", "", "", {"type": kind}), hypothesis={"answer": a}, derivation={"answer": b},
                          review={"verdict": "accept"}, hyp_check=check, der_check=check, diversity_info={"pairs": []},
                          derivation_independence={"a": "a", "b": "b", "established": True, "reasons": []}, expected_models={},
                          acceptance_policy=acceptance.named("default"))
    found = record(passed)
    assert (found["status"], found["accepted_answer"], found["derivation_agrees"]) == ("inconclusive", None, None)
    assert any("was not decided" in lim for lim in found["limitations"])
    # A complete check settles it, and two programs are never compared: both as before.
    assert record(CheckResult("passed", "m", complete=True))["status"] == record(passed, "pytest")["status"] == "reproduced"


# -- in the state machine ---------------------------------------------------------------------------------------------------

def reviewed(cfg, review, task=None):  # noqa: F811
    """A workflow whose reviewer signs ``review``."""
    flow = Flow(cfg, task or number_task())
    flow.fed.nodes[flow.wf.holder("review")["node_id"]].provider.review = lambda *args: dict(review)
    flow.contribute()
    return flow


@pytest.mark.parametrize("review, verdict, concerns", [
    ({"verdict": "reject", "concerns": ["no"], "own_answer": "9**9**9**9"}, "reject", ["no"]),
    ({"verdict": "reject", "concerns": 5, "own_answer": "5"}, "unclear", []),  # it rejects its own answer
    ({"verdict": ["reject"], "concerns": ["no", 5, {}], "own_answer": 5}, "unclear", ["no"]),
])
def test_whatever_a_reviewer_signs_the_synthesis_is_recorded(no_sympy, cfg, review, verdict, concerns):  # noqa: F811
    flow = reviewed(cfg, review).reveal()
    soon(flow.submit)
    found = flow.wf.syntheses[0]["record"]["review"]
    assert (found["verdict"], found["concerns"]) == (verdict, concerns)


CHECKS = {
    "nothing to compare with": {"type": "sympy_equivalent"},
    "a number for a formula": {"type": "sympy_equivalent", "expression": 5},
    "a list for a formula": {"type": "sympy_equivalent", "expression": ["5"]},
    "a list for a form": {"type": "sympy_equivalent", "expression": "5", "form": ["expanded"]},
    "a list for a variable": {"type": "integer_condition", "conditions": ["n"], "variable": ["n"]},
    "a list for a bound": {"type": "integer_condition", "conditions": ["n"], "upper_bound": [1]},
    "conditions that are numbers": {"type": "integer_condition", "conditions": [1]},
    "a condition without an end": {"type": "integer_condition", "conditions": ["n**9**9**9"]},
}


@pytest.mark.parametrize("what", CHECKS)
def test_checks_of_any_shape_are_left_to_the_checkers(cfg, what):  # noqa: F811
    """The requester wrote them, and they are first read at the end of a block, where no operation can be refused."""
    task = Task("num-1", "math", "2 + 3", "a number", CHECKS[what], mock={"correct": "5", "distractors": []})
    flow = Flow(cfg, task, attest=False).contribute().reveal()
    assert sorted(flow.cr["attest_roles"]) == ["derivation", "hypothesis"] and flow.cr["outcomes_settled_at"] is None


@pytest.mark.parametrize("text", ["5", "[1]", "null", "not JSON", "[" * 50 + "]" * 50, '{"answer": [5], "error": {}, "concerns": {}}'])
def test_a_contribution_of_any_shape_can_be_read(text):
    assert read_contribution(text) == {"answer": None, "error": None, "own_answer": None, "served_model": None, "verdict": "unclear",
                                       "concerns": []}


def test_a_contribution_is_read_as_its_node_wrote_it():
    said = {"answer": "5", "error": None, "served_model": "m", "verdict": "accept", "concerns": ["a"], "own_answer": "5"}
    assert read_contribution(json.dumps({**said, "task_id": "t"})) == said


def test_what_no_rule_foresaw_is_refused_and_does_not_stop_the_node(cfg, monkeypatch):  # noqa: F811
    machine = Flow(cfg, number_task()).reg.machine

    def handler(raised):
        def fails(payload):
            raise raised
        monkeypatch.setattr(StateMachine, "_validate_activate", fails and (lambda self, payload: fails(payload)))
    for raised in (TypeError("x"), KeyError("x"), AttributeError("x"), ValueError("x"), IndexError("x"), ZeroDivisionError("x")):
        handler(raised)
        with pytest.raises(Unforeseen, match="malformed activateNode"):
            machine._validate("activateNode", {})
        assert machine.check("activateNode", {}).code == 1
    handler(RegistryError("as the rule says"))
    with pytest.raises(RegistryError, match="as the rule says") as refused:
        machine._validate("activateNode", {})
    assert not isinstance(refused.value, Unforeseen)
    for raised in (RuntimeError("the state is wrong"), MemoryError(), RecursionError()):  # these say nothing about the payload
        handler(raised)
        with pytest.raises(type(raised)):
            machine._validate("activateNode", {})


# -- the shape of an operation ----------------------------------------------------------------------------------------------

def test_a_long_list_is_looked_through_once():
    def refused(items):
        with pytest.raises(schemas.SchemaError) as e:
            schemas.validate("checkpoint", {"provenance": {"parent_checkpoint_ids": items, "method_reference": "x"}})
        return str(e.value)
    assert "has an item twice" not in soon(refused, [{"a": i} for i in range(20_000)])  # 38 KB took 9 s, and this 400
    assert "has an item twice" in refused(["cp-1", "cp-1"]) and "has an item twice" not in refused(["cp-1", "cp-2", 1, True])


def test_no_rule_calls_what_has_no_bound():
    """The modules that the state machine's rules are in don't name sympy's comparison."""
    import dgi.rules
    import dgi.workflow

    for path in [*Path(dgi.rules.__file__).parent.glob("*.py"), Path(dgi.workflow.__file__)]:
        assert "answers_equivalent" not in path.read_text(encoding="utf-8"), path.name

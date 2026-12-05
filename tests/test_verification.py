import pytest

from dgi.verification import answers_equivalent, check
from dgi.verification.math_sympy import UnsafeExpression, safe_parse


@pytest.mark.parametrize("text", [
    "__import__('os').system('true')",
    "x.__class__",
    "open('/etc/passwd')",
    "exec",
    "lambda: 1",
    "x" * 500,
])
def test_untrusted_expressions_never_reach_the_parser(text):
    with pytest.raises(UnsafeExpression):
        safe_parse(text)


def test_fixtures_correct_answers_pass_and_scoring_agrees(task_map):
    for task in task_map.values():
        result = check(task, task.mock["correct"], allow_code_execution=True)
        expected = "not_applicable" if task.kind == "general" else "passed"
        assert result.outcome == expected, task.task_id


def test_antiderivative_up_to_constant(task_map):
    t = task_map["math-001"]
    assert check(t, "x*sin(x) + cos(x) + 7", allow_code_execution=False).outcome == "passed"
    assert answers_equivalent(t, "x*sin(x) + cos(x) + 7", "x*sin(x) + cos(x)") is True


def test_roots_require_completeness(task_map):
    t = task_map["math-006"]
    assert check(t, "[0, 1, -1]", allow_code_execution=False).outcome == "passed"
    res = check(t, "[-1, 1]", allow_code_execution=False)
    assert res.outcome == "failed" and "missing" in res.detail


def test_garbage_answer_fails_cleanly(task_map):
    assert check(task_map["math-001"], "import os", allow_code_execution=False).outcome == "failed"
    assert check(task_map["math-001"], None, allow_code_execution=False).outcome == "failed"


def test_code_execution_is_opt_in(task_map):
    t = task_map["code-002"]
    assert check(t, t.mock["correct"], allow_code_execution=False).outcome == "skipped"


def test_visible_tests_have_partial_coverage(task_map):
    """A solution can pass the visible tests and still be wrong (scored by hidden tests)."""
    from dgi.eval.metrics import Scorer

    t = task_map["code-002"]
    float_fib = t.mock["distractors"][1]
    assert check(t, float_fib, allow_code_execution=True).outcome == "passed"
    assert check(t, float_fib, allow_code_execution=True).complete is False
    assert Scorer(allow_code_execution=True).is_correct(t, float_fib) is False


@pytest.mark.parametrize("raw, expected", [
    ("1 passed in 0.01s", "1 passed"),
    ("1 failed, 1 passed in 12.34s", "1 failed, 1 passed"),
    ("==== 3 passed in 181.43s (0:03:01) ====", "3 passed"),
    ("", ""),
])
def test_pytest_summary_drops_wall_clock_time(raw, expected):
    """Check details are signed, so they must not vary with machine speed."""
    from dgi.verification.code_pytest import _summary

    assert _summary(raw) == expected


def test_runaway_code_is_contained(task_map, monkeypatch):
    import dgi.verification.code_pytest as cp

    monkeypatch.setattr(cp, "TIMEOUT_SECONDS", 3)
    res = cp.run_tests("def fib(n):\n    while True:\n        pass\n", task_map["code-002"].verifier["tests"])
    assert res.outcome == "failed"


def test_agreement_is_not_verification(task_map):
    t = task_map["general-001"]
    assert answers_equivalent(t, "Venus", "venus.") is True
    assert check(t, "Venus", allow_code_execution=True).outcome == "not_applicable"

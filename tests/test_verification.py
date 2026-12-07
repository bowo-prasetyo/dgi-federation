import pytest

from dgi.verification import answers_equivalent, check
from dgi.verification.base import CheckResult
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


# ---------------------------------------------------------------------------
# Code-check cache
# ---------------------------------------------------------------------------

@pytest.fixture
def fresh_cache():
    import dgi.verification.code_pytest as cp

    cp.clear_cache()
    yield cp
    cp.clear_cache()


def test_identical_code_checks_run_once(fresh_cache, task_map, monkeypatch):
    cp = fresh_cache
    t = task_map["code-002"]
    runs = []
    real = cp._execute
    monkeypatch.setattr(cp, "_execute", lambda *a: runs.append(a) or real(*a))

    first = check(t, t.mock["correct"], allow_code_execution=True)
    second = check(t, t.mock["correct"], allow_code_execution=True)
    assert first == second and first.outcome == "passed"
    assert len(runs) == 1
    assert (cp.cache_stats().hits, cp.cache_stats().misses) == (1, 1)

    check(t, t.mock["distractors"][0], allow_code_execution=True)  # different answer: runs
    cp.run_tests(t.mock["correct"], t.reference["hidden_tests"], label="hidden")  # different tests: runs
    assert len(runs) == 3


def test_cache_key_includes_limits(fresh_cache, task_map, monkeypatch):
    cp = fresh_cache
    t = task_map["code-002"]
    runs = []
    monkeypatch.setattr(cp, "_execute", lambda *a: runs.append(a) or CheckResult("passed", "m", "1 passed"))
    cp.run_tests(t.mock["correct"], t.verifier["tests"])
    monkeypatch.setattr(cp, "TIMEOUT_SECONDS", 5)
    cp.run_tests(t.mock["correct"], t.verifier["tests"])
    assert len(runs) == 2 and runs[1][4] == 5


def test_error_results_are_not_cached(fresh_cache, monkeypatch):
    cp = fresh_cache
    results = iter([CheckResult("error", "m", "pytest exited with 4"), CheckResult("passed", "m", "1 passed")])
    monkeypatch.setattr(cp, "_execute", lambda *a: next(results))
    assert cp.run_tests("x = 1", "def test(): pass").outcome == "error"
    assert cp.run_tests("x = 1", "def test(): pass").outcome == "passed"  # retried, not served from cache
    assert cp.cache_stats().size == 1


def test_cache_is_bounded(fresh_cache, monkeypatch):
    cp = fresh_cache
    monkeypatch.setattr(cp, "CACHE_SIZE", 2)
    monkeypatch.setattr(cp, "_execute", lambda *a: CheckResult("passed", "m", ""))
    for i in range(5):
        cp.run_tests(f"x = {i}", "def test(): pass")
    assert cp.cache_stats().size == 2


# ---------------------------------------------------------------------------
# Answer shapes. Answers are model output; no shape may crash a run. A real
# model wrote "[[2, -3, sqrt(3), -sqrt(3)]]" and stopped the Colab experiment.
# ---------------------------------------------------------------------------

def _task(verifier):
    from dgi.tasks import Task
    return Task(task_id="t", kind="math", prompt="p", answer_format="", verifier=verifier, reference={"answer": "0"})


ROOTS = {"type": "sympy_roots", "equation": "x**2 - 4", "variable": "x"}


@pytest.mark.parametrize("answer, outcome", [
    ("[[2, -2]]", "passed"),            # a list wrapped in a list is notation
    ("[(2, -2)]", "passed"),            # so is a tuple inside it
    ("[2, [-2]]", "passed"),
    ("[[2, -3, sqrt(3), -sqrt(3)]]", "failed"),  # the answer that crashed: now simply wrong
    ("[[]]", "failed"),
])
def test_nested_root_lists_are_read_not_crashed_on(answer, outcome):
    assert check(_task(ROOTS), answer, allow_code_execution=False).outcome == outcome


@pytest.mark.parametrize("verifier, answer, outcome", [
    ({"type": "sympy_antiderivative", "integrand": "2*x"}, "[x**2]", "passed"),   # one-element list = its element
    ({"type": "sympy_antiderivative", "integrand": "2*x"}, "[x**2, 1]", "failed"),
    ({"type": "sympy_equivalent", "expression": "1"}, "[[1]]", "passed"),
    ({"type": "sympy_equivalent", "expression": "1"}, "[1, 2]", "failed"),
    ({"type": "sympy_equivalent", "expression": "x + 1", "form": "expanded"}, "[x, 1]", "failed"),
])
def test_lists_where_one_value_is_expected(verifier, answer, outcome):
    assert check(_task(verifier), answer, allow_code_execution=False).outcome == outcome


def test_agreement_on_odd_shapes_is_undetermined_not_a_crash():
    eq = _task({"type": "sympy_equivalent", "expression": "1"})
    assert answers_equivalent(eq, "[1, 2]", "1") is None
    assert answers_equivalent(eq, "[1]", "1") is True
    assert answers_equivalent(_task(ROOTS), "[[2, -2]]", "[-2, 2]") is True


def test_a_checker_that_raises_gives_error_not_an_exception(monkeypatch):
    from dgi.verification import math_sympy

    def boom(*a, **k):
        raise TypeError("unexpected shape")
    monkeypatch.setattr(math_sympy, "check_roots", boom)
    result = check(_task(ROOTS), "[2, -2]", allow_code_execution=False)
    assert result.outcome == "error" and "could not evaluate" in result.detail

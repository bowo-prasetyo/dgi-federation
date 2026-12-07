"""The hard benchmark: partial checks, the disputed rule, and the benchmark file itself."""

import json
import sys
from pathlib import Path

import pytest

from dgi.config import build_federation, load_config
from dgi.eval import run_eval, to_markdown
from dgi.eval.metrics import Scorer
from dgi.tasks import load_tasks
from dgi.verification import answers_equivalent, check
from dgi.verification.base import CheckResult
from dgi.verification.math_sympy import check_integer_condition, check_roots
from dgi.workflow import synthesize

ROOT = Path(__file__).resolve().parent.parent
HARD = ROOT / "benchmarks" / "hard-60.jsonl"


@pytest.fixture(scope="module")
def hard():
    return {t.task_id: t for t in load_tasks(HARD)}


# --- partial checks ----------------------------------------------------------------

def test_integer_condition_checks_the_property_not_minimality():
    conds = ["Mod(3**n - 1, 97)"]
    assert check_integer_condition("48", conds).outcome == "passed"
    assert check_integer_condition("96", conds).outcome == "passed"   # also satisfies it: not the smallest
    assert check_integer_condition("47", conds).outcome == "failed"
    res = check_integer_condition("48", conds)
    assert res.complete is False and "minimality not checked" in res.detail


@pytest.mark.parametrize("answer", ["n = 48", "48.0", "-48", "0", "10**9", "9**9**9", "1" * 13, "", "x"])
def test_integer_answers_must_be_plain_positive_digits_in_range(answer):
    assert check_integer_condition(answer, ["Mod(n, 1)"], upper_bound=10**6).outcome == "failed"


def test_partial_root_check_misses_missing_roots():
    eq = "(x - 2)**2*(x**2 - 3)"
    assert check_roots("[2, sqrt(3), -sqrt(3)]", eq, complete=False, domain="real").outcome == "passed"
    assert check_roots("[sqrt(3)]", eq, complete=False, domain="real").outcome == "passed"   # incomplete, passes
    assert check_roots("[sqrt(3)]", eq).outcome == "failed"                                   # complete check catches it
    assert check_roots("[]", eq, complete=False).outcome == "failed"
    assert check_roots("[5]", eq, complete=False).outcome == "failed"
    assert check_roots("[I]", "x**2 + 1", complete=False, domain="real").outcome == "failed"


# --- the disputed rule ------------------------------------------------------------------

INDEPENDENT = {"a": "node-a", "b": "node-c", "established": True, "reasons": []}


def _synth(task, h, d, hyp_check, der_check):
    return synthesize(task, hypothesis={"answer": h}, derivation={"answer": d}, review={"verdict": "accept"},
                      hyp_check=hyp_check, der_check=der_check, diversity_info={"pairs": [], "warnings": []},
                      derivation_independence=INDEPENDENT, expected_models={})


def test_two_answers_passing_a_partial_check_but_disagreeing_are_disputed(hard):
    t = next(t for t in hard.values() if t.verifier.get("type") == "integer_condition" and "97" in t.prompt)
    h, d = "96", "48"
    hc = check(t, h, allow_code_execution=False)
    dc = check(t, d, allow_code_execution=False)
    assert hc.outcome == dc.outcome == "passed" and not hc.complete
    record = _synth(t, h, d, hc, dc)
    assert record["status"] == "disputed" and record["accepted_answer"] is None
    assert any("partial objective check" in x for x in record["dissent"])


def test_agreement_on_a_partial_check_is_still_accepted(hard):
    t = next(t for t in hard.values() if t.verifier.get("type") == "integer_condition")
    ref = t.reference["answer"]
    c = check(t, ref, allow_code_execution=False)
    record = _synth(t, ref, ref, c, c)
    assert record["status"] == "reproduced" and record["accepted_answer"] == ref
    assert any("partial coverage" in x for x in record["limitations"])


def test_complete_checks_are_unaffected(task_map):
    passed = CheckResult("passed", "sympy:substitute-and-solveset", "ok", complete=True)
    record = _synth(task_map["math-005"], "[2, 3]", "[3, 2]", passed, passed)
    assert record["status"] == "reproduced"


# --- the benchmark file -------------------------------------------------------------------

def test_benchmark_shape(hard):
    tasks = list(hard.values())
    assert len(tasks) == 60
    by_track = {}
    for t in tasks:
        by_track.setdefault(t.track, []).append(t)
    assert {k: len(v) for k, v in by_track.items()} == {"complete-check": 20, "partial-check": 20, "code": 20}
    # Interleaved: every block of three tasks has one task from each track.
    assert all(len({t.track for t in tasks[i:i + 3]}) == 3 for i in range(0, 60, 3))
    assert all(t.kind == "code" for t in by_track["code"])


def test_math_tasks_are_valid(hard):
    """Reference passes check and scoring; on partial checks some wrong distractor passes the check."""
    scorer = Scorer(allow_code_execution=False)
    for t in hard.values():
        if t.kind != "math":
            continue
        ref = t.mock["correct"]
        assert check(t, ref, allow_code_execution=False).outcome == "passed", t.task_id
        assert scorer.is_correct(t, ref) is True, t.task_id
        fooled = 0
        for d in t.mock["distractors"]:
            assert scorer.is_correct(t, d) is False, (t.task_id, d)
            fooled += check(t, d, allow_code_execution=False).outcome == "passed"
        assert (fooled > 0) == (t.track == "partial-check"), t.task_id


def test_code_tasks_have_a_plausible_bug_that_passes_the_visible_tests(hard):
    scorer = Scorer(allow_code_execution=True)
    for t in hard.values():
        if t.kind != "code":
            continue
        plausible, broken = t.mock["distractors"]
        assert scorer.is_correct(t, t.mock["correct"]) is True, t.task_id
        assert check(t, plausible, allow_code_execution=True).outcome == "passed", t.task_id
        assert scorer.is_correct(t, plausible) is False, t.task_id
        assert check(t, broken, allow_code_execution=True).outcome == "failed", t.task_id


def test_generator_is_deterministic_and_matches_the_file():
    """Same tasks in the same order. Only fields that do not depend on how SymPy prints are compared,
    so a newer SymPy that writes an equivalent reference differently does not fail this test."""
    sys.path.insert(0, str(ROOT / "benchmarks"))
    import generate_hard

    keys = ("kind", "track", "category", "difficulty", "answer_format")
    lines = [json.loads(ln) for ln in HARD.read_text().splitlines() if ln.strip() and not ln.startswith("//")]
    fresh = generate_hard.generate()
    assert [tuple(t[k] for k in keys) for t in lines] == [tuple(t[k] for k in keys) for t in fresh]
    assert [t["prompt"].split(" ")[:6] for t in lines] == [t["prompt"].split(" ")[:6] for t in fresh]
    assert [t["prompt"] for t in lines if t["kind"] == "code"] == [t["prompt"] for t in fresh if t["kind"] == "code"]


def test_report_breaks_results_down_by_track(hard):
    tasks = list(hard.values())[:6]
    report = run_eval(build_federation(load_config(ROOT / "configs/genesis-mock.toml"), tasks), tasks)
    assert set(report["by_track"]) == {"complete-check", "partial-check", "code"}
    assert "## By track" in to_markdown(report)
    assert {r["track"] for r in report["tasks"]} == {"complete-check", "partial-check", "code"}


def test_integer_answers_compare_numerically(hard):
    t = next(t for t in hard.values() if t.verifier.get("type") == "integer_condition")
    assert answers_equivalent(t, "48", "48") is True and answers_equivalent(t, "48", "96") is False

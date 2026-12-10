"""The two benchmarks of factual questions without an objective check (ADR 0002 §4)."""

import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from dgi.config import build_federation
from dgi.eval import run_eval
from dgi.eval.metrics import Scorer
from dgi.tasks import load_tasks
from dgi.verification import answers_equivalent

ROOT = Path(__file__).resolve().parent.parent
SETS = {name: load_tasks(ROOT / "benchmarks" / f"nocheck-{name}.jsonl") for name in ("explore", "confirm")}


@pytest.mark.parametrize("name", sorted(SETS))
def test_the_generator_reproduces_each_set(name):
    out = subprocess.run([sys.executable, str(ROOT / "benchmarks" / "generate_nocheck.py"), name],
                         capture_output=True, text=True, check=True, cwd=ROOT)
    assert out.stdout == (ROOT / "benchmarks" / f"nocheck-{name}.jsonl").read_text(encoding="utf-8")


@pytest.mark.parametrize("name", sorted(SETS))
def test_each_set_has_the_same_mix(name):
    tasks = SETS[name]
    assert len(tasks) == 200 and len({t.prompt for t in tasks}) == 200
    assert Counter(t.verifier["answer_type"] for t in tasks) == {"year": 60, "name": 55, "number": 45, "choice": 40}
    # Each letter is the right answer to a quarter of the multiple-choice questions, so guessing a letter gains nothing.
    letters = Counter(t.reference["accepted_answers"][0] for t in tasks if t.verifier["answer_type"] == "choice")
    assert letters == {"A": 10, "B": 10, "C": 10, "D": 10}
    for t in tasks:
        assert t.kind == "general" and t.track == "no-check" and t.verifier["type"] == "none"
        assert t.answer_format


def test_the_sets_share_no_question_with_each_other_or_any_other_benchmark():
    explore, confirm = ({t.prompt for t in SETS[n]} for n in ("explore", "confirm"))
    assert not explore & confirm
    ids = [t.task_id for tasks in SETS.values() for t in tasks]
    assert len(set(ids)) == len(ids)
    for path in sorted((ROOT / "benchmarks").glob("*.jsonl")):
        if not path.name.startswith("nocheck-"):
            other = {t.prompt for t in load_tasks(path)}
            assert not (explore | confirm) & other, path.name


@pytest.mark.parametrize("name", sorted(SETS))
def test_references_score_right_and_distractors_wrong(name):
    scorer = Scorer(allow_code_execution=False)
    for t in SETS[name]:
        assert scorer.is_correct(t, t.mock["correct"]) is True, t.task_id
        for d in t.mock["distractors"]:
            assert scorer.is_correct(t, d) is False, (t.task_id, d)


def test_answers_written_differently_still_agree():
    """The point of typed answers: the same answer in two wordings counts as agreement."""
    by_type = {}
    for t in SETS["explore"]:
        by_type.setdefault(t.verifier["answer_type"], t)
    year, number, name, choice = (by_type[k] for k in ("year", "number", "name", "choice"))
    ref = {k: t.reference["accepted_answers"][0] for k, t in by_type.items()}
    assert answers_equivalent(year, ref["year"], f"In {ref['year']}.") is True
    assert answers_equivalent(number, ref["number"], ref["number"] + ".") is True
    assert answers_equivalent(name, ref["name"], ref["name"].upper() + ".") is True
    assert answers_equivalent(choice, ref["choice"], f"({ref['choice'].lower()})") is True


def test_the_mock_federation_runs_the_benchmark(mock_config):
    tasks = SETS["explore"][::20]  # a few of each type
    report = run_eval(build_federation(mock_config, tasks), tasks)
    assert report["progress"]["tasks_done"] == len(tasks)
    assert set(report["federation_status_counts"]) <= {"agreed", "disputed", "inconclusive"}

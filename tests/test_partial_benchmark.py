"""benchmarks/partial-explore.jsonl and its generator (docs/results/partial-easy.md)."""

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from dgi.eval.metrics import Scorer
from dgi.tasks import load_tasks
from dgi.verification import check

ROOT = Path(__file__).resolve().parent.parent
GEN = ROOT / "benchmarks" / "generate_partial.py"
EXPLORE = ROOT / "benchmarks" / "partial-explore.jsonl"


@pytest.fixture(scope="module")
def explore():
    return load_tasks(EXPLORE)


def _generate(*args: str) -> str:
    return subprocess.run([sys.executable, str(GEN), *args], capture_output=True, text=True, check=True).stdout


def test_the_generator_reproduces_the_file():
    assert _generate("--set", "explore") == EXPLORE.read_text(encoding="utf-8")


def test_the_mix_and_the_ids(explore):
    assert len(explore) == 100
    assert [t.task_id for t in explore] == [f"pexp-{i:03d}" for i in range(1, 101)]
    assert {t.track for t in explore} == {"partial-check"}
    kinds = Counter(t.verifier["type"] for t in explore)
    assert kinds == {"integer_condition": 50, "sympy_roots": 50}
    assert all(t.verifier.get("complete") is False for t in explore if t.verifier["type"] == "sympy_roots")
    assert len(Counter(t.category for t in explore)) == 8


def test_references_pass_and_a_plausible_wrong_answer_passes_the_check_too(explore):
    scorer = Scorer(allow_code_execution=False)
    for t in explore:
        assert check(t, t.reference["answer"], allow_code_execution=False).outcome == "passed", t.task_id
        assert scorer.is_correct(t, t.reference["answer"]) is True, t.task_id
        fooled = 0
        for d in t.mock["distractors"]:
            assert scorer.is_correct(t, d) is False, (t.task_id, d)
            fooled += check(t, d, allow_code_execution=False).outcome == "passed"
        assert fooled >= 1, t.task_id  # the check is partial: some wrong answer passes it


def test_no_prompt_is_shared_with_another_benchmark(explore):
    mine = {t.prompt for t in explore}
    for path in (ROOT / "benchmarks").glob("*.jsonl"):
        if path == EXPLORE:
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("//"):
                assert json.loads(line)["prompt"] not in mine, path.name


def test_the_confirmation_set_is_new_and_its_size_is_bounded(explore):
    confirm = [json.loads(line) for line in _generate("--set", "confirm", "--tasks", "100").splitlines()
               if line.strip() and not line.startswith("//")]
    assert len(confirm) == 100 and confirm[0]["task_id"] == "pcon-001"
    assert not {t["prompt"] for t in confirm} & {t.prompt for t in explore}
    for bad in (["--set", "confirm"], ["--set", "confirm", "--tasks", "99"], ["--set", "confirm", "--tasks", "401"],
                ["--set", "explore", "--tasks", "50"]):
        assert subprocess.run([sys.executable, str(GEN), *bad], capture_output=True, check=False).returncode != 0, bad

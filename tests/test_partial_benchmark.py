"""The partial-check sets and their generator (docs/results/partial-easy.md, partial-easier.md)."""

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
EASIER = ROOT / "benchmarks" / "partial-easier.jsonl"
SETS = [("explore", EXPLORE, "pexp"), ("easier", EASIER, "pezx")]


@pytest.fixture(scope="module")
def explore():
    return load_tasks(EXPLORE)


@pytest.fixture(scope="module", params=SETS, ids=[s[0] for s in SETS])
def exploratory(request):
    name, path, prefix = request.param
    return name, path, prefix, load_tasks(path)


def _generate(*args: str) -> str:
    return subprocess.run([sys.executable, str(GEN), *args], capture_output=True, text=True, check=True).stdout


@pytest.mark.parametrize(("name", "path"), [(s[0], s[1]) for s in SETS])
def test_the_generator_reproduces_the_file(name, path):
    assert _generate("--set", name) == path.read_text(encoding="utf-8")


def test_the_mix_and_the_ids(exploratory):
    _, _, prefix, explore = exploratory
    assert len(explore) == 100
    assert [t.task_id for t in explore] == [f"{prefix}-{i:03d}" for i in range(1, 101)]
    assert {t.track for t in explore} == {"partial-check"}
    kinds = Counter(t.verifier["type"] for t in explore)
    assert kinds == {"integer_condition": 50, "sympy_roots": 50}
    assert all(t.verifier.get("complete") is False for t in explore if t.verifier["type"] == "sympy_roots")
    assert len(Counter(t.category for t in explore)) == 8


def test_references_pass_and_a_plausible_wrong_answer_passes_the_check_too(exploratory):
    explore = exploratory[3]
    scorer = Scorer(allow_code_execution=False)
    for t in explore:
        assert check(t, t.reference["answer"], allow_code_execution=False).outcome == "passed", t.task_id
        assert scorer.is_correct(t, t.reference["answer"]) is True, t.task_id
        fooled = 0
        for d in t.mock["distractors"]:
            assert scorer.is_correct(t, d) is False, (t.task_id, d)
            fooled += check(t, d, allow_code_execution=False).outcome == "passed"
        assert fooled >= 1, t.task_id  # the check is partial: some wrong answer passes it


def test_no_prompt_is_shared_with_another_benchmark(exploratory):
    _, own, _, explore = exploratory
    mine = {t.prompt for t in explore}
    for path in (ROOT / "benchmarks").glob("*.jsonl"):
        if path == own:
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


def test_the_easier_set_uses_its_own_builders_and_its_confirmation_is_new():
    easier, first = load_tasks(EASIER), load_tasks(EXPLORE)
    # Kept from the first set: the three kinds the pool solved most often. The rest are new.
    assert {t.category for t in easier} == {"common_multiple", "two_remainders", "square_divisible",
                                            "times_divisible", "three_integer_roots", "double_root",
                                            "pair_and_root", "quartic_one_pair"}
    confirm = [json.loads(line) for line in _generate("--set", "easier-confirm", "--tasks", "200").splitlines()
               if line.strip() and not line.startswith("//")]
    assert len(confirm) == 200 and confirm[0]["task_id"] == "pezc-001"
    assert not {t["prompt"] for t in confirm} & ({t.prompt for t in easier} | {t.prompt for t in first})
    for bad in (["--set", "easier-confirm", "--tasks", "99"], ["--set", "easier-confirm", "--tasks", "201"],
                ["--set", "easier", "--tasks", "50"]):
        assert subprocess.run([sys.executable, str(GEN), *bad], capture_output=True, check=False).returncode != 0, bad


def test_the_easier_confirmation_file_is_the_generated_one():
    # Sized from the exploratory run by the rule fixed in docs/results/partial-easier.md: 134 tasks.
    path = ROOT / "benchmarks" / "partial-easier-confirm.jsonl"
    assert _generate("--set", "easier-confirm", "--tasks", "134") == path.read_text(encoding="utf-8")

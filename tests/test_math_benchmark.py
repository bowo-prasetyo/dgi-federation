"""The generated maths benchmark, the verifier fixes it relies on, and resumable evaluation."""

import json
from pathlib import Path

import pytest

from dgi.config import build_federation, load_config
from dgi.eval import run_eval, to_markdown
from dgi.eval.metrics import Scorer, paired_comparison
from dgi.tasks import Task, load_tasks
from dgi.verification import check
from dgi.verification.math_sympy import check_antiderivative, check_equivalent

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "benchmarks" / "math-120.jsonl"


@pytest.fixture(scope="module")
def bench():
    return load_tasks(BENCH)


# --- verifier fairness -------------------------------------------------------

@pytest.mark.parametrize("answer", ["log(abs(x - 1)) - log(abs(x + 1))", "log(Abs(x - 1)) - log(x + 1)",
                                    "ln(abs(x-1)) - ln(abs(x+1)) + C"])
def test_log_abs_antiderivatives_pass(answer):
    assert check_antiderivative(answer, "2/((x - 1)*(x + 1))").outcome == "passed"


def test_abs_outside_log_is_not_waved_through():
    assert check_antiderivative("abs(x)", "1").outcome == "failed"


def test_arc_spellings_are_accepted():
    assert check_antiderivative("arctan(x)", "1/(x**2 + 1)").outcome == "passed"


def test_expanded_form_is_required_when_asked():
    assert check_equivalent("(x + 1)**3", "(x + 1)**3", "expanded").outcome == "failed"
    assert check_equivalent("x**3 + 3*x**2 + 3*x + 1", "(x + 1)**3", "expanded").outcome == "passed"
    assert check_equivalent("(x + 1)**3", "(x + 1)**3").outcome == "passed"  # no form: plain equivalence


def test_scorer_respects_form(task_map):
    t = task_map["math-008"]
    scorer = Scorer(allow_code_execution=False)
    assert scorer.is_correct(t, "(x + 1)**3") is False
    assert scorer.is_correct(t, "x**3 + 3*x**2 + 3*x + 1") is True


# --- the benchmark itself ------------------------------------------------------

def test_benchmark_shape(bench):
    assert len(bench) == 120
    assert all(t.kind == "math" and t.category and t.difficulty in ("easy", "medium", "hard") for t in bench)
    for level in ("easy", "medium", "hard"):
        assert sum(t.difficulty == level for t in bench) == 40


def test_every_reference_passes_and_every_distractor_fails(bench):
    for t in bench:
        assert check(t, t.reference["answer"], allow_code_execution=False).outcome == "passed", t.task_id
        for d in t.mock["distractors"]:
            assert check(t, d, allow_code_execution=False).outcome == "failed", (t.task_id, d)


def test_nodes_never_see_reference_or_metadata(bench):
    view = json.dumps([t.public_view() for t in bench])
    assert "reference" not in view and "distractors" not in view and "difficulty" not in view


# --- resumable evaluation ------------------------------------------------------

def _fed(tasks):
    return build_federation(load_config(ROOT / "configs/genesis-mock.toml"), tasks)


def test_resumed_eval_matches_uninterrupted(tmp_path, bench):
    tasks = bench[:24]
    whole = run_eval(_fed(tasks), tasks)
    path = tmp_path / "progress.jsonl"
    first = run_eval(_fed(tasks), tasks, progress_path=path, max_tasks=10)
    assert first["progress"] == {"tasks_done": 10, "tasks_total": 24, "complete": False, "resumed_from_earlier_runs": 0}
    assert "Partial run: 10 of 24" in to_markdown(first)
    second = run_eval(_fed(tasks), tasks, progress_path=path)  # a new federation, as after a Colab reset
    assert second["progress"]["complete"] and second["progress"]["resumed_from_earlier_runs"] == 10
    assert second["summary"] == whole["summary"]
    assert second["by_difficulty"] == whole["by_difficulty"]
    assert second["ledger"]["workflows_recorded"] == 14  # the first 10 live in the other ledger
    assert "earlier ledger" in to_markdown(second)


def test_cut_off_last_line_is_redone(tmp_path, bench):
    tasks = bench[:4]
    path = tmp_path / "progress.jsonl"
    run_eval(_fed(tasks), tasks, progress_path=path, max_tasks=2)
    with path.open("a") as f:
        f.write('{"task_id": "antider')  # a disconnect in the middle of a write
    report = run_eval(_fed(tasks), tasks, progress_path=path)
    assert report["progress"]["complete"] and report["progress"]["resumed_from_earlier_runs"] == 2


def test_progress_from_a_different_config_is_refused(tmp_path, bench):
    tasks = bench[:3]
    path = tmp_path / "progress.jsonl"
    run_eval(_fed(tasks), tasks, progress_path=path, max_tasks=1)
    other = build_federation(load_config(ROOT / "configs/correlated-mock.toml"), tasks)
    with pytest.raises(ValueError, match="different federation setup"):
        run_eval(other, tasks, progress_path=path)


def test_paired_comparison():
    assert paired_comparison([True, True, False, None], [False, True, True, None]) == {
        "only_first_correct": 1, "only_second_correct": 1, "p_value": 1.0}
    c = paired_comparison([True] * 10, [False] * 10)
    assert c["only_first_correct"] == 10 and c["p_value"] == 0.002
    assert paired_comparison([True], [True])["p_value"] is None


def test_metadata_is_optional():
    t = Task.from_dict({"task_id": "t", "kind": "math", "prompt": "p", "verifier": {"type": "none"}})
    assert t.category == "" and t.difficulty == ""


# --- call accounting -----------------------------------------------------------

def test_actual_calls_are_counted_per_node(bench):
    tasks = bench[:5]
    fed = _fed(tasks)
    report = run_eval(fed, tasks)
    ac = report["actual_calls"]
    # 3 shared baseline samples + the hypothesis call on node A; one review; one derivation.
    assert {n: c["calls"] for n, c in ac["by_node"].items()} == {"node-a": 20, "node-b": 5, "node-c": 5}
    assert ac["total"] == 30 and ac["tasks_counted"] == 5 and ac["tasks_not_counted"] == 0
    # The per-arm "if run alone" counts add up to more than was actually spent.
    assert sum(report["summary"][arm]["model_calls"] for arm in report["summary"]) > ac["total"]
    md = to_markdown(report)
    assert "Model calls (if run alone)" in md and "Total: 30 over 5 tasks, 6.0 per task." in md
    assert all(type(n.provider).__name__ != "_CountingProvider" for n in fed.nodes.values())  # unwrapped again


def test_failed_calls_are_counted(bench):
    from dgi.providers import MockProvider, ProviderError

    class Failing(MockProvider):
        def solve(self, task, *, sample=0):
            raise ProviderError("reply could not be parsed")

    tasks = bench[:2]
    cfg = load_config(ROOT / "configs/genesis-mock.toml")
    a = next(n.spec for n in cfg.nodes if n.spec.role == "hypothesis")
    fed = build_federation(cfg, tasks, providers={a.node_id: Failing(a.model.model_id, a.model.family)})
    report = run_eval(fed, tasks)
    assert report["actual_calls"]["by_node"][a.node_id]["calls"] == 8


def test_rows_from_before_call_tracking_are_not_guessed(tmp_path, bench):
    tasks = bench[:4]
    path = tmp_path / "progress.jsonl"
    run_eval(_fed(tasks), tasks, progress_path=path, max_tasks=2)
    lines = path.read_text().splitlines()
    old = [lines[0]] + [json.dumps({k: v for k, v in json.loads(ln).items() if k != "actual_calls"}) for ln in lines[1:]]
    path.write_text("\n".join(old) + "\n")
    report = run_eval(_fed(tasks), tasks, progress_path=path)
    ac = report["actual_calls"]
    assert ac["tasks_counted"] == 2 and ac["tasks_not_counted"] == 2 and ac["total"] == 12
    assert "Not counted: 2 task(s)" in to_markdown(report)


# --- the confirmation set ------------------------------------------------------

CONFIRM = ROOT / "benchmarks" / "math-confirm.jsonl"


def test_confirmation_set_is_fresh_and_balanced():
    confirm = load_tasks(CONFIRM)
    assert len(confirm) == 201
    for level in ("easy", "medium", "hard"):
        assert sum(t.difficulty == level for t in confirm) == 67
    earlier = load_tasks(BENCH) + load_tasks(ROOT / "benchmarks" / "hard-60.jsonl")
    assert not {t.prompt for t in confirm} & {t.prompt for t in earlier}
    assert not {t.task_id for t in confirm} & {t.task_id for t in earlier}
    assert len({t.prompt for t in confirm}) == len(confirm)


def test_confirmation_references_pass_and_distractors_fail():
    for t in load_tasks(CONFIRM):
        assert check(t, t.reference["answer"], allow_code_execution=False).outcome == "passed", t.task_id
        for d in t.mock["distractors"]:
            assert check(t, d, allow_code_execution=False).outcome == "failed", (t.task_id, d)


def test_generator_reproduces_both_benchmarks(tmp_path):
    """The generator's defaults still give math-120, and the documented options give math-confirm."""
    import subprocess
    import sys

    gen = ROOT / "benchmarks" / "generate_math.py"
    out = subprocess.run([sys.executable, str(gen)], capture_output=True, text=True, check=True, cwd=ROOT)
    assert out.stdout == BENCH.read_text(encoding="utf-8")
    out = subprocess.run([sys.executable, str(gen), "--seed", "20261208", "--scale", "5/3",
                          "--exclude", "benchmarks/math-120.jsonl", "--exclude", "benchmarks/hard-60.jsonl",
                          "--id-prefix", "c", "--wider"], capture_output=True, text=True, check=True, cwd=ROOT)
    assert out.stdout == CONFIRM.read_text(encoding="utf-8")


def test_generator_reproduces_the_second_confirmation_set():
    """math-confirm2 comes from the options its header records (``--extra`` among them)."""
    import subprocess
    import sys

    path = ROOT / "benchmarks" / "math-confirm2.jsonl"
    out = subprocess.run([sys.executable, str(ROOT / "benchmarks" / "generate_math.py"), "--seed", "20261209",
                          "--scale", "5/3", "--exclude", "benchmarks/math-120.jsonl",
                          "--exclude", "benchmarks/hard-60.jsonl", "--exclude", "benchmarks/math-confirm.jsonl",
                          "--exclude", "benchmarks/phase1-smoke.jsonl", "--id-prefix", "d", "--wider", "--extra"],
                         capture_output=True, text=True, check=True, cwd=ROOT)
    assert out.stdout == path.read_text(encoding="utf-8")


def test_the_second_confirmation_set_repeats_no_prompt():
    new = load_tasks(ROOT / "benchmarks" / "math-confirm2.jsonl")
    assert len(new) == 201 and len({t.prompt for t in new}) == 201
    for level in ("easy", "medium", "hard"):
        assert sum(t.difficulty == level for t in new) == 67
    for other in sorted((ROOT / "benchmarks").glob("*.jsonl")):
        if other.name != "math-confirm2.jsonl":
            assert not {t.prompt for t in new} & {t.prompt for t in load_tasks(other)}, other.name
            assert not {t.task_id for t in new} & {t.task_id for t in load_tasks(other)}, other.name
    for t in new:
        assert check(t, t.reference["answer"], allow_code_execution=False).outcome == "passed", t.task_id
        for d in t.mock["distractors"]:
            assert check(t, d, allow_code_execution=False).outcome == "failed", (t.task_id, d)


def test_generator_reproduces_the_third_confirmation_set():
    """math-confirm3, for configuration H's stage 2 (docs/results/rescue-pairs.md), from its header's options."""
    import subprocess
    import sys

    path = ROOT / "benchmarks" / "math-confirm3.jsonl"
    args = ["--seed", "20261215", "--scale", "4/3"]
    for name in ("math-120", "math-60", "math-60b", "hard-60", "math-confirm", "math-confirm2", "phase1-smoke"):
        args += ["--exclude", f"benchmarks/{name}.jsonl"]
    out = subprocess.run([sys.executable, str(ROOT / "benchmarks" / "generate_math.py"), *args,
                          "--id-prefix", "h", "--wider", "--extra"], capture_output=True, text=True, check=True, cwd=ROOT)
    assert out.stdout == path.read_text(encoding="utf-8")


def test_the_third_confirmation_set_repeats_no_prompt():
    new = load_tasks(ROOT / "benchmarks" / "math-confirm3.jsonl")
    assert len(new) == 159 and len({t.prompt for t in new}) == 159
    for level in ("easy", "medium", "hard"):
        assert sum(t.difficulty == level for t in new) == 53
    for other in sorted((ROOT / "benchmarks").glob("*.jsonl")):
        if other.name != "math-confirm3.jsonl":
            assert not {t.prompt for t in new} & {t.prompt for t in load_tasks(other)}, other.name
            assert not {t.task_id for t in new} & {t.task_id for t in load_tasks(other)}, other.name
    for t in new:
        assert check(t, t.reference["answer"], allow_code_execution=False).outcome == "passed", t.task_id
        for d in t.mock["distractors"]:
            assert check(t, d, allow_code_execution=False).outcome == "failed", (t.task_id, d)

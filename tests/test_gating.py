"""ADR 0002: deciding without the check, measured on a recording whose tasks have one."""

from pathlib import Path

import pytest

from dgi.cli import main
from dgi.config import load_config
from dgi.eval.gating import _accepts, gating_comparison, render_gating
from dgi.providers import ModelProvider
from dgi.replay import record
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def pool_config():
    return load_config(ROOT / "configs" / "pool-mock.toml")


@pytest.fixture(scope="module")
def math_tasks():
    return load_tasks(ROOT / "benchmarks" / "math-60.jsonl")[:4]


class Solver(ModelProvider):
    """Right on tasks 001 and 005 (every node), wrong otherwise with an answer of its own, so wrong answers never agree
    (not even up to a constant, as antiderivatives are compared)."""

    def __init__(self, model_id, index, review, shared_wrong=False):
        self.model_id, self.index, self.style, self.shared = model_id, index, review, shared_wrong

    def describe(self):
        return {"prompts": {"template_version": "t", "solve_system": "s", "review_system": "r",
                            "templates": {"solve_prompt": "s", "review_prompt": "r"}},
                "inference": {"model_id": self.model_id}}

    def solve(self, task, *, sample=0):
        right = int(task.task_id.rsplit("-", 1)[1]) % 4 == 1  # 001, 005: math-60 ids are odd
        return {"answer": task.reference["answer"] if right else f"{1000 + (0 if self.shared else self.index)}*x",
                "rationale": "r"}

    def review(self, task, hypothesis):
        if self.style == "reject":
            return {"verdict": "reject", "concerns": ["lacks justification"]}
        right = hypothesis["answer"] == task.reference["answer"]
        return {"verdict": "accept" if right else "reject", "concerns": [] if right else ["wrong value"]}


def _record(cfg, tasks, path, review, shared_wrong=False):
    providers = {n.spec.node_id: Solver(n.spec.model.model_id, i, review, shared_wrong)
                 for i, n in enumerate(cfg.nodes)}
    record(cfg, tasks, path, providers=providers)
    return path


def test_the_rules():
    assert _accepts("accept_all", False, "reject")
    assert _accepts("review", False, "accept") and not _accepts("review", True, "unclear")
    assert _accepts("agree", True, "reject") and not _accepts("agree", False, "accept")
    assert _accepts("agree_review_lowers", True, "unclear") and _accepts("agree_review_lowers", True, "failed")
    assert not _accepts("agree_review_lowers", True, "reject")
    assert _accepts("agree_and_review", True, "accept") and not _accepts("agree_and_review", True, "unclear")


def test_signals_are_scored_against_the_hidden_check(pool_config, math_tasks, tmp_path):
    g = gating_comparison(pool_config, math_tasks, _record(pool_config, math_tasks, tmp_path / "fair", "fair"),
                          resamples=200)
    n = len(pool_config.nodes)
    rules = g["all_triples"]["rules"]
    assert g["all_triples"]["triples"] == len(math_tasks) * n * (n - 1) * (n - 2)
    assert rules["accept_all"]["precision"] == 0.5 and rules["accept_all"]["coverage"] == 1.0
    for r in ("review", "agree", "agree_review_lowers", "agree_and_review"):
        assert rules[r]["precision"] == 1.0 and rules[r]["right_kept"] == 1.0 and rules[r]["coverage"] == 0.5
    assert g["fixed_roles"]["hypothesis"] == "node-a" and g["fixed_roles"]["triples"] == len(math_tasks)
    assert g["self_agree"]["node"] == pool_config.baseline_node_id()
    assert g["self_agree"]["coverage"] == 1.0  # the same answer twice: agreement accepts the wrong ones too
    assert g["self_agree"]["precision"] == 0.5
    assert [c["confirmed"] for c in g["comparisons"]] == [False, False]  # no difference to find
    assert "Deciding without the check" in render_gating(g)


def test_a_reviewer_that_rejects_everything_only_lowers(pool_config, math_tasks, tmp_path):
    g = gating_comparison(pool_config, math_tasks, _record(pool_config, math_tasks, tmp_path / "rej", "reject"),
                          resamples=200)
    rules = g["all_triples"]["rules"]
    assert rules["review"]["accepted"] == rules["agree_review_lowers"]["accepted"] == 0
    assert rules["agree"]["precision"] == 1.0
    lowers = g["comparisons"][1]
    assert lowers["better"] == "agree_review_lowers" and lowers["precision_difference"] is None
    assert not lowers["confirmed"] and lowers["right_kept_ratio"] == 0


def test_a_review_that_catches_shared_errors_is_confirmed_as_a_lowering(pool_config, tmp_path):
    tasks = load_tasks(ROOT / "benchmarks" / "math-60.jsonl")[:8]
    g = gating_comparison(pool_config, tasks, _record(pool_config, tasks, tmp_path / "s", "fair", shared_wrong=True),
                          resamples=400)
    rules = g["all_triples"]["rules"]
    assert rules["agree"]["precision"] == 0.5  # every node gives the same wrong answer: agreement is no help
    assert rules["agree_review_lowers"]["precision"] == 1.0 and rules["agree_review_lowers"]["right_kept"] == 1.0
    agree_vs_review, lowers_vs_agree = g["comparisons"]
    assert not agree_vs_review["confirmed"] and agree_vs_review["precision_difference"] == -0.5
    assert lowers_vs_agree["confirmed"] and lowers_vs_agree["lower_bound"] > 0
    assert lowers_vs_agree["right_kept_ratio"] == 1.0


def test_cli_writes_the_report(pool_config, math_tasks, tmp_path):
    cache = _record(pool_config, math_tasks, tmp_path / "c", "fair")
    out = tmp_path / "out"
    assert main(["gating", "--config", str(ROOT / "configs" / "pool-mock.toml"),
                 "--tasks", str(ROOT / "benchmarks" / "math-60.jsonl"), "--cache", str(cache),
                 "--out", str(out)]) == 0
    # math-60 has more tasks than were recorded: the rest have no answers and are skipped, not an error
    assert (out / "gating.md").exists() and (out / "gating.json").exists()


def test_the_independence_filter_drops_agreement_between_related_nodes(pool_config, math_tasks, tmp_path):
    """node-a and node-d share an operator and a model family, and here give the same wrong answer. Over every
    triple their agreement accepts it; over pairs established as independent (the gate 'agreed' needs) it is gone."""
    providers = {}
    for i, n in enumerate(pool_config.nodes):
        index = 0 if n.spec.node_id == "node-d" else i  # node-d's wrong answers are node-a's
        providers[n.spec.node_id] = Solver(n.spec.model.model_id, index, "fair")
    record(pool_config, math_tasks, tmp_path / "related", providers=providers)
    g = gating_comparison(pool_config, math_tasks, tmp_path / "related", resamples=200)

    ind = g["independent_pairs"]
    blocked = {(p["a"], p["b"]): p["reasons"] for p in ind["pairs"] if not p["established"]}
    assert set(blocked) == {("node-a", "node-d"), ("node-b", "node-f")}
    assert {"same operator", "same model family"} <= set(blocked[("node-a", "node-d")])
    n = len(pool_config.nodes)
    independent_ordered = n * (n - 1) - 2 * len(blocked)
    assert ind["triples"] == len(math_tasks) * independent_ordered * (n - 2)

    assert g["all_triples"]["rules"]["agree"]["precision"] < 1.0  # a/d agreeing on a wrong answer
    assert ind["rules"]["agree"]["precision"] == 1.0
    assert ind["rules"]["agree"]["right_kept"] == 1.0
    assert len(ind["comparisons"]) == len(g["comparisons"])
    md = render_gating(g)
    assert "## Pairs established as independent" in md and "| node-a / node-d | no | same operator" in md

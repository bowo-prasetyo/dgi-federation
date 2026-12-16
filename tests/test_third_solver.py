"""The third-solver analysis (ADR 0003 §7): would a third independent node make agreement safer?"""

from fractions import Fraction
from itertools import combinations
from pathlib import Path

import pytest

from dgi.acceptance import POLICIES, decide
from dgi.config import load_config
from dgi.eval.third import independent_pairs, render_third_solver, third_solver
from dgi.providers import ModelProvider, ProviderError
from dgi.replay import record
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent


class Fixed(ModelProvider):
    """Answers from a table: task id -> answer, or None for a failed call."""

    def __init__(self, model_id, table):
        self.model_id, self.table = model_id, table

    def solve(self, task, *, sample=0):
        a = self.table.get(task.task_id, "nothing")
        if a is None:
            raise ProviderError("simulated outage")
        return {"answer": a, "rationale": "r"}

    def review(self, task, hypothesis):
        return {"verdict": "accept", "concerns": []}


@pytest.fixture(scope="module")
def setup(tmp_path_factory):
    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    tasks = load_tasks(ROOT / "benchmarks" / "nocheck-confirm.jsonl")[:2]
    return cfg, tasks


def test_counts_two_and_three_way_agreement(setup, tmp_path):
    cfg, tasks = setup
    t1, t2 = tasks
    nodes = [n.spec.node_id for n in cfg.nodes]
    ind = independent_pairs(cfg)
    assert 0 < len(ind) < len(nodes) * (len(nodes) - 1) // 2  # the mock pool has related nodes too
    # Task 1: an independent pair shares a wrong answer, the rest are right.
    # Task 2: the first node's call fails and nobody agrees.
    w1, w2 = sorted(next(iter(ind)))
    wrong = t1.mock["distractors"][0]
    table = {n: {t1.task_id: (wrong if n in (w1, w2) else _reference(t1)),
                 t2.task_id: (None if i == 0 else str(1000 + i))} for i, n in enumerate(nodes)}
    providers = {c.spec.node_id: Fixed(c.spec.model.model_id, table[c.spec.node_id]) for c in cfg.nodes}
    record(cfg, tasks, tmp_path, providers=providers, baseline_samples=1)
    r = third_solver(cfg, tasks, tmp_path)
    g = r["groups"]["all"]

    # The same counts, by brute force over the independent pairs.
    right_pairs, three_right = 0, Fraction(0)
    for a, b in combinations(nodes, 2):
        if frozenset((a, b)) not in ind or {a, b} & {w1, w2}:
            continue
        right_pairs += 1
        thirds = [c for c in nodes if c not in (a, b) and frozenset((a, c)) in ind and frozenset((b, c)) in ind]
        if thirds:
            three_right += Fraction(sum(1 for c in thirds if c not in (w1, w2)), len(thirds))
    assert g["two_way"] == {"right": right_pairs, "wrong": 1, "unscored": 0}
    assert g["three_way"]["wrong"] == 0 and g["wrong_caught"] == 1.0
    assert abs(g["three_way"]["right"] - float(three_right)) < 1e-9
    assert g["tasks_with_agreement"] == 1  # task 2: no agreement, and the failed call is left out
    assert "Three-way" in render_third_solver(r)


def _reference(task):
    return task.reference["accepted_answers"][0]


def test_the_profiles_are_named_and_never_accept_more_than_the_default():
    assert POLICIES["reviewed"] == {"partial_check": "reviewer_accepts", "agreed": "reviewer_accepts"}
    assert POLICIES["high_stakes"] == {"partial_check": "never", "agreed": "never"}
    agreed = {"status": "agreed", "candidate_from": "hypothesis",
              "checks": {"hypothesis": {"outcome": "not_applicable", "complete": False},
                         "derivation": {"outcome": "not_applicable", "complete": False}}}
    assert decide(POLICIES["reviewed"], **agreed, verdict="accept")["accepted"]
    assert not decide(POLICIES["reviewed"], **agreed, verdict="unclear")["accepted"]
    assert not decide(POLICIES["high_stakes"], **agreed, verdict="accept")["accepted"]
    complete = {"status": "supported", "candidate_from": "hypothesis",
                "checks": {"hypothesis": {"outcome": "passed", "complete": True},
                           "derivation": {"outcome": "passed", "complete": True}}}
    assert decide(POLICIES["high_stakes"], **complete, verdict="reject")["accepted"]  # a complete check always is

"""The third-solver analysis (ADR 0003 §7): would a third independent node make agreement safer?"""

from dataclasses import replace
from fractions import Fraction
from itertools import combinations
from pathlib import Path

import pytest

from dgi import acceptance, diversity, selection
from dgi.acceptance import POLICIES, decide
from dgi.config import build_federation, load_config
from dgi.eval.third import independent_pairs, render_third_solver, third_solver
from dgi.providers import ModelProvider, ProviderError
from dgi.registry import RegistryError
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
    assert POLICIES["high_stakes"] == {"partial_check": "never", "agreed": "third_agrees"}  # ADR 0005
    agreed = {"status": "agreed", "candidate_from": "hypothesis",
              "checks": {"hypothesis": {"outcome": "not_applicable", "complete": False},
                         "derivation": {"outcome": "not_applicable", "complete": False}}}
    assert decide(POLICIES["reviewed"], **agreed, verdict="accept")["accepted"]
    assert not decide(POLICIES["reviewed"], **agreed, verdict="unclear")["accepted"]
    assert not decide(POLICIES["high_stakes"], **agreed, verdict="accept")["accepted"]  # no third solver
    assert not decide(POLICIES["high_stakes"], **agreed, verdict="accept", third=False)["accepted"]
    assert decide(POLICIES["high_stakes"], **agreed, verdict="unclear", third=True)["accepted"]
    complete = {"status": "supported", "candidate_from": "hypothesis",
                "checks": {"hypothesis": {"outcome": "passed", "complete": True},
                           "derivation": {"outcome": "passed", "complete": True}}}
    assert decide(POLICIES["high_stakes"], **complete, verdict="reject")["accepted"]  # a complete check always is


# -- the third independent solver in a workflow (ADR 0005) ------------------------------


def _fed(policy, tasks, providers=None):
    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    cfg = replace(cfg, selection=replace(cfg.selection, acceptance=policy))
    return build_federation(cfg, tasks, providers=providers)


@pytest.fixture(scope="module")
def nocheck():
    return load_tasks(ROOT / "benchmarks" / "nocheck-confirm.jsonl")[:30]


def test_high_stakes_draws_a_third_solver_for_agreed_answers_only(nocheck):
    fed = _fed("high_stakes", nocheck)
    results = [fed.workflow.run(t) for t in nocheck]
    agreed = [r for r in results if r.status == "agreed"]
    assert agreed and any(r.accepted_answer for r in agreed)
    for r in results:
        wf = fed.registry.workflow(r.workflow_id)
        if r.status != "agreed":
            assert "corroboration" not in r.record and wf.corroboration is None
            continue
        third = r.record["corroboration"]
        assert r.record["acceptance"]["accepted"] is third["agrees"]
        holder = wf.holder(selection.CORROBORATION)
        if holder is not None:
            ops = {a["operator_id"] for a in wf.current if a["role"] in selection.ROLES}
            assert holder["operator_id"] not in ops
            for role in ("hypothesis", "derivation"):
                a, b = (fed.registry.node(holder["node_id"]), fed.registry.node(wf.holder(role)["node_id"]))
                assert diversity.independence(diversity.pair_relationships(a, b))["established"]
            assert r.model_calls == 4
        # The floor: nothing accepted that the default would not accept from the same record.
        if r.accepted_answer is not None:
            assert acceptance.would_accept(r.record, acceptance.DEFAULT)
    fed.registry.verify_log()


def test_a_third_solver_that_disagrees_blocks_acceptance(nocheck):
    """Everyone gives the reference answer except one node; where it is the third solver, the agreed
    answer is not accepted, and where it is not, it is."""
    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    dissenter = cfg.nodes[-1].spec.node_id
    table = {c.spec.node_id: {t.task_id: (t.mock["distractors"][0] if c.spec.node_id == dissenter
                                          else t.reference["accepted_answers"][0]) for t in nocheck}
             for c in cfg.nodes}
    providers = {c.spec.node_id: Fixed(c.spec.model.model_id, table[c.spec.node_id]) for c in cfg.nodes}
    fed = _fed("high_stakes", nocheck, providers)
    seen = {True: 0, False: 0}
    for t in nocheck:
        r = fed.workflow.run(t)
        if r.status != "agreed":
            continue
        holder = fed.registry.workflow(r.workflow_id).holder(selection.CORROBORATION)
        by_dissenter = holder is not None and holder["node_id"] == dissenter
        assert r.record["corroboration"]["agrees"] is (not by_dissenter and holder is not None)
        seen[by_dissenter] += 1
    assert seen[True] and seen[False]


def test_the_default_policy_never_asks_for_a_third_solver(nocheck):
    fed = _fed("default", nocheck[:10])
    for t in nocheck[:10]:
        r = fed.workflow.run(t)
        assert "corroboration" not in r.record and r.model_calls <= 3


def test_a_silent_third_solver_moves_on_and_none_left_means_not_accepted(nocheck):
    fed = _fed("high_stakes", nocheck)
    for n in fed.nodes.values():  # every node goes silent once the three roles are in
        n.provider._real_solve = n.provider.solve
    calls = {}

    def gate(node):
        def solve(task, *, sample=0):
            wid = [w for w in fed.registry.state.workflows.values() if w.body["task_id"] == task.task_id][-1]
            if wid.holder(selection.CORROBORATION) and wid.holder(selection.CORROBORATION)["node_id"] == node:
                calls[node] = calls.get(node, 0) + 1
                raise ProviderError("simulated outage")
            return fed.nodes[node].provider._real_solve(task, sample=sample)
        return solve
    for node_id, n in fed.nodes.items():
        n.provider.solve = gate(node_id)
    for t in nocheck:
        r = fed.workflow.run(t)
        if r.status == "agreed":
            wf = fed.registry.workflow(r.workflow_id)
            assert r.record["corroboration"] == {"answer": None, "agrees": False}
            assert r.accepted_answer is None
            assert all(w["role"] == selection.CORROBORATION and w["reason"] == "no_answer" for w in wf.withdrawals)
            assert r.ran
    assert calls
    fed.registry.verify_log()


def test_the_registry_draws_a_third_solver_only_when_the_policy_asks_and_the_roles_are_in(nocheck):
    fed = _fed("default", nocheck[:1])
    r = fed.workflow.run(nocheck[0])
    with pytest.raises(RegistryError, match="does not ask for a third"):
        fed.registry.assign_corroboration(fed.registry.prepare_corroboration(r.workflow_id, ""))
    fed = _fed("high_stakes", nocheck[:1])
    fed.workflow._assign(nocheck[0], "wf-early.r1000")
    with pytest.raises(RegistryError, match="only after"):
        fed.registry.assign_corroboration(fed.registry.prepare_corroboration("wf-early.r1000", ""))


def test_third_agrees_is_for_agreed_answers_only():
    with pytest.raises(ValueError, match="'agreed' only"):
        acceptance.validate({"partial_check": "third_agrees", "agreed": "never"})

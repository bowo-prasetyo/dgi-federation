"""Configuration G (ADR 0001 §16): F plus a preference against pairs whose errors are correlated."""

from dataclasses import replace
from fractions import Fraction
from math import comb
from pathlib import Path

import pytest

from dgi import records, selection
from dgi.config import build_federation, load_config
from dgi.eval.experiment import run_experiment
from dgi.registry import RegistryError, _check_requirements
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent


def _req(**pc):
    return {"mode": "complementary_pairs", "independence": "default", "insufficient_policy": "run_weaker",
            "task_kind": "math",
            "reviewer_eligibility": {"min_reviews": 3, "max_missed_permille": 700, "max_false_rejection_permille": 300},
            "paired_contributor_eligibility": {"min_discordant": 10, "max_p_permille": 50, "min_operators": 3},
            "pair_complementarity": {"min_pairs": 20, "max_p_permille": 50, **pc}}


def _entry(node_id, operator, family, co=None):
    return {"node_id": node_id, "operator_id": operator, "capabilities": ["math"], "infrastructure": [],
            "runtime_provenance_id": "sha256:" + "0" * 64, "model_provenance_id": "sha256:" + "1" * 64,
            "model": {"model_id": f"m-{node_id}", "family": family, "provider": "mock",
                      "lineage_status": "declared", "known_ancestors": []},
            "review_records": {}, "contribution_records": {}, "pairing_records": {},
            "co_failure_records": co or {}}


def _co(pairs, self_wrong, other_wrong, both):
    return {"math": {"pairs": pairs, "self_wrong": self_wrong, "other_wrong": other_wrong, "both_wrong": both}}


def test_the_co_failure_test_is_fishers_exact_test():
    assert selection.co_failure_p(20, 10, 10, 10) == Fraction(1, comb(20, 10))  # every error shared
    assert selection.co_failure_p(20, 10, 10, 0) == 1  # none shared: nothing to see
    p = selection.co_failure_p(20, 10, 10, 5)
    assert Fraction(1, 2) < p < 1  # what chance gives
    assert selection.co_failure_p(0, 0, 0, 0) == 1


def test_a_pair_is_correlated_only_on_enough_evidence():
    a = _entry("a", "op-a", "x", co={"b": _co(20, 10, 10, 10)})
    b = _entry("b", "op-b", "y")
    assert selection.correlated(a, b, _req())
    assert not selection.correlated(a, b, _req(min_pairs=21))  # too few shared workflows yet
    a["co_failure_records"]["b"] = _co(20, 10, 10, 5)
    assert not selection.correlated(a, b, _req())


def test_the_draw_avoids_a_correlated_pair_where_the_pool_allows():
    # Every derivation candidate but one failed together with every hypothesis candidate.
    ids = ["n1", "n2", "n3", "n4"]
    pool = [_entry(n, f"op-{n}", f"fam-{n}") for n in ids]
    for e in pool:
        for other in ids:
            if other != e["node_id"] and "n4" not in (other, e["node_id"]):
                e["co_failure_records"][other] = _co(20, 10, 10, 10)
    for i in range(20):
        r = selection.draw(pool, f"sha256:seed-{i}", "wf", _req())
        roles = {a["role"]: a["node_id"] for a in r["assignments"]}
        assert "n4" in (roles["hypothesis"], roles["derivation"]), r
        assert r["correlated_pairs"] == ["n1|n2", "n1|n3", "n2|n3"]
        assert r["outcome"] == "assigned" and r["preferences"] == [selection.C_DER_INDEPENDENT,
                                                                   selection.C_PAIR_UNCORRELATED]


def test_the_pair_preference_is_dropped_before_independence():
    # Two candidates only: the pair is correlated, and n1/n2 is the only independent pair.
    pool = [_entry("n1", "op-1", "x", co={"n2": _co(20, 10, 10, 10)}),
            _entry("n2", "op-2", "y", co={"n1": _co(20, 10, 10, 10)}),
            _entry("n3", "op-3", "x")]  # same family as n1: not independent of it
    r = selection.draw(pool, "sha256:s", "wf", _req())
    roles = {a["role"]: a["node_id"] for a in r["assignments"]}
    assert r["outcome"] == "assigned"  # a preference, never a weakening
    assert {roles["hypothesis"], roles["derivation"]} in ({"n1", "n2"}, {"n2", "n3"})
    assert selection.independent(*(next(e for e in pool if e["node_id"] == roles[x])
                                   for x in ("hypothesis", "derivation")))["established"]


def test_co_failure_records_are_kept_for_both_orders():
    rec: dict = {}
    synthesis = {"objective_checks": [{"subject": "hypothesis", "outcome": "failed"},
                                      {"subject": "derivation", "outcome": "passed", "complete": True}],
                 "limitations": [], "review": {"verdict": "reject"}}
    records.apply_synthesis(rec, task_kind="math", holders={"hypothesis": "h", "derivation": "d", "review": "r"},
                            record=synthesis)
    assert rec["co_failure"]["h"]["d"]["math"] == {"pairs": 1, "self_wrong": 1, "other_wrong": 0, "both_wrong": 0}
    assert rec["co_failure"]["d"]["h"]["math"] == {"pairs": 1, "self_wrong": 0, "other_wrong": 1, "both_wrong": 0}


def test_requirements_for_g_are_checked():
    _check_requirements(_req())
    bad = _req()
    del bad["pair_complementarity"]
    with pytest.raises(RegistryError, match="pair_complementarity is required"):
        _check_requirements(bad)
    with pytest.raises(RegistryError, match="needs integers"):
        _check_requirements(_req(max_p_permille=2000))
    f = {**_req(), "mode": "paired_contributors"}
    with pytest.raises(RegistryError, match="only for, mode 'complementary_pairs'"):
        _check_requirements(f)


def test_only_g_pools_carry_co_failure_records_and_the_ledger_verifies():
    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    tasks = load_tasks(ROOT / "benchmarks" / "math-120.jsonl")[:4]
    for mode, carries in (("paired_contributors", False), ("complementary_pairs", True)):
        fed = build_federation(replace(cfg, selection=replace(cfg.selection, mode=mode)), tasks)
        results = [fed.workflow.run(t) for t in tasks]
        wf = fed.registry.workflow(results[-1].workflow_id)
        assert all(("co_failure_records" in e) == carries for e in wf.pool), mode
        assert ("correlated_pairs" in wf.assignment) == carries
        fed.registry.verify_log()


def test_the_experiment_runs_g_next_to_f():
    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    tasks = load_tasks(ROOT / "benchmarks" / "math-120.jsonl")[:6]
    report = run_experiment(cfg, tasks, seeds=2, configurations=("F", "G"))
    assert set(report["configurations"]) == {"F", "G"} and "F_vs_G" in report["paired"]

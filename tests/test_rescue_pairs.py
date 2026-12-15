"""Configuration H (ADR 0001 §19): F plus a preference against derivation partners shown to rescue
the hypothesis node worse than its other partners do."""

from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import pytest

from dgi import selection
from dgi.config import build_federation, load_config
from dgi.eval.experiment import run_experiment
from dgi.registry import RegistryError, _check_requirements
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent


def _req(**pr):
    return {"mode": "rescue_pairs", "independence": "default", "insufficient_policy": "run_weaker",
            "task_kind": "math",
            "reviewer_eligibility": {"min_reviews": 3, "max_missed_permille": 700, "max_false_rejection_permille": 300},
            "paired_contributor_eligibility": {"min_discordant": 10, "max_p_permille": 50, "min_operators": 3},
            "pair_rescue": {"min_failures": 10, "max_p_permille": 50, **pr}}  # explicit values for the unit tests


def _entry(node_id, operator, family, co=None):
    return {"node_id": node_id, "operator_id": operator, "capabilities": ["math"], "infrastructure": [],
            "runtime_provenance_id": "sha256:" + "0" * 64, "model_provenance_id": "sha256:" + "1" * 64,
            "model": {"model_id": f"m-{node_id}", "family": family, "provider": "mock",
                      "lineage_status": "declared", "known_ancestors": []},
            "review_records": {}, "contribution_records": {}, "pairing_records": {},
            "co_failure_records": co or {}}


def _co(self_wrong, both):
    """h's record against a partner: h wrong ``self_wrong`` times, the partner wrong too ``both`` of them."""
    return {"math": {"pairs": 40, "self_wrong": self_wrong, "other_wrong": both, "both_wrong": both}}


def test_the_rescue_test_is_fishers_exact_test_lower_tail():
    assert selection.rescue_p(10, 0, 10, 10) == Fraction(1, 184756)  # 0 of 10 against 10 of 10: C(20,10)
    assert selection.rescue_p(10, 10, 10, 0) == 1  # rescued every time: nothing against it
    assert selection.rescue_p(0, 0, 10, 5) == 1  # no evidence
    assert Fraction(1, 2) < selection.rescue_p(10, 5, 10, 5) < 1  # what chance gives


def test_a_partner_is_a_poor_rescuer_only_on_enough_evidence():
    h = _entry("h", "op-h", "x", co={"d": _co(10, 9), "e": _co(10, 1), "f": _co(10, 2)})
    d = _entry("d", "op-d", "y")
    assert selection.poor_rescuer(h, d, _req())  # rescued 1 in 10, the others 17 in 20
    assert not selection.poor_rescuer(h, d, _req(min_failures=11))  # too few failures of h with d yet
    assert not selection.poor_rescuer(h, _entry("e", "op-e", "z"), _req())  # a good rescuer
    h["co_failure_records"]["d"] = _co(10, 3)
    assert not selection.poor_rescuer(h, d, _req())


def test_rescue_is_read_in_the_hypothesis_nodes_direction():
    # d rescues h poorly; h rescues d well. Only h>d is excluded.
    h = _entry("h", "op-h", "x", co={"d": _co(10, 10), "e": _co(10, 0)})
    d = _entry("d", "op-d", "y", co={"h": _co(10, 0), "e": _co(10, 0)})
    e = _entry("e", "op-e", "z")
    assert selection.poor_rescuers([h, d, e], _req()) == ["h>d"]


def test_the_draw_avoids_a_poor_rescuer_where_the_pool_allows():
    ids = ["n1", "n2", "n3", "n4"]
    pool = [_entry(n, f"op-{n}", f"fam-{n}") for n in ids]
    for e in pool:  # every node is rescued well by n4 and poorly by the others
        others = [x for x in ids if x != e["node_id"]]
        e["co_failure_records"] = {x: _co(15, 0 if x == "n4" else 14) for x in others}
    for i in range(20):
        r = selection.draw(pool, f"sha256:seed-{i}", "wf", _req())
        roles = {a["role"]: a["node_id"] for a in r["assignments"]}
        assert r["outcome"] == "assigned" and r["preferences"] == [selection.C_DER_INDEPENDENT,
                                                                   selection.C_PAIR_RESCUES]
        if roles["hypothesis"] != "n4":
            assert roles["derivation"] == "n4", r  # n4 is the only partner not excluded


def test_the_rescue_preference_is_dropped_before_independence():
    # n3 is the only good rescuer of n1, but shares its family: not independent.
    pool = [_entry("n1", "op-1", "x", co={"n2": _co(15, 15), "n3": _co(15, 0)}),
            _entry("n2", "op-2", "y"), _entry("n3", "op-3", "x")]
    r = selection.draw(pool, "sha256:s", "wf", _req())
    assert r["outcome"] == "assigned"  # a preference, never a weakening
    roles = {a["role"]: a["node_id"] for a in r["assignments"]}
    assert selection.independent(*(next(e for e in pool if e["node_id"] == roles[x])
                                   for x in ("hypothesis", "derivation")))["established"]


def test_requirements_for_h_are_checked():
    _check_requirements(_req())
    bad = _req()
    del bad["pair_rescue"]
    with pytest.raises(RegistryError, match="pair_rescue is required"):
        _check_requirements(bad)
    with pytest.raises(RegistryError, match="needs integers"):
        _check_requirements(_req(max_p_permille=2000))
    with pytest.raises(RegistryError, match="only for, mode 'rescue_pairs'"):
        _check_requirements({**_req(), "mode": "paired_contributors"})


def test_h_pools_carry_co_failure_records_and_the_ledger_verifies():
    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    tasks = load_tasks(ROOT / "benchmarks" / "math-120.jsonl")[:6]
    fed = build_federation(replace(cfg, selection=replace(cfg.selection, mode="rescue_pairs")), tasks)
    results = [fed.workflow.run(t) for t in tasks]
    wf = fed.registry.workflow(results[-1].workflow_id)
    assert all("co_failure_records" in e for e in wf.pool) and "poor_rescuers" in wf.assignment
    assert wf.requirements["pair_rescue"] == {"min_failures": 5, "max_p_permille": 50}
    fed.registry.verify_log()


def test_the_experiment_runs_h_next_to_f():
    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    tasks = load_tasks(ROOT / "benchmarks" / "math-120.jsonl")[:6]
    report = run_experiment(cfg, tasks, seeds=2, configurations=("F", "H"))
    assert set(report["configurations"]) == {"F", "H"} and "F_vs_H" in report["paired"]

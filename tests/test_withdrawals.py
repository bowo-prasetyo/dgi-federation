"""Withdrawals in the paired record (ADR 0001 §15): an operator's own withdrawal from a solving role
counts as a lost pair; a requester's unverifiable claim of unavailability does not."""

from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import pytest

from dgi import selection
from dgi.config import _key, build_federation, load_config
from dgi.registry import build_withdrawal_request
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def cfg():
    c = load_config(ROOT / "configs" / "pool-mock.toml")
    return replace(c, selection=replace(c.selection, mode="paired_contributors"))


@pytest.fixture(scope="module")
def tasks():
    return load_tasks(ROOT / "benchmarks" / "math-120.jsonl")


def _withdraw(fed, cfg, wid, role, *, by="operator"):
    reg = fed.registry
    holder = reg.workflow(wid).holder(role)
    if by == "operator":
        key, signer, reason = _key(cfg, None, f"operator-{holder['operator_id']}"), holder["operator_id"], "withdrawn"
    else:
        key, signer, reason = fed.requester.key, fed.requester.requester_id, "unavailable"
    req = build_withdrawal_request(reg.network_id, workflow_id=wid, role=role, node_id=holder["node_id"],
                                   reason=reason, signer_kind=by, signer_id=signer, key=key)
    reg.record_withdrawal(reg.prepare_withdrawal(req))
    return holder["node_id"]


def _assigned(fed, task, wid):
    fed.workflow._assign(task, wid)
    return fed.registry.workflow(wid)


def test_an_operator_withdrawal_from_a_solving_role_is_a_lost_pair(cfg, tasks):
    fed = build_federation(cfg, tasks[:1])
    _assigned(fed, tasks[0], "wf-1")
    node = _withdraw(fed, cfg, "wf-1", "derivation")
    assert fed.registry.state.records["withdrawal"] == {node: {"math": {"withdrawn": 1}}}
    # The next workflow's frozen pool carries it, and the paired record counts it as lost.
    wf = _assigned(fed, tasks[0], "wf-2")
    entry = next(e for e in wf.pool if e["node_id"] == node)
    assert entry["pairing_records"]["math"] == {"pairs": 0, "won": 0, "lost": 0, "withdrawn": 1}
    assert selection.paired_record(entry, "math") == (0, 1)
    fed.registry.verify_log()  # a replica that replays the ledger counts the same


@pytest.mark.parametrize(("role", "by"), [("derivation", "requester"), ("review", "operator")])
def test_unavailability_claims_and_review_withdrawals_do_not_count(cfg, tasks, role, by):
    fed = build_federation(cfg, tasks[:1])
    _assigned(fed, tasks[0], "wf-1")
    _withdraw(fed, cfg, "wf-1", role, by=by)
    assert "withdrawal" not in fed.registry.state.records
    wf = _assigned(fed, tasks[0], "wf-2")
    assert not any("withdrawn" in kind for e in wf.pool for kind in e["pairing_records"].values())
    assert sum(fed.registry.state.withdrawals_by_operator.values()) == 1  # still in the public record


def test_pools_without_operator_withdrawals_are_unchanged(cfg, tasks):
    fed = build_federation(cfg, tasks[:2])
    for t in tasks[:2]:
        fed.workflow.run(t)
    wf = _assigned(fed, tasks[0], "wf-x")
    assert all(set(rec) == {"pairs", "won", "lost"} for e in wf.pool for rec in e["pairing_records"].values())


def test_repeated_withdrawals_exclude_a_node_by_the_same_sign_test():
    req = {"mode": "paired_contributors", "independence": "default", "insufficient_policy": "run_weaker",
           "task_kind": "math", "paired_contributor_eligibility": {"min_discordant": 10, "max_p_permille": 50,
                                                                    "min_operators": 3}}
    entry = {"node_id": "n", "pairing_records": {"math": {"pairs": 4, "won": 1, "lost": 1, "withdrawn": 8}}}
    assert selection.paired_record(entry, "math") == (1, 9)
    assert selection.sign_test_p(1, 9) == Fraction(11, 1024) and selection.paired_excluded(entry, req)
    entry["pairing_records"]["math"]["withdrawn"] = 0
    assert not selection.paired_excluded(entry, req)  # 1 won, 1 lost: a newcomer

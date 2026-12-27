"""Liveness (ADR 0004): silence is a liveness event, not an epistemic result.

A withdrawal, a reply without an answer and a missed deadline each move the role on to the next
node of the same draw. None is checked, scored or counted as a lost pair; each is counted in the
node's liveness record, and the liveness gate keeps a node whose roles often move on out of draws.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from dgi import selection
from dgi.config import _key, build_federation, load_config
from dgi.keys import KeyPair
from dgi.registry import RegistryError, build_missed_deadline, build_withdrawal_request
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def cfg():
    c = load_config(ROOT / "configs" / "pool-mock.toml")
    return replace(c, selection=replace(c.selection, mode="paired_contributors", deadline=6))


@pytest.fixture(scope="module")
def tasks():
    return load_tasks(ROOT / "benchmarks" / "math-120.jsonl")


def _assigned(fed, task, wid):
    fed.workflow._assign(task, wid)
    return fed.registry.workflow(wid)


def _withdraw(fed, cfg, wid, role):
    reg = fed.registry
    holder = reg.workflow(wid).holder(role)
    req = build_withdrawal_request(reg.network_id, workflow_id=wid, role=role, node_id=holder["node_id"],
                                   reason="withdrawn", signer_kind="operator", signer_id=holder["operator_id"],
                                   key=_key(cfg, None, f"operator-{holder['operator_id']}"))
    reg.record_withdrawal(reg.prepare_withdrawal(req))
    return holder["node_id"]


def _pass_deadline(fed, wid, role, node_id):
    reg = fed.registry
    expires = reg.role_deadline(reg.workflow(wid), role, node_id)
    while reg.height <= expires:
        reg.append_beacon(reg.network_id)


# -- the three events -----------------------------------------------------------

def test_an_operator_withdrawal_is_a_liveness_event_not_a_lost_pair(cfg, tasks):
    fed = build_federation(cfg, tasks[:1])
    _assigned(fed, tasks[0], "wf-1.r1000")
    node = _withdraw(fed, cfg, "wf-1.r1000", "derivation")
    rec = fed.registry.state.records
    assert rec["liveness"][node]["withdrawn"] == 1 and "pairing" not in rec
    entry = next(e for e in _assigned(fed, tasks[0], "wf-2.r1000").pool if e["node_id"] == node)
    assert entry["liveness_records"]["withdrawn"] == 1
    assert selection.paired_record(entry, "math") == (0, 0)  # ADR 0001 §15's lost pair is gone
    fed.registry.verify_log()


def test_no_answer_is_signed_by_the_node_itself(cfg, tasks):
    fed = build_federation(cfg, tasks[:1])
    reg = fed.registry
    holder = _assigned(fed, tasks[0], "wf-1.r1000").holder("hypothesis")
    base = {"workflow_id": "wf-1.r1000", "role": "hypothesis", "node_id": holder["node_id"], "reason": "no_answer"}
    by_operator = build_withdrawal_request(reg.network_id, **base, signer_kind="operator",
                                           signer_id=holder["operator_id"],
                                           key=_key(cfg, None, f"operator-{holder['operator_id']}"))
    with pytest.raises(RegistryError, match="'no_answer' by the node itself"):
        reg.record_withdrawal(reg.prepare_withdrawal(by_operator))
    forged = build_withdrawal_request(reg.network_id, **base, signer_kind="node", signer_id=holder["node_id"],
                                      key=KeyPair.generate())
    with pytest.raises(RegistryError, match="invalid withdrawal signature"):
        reg.record_withdrawal(reg.prepare_withdrawal(forged))
    own = build_withdrawal_request(reg.network_id, **base, signer_kind="node", signer_id=holder["node_id"],
                                   key=fed.nodes[holder["node_id"]].key)
    reg.record_withdrawal(reg.prepare_withdrawal(own))
    assert reg.state.records["liveness"][holder["node_id"]]["no_answer"] == 1


def test_a_missed_deadline_is_checked_against_the_ledger_not_anyone_s_word(cfg, tasks):
    fed = build_federation(cfg, tasks[:1])
    reg = fed.registry
    wf = _assigned(fed, tasks[0], "wf-1.r1000")
    holder = wf.holder("review")
    grant = wf.grants[reg.active_grant(wf, "review", holder["node_id"])]
    assert reg.role_deadline(wf, "review", holder["node_id"]) == grant["constraints"]["valid_from"] + 6
    missed = build_missed_deadline(reg.network_id, workflow_id="wf-1.r1000", role="review", node_id=holder["node_id"])
    with pytest.raises(RegistryError, match="the deadline has not passed"):
        reg.record_withdrawal(reg.prepare_withdrawal(missed))
    _pass_deadline(fed, "wf-1.r1000", "review", holder["node_id"])
    signed = {**missed, "signature": "x"}
    with pytest.raises(RegistryError, match="carries no signature"):
        reg.record_withdrawal(reg.prepare_withdrawal(signed))
    reg.record_withdrawal(reg.prepare_withdrawal(missed))
    assert wf.holder("review")["operator_id"] != holder["operator_id"]
    assert reg.state.records["liveness"][holder["node_id"]]["missed_deadline"] == 1
    reg.verify_log()


def test_a_late_contribution_is_refused(cfg, tasks):
    """The deadline is the grant's lifetime: after it, nothing the holder sends is recorded."""
    fed = build_federation(cfg, tasks[:1])
    wf = _assigned(fed, tasks[0], "wf-1.r1000")
    holder = wf.holder("hypothesis")
    node = fed.nodes[holder["node_id"]]
    grant = fed.registry.active_grant(wf, "hypothesis", holder["node_id"])
    late = node.solve(tasks[0], "wf-1.r1000", 1, "hypothesis", role="hypothesis", grant_id=grant)
    _pass_deadline(fed, "wf-1.r1000", "hypothesis", holder["node_id"])
    with pytest.raises(RegistryError, match="too late"):
        fed.registry.record_checkpoint(late.checkpoint)


def test_the_requester_cannot_move_a_role_by_claiming_unavailability(cfg, tasks):
    fed = build_federation(cfg, tasks[:1])
    reg = fed.registry
    holder = _assigned(fed, tasks[0], "wf-1.r1000").holder("derivation")
    claim = build_withdrawal_request(reg.network_id, workflow_id="wf-1.r1000", role="derivation",
                                     node_id=holder["node_id"], reason="unavailable", signer_kind="requester",
                                     signer_id=fed.requester.requester_id, key=fed.requester.key)
    with pytest.raises(RegistryError, match="as is 'unavailable'"):  # the node's word, and nobody else's (ADR 0013)
        reg.record_withdrawal(reg.prepare_withdrawal(claim))
    assert reg.workflow("wf-1.r1000").holder("derivation") == holder


# -- in a running workflow ----------------------------------------------------------

def test_a_silent_reviewer_is_replaced_and_never_counts_as_no_rejection(cfg, tasks):
    """The gap ADR 0004 closes: a review with no verdict used to pass 'no rejection'."""
    from dgi.providers import ProviderError

    nocheck = load_tasks(ROOT / "benchmarks" / "nocheck-confirm.jsonl")[:12]
    fed = build_federation(cfg, nocheck)

    def silent(task, hypothesis):
        raise ProviderError("simulated outage")
    fed.nodes["node-d"].provider.review = silent
    results = [fed.workflow.run(t) for t in nocheck]
    for r in results:
        if r.ran:
            assert r.roles["review"] != "node-d"
            assert r.record["review"]["verdict"] in ("accept", "reject", "unclear")
    moved = [w for r in results for w in fed.registry.workflow(r.workflow_id).withdrawals]
    assert moved and all((w["node_id"], w["role"], w["reason"]) == ("node-d", "review", "no_answer") for w in moved)
    assert any(r.status == "agreed" for r in results)  # the case the old default accepted on silence
    assert "node-d" not in fed.registry.state.records.get("review", {})
    fed.registry.verify_log()


# -- the liveness gate ----------------------------------------------------------------

REQ = {"mode": "paired_contributors", "independence": "default", "insufficient_policy": "run_weaker",
       "task_kind": "math"}


def _entry(node, op, missed=0, assigned=0):
    e = {"node_id": node, "operator_id": op, "capabilities": ["math"]}
    if missed:
        e["liveness_records"] = {"assigned": assigned, "withdrawn": 0, "no_answer": missed, "missed_deadline": 0}
    return e


def test_the_gate_leaves_out_a_node_that_often_goes_silent():
    pool = [_entry("a", "o1", missed=10, assigned=20), _entry("b", "o2"), _entry("c", "o3"), _entry("d", "o4")]
    live, out, back = selection.live_pool(pool, REQ)
    assert out == ["a"] and back == [] and [e["node_id"] for e in live] == ["b", "c", "d"]
    pool[0]["liveness_records"]["no_answer"] = 5  # 25%: at the threshold, not over it
    assert selection.live_pool(pool, REQ)[1] == []
    pool[0]["liveness_records"] = {"assigned": 19, "no_answer": 19}  # fewer than min_assigned grants: a newcomer
    assert selection.live_pool(pool, REQ)[1] == []


def test_the_gate_readmits_the_least_silent_first_when_too_few_operators_are_left():
    pool = [_entry("a", "o1", missed=18, assigned=20), _entry("b", "o2", missed=12, assigned=20),
            _entry("c", "o3", missed=10, assigned=20), _entry("d", "o4")]
    live, out, back = selection.live_pool(pool, REQ)
    assert back == ["c", "b"] and out == ["a"] and len({e["operator_id"] for e in live}) == 3


def test_a_fixed_assignment_is_never_gated():
    pool = [_entry("a", "o1", missed=20, assigned=20)]
    assert selection.live_pool(pool, {**REQ, "mode": "fixed"}) == (pool, [], [])


def test_pools_and_registrations_without_liveness_events_are_unchanged(cfg, tasks):
    fed = build_federation(replace(cfg, selection=replace(cfg.selection, deadline=None)), tasks[:2])
    for t in tasks[:2]:
        fed.workflow.run(t)
    wf = _assigned(fed, tasks[0], "wf-x.r1000")
    assert not any("liveness_records" in e for e in wf.pool)
    assert "deadline" not in wf.requirements and "liveness" not in wf.requirements
    assert "liveness_excluded" not in wf.assignment
    assert all(set(rec) == {"pairs", "won", "lost"} for e in wf.pool for rec in e["pairing_records"].values())


def test_deadline_and_gate_settings_go_into_the_requirements(cfg):
    req = replace(cfg.selection, deadline=12, liveness_max_missed_permille=100).requirements("math")
    assert req["deadline"] == 12 and req["liveness"] == {"min_assigned": 20, "max_missed_permille": 100}
    with pytest.raises(ValueError, match="deadline"):
        replace(cfg.selection, deadline=0)


def test_f_counts_only_nodes_the_gate_lets_through():
    """Found by the first replay: with the gate applied after F's eligibility, F counted a gated
    node towards its minimum pool, re-admitted no one, and the draw ran weaker for no reason."""
    req = selection.SelectionConfig(mode="paired_contributors").requirements("math")
    def node(n, op, won, lost, missed=0):
        e = _entry(n, op, missed=missed, assigned=40 if missed else 0)
        e.update(model={"model_id": n, "family": n, "lineage": {"status": "declared", "known_ancestors": [n]}},
                 runtime_provenance_id=n, infrastructure={}, pairing_records={"math": {"pairs": won + lost,
                                                                                      "won": won, "lost": lost}})
        return e
    # b and e lose to their co-solvers often enough to be excluded by F; c is gated for silence.
    pool = [node("a", "o1", 10, 0), node("b", "o2", 0, 12), node("c", "o3", 8, 2, missed=20),
            node("d", "o4", 9, 1), node("e", "o5", 0, 12)]
    result = selection.draw(pool, "seed", "wf", req)
    assert result["liveness_excluded"] == ["c"]
    assert result["readmitted"]  # F re-admits from the nodes the gate let through
    assert selection.C_CONTRIBUTOR_POOL not in result["weakened"] + result["unmet"]
    assert "c" not in {a["node_id"] for a in result["assignments"]}

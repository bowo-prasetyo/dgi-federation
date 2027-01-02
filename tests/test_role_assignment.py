"""Task-scoped role assignment (ADR 0001): the draw, the ledger records, grants,
withdrawals, synthesis by anyone, and the A-D experiment."""

import copy
from collections import Counter
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import pytest

from dgi import selection
from dgi.config import build_federation, checker_environment, load_config
from dgi.eval.experiment import experiment_markdown, run_experiment
from dgi.keys import KeyPair
from dgi.registry import LocalRegistry, RegistryError, build_withdrawal_request
from dgi.tasks import load_tasks
from dgi.workflow import build_synthesis, reproduce_synthesis

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def pool_config():
    return load_config(ROOT / "configs" / "pool-mock.toml")


@pytest.fixture(scope="module")
def math_tasks():
    return load_tasks(ROOT / "benchmarks" / "math-120.jsonl")


def _entry(node_id, operator, family, caps=("math", "code", "general"), ancestors=()):
    return {"node_id": node_id, "operator_id": operator, "capabilities": list(caps), "infrastructure": [],
            "runtime_provenance_id": "sha256:" + "0" * 64, "model_provenance_id": "sha256:" + "1" * 64,
            "model": {"model_id": f"m-{node_id}", "family": family, "provider": "mock",
                      "lineage_status": "declared", "known_ancestors": list(ancestors)},
            "review_records": {}}


def _req(mode="constrained", independence="default", policy="run_weaker", kind="math", **extra):
    return {"mode": mode, "independence": independence, "insufficient_policy": policy, "task_kind": kind, **extra}


POOL = [_entry("n1", "op-1", "alpha"), _entry("n2", "op-1", "alpha"), _entry("n3", "op-2", "beta"),
        _entry("n4", "op-3", "gamma"), _entry("n5", "op-4", "delta", caps=("math",))]


# ---------------------------------------------------------------------------
# The draw (pure)
# ---------------------------------------------------------------------------

def test_draw_is_deterministic_and_seed_dependent():
    a = selection.draw(POOL, "sha256:seed-1", "wf-x", _req())
    assert a == selection.draw(copy.deepcopy(POOL), "sha256:seed-1", "wf-x", _req())
    others = {tuple(x["node_id"] for x in selection.draw(POOL, f"sha256:seed-{i}", "wf-x", _req())["assignments"])
              for i in range(30)}
    assert len(others) > 3  # the seed really changes who is chosen


def test_operators_not_nodes_are_the_unit_of_selection():
    """Ten nodes under one operator give it one ticket, not ten (spec §9.7, ADR 0001 §4.2)."""
    pool = [_entry(f"big-{i}", "op-big", "alpha") for i in range(10)] + \
        [_entry("s1", "op-s1", "beta"), _entry("s2", "op-s2", "gamma"), _entry("s3", "op-s3", "delta")]
    counts = Counter(selection.draw(pool, "sha256:s", f"wf-{i}", _req(mode="random"))["assignments"][0]["operator_id"]
                     for i in range(400))
    assert 60 <= counts["op-big"] <= 140  # about 1/4 of 400, not 10/13


@pytest.mark.parametrize("seed", range(25))
def test_constrained_draw_meets_the_constraints(seed):
    out = selection.draw(POOL, f"sha256:{seed}", f"wf-{seed}", _req())
    a = {x["role"]: x for x in out["assignments"]}
    assert out["outcome"] == "assigned"
    assert a["hypothesis"]["operator_id"] != a["derivation"]["operator_id"]
    assert a["hypothesis"]["operator_id"] != a["review"]["operator_id"]
    assert len({x["node_id"] for x in a.values()}) == 3


@pytest.mark.parametrize("seed", range(10))
def test_strict_requires_distinct_operators_and_independent_derivation(seed):
    out = selection.draw(POOL, f"sha256:{seed}", "wf-s", _req(independence="strict"))
    a = {x["role"]: x for x in out["assignments"]}
    assert len({x["operator_id"] for x in a.values()}) == 3
    by_id = {e["node_id"]: e for e in POOL}
    assert selection.independent(by_id[a["hypothesis"]["node_id"]], by_id[a["derivation"]["node_id"]])["established"]


def test_capability_is_never_weakened():
    out = selection.draw(POOL, "sha256:c", "wf-c", _req(kind="code"))
    assert "n5" not in {x["node_id"] for x in out["assignments"]}
    only_math = [_entry(f"m{i}", f"op-{i}", f"f{i}", caps=("math",)) for i in range(4)]
    out = selection.draw(only_math, "sha256:c", "wf-c", _req(kind="code"))
    assert out["outcome"] == "insufficient" and selection.C_CAPABILITY in out["unmet"]


@pytest.mark.parametrize("policy, outcome", [("run_weaker", "assigned_weaker"), ("cancel", "insufficient"),
                                             ("wait", "insufficient")])
def test_unmet_constraints_are_never_relaxed_silently(policy, outcome):
    one_operator = [_entry(f"n{i}", "op-1", f"f{i}") for i in range(4)]
    out = selection.draw(one_operator, "sha256:x", "wf-x", _req(policy=policy))
    assert out["outcome"] == outcome
    listed = out["weakened"] if outcome == "assigned_weaker" else out["unmet"]
    assert selection.C_DER_OPERATOR in listed and selection.C_REV_OPERATOR in listed


def test_replacement_follows_the_same_ranking():
    out = selection.draw(POOL, "sha256:r", "wf-r", _req())
    hyp = out["assignments"][0]
    rep = selection.replacement(POOL, "sha256:r", "wf-r", _req(), out["assignments"], "hypothesis",
                                {hyp["operator_id"]})
    new = rep["assignments"][0]
    assert new["operator_id"] != hyp["operator_id"]
    # the next operator in the hypothesis ranking that keeps every constraint
    others = {x["operator_id"] for x in out["assignments"][1:]}
    ranking = [o for o in out["rankings"]["hypothesis"] if o != hyp["operator_id"] and o not in others]
    assert new["operator_id"] == ranking[0]


# ---------------------------------------------------------------------------
# Ledger: registration, beacon, assignment, grants
# ---------------------------------------------------------------------------

def test_pool_federation_assigns_roles_per_workflow(pool_config, math_tasks):
    fed = build_federation(pool_config, math_tasks[:30])
    results = [fed.workflow.run(t) for t in math_tasks[:30]]
    fed.registry.verify_log()
    assert all(r.assignment_outcome == "assigned" for r in results)
    for r in results:
        cps = [fed.registry.state.checkpoints[c] for c in r.checkpoint_ids]
        assert [c["participants"][0]["role"] for c in cps] == ["hypothesis", "derivation", "review"]
        assert [c["participants"][0]["node_id"] for c in cps] == [r.roles[x] for x in selection.ROLES]
        grants = [c["authorization"]["capability_grant_id"] for c in cps]
        wf = fed.registry.workflow(r.workflow_id)
        assert all(wf.grant_status[g] == "used" for g in grants)
        assert all(wf.grants[g]["issuer"] == selection.SELECTION_PROTOCOL for g in grants)
    assert len({tuple(sorted(r.roles.items())) for r in results}) > 5  # roles rotate between workflows
    held = Counter(r.roles["hypothesis"] for r in results)
    assert len(held) >= 4  # no permanent hypothesis node


def test_assignment_can_be_recomputed_and_tampering_is_rejected(pool_config, math_tasks):
    fed = build_federation(pool_config, math_tasks[:1])
    reg, req = fed.registry, fed.requester
    from dgi.registry import build_workflow_registration
    reg.register_workflow(build_workflow_registration(
        reg.network_id, workflow_id="wf-manual.r1000", workflow_type="t", task_id=math_tasks[0].task_id,
        task_hash="sha256:" + "2" * 64, requirements=pool_config.selection.requirements("math"), seed_delay=2,
        requester_id=req.requester_id, requester_key=req.key))
    with pytest.raises(RegistryError, match="seed .* is not available"):
        reg.prepare_role_assignment("wf-manual.r1000")
    reg.append_beacon("b")
    with pytest.raises(RegistryError, match="not available"):  # k = 2: one beacon is not enough
        reg.prepare_role_assignment("wf-manual.r1000")
    reg.append_beacon("b")
    honest = reg.prepare_role_assignment("wf-manual.r1000")
    forged = copy.deepcopy(honest)
    forged["assignments"][0]["node_id"] = next(e["node_id"] for e in honest["assignments"][1:])
    with pytest.raises(RegistryError, match="does not match the draw"):
        reg.record_role_assignment(forged)
    reg.record_role_assignment(honest)
    # The same request again is refused by the state: the workflow already has its assignment
    # (ADR 0007 §30, Amendment 13).
    with pytest.raises(RegistryError, match="already has a role assignment"):
        reg.record_role_assignment(reg.prepare_role_assignment("wf-manual.r1000"))
    with pytest.raises(RegistryError, match="already has a role assignment"):
        reg.machine._validate_role_assignment({"network_id": reg.network_id, "workflow_id": "wf-manual.r1000"})


def test_beacon_must_follow_the_standin_rule(fed):
    with pytest.raises(RegistryError, match="beacon"):
        fed.registry._append("beaconRound", {"beacon_seed": "s", "network_id": fed.registry.network_id, "round": 1,
                                             "source": selection.RANDOMNESS_SOURCE, "value": "sha256:" + "a" * 64})
    fed.registry.append_beacon("s")
    with pytest.raises(RegistryError, match="differs"):  # the seed cannot be switched to steer later rounds
        fed.registry.append_beacon("other")


def test_pool_is_frozen_at_registration_height(pool_config, math_tasks):
    from dgi.registry import build_activation, build_registration, build_workflow_registration
    fed = build_federation(pool_config, math_tasks[:1])
    reg, req = fed.registry, fed.requester
    reg.register_workflow(build_workflow_registration(
        reg.network_id, workflow_id="wf-frozen.r1000", workflow_type="t", task_id="x", task_hash="sha256:" + "2" * 64,
        requirements=pool_config.selection.requirements("math"), seed_delay=1, requester_id=req.requester_id,
        requester_key=req.key))
    late = replace(pool_config.nodes[0].spec, node_id="node-late", operator_id="operator-late")
    op_key, node_key = KeyPair.generate(), KeyPair.generate()
    reg.register_node(build_registration(reg.network_id, late, op_key, node_key))
    reg.activate_node(build_activation(reg.network_id, "node-late", op_key))
    reg.append_beacon("b")
    pool_ids = {e["node_id"] for e in reg.workflow("wf-frozen.r1000").pool}
    assert "node-late" not in pool_ids and len(pool_ids) == 6


def test_checkpoints_need_a_matching_unused_grant(pool_config, math_tasks):
    fed = build_federation(pool_config, math_tasks[:1])
    task = math_tasks[0]
    wid = "wf-grants.r1000"
    fed.workflow._workflow_id = lambda t: wid
    fed.workflow._assign(task, wid)
    wf = fed.registry.workflow(wid)
    holder = wf.holder("hypothesis")["node_id"]
    outsider = next(n for n in fed.nodes if n not in {a["node_id"] for a in wf.current})
    grant = fed.registry.active_grant(wf, "hypothesis", holder)

    # A node not assigned the role refuses, and the ledger would refuse its checkpoint anyway.
    with pytest.raises(ValueError, match="does not authorise"):
        fed.nodes[outsider].solve(task, wid, 1, "hypothesis", role="hypothesis", grant_id=grant)
    forged = fed.nodes[outsider].produce(workflow_id=wid, artifact_type="hypothesis", content={"a": 1}, sequence=1,
                                         parents=[], role="hypothesis", grant_id=grant)
    with pytest.raises(RegistryError, match="was issued to"):
        fed.registry.record_checkpoint(forged.checkpoint)
    no_grant = fed.nodes[holder].produce(workflow_id=wid, artifact_type="hypothesis", content={"a": 1}, sequence=1,
                                         parents=[], role="hypothesis")
    with pytest.raises(RegistryError, match="must reference its role grant"):
        fed.registry.record_checkpoint(no_grant.checkpoint)
    wrong_role = fed.nodes[holder].produce(workflow_id=wid, artifact_type="review", content={"a": 1}, sequence=1,
                                           parents=[], role="review", grant_id=grant)
    with pytest.raises(RegistryError, match="allows contribute:hypothesis"):
        fed.registry.record_checkpoint(wrong_role.checkpoint)

    ok = fed.nodes[holder].solve(task, wid, 1, "hypothesis", role="hypothesis", grant_id=grant)
    fed.registry.record_checkpoint(ok.checkpoint)
    again = fed.nodes[holder].produce(workflow_id=wid, artifact_type="hypothesis", content={"b": 2}, sequence=2,
                                      parents=[], role="hypothesis", grant_id=grant)
    again.checkpoint["checkpoint_id"] = f"{wid}.cp9"
    with pytest.raises(RegistryError):  # signature no longer matches, and the grant is used
        fed.registry.record_checkpoint(again.checkpoint)
    assert wf.grant_status[grant] == "used"


# ---------------------------------------------------------------------------
# Withdrawal and replacement
# ---------------------------------------------------------------------------

def test_an_offline_node_misses_its_deadline_and_is_replaced_deterministically(pool_config, math_tasks):
    """ADR 0004: no reply is a missed deadline once the grant expires, checked by the registry against its
    own height; the requester's word is not needed and no longer accepted."""
    cfg = replace(pool_config, selection=replace(pool_config.selection, deadline=8))
    task = math_tasks[3]
    probe = build_federation(cfg, [task])
    first = probe.registry.workflow(probe.workflow.run(task).workflow_id)
    down = first.holder("derivation")

    fed = build_federation(cfg, [task])
    del fed.bus._handlers[down["node_id"]]  # the node is offline
    r = fed.workflow.run(task)
    wf = fed.registry.workflow(r.workflow_id)
    assert r.ran and r.withdrawals == 1
    assert wf.withdrawals[0] | {"height": 0} == {"role": "derivation", "node_id": down["node_id"],
                                               "operator_id": down["operator_id"], "reason": "missed_deadline",
                                               "signer_kind": "ledger", "height": 0, "outcome": "assigned"}
    expected = selection.replacement(wf.pool, wf.assignment["seed"]["value"], wf.workflow_id, wf.requirements,
                                     wf.assignment["assignments"], "derivation", {down["operator_id"]})
    assert r.roles["derivation"] == expected["assignments"][1]["node_id"]
    assert r.roles["derivation"] != down["node_id"]
    assert fed.registry.state.withdrawals_by_operator == {down["operator_id"]: 1}
    assert fed.registry.state.records["liveness"][down["node_id"]]["missed_deadline"] == 1
    assert r.record["role_assignment"]["withdrawals"] == 1
    revoked = [g for g, s in wf.grant_status.items() if s == "revoked"]
    assert len(revoked) == 1 and wf.grants[revoked[0]]["subject"]["node_id"] == down["node_id"]
    fed.registry.verify_log()


def test_withdrawal_signatures(pool_config, math_tasks):
    fed = build_federation(pool_config, math_tasks[:1])
    wid = "wf-w.r1000"
    fed.workflow._assign(math_tasks[0], wid)
    wf = fed.registry.workflow(wid)
    holder = wf.holder("review")
    reg = fed.registry
    # The requester can neither withdraw for the operator nor claim the node is unavailable (ADR 0004).
    for reason in ("withdrawn", "unavailable"):
        req = build_withdrawal_request(reg.network_id, workflow_id=wid, role="review", node_id=holder["node_id"],
                                       reason=reason, signer_kind="requester",
                                       signer_id=fed.requester.requester_id, key=fed.requester.key)
        with pytest.raises(RegistryError, match="signed by the node's operator|reason must be one of"):
            reg.record_withdrawal(reg.prepare_withdrawal(req))
    # A key that is not the operator's cannot withdraw for it.
    stranger = build_withdrawal_request(reg.network_id, workflow_id=wid, role="review", node_id=holder["node_id"],
                                        reason="withdrawn", signer_kind="operator", signer_id=holder["operator_id"],
                                        key=KeyPair.generate())
    with pytest.raises(RegistryError, match="invalid withdrawal signature"):
        reg.record_withdrawal(reg.prepare_withdrawal(stranger))
    from dgi.config import _key
    op_key = _key(pool_config, None, f"operator-{holder['operator_id']}")
    own = build_withdrawal_request(reg.network_id, workflow_id=wid, role="review", node_id=holder["node_id"],
                                   reason="withdrawn", signer_kind="operator", signer_id=holder["operator_id"],
                                   key=op_key)
    payload = reg.prepare_withdrawal(own)
    tampered = copy.deepcopy(payload)
    if tampered["result"]["assignments"]:
        tampered["result"]["assignments"][2]["node_id"] = holder["node_id"]
    with pytest.raises(RegistryError, match="does not match"):
        reg.record_withdrawal(tampered)
    reg.record_withdrawal(payload)
    assert holder["operator_id"] in wf.withdrawn_operators
    assert wf.holder("review")["operator_id"] != holder["operator_id"]


# ---------------------------------------------------------------------------
# Insufficient participants
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("policy, status", [("cancel", "insufficient_participants"), ("wait", "pending")])
def test_insufficient_pool_does_not_run(pool_config, math_tasks, policy, status):
    one_op = replace(pool_config, nodes=[replace(n, spec=replace(n.spec, operator_id="operator-1"))
                                         for n in pool_config.nodes],
                     selection=replace(pool_config.selection, insufficient_policy=policy))
    fed = build_federation(one_op, math_tasks[:1])
    r = fed.workflow.run(math_tasks[0])
    assert r.status == status and not r.ran and r.accepted_answer is None
    assert r.checkpoint_ids == [] and r.model_calls == 0
    assert selection.C_DER_OPERATOR in r.record["unmet"]
    assert fed.registry.workflow(r.workflow_id).grants == {}
    fed.registry.verify_log()


def test_run_weaker_is_labelled_and_never_reproduced(pool_config, math_tasks):
    one_op = replace(pool_config, nodes=[replace(n, spec=replace(n.spec, operator_id="operator-1"))
                                         for n in pool_config.nodes])
    fed = build_federation(one_op, math_tasks[:40])
    results = [fed.workflow.run(t) for t in math_tasks[:40]]
    assert all(r.assignment_outcome == "assigned_weaker" for r in results)
    assert not any(r.status == "reproduced" for r in results)
    assert all(selection.C_DER_OPERATOR in r.record["role_assignment"]["weakened"] for r in results)
    assert all(any("role assignment was weakened" in lim for lim in r.record["limitations"]) for r in results)


# ---------------------------------------------------------------------------
# Synthesis by anyone
# ---------------------------------------------------------------------------

def test_any_member_can_reproduce_the_synthesis_and_it_is_recorded_once(pool_config, math_tasks):
    fed = build_federation(pool_config, math_tasks[:5])
    r = fed.workflow.run(math_tasks[4])
    wf = fed.registry.workflow(r.workflow_id)
    env = checker_environment(pool_config)
    again = reproduce_synthesis(fed.registry, fed.store, math_tasks[4], r.workflow_id,
                                allow_code_execution=pool_config.allow_code_execution, checker_environment=env)
    assert again == wf.syntheses[0]
    height = fed.registry.height
    assert fed.registry.submit_synthesis(again) is None  # identical content: recorded once
    assert fed.registry.height == height

    records_before = copy.deepcopy(fed.registry.state.records)
    other_env = build_synthesis(fed.registry.network_id, r.workflow_id, again["inputs"], again["record"],
                                {**env, "dependencies": {**env["dependencies"], "sympy": "0.0-other"}},
                                again["contents"])
    assert fed.registry.submit_synthesis(other_env) is None  # the same record in another environment: one is enough (ADR 0007 §48)
    assert wf.syntheses == [again] and fed.registry.state.records == records_before


def test_synthesis_must_cite_the_assigned_contributions(pool_config, math_tasks, monkeypatch):
    fed = build_federation(pool_config, math_tasks[:2])
    sent = []
    with monkeypatch.context() as patch:
        patch.setattr(fed.registry, "submit_synthesis", sent.append)  # not recorded yet: a workflow has one synthesis
        fed.workflow.run(math_tasks[0])
    [good] = sent
    bad = copy.deepcopy(good)
    bad["inputs"]["derivation"]["content_hash"] = bad["inputs"]["hypothesis"]["content_hash"]
    with pytest.raises(RegistryError, match="content hash does not match"):
        fed.registry.submit_synthesis(bad)
    swapped = copy.deepcopy(good)
    swapped["inputs"]["derivation"], swapped["inputs"]["hypothesis"] = good["inputs"]["hypothesis"], \
        good["inputs"]["derivation"]
    with pytest.raises(RegistryError, match="not produced by the node holding that role"):
        fed.registry.submit_synthesis(swapped)
    no_env = {**copy.deepcopy(good), "checker_environment": {}}
    with pytest.raises(RegistryError, match="names its environment"):
        fed.registry.submit_synthesis(no_env)
    fed.registry.submit_synthesis(good)


# ---------------------------------------------------------------------------
# Records, eligibility, persistence
# ---------------------------------------------------------------------------

def _with_reviews(**counts):
    entry = _entry("r", "op-r", "rho")
    entry["review_records"] = {"math": counts}
    return entry


ELIGIBLE = _req(mode="eligible", reviewer_eligibility={"min_reviews": 5, "max_missed_permille": 700,
                                                        "max_false_rejection_permille": 300})


@pytest.mark.parametrize("counts, default_ok, strict_ok", [
    ({}, True, False),  # newcomer: may build a record, but not on strict work
    # Accepts everything: 2 of 2 wrong missed (too few to judge), 20 right accepted.
    ({"missed_errors": 2, "correct_accepts": 20}, True, False),
    # Accepts everything, with evidence: 8 of 8 wrong missed. A single error rate over all
    # 28 reviews (8/28) would have let it through.
    ({"missed_errors": 8, "correct_accepts": 20}, False, False),
    ({"correct_rejections": 5, "missed_errors": 3, "correct_accepts": 18, "false_rejections": 2}, True, True),
    ({"correct_rejections": 5, "missed_errors": 1, "correct_accepts": 6, "false_rejections": 3}, False, False),
    ({"correct_rejections": 1, "unclear_on_wrong": 5, "correct_accepts": 9}, False, False),
])
def test_reviewer_eligibility_judges_each_error_rate_separately(counts, default_ok, strict_ok):
    entry = _with_reviews(**counts)
    assert selection.reviewer_eligible(entry, ELIGIBLE) is default_ok
    assert selection.reviewer_eligible(entry, {**ELIGIBLE, "independence": "strict"}) is strict_ok


def test_eligible_mode_stops_drawing_a_poor_reviewer(pool_config, math_tasks):
    cfg = replace(pool_config, selection=replace(pool_config.selection, mode="eligible"))
    fed = build_federation(cfg, math_tasks)
    req = cfg.selection.requirements("math")
    ineligible_runs = 0
    for t in math_tasks:
        r = fed.workflow.run(t)
        entry = next(e for e in fed.registry.workflow(r.workflow_id).pool if e["node_id"] == "node-e")
        if not selection.reviewer_eligible(entry, req):  # judged on the record frozen at this workflow's height
            ineligible_runs += 1
            assert r.roles["review"] != "node-e"
    assert ineligible_runs > 20, "node-e's poor record should exclude it for much of the run"
    rec = fed.registry.state.records["review"]["node-e"]["math"]
    assert rec["missed_errors"] > rec["correct_rejections"]  # the mock rubber-stamps


# ---------------------------------------------------------------------------
# Contributor eligibility (configuration E, ADR 0001 §14)
# ---------------------------------------------------------------------------

CONTRIB_RULES = {"min_contributions": 10, "min_right_permille": 300, "min_operators": 3}
CONTRIBUTORS = _req(mode="eligible_contributors",
                    reviewer_eligibility=ELIGIBLE["reviewer_eligibility"], contributor_eligibility=CONTRIB_RULES)


def _with_contributions(entry, hyp=(0, 0), der=(0, 0), partial=0, kind="math"):
    """``hyp`` and ``der``: (passed a complete check, failed a check)."""
    entry = copy.deepcopy(entry)
    entry["contribution_records"] = {
        role: {kind: {"passed_complete_check": right, "failed_check": wrong, "passed_partial_check": partial,
                      "contributions": right + wrong + partial}}
        for role, (right, wrong) in (("hypothesis", hyp), ("derivation", der))}
    return entry


@pytest.mark.parametrize("hyp, der, partial, default_ok, strict_ok", [
    ((0, 0), (0, 0), 0, True, False),  # newcomer: may build a record, but not on strict work
    ((1, 8), (0, 0), 0, True, False),  # 9 definitive answers: still too few to judge
    ((2, 8), (0, 0), 0, False, False),  # 10 definitive, 20% right
    ((3, 7), (0, 0), 0, True, True),  # exactly 30% right meets the threshold
    ((1, 6), (2, 1), 0, True, True),  # hypothesis and derivation are pooled: 3 of 10
    ((0, 4), (0, 0), 30, True, False),  # partial passes are not definitive, so they do not count
])
def test_contributor_eligibility_is_a_threshold_on_definitive_answers(hyp, der, partial, default_ok, strict_ok):
    entry = _with_contributions(_entry("n", "op", "alpha"), hyp=hyp, der=der, partial=partial)
    assert selection.contributor_eligible(entry, CONTRIBUTORS) is default_ok
    assert selection.contributor_eligible(entry, {**CONTRIBUTORS, "independence": "strict"}) is strict_ok


def test_contributor_eligibility_is_per_kind_of_task():
    entry = _with_contributions(_entry("n", "op", "alpha"), hyp=(0, 20), kind="code")
    assert selection.contributor_eligible(entry, CONTRIBUTORS)  # a newcomer at math
    assert not selection.contributor_eligible(entry, {**CONTRIBUTORS, "task_kind": "code"})


WEAK = (1, 19)
CONTRIB_POOL = [_entry("p1", "op-1", "alpha"), _entry("p2", "op-2", "beta"), _entry("p3", "op-3", "gamma"),
                _entry("p4", "op-4", "delta"), _entry("p5", "op-5", "epsilon")]


@pytest.mark.parametrize("seed", range(25))
def test_weak_solvers_are_never_drawn_to_solve(seed):
    pool = [_with_contributions(e, hyp=WEAK) if e["node_id"] == "p5" else e for e in CONTRIB_POOL]
    out = selection.draw(pool, f"sha256:{seed}", f"wf-{seed}", CONTRIBUTORS)
    a = {x["role"]: x["node_id"] for x in out["assignments"]}
    assert out["outcome"] == "assigned" and not out["weakened"]
    assert "p5" not in (a["hypothesis"], a["derivation"])  # it may still review
    assert selection.C_CONTRIBUTOR_ELIGIBLE in out["constraints_applied"]


def test_the_threshold_does_not_change_who_is_drawn_when_everyone_meets_it():
    """A threshold, not a ranking: with no one excluded, E draws exactly what D draws."""
    d_req = {k: v for k, v in CONTRIBUTORS.items() if k != "contributor_eligibility"} | {"mode": "eligible"}
    for i in range(20):
        e = selection.draw(CONTRIB_POOL, f"sha256:{i}", f"wf-{i}", CONTRIBUTORS)["assignments"]
        assert e == selection.draw(CONTRIB_POOL, f"sha256:{i}", f"wf-{i}", d_req)["assignments"]


@pytest.mark.parametrize("policy, outcome", [("run_weaker", "assigned_weaker"), ("wait", "insufficient"),
                                             ("cancel", "insufficient")])
def test_too_few_eligible_operators_is_reported_not_hidden(policy, outcome):
    """Three of five operators weak: a draw over the two left would be predictable (§14.2, item 3)."""
    pool = [_with_contributions(e, hyp=WEAK) if e["node_id"] in ("p1", "p2", "p3") else e for e in CONTRIB_POOL]
    out = selection.draw(pool, "sha256:s", "wf-1", {**CONTRIBUTORS, "insufficient_policy": policy})
    assert out["outcome"] == outcome
    if outcome == "assigned_weaker":
        assert out["weakened"] == [selection.C_CONTRIBUTOR_POOL]
        # The threshold is not applied, so the draw is the one D would make.
        d_req = {k: v for k, v in CONTRIBUTORS.items() if k != "contributor_eligibility"} | {"mode": "eligible"}
        assert out["assignments"] == selection.draw(pool, "sha256:s", "wf-1", d_req)["assignments"]
    else:
        assert out["unmet"] == [selection.C_CONTRIBUTOR_POOL] and out["assignments"] == []


def test_operators_not_nodes_count_towards_the_minimum_pool():
    pool = [_with_contributions(e, hyp=WEAK) if e["node_id"] in ("p3", "p4", "p5") else e for e in CONTRIB_POOL]
    pool.append(_entry("p1b", "op-1", "alpha-2"))  # a second eligible node under op-1 adds no operator
    assert not selection.contributor_pool_met(pool, CONTRIBUTORS)
    assert selection.contributor_pool_met(pool, {**CONTRIBUTORS, "contributor_eligibility":
                                                 {**CONTRIB_RULES, "min_operators": 2}})


def test_replacement_keeps_to_the_contributor_threshold():
    pool = [_with_contributions(e, hyp=WEAK) if e["node_id"] == "p5" else e for e in CONTRIB_POOL]
    for i in range(20):
        first = selection.draw(pool, f"sha256:{i}", f"wf-{i}", CONTRIBUTORS)
        hyp = next(x for x in first["assignments"] if x["role"] == "hypothesis")
        out = selection.replacement(pool, f"sha256:{i}", f"wf-{i}", CONTRIBUTORS, first["assignments"],
                                    "hypothesis", {hyp["operator_id"]})
        new = next(x for x in out["assignments"] if x["role"] == "hypothesis")
        assert new["node_id"] not in ("p5", hyp["node_id"])


def test_registry_checks_contributor_requirements(pool_config):
    from dgi.registry import _check_requirements

    _check_requirements(CONTRIBUTORS)
    for bad in ({k: v for k, v in CONTRIBUTORS.items() if k != "contributor_eligibility"},
                {**CONTRIBUTORS, "contributor_eligibility": {**CONTRIB_RULES, "min_right_permille": 1001}},
                {**CONTRIBUTORS, "contributor_eligibility": {"min_contributions": 10}},
                {**ELIGIBLE, "contributor_eligibility": CONTRIB_RULES}):
        with pytest.raises(RegistryError, match="contributor_eligibility"):
            _check_requirements(bad)
    req = replace(pool_config.selection, mode="eligible_contributors").requirements("math")
    assert req["contributor_eligibility"] == {"min_contributions": 20, "min_right_permille": 300, "min_operators": 3}
    assert "reviewer_eligibility" in req


def test_eligible_contributors_mode_keeps_weak_solvers_out(pool_config, math_tasks):
    """End to end on the mock pool, with a threshold high enough to exclude someone."""
    sel = replace(pool_config.selection, mode="eligible_contributors", contributor_min_contributions=5,
                  contributor_min_right_permille=650)
    cfg = replace(pool_config, selection=sel)
    fed = build_federation(cfg, math_tasks)
    req = sel.requirements("math")
    excluded = weakened = 0
    for t in math_tasks:
        r = fed.workflow.run(t)
        wf = fed.registry.workflow(r.workflow_id)
        if selection.C_CONTRIBUTOR_POOL in wf.weakened:
            weakened += 1
            assert r.status != "reproduced"
            continue
        for role in ("hypothesis", "derivation"):  # judged on the record frozen at this workflow's height
            entry = next(e for e in wf.pool if e["node_id"] == r.roles[role])
            assert selection.contributor_eligible(entry, req)
        excluded += sum(1 for e in wf.pool if not selection.contributor_eligible(e, req))
    assert excluded > 0, "the threshold should exclude some node for part of the run"
    fed.registry.verify_log()
    records = fed.registry.state.records["contribution"]
    assert set(records) <= {"node-a", "node-b", "node-c", "node-d", "node-e", "node-f"}


# ---------------------------------------------------------------------------
# Paired contributor eligibility (configuration F, ADR 0001 §14.7)
# ---------------------------------------------------------------------------

PAIRED_RULES = {"min_discordant": 10, "max_p_permille": 50, "min_operators": 3}
PAIRED = _req(mode="paired_contributors", reviewer_eligibility=ELIGIBLE["reviewer_eligibility"],
              paired_contributor_eligibility=PAIRED_RULES)


def _with_pairs(entry, won, lost, kind="math"):
    entry = copy.deepcopy(entry)
    entry["pairing_records"] = {kind: {"pairs": won + lost + 5, "won": won, "lost": lost}}
    return entry


def test_sign_test_is_exact():
    assert selection.sign_test_p(0, 0) == 1
    assert selection.sign_test_p(0, 5) == Fraction(1, 32)
    assert selection.sign_test_p(2, 8) == Fraction(56, 1024)  # 5.5%: not yet below 5%
    assert selection.sign_test_p(1, 9) == Fraction(11, 1024)


@pytest.mark.parametrize("won, lost, default_out, strict_out", [
    (0, 0, False, True),  # newcomer: eligible for default work only
    (0, 9, False, True),  # 9 decided pairs: too few to judge
    (2, 8, False, False),  # p = 5.5%: not shown to be weaker
    (1, 9, True, True),  # p = 1.1%
    (12, 28, True, True),  # p = 0.8%: a long record, not just a short losing streak
    (8, 2, False, False),  # winning is never held against a node
])
def test_paired_exclusion_needs_a_significant_losing_record(won, lost, default_out, strict_out):
    entry = _with_pairs(_entry("n", "op", "alpha"), won, lost)
    assert selection.paired_excluded(entry, PAIRED) is default_out
    assert selection.paired_excluded(entry, {**PAIRED, "independence": "strict"}) is strict_out


def test_paired_records_are_per_kind_of_task():
    entry = _with_pairs(_entry("n", "op", "alpha"), 0, 20, kind="code")
    assert not selection.paired_excluded(entry, PAIRED)
    assert selection.paired_excluded(entry, {**PAIRED, "task_kind": "code"})


@pytest.mark.parametrize("seed", range(25))
def test_paired_weak_solver_is_never_drawn_to_solve(seed):
    pool = [_with_pairs(e, 1, 19) if e["node_id"] == "p5" else e for e in CONTRIB_POOL]
    out = selection.draw(pool, f"sha256:{seed}", f"wf-{seed}", PAIRED)
    a = {x["role"]: x["node_id"] for x in out["assignments"]}
    assert out["outcome"] == "assigned" and out["readmitted"] == []
    assert "p5" not in (a["hypothesis"], a["derivation"])


def test_paired_rule_draws_as_d_when_no_one_is_excluded():
    d_req = {k: v for k, v in PAIRED.items() if k != "paired_contributor_eligibility"} | {"mode": "eligible"}
    pool = [_with_pairs(e, 3, 7) for e in CONTRIB_POOL]  # losing, but not significantly
    for i in range(20):
        f = selection.draw(pool, f"sha256:{i}", f"wf-{i}", PAIRED)["assignments"]
        assert f == selection.draw(pool, f"sha256:{i}", f"wf-{i}", d_req)["assignments"]


def test_floor_readmits_the_weakest_evidence_first_and_is_not_weaker():
    """Three of five excluded: the one with the least evidence against it comes back."""
    records = {"p1": (0, 20), "p2": (1, 12), "p3": (2, 18)}  # p: 1e-6, 0.17%, 0.02%
    pool = [_with_pairs(e, *records[e["node_id"]]) if e["node_id"] in records else e for e in CONTRIB_POOL]
    eligible, readmitted = selection.paired_eligible(pool, PAIRED)
    assert readmitted == ["p2"] and eligible == {"p2", "p4", "p5"}
    for i in range(20):
        out = selection.draw(pool, f"sha256:{i}", f"wf-{i}", PAIRED)
        a = {x["role"]: x["node_id"] for x in out["assignments"]}
        assert out["outcome"] == "assigned" and not out["weakened"] and out["readmitted"] == ["p2"]
        assert {a["hypothesis"], a["derivation"]} <= eligible


def test_floor_counts_operators_and_skips_nodes_that_add_none():
    pool = [_with_pairs(e, 0, 20) if e["node_id"] in ("p3", "p4", "p5") else e for e in CONTRIB_POOL]
    pool.append(_with_pairs(_entry("p1b", "op-1", "alpha-2"), 0, 30))  # excluded, and op-1 already counts
    eligible, readmitted = selection.paired_eligible(pool, PAIRED)
    assert len(readmitted) == 1 and readmitted[0] in ("p3", "p4", "p5") and "p1b" not in eligible


@pytest.mark.parametrize("policy, outcome", [("run_weaker", "assigned_weaker"), ("cancel", "insufficient")])
def test_strict_workflows_are_never_filled_by_readmission(policy, outcome):
    req = {**PAIRED, "independence": "strict", "insufficient_policy": policy}
    pool = [_with_pairs(e, 5, 5) for e in CONTRIB_POOL[:2]]  # two operators with a record, three newcomers
    pool += CONTRIB_POOL[2:]
    eligible, readmitted = selection.paired_eligible(pool, req)
    assert readmitted == [] and eligible == {"p1", "p2"}
    out = selection.draw(pool, "sha256:s", "wf-1", req)
    assert out["outcome"] == outcome
    assert selection.C_CONTRIBUTOR_POOL in (out["weakened"] if outcome == "assigned_weaker" else out["unmet"])


def test_paired_replacement_keeps_to_the_rule():
    pool = [_with_pairs(e, 1, 19) if e["node_id"] == "p5" else e for e in CONTRIB_POOL]
    for i in range(20):
        first = selection.draw(pool, f"sha256:{i}", f"wf-{i}", PAIRED)
        hyp = next(x for x in first["assignments"] if x["role"] == "hypothesis")
        out = selection.replacement(pool, f"sha256:{i}", f"wf-{i}", PAIRED, first["assignments"],
                                    "hypothesis", {hyp["operator_id"]})
        new = next(x for x in out["assignments"] if x["role"] == "hypothesis")
        assert new["node_id"] not in ("p5", hyp["node_id"])


def test_registry_checks_paired_requirements(pool_config):
    from dgi.registry import _check_requirements

    _check_requirements(PAIRED)
    for bad in ({k: v for k, v in PAIRED.items() if k != "paired_contributor_eligibility"},
                {**PAIRED, "paired_contributor_eligibility": {**PAIRED_RULES, "max_p_permille": 1001}},
                {**PAIRED, "paired_contributor_eligibility": {"min_discordant": 10}},
                {**ELIGIBLE, "paired_contributor_eligibility": PAIRED_RULES}):
        with pytest.raises(RegistryError, match="paired_contributor_eligibility"):
            _check_requirements(bad)
    req = replace(pool_config.selection, mode="paired_contributors").requirements("math")
    assert req["paired_contributor_eligibility"] == {"min_discordant": 10, "max_p_permille": 50, "min_operators": 3}


def test_pairing_records_count_only_definitive_pairs():
    from dgi import records

    def rec(h, d):
        checks = [{"subject": "hypothesis", **h}, {"subject": "derivation", **d}]
        return {"objective_checks": checks, "limitations": [], "review": {"verdict": "accept"}}

    right, wrong, partial = ({"outcome": "passed", "complete": True}, {"outcome": "failed"},
                             {"outcome": "passed", "complete": False})
    table: dict = {}
    holders = {"hypothesis": "a", "derivation": "b", "review": "c"}
    for h, d in ((right, wrong), (right, wrong), (wrong, right), (right, right), (partial, wrong)):
        records.apply_synthesis(table, task_kind="math", holders=holders, record=rec(h, d))
    assert table["pairing"]["a"]["math"] == {"pairs": 4, "won": 2, "lost": 1}
    assert table["pairing"]["b"]["math"] == {"pairs": 4, "won": 1, "lost": 2}


def test_paired_contributors_mode_end_to_end(pool_config, math_tasks):
    """On the mock pool: records build up, someone is excluded, the ledger replays."""
    # 0.15, not 0.10: the draws are seeded by the workflow id, which carries its expiry since Amendment 14
    # (§31.3 item 2); with the draws that gives, no one reaches 0.10 within this run (§31.8).
    sel = replace(pool_config.selection, mode="paired_contributors", contributor_paired_min_discordant=6,
                  contributor_paired_max_p_permille=150)
    fed = build_federation(replace(pool_config, selection=sel), math_tasks)
    req = sel.requirements("math")
    excluded = 0
    for t in math_tasks:
        r = fed.workflow.run(t)
        wf = fed.registry.workflow(r.workflow_id)
        assert all("pairing_records" in e for e in wf.pool)
        eligible, readmitted = selection.paired_eligible(wf.pool, req)
        assert wf.assignment["readmitted"] == readmitted
        if r.ran and selection.C_CONTRIBUTOR_POOL not in wf.weakened:
            assert {r.roles["hypothesis"], r.roles["derivation"]} <= eligible
        excluded += sum(1 for e in wf.pool if e["node_id"] not in eligible)
    assert excluded > 0, "the mock pool's weak solvers should be excluded for part of the run"
    fed.registry.verify_log()


def test_other_modes_keep_their_pool_snapshot(pool_config, math_tasks):
    """Ledgers written before F replay unchanged: only F's pool carries paired records."""
    fed = build_federation(replace(pool_config, selection=replace(pool_config.selection, mode="eligible")),
                           math_tasks[:3])
    r = fed.workflow.run(math_tasks[0])
    assert all("pairing_records" not in e for e in fed.registry.workflow(r.workflow_id).pool)
    assert "readmitted" not in fed.registry.workflow(r.workflow_id).assignment


def test_experiment_counts_workflows_short_of_eligible_solvers(pool_config, math_tasks):
    from dgi.eval.experiment import run_once

    # Everyone needs 95% right after 3 answers: soon too few operators are eligible.
    sel = replace(pool_config.selection, mode="eligible_contributors", contributor_min_contributions=3,
                  contributor_min_right_permille=950)
    out = run_once(replace(pool_config, selection=sel), math_tasks[:40], label="s1")
    short = out["measures"]["contributor_pool_short"]
    assert 0 < short < 40
    assert out["measures"]["insufficient"] == 0  # run_weaker: they run, labelled weaker
    assert all(x["status"] != "reproduced" for x in out["rows"] if x["contributor_pool_short"])


def test_persisted_pool_ledger_replays(pool_config, math_tasks, tmp_path):
    fed = build_federation(pool_config, math_tasks[:6], state_dir=tmp_path)
    for t in math_tasks[:6]:
        fed.workflow.run(t)
    again = LocalRegistry(pool_config.network_id, tmp_path / "registry.jsonl")
    again.verify_log()
    assert again.state.records == fed.registry.state.records
    assert {w: s.current for w, s in again.state.workflows.items()} == \
        {w: s.current for w, s in fed.registry.state.workflows.items()}
    fed2 = build_federation(pool_config, math_tasks[:6], state_dir=tmp_path)
    r = fed2.workflow.run(math_tasks[0])
    assert r.workflow_id.startswith(f"wf-{math_tasks[0].task_id}-2.r")  # its id carries its expiry (§31.3 item 2)


def test_capability_change_on_a_registered_node_is_refused(pool_config, math_tasks, tmp_path):
    build_federation(pool_config, math_tasks[:1], state_dir=tmp_path)
    changed = replace(pool_config, nodes=[replace(n, spec=replace(n.spec, capabilities=("math",)))
                                          if n.spec.node_id == "node-a" else n for n in pool_config.nodes])
    with pytest.raises(ValueError, match="capabilities"):
        build_federation(changed, math_tasks[:1], state_dir=tmp_path)


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def test_config_modes(mock_config, pool_config):
    assert mock_config.selection.mode == "fixed"  # existing three-node configs keep their setup
    assert mock_config.selection.fixed_roles == {"hypothesis": "node-a", "derivation": "node-c", "review": "node-b"}
    assert pool_config.selection.mode == "paired_contributors"  # the default since ADR 0001 §14.8
    assert pool_config.selection.fixed_roles["derivation"] == "node-c"
    assert next(n for n in pool_config.nodes if n.spec.node_id == "node-f").spec.capabilities == ("math", "general")


def test_a_pool_without_a_mode_uses_paired_contributors(tmp_path):
    """ADR 0001 §14.8: F is the default; a three-node config with fixed roles stays fixed."""
    assert selection.SelectionConfig().mode == "paired_contributors"
    text = (ROOT / "configs" / "pool-mock.toml").read_text()
    assert 'mode = "paired_contributors"' in text
    p = tmp_path / "c.toml"
    p.write_text(text.replace('mode = "paired_contributors"', "", 1))
    cfg = load_config(p)
    assert cfg.selection.mode == "paired_contributors"
    assert cfg.selection.requirements("math")["paired_contributor_eligibility"] == {
        "min_discordant": 10, "max_p_permille": 50, "min_operators": 3}


def test_config_rejects_bad_selection(tmp_path):
    text = (ROOT / "configs" / "pool-mock.toml").read_text()
    for bad, msg in ((text.replace('mode = "paired_contributors"', 'mode = "vote"'), "mode"),
                     (text.replace("seed_delay = 1", "seed_delay = 1\ncommittee = 3"), "unknown"),
                     (text.replace('capabilities = ["math", "general"]', 'capabilities = ["poetry"]'), "capabilities"),
                     (text.replace('role = "review"\n', ""), None)):
        p = tmp_path / "c.toml"
        p.write_text(bad)
        if msg is None:
            cfg = load_config(p)  # a pool without a full set of fixed roles is fine...
            assert cfg.selection.fixed_roles == {}
            with pytest.raises(ValueError, match="fixed"):  # ...but cannot run configuration A
                replace(cfg.selection, mode="fixed")
        else:
            with pytest.raises(ValueError, match=msg):
                load_config(p)


# ---------------------------------------------------------------------------
# Experiment
# ---------------------------------------------------------------------------

def test_experiment_runs_all_configurations(pool_config, math_tasks):
    report = run_experiment(pool_config, math_tasks[:20], seeds=2)
    assert set(report["configurations"]) == {"A", "B", "C", "D", "E", "F"}
    assert report["configurations"]["A"]["runs"] == 1 and report["configurations"]["B"]["runs"] == 2
    c = report["configurations"]["C"]["measures"]
    assert c["same_operator_pairs"]["max"] == 0  # constraint holds in every run
    assert c["independent_pairs"]["min"] == 20  # the draw prefers an independent derivation contributor
    assert report["configurations"]["C"]["measures"]["wrong_accepted"]["runs"] == 2
    assert set(report["paired"]) == {"B_vs_C", "C_vs_D", "D_vs_E", "D_vs_F", "E_vs_F"}
    assert sum(report["paired"]["C_vs_D"]["accuracy"].values()) == 2
    # Paired: D sees the same beacon values as C, so it changes only who reviews.
    assert report["paired"]["C_vs_D"]["accuracy"]["equal"] == 2
    md = experiment_markdown(report)
    assert "Mock providers in use" in md and "declared" in md
    assert "Solving roles per node" in md and "Too few eligible solvers" in md and "re-admitted" in md
    a_roles = report["configurations"]["A"]["solving_roles"]
    assert a_roles["node-a"]["hypothesis"] == 20 and a_roles["node-c"]["derivation"] == 20


def test_a_range_of_seeds_gives_the_runs_a_longer_experiment_gives_for_them(pool_config, math_tasks):
    """An experiment too long for one job is split into ranges of seeds: seeds 3 and 4 alone give
    exactly the runs that seeds 1 to 4 give for seeds 3 and 4. A runs once, either way."""
    tasks = math_tasks[:12]
    whole = run_experiment(pool_config, tasks, seeds=4, configurations=("A", "F"))
    part = run_experiment(pool_config, tasks, seeds=2, first_seed=3, configurations=("A", "F"))
    assert [r["label"] for r in part["configurations"]["F"]["per_run"]] == ["s3", "s4"]
    assert part["configurations"]["F"]["per_run"] == whole["configurations"]["F"]["per_run"][2:]
    assert part["configurations"]["A"]["per_run"] == whole["configurations"]["A"]["per_run"]
    assert part["first_seed"] == 3 and "first_seed" not in whole  # a full run's report is unchanged
    assert "(seeds 3 to 4)" in experiment_markdown(part)
    with pytest.raises(ValueError, match="first_seed"):
        run_experiment(pool_config, tasks, seeds=1, first_seed=0)


def test_experiment_compares_every_run_with_the_baselines(pool_config, math_tasks):
    tasks = math_tasks[:20]
    report = run_experiment(pool_config, tasks, seeds=2, configurations=("A", "C"))
    base = report["baselines"]
    assert base["node_id"] == pool_config.baseline_node_id()
    assert set(base["arms"]) == {"verified_best_of_3", "single"}
    assert "correct" not in base  # per-task values stay internal; the task lists below carry them
    for letter, runs in (("A", 1), ("C", 2)):
        v = report["configurations"][letter]["vs_baselines"]["verified_best_of_3"]
        assert len(v["per_run"]) == runs
        assert v["runs_ahead"] + v["runs_behind"] + v["runs_tied"] == runs
        for r in v["per_run"]:
            assert len(r["only_configuration_tasks"]) == r["only_configuration_correct"]
            assert len(r["only_baseline_tasks"]) == r["only_baseline_correct"]
            assert not set(r["only_configuration_tasks"]) & set(r["only_baseline_tasks"])
    # Cross-check A's split against the per-run accuracies: A's correct count minus the
    # baseline's equals (only A right) minus (only the baseline right).
    a = report["configurations"]["A"]
    r = a["vs_baselines"]["verified_best_of_3"]["per_run"][0]
    a_correct = round(a["per_run"][0]["accuracy"] * len(tasks))
    b_correct = round(base["arms"]["verified_best_of_3"]["accuracy"] * len(tasks))
    assert a_correct - b_correct == r["only_configuration_correct"] - r["only_baseline_correct"]
    md = experiment_markdown(report)
    assert "Against the single-model baselines" in md and "Configuration A against checked best-of-3" in md
    assert "exploratory" in md

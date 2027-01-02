"""End-to-end workflow and the synthesis status rules."""


import pytest

from dgi.config import build_federation
from dgi.providers import ModelProvider, ProviderError
from dgi.transport import LocalBus, TransportError
from dgi.verification.base import CheckResult
from dgi.workflow import synthesize


class Scripted(ModelProvider):
    """Returns fixed answers; records what it was shown."""

    def __init__(self, answer=None, verdict="accept", served=None, fail=False):
        self.model_id = "scripted"
        self.answer, self.verdict, self.served, self.fail = answer, verdict, served, fail
        self.seen_hypotheses = []

    def solve(self, task, *, sample=0):
        if self.fail:
            raise ProviderError("upstream unavailable")
        return {"answer": self.answer, "rationale": "", "served_model": self.served}

    def review(self, task, hypothesis):
        self.seen_hypotheses.append(hypothesis)
        return {"verdict": self.verdict, "concerns": ["looks off"] if self.verdict == "reject" else [],
                "served_model": self.served}


def scripted_fed(mock_config, tasks, *, hyp, der, verdict="accept", **kw):
    providers = {"node-a": Scripted(hyp, **kw), "node-b": Scripted(None, verdict), "node-c": Scripted(der)}
    return build_federation(mock_config, tasks, providers=providers), providers


@pytest.mark.parametrize("hyp, der, status, accepted_from", [
    ("x*sin(x) + cos(x)", "x*sin(x) + cos(x) + 1", "reproduced", "hypothesis"),
    ("x*sin(x) + cos(x)", "x*sin(x) - cos(x)", "supported", "hypothesis"),
    ("x*sin(x) - cos(x)", "x*sin(x) + cos(x)", "refuted", "derivation"),
    ("x*sin(x) - cos(x)", "x**2", "refuted", None),
])
def test_math_status_rules(mock_config, tasks, task_map, hyp, der, status, accepted_from):
    fed, _ = scripted_fed(mock_config, tasks, hyp=hyp, der=der)
    result = fed.workflow.run(task_map["math-001"])
    assert result.status == status
    assert result.record["accepted_from"] == accepted_from


def test_model_agreement_never_supports_a_claim(mock_config, tasks, task_map):
    """Spec §1.3 'no consensus-as-truth': two independent models agreeing on a wrong answer, with no check,
    are only 'agreed' (ADR 0002 Part B), never 'supported', and the record says agreement is not verification."""
    fed, _ = scripted_fed(mock_config, tasks, hyp="Venus", der="venus")
    result = fed.workflow.run(task_map["general-001"])
    assert result.status == "agreed"
    assert result.accepted_answer == "Venus"  # accepted for that status: a signal, not proof
    assert any("not verification" in lim for lim in result.record["limitations"])
    assert any("'agreed' relies on operator independence that is not even declared" in lim
               for lim in result.record["limitations"])


def test_disagreement_without_objective_check_is_disputed(mock_config, tasks, task_map):
    fed, _ = scripted_fed(mock_config, tasks, hyp="Mercury", der="Venus")
    assert fed.workflow.run(task_map["general-001"]).status == "disputed"


def test_reviewer_dissent_is_preserved(mock_config, tasks, task_map):
    fed, _ = scripted_fed(mock_config, tasks, hyp="[2, 3]", der="[3, 2]", verdict="reject")
    result = fed.workflow.run(task_map["math-005"])
    assert result.status == "reproduced"
    assert any("rejected" in d for d in result.record["dissent"])


def test_partial_coverage_is_disclosed(mock_config, tasks, task_map):
    t = task_map["code-002"]
    fed, _ = scripted_fed(mock_config, tasks, hyp=t.mock["distractors"][1], der=t.mock["correct"])
    result = fed.workflow.run(t)
    assert result.status == "reproduced"  # both pass the visible tests...
    assert any("partial coverage" in lim for lim in result.record["limitations"])  # ...which is disclosed


def test_provider_failure_is_a_liveness_event_not_a_wrong_answer(mock_config, tasks, task_map):
    """ADR 0004: a node whose model fails replies 'no answer'. Nothing is checked or scored; the role
    would move on, and a fixed assignment has no one to move it to, so the workflow does not run."""
    fed, _ = scripted_fed(mock_config, tasks, hyp=None, der="[2, 3]", fail=True)
    result = fed.workflow.run(task_map["math-005"])
    assert result.status == "insufficient_participants" and result.accepted_answer is None
    assert result.record["unmet"] == ["hypothesis: no replacement for node-a (no_answer)"]
    wf = fed.registry.workflow(result.workflow_id)
    assert [(w["node_id"], w["reason"], w["signer_kind"]) for w in wf.withdrawals] == [("node-a", "no_answer", "node")]
    records = fed.registry.state.records
    assert records["liveness"]["node-a"]["no_answer"] == 1
    assert "contribution" not in records and "pairing" not in records  # never counted as a wrong answer
    fed.registry.verify_log()


def test_served_model_mismatch_is_flagged(mock_config, tasks, task_map):
    fed, _ = scripted_fed(mock_config, tasks, hyp="[2, 3]", der="[2, 3]", served="some-fallback-model")
    result = fed.workflow.run(task_map["math-005"])
    assert any("not the registered model" in lim for lim in result.record["limitations"])


def test_derivation_is_independent_of_hypothesis(fed, task_map):
    result = fed.workflow.run(task_map["math-002"])
    cps = fed.registry.state.checkpoints
    cp1, cp2, cp3 = (cps[c] for c in result.checkpoint_ids)
    assert cp2["provenance"]["parent_checkpoint_ids"] == []  # derivation did not build on the hypothesis
    assert cp3["provenance"]["parent_checkpoint_ids"] == [cp1["checkpoint_id"]]
    # Fixed mode (the genesis config): the configured roles, recorded per contribution.
    assert [(c["participants"][0]["node_id"], c["participants"][0]["role"]) for c in (cp1, cp2, cp3)] == \
        [("node-a", "hypothesis"), ("node-c", "derivation"), ("node-b", "review")]
    # Synthesis is a ledger computation that names its inputs, not a checkpoint by any node.
    synthesis = fed.registry.workflow(result.workflow_id).syntheses[0]
    assert {r: i["checkpoint_id"] for r, i in synthesis["inputs"].items()} == \
        {"hypothesis": cp1["checkpoint_id"], "derivation": cp2["checkpoint_id"], "review": cp3["checkpoint_id"]}


def test_reviewer_never_sees_reference_answers(mock_config, tasks, task_map):
    fed, providers = scripted_fed(mock_config, tasks, hyp="[2, 3]", der="[2, 3]")
    fed.workflow.run(task_map["math-005"])
    shown = providers["node-b"].seen_hypotheses[0]
    assert shown == {"answer": "[2, 3]", "rationale": shown["rationale"]}  # and nothing else (ADR 0007 §48.5)


def test_synthesis_record_in_ledger_matches_result(fed, task_map):
    result = fed.workflow.run(task_map["math-003"])
    synthesis = fed.registry.workflow(result.workflow_id).syntheses[0]
    assert synthesis["record"] == result.record
    assert synthesis["checker_environment"]["software_hash"].startswith("sha256:")
    fed.registry.verify_log()


def test_full_benchmark_run_produces_valid_ledger(fed, tasks):
    for t in tasks:
        fed.workflow.run(t)
    fed.registry.verify_log()
    assert len(fed.registry.state.checkpoints) == 3 * len(tasks)
    assert all(len(wf.syntheses) == 1 for wf in fed.registry.state.workflows.values())


def test_workflow_is_reproducible(mock_config, tasks):
    a = [build_federation(mock_config, tasks).workflow.run(t).record for t in tasks]
    b = [build_federation(mock_config, tasks).workflow.run(t).record for t in tasks]
    assert a == b


def test_persisted_state_resumes(mock_config, tasks, task_map, tmp_path):
    fed1 = build_federation(mock_config, tasks, state_dir=tmp_path)
    fed1.workflow.run(task_map["math-001"])
    fed2 = build_federation(mock_config, tasks, state_dir=tmp_path)
    r = fed2.workflow.run(task_map["math-001"])
    assert r.workflow_id.startswith("wf-math-001-2.r")  # its id carries its expiry (ADR 0007 §31.3 item 2)
    fed2.registry.verify_log()


# ---------------------------------------------------------------------------
# Transport
# ---------------------------------------------------------------------------

def test_bus_rejects_forged_and_replayed_messages(fed):
    a, c = fed.by_role("hypothesis"), fed.by_role("synthesis")
    payload = {"task_id": "math-001", "workflow_id": "wf-x", "sequence": 1, "artifact_type": "hypothesis"}
    env = LocalBus.envelope(fed.registry.network_id, c.key, c.node_id, a.node_id, "solve", payload, 1)
    fed.bus.request(env)
    with pytest.raises(TransportError, match="replayed"):
        fed.bus.request(env)
    forged = LocalBus.envelope(fed.registry.network_id, a.key, c.node_id, a.node_id, "solve", payload, 2)
    with pytest.raises(TransportError, match="signature"):
        fed.bus.request(forged)
    stranger = LocalBus.envelope(fed.registry.network_id, a.key, "node-z", a.node_id, "solve", payload, 3)
    with pytest.raises(TransportError, match="not an Active node"):
        fed.bus.request(stranger)


# ---------------------------------------------------------------------------
# Pure synthesis function
# ---------------------------------------------------------------------------

INDEPENDENT = {"a": "node-a", "b": "node-c", "established": True, "reasons": []}
NOT_INDEPENDENT = {"a": "node-a", "b": "node-c", "established": False, "reasons": ["same operator", "same model family"]}
PASSED = CheckResult("passed", "sympy:substitute-and-solveset", "ok", complete=True)


@pytest.mark.parametrize("independence, status", [(INDEPENDENT, "reproduced"), (NOT_INDEPENDENT, "supported")])
def test_reproduced_requires_established_independence(task_map, independence, status):
    record = synthesize(task_map["math-005"], hypothesis={"answer": "[2, 3]"}, derivation={"answer": "[3, 2]"},
                        review={"verdict": "accept"}, hyp_check=PASSED, der_check=PASSED,
                        diversity_info={"pairs": [], "warnings": []}, derivation_independence=independence,
                        expected_models={})
    assert record["status"] == status
    assert record["accepted_answer"] == "[2, 3]"  # the verified answer is accepted either way
    assert record["independence"]["hypothesis_vs_derivation"] == independence
    explained = any("not established as independent (same operator; same model family)" in lim
                    for lim in record["limitations"])
    assert explained == (status == "supported")


def test_correlated_nodes_never_reproduce(tasks, task_map):
    """Node C shares node A's operator and family: a matching verified answer is not an independent reproduction."""
    from pathlib import Path

    from dgi.config import load_config

    cfg = load_config(Path(__file__).resolve().parent.parent / "configs" / "correlated-mock.toml")
    providers = {"node-a": Scripted("[2, 3]"), "node-b": Scripted(None), "node-c": Scripted("[2, 3]")}
    result = build_federation(cfg, tasks, providers=providers).workflow.run(task_map["math-005"])
    assert result.status == "supported"
    gate = result.record["independence"]["hypothesis_vs_derivation"]
    assert gate["established"] is False
    assert {"same operator", "same model family", "lineage not fully declared"} <= set(gate["reasons"])

def test_skipped_check_never_supports(task_map):
    t = task_map["code-001"]
    skipped = CheckResult("skipped", "pytest:visible-tests", "disabled")
    record = synthesize(t, hypothesis={"answer": "a"}, derivation={"answer": "b"}, review={"verdict": "accept"},
                        hyp_check=skipped, der_check=skipped, diversity_info={"pairs": [], "warnings": []},
                        derivation_independence=INDEPENDENT, expected_models={})
    assert record["status"] == "inconclusive" and record["accepted_answer"] is None
    assert any("skipped" in lim for lim in record["limitations"])


# ---------------------------------------------------------------------------
# The self-contradiction rule for reviews
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("task_id, hyp, review, verdict", [
    # Rejects [2, 3] while its own answer is [3, 2]: the same roots, so it contradicts itself.
    ("math-005", "[2, 3]", {"verdict": "reject", "own_answer": "[3, 2]"}, "unclear"),
    # The same formula, written another way.
    ("math-001", "x*sin(x) + cos(x)", {"verdict": "reject", "own_answer": "$x \\cdot \\sin(x)  + cos(x)$"}, "unclear"),
    # They differ by a constant, which the state machine doesn't work out (ADR 0007 §47): the rejection stands.
    ("math-001", "x*sin(x) + cos(x)", {"verdict": "reject", "own_answer": "x*sin(x) + cos(x) + 7"}, "reject"),
    # A wrong hypothesis that matches the reviewer's own (wrong) answer: still a contradiction.
    ("math-005", "[-2, -3]", {"verdict": "reject", "own_answer": "[-3, -2]"}, "unclear"),
    # Its own answer differs: the rejection stands, right or wrong.
    ("math-005", "[2, 3]", {"verdict": "reject", "own_answer": "[2]"}, "reject"),
    ("math-005", "[2, 3]", {"verdict": "reject", "own_answer": ""}, "reject"),  # no own answer
    ("math-005", "[2, 3]", {"verdict": "reject"}, "reject"),  # prompt v1 replies have none
    ("math-005", "[2, 3]", {"verdict": "reject", "own_answer": "not maths ]["}, "reject"),  # cannot compare
    ("math-005", "[2, 3]", {"verdict": "accept", "own_answer": "[2, 3]"}, "accept"),  # only rejections change
    ("math-005", "[2, 3]", {"verdict": "unclear", "own_answer": "[2, 3]"}, "unclear"),
])
def test_a_rejection_of_the_reviewers_own_answer_is_recorded_as_unclear(task_map, task_id, hyp, review, verdict):
    from dgi.workflow import effective_review

    out = effective_review(task_map[task_id], review, hyp)
    assert out["verdict"] == verdict and out["model_verdict"] == review["verdict"]
    assert out["rule"] == ("self_contradiction" if verdict != review["verdict"] else None)


def test_code_reviews_are_never_changed(task_map):
    """Two programs cannot be compared for equivalence, so the rule never applies to them."""
    from dgi.workflow import effective_review

    out = effective_review(task_map["code-001"], {"verdict": "reject", "own_answer": "same"}, "same")
    assert out["verdict"] == "reject" and out["rule"] is None


def test_synthesis_records_the_rule_and_keeps_the_models_verdict(task_map):
    from dgi import schemas

    record = synthesize(task_map["math-005"], hypothesis={"answer": "[2, 3]"}, derivation={"answer": "[3, 2]"},
                        review={"verdict": "reject", "concerns": ["lacks justification"], "own_answer": "[2, 3]"},
                        hyp_check=PASSED, der_check=PASSED, diversity_info={"pairs": [], "warnings": []},
                        derivation_independence=INDEPENDENT, expected_models={})
    assert record["review"] == {"verdict": "unclear", "concerns": ["lacks justification"],
                                "model_verdict": "reject", "rule": "self_contradiction"}
    assert record["status"] == "reproduced"  # the review never changes the status (Phase 1)
    assert any("equivalent to its own" in d and "lacks justification" in d for d in record["dissent"])
    assert not any("rejected a hypothesis that passed" in d for d in record["dissent"])
    schemas.validate("verification_record", record)


# ---------------------------------------------------------------------------
# The 'agreed' status: tasks without a check (ADR 0002 Part B)
# ---------------------------------------------------------------------------

NO_CHECK = CheckResult("not_applicable", "none", "no objective verification method for this task")


def _no_check(task_map, *, hyp="Mercury", der="mercury", review=None, independence=INDEPENDENT,
              role_assignment=None, check=NO_CHECK):
    from dgi import schemas

    record = synthesize(task_map["general-001"], hypothesis={"answer": hyp}, derivation={"answer": der},
                        review=review or {"verdict": "accept"}, hyp_check=check, der_check=check,
                        diversity_info={"pairs": [], "warnings": []}, derivation_independence=independence,
                        expected_models={}, role_assignment=role_assignment)
    schemas.validate("verification_record", record)
    return record


@pytest.mark.parametrize("review", [
    {"verdict": "accept"},
    {"verdict": "unclear"},
    # A rejection of the reviewer's own answer is 'unclear' under the self-contradiction rule: it does not lower.
    {"verdict": "reject", "own_answer": "MERCURY", "concerns": ["no source"]},
])
def test_independent_agreement_without_a_check_is_agreed(task_map, review):
    record = _no_check(task_map, review=review)
    assert record["status"] == "agreed"
    assert record["accepted_answer"] == "Mercury" and record["accepted_from"] == "hypothesis"
    assert record["derivation_agrees"] is True
    assert any("model agreement is not verification" in lim for lim in record["limitations"])


def test_a_review_rejection_makes_agreement_disputed(task_map):
    record = _no_check(task_map, review={"verdict": "reject", "own_answer": "Venus", "concerns": ["wrong planet"]})
    assert record["status"] == "disputed"
    assert record["accepted_answer"] is None and record["accepted_from"] is None
    assert record["review"]["verdict"] == "reject" and record["review"]["rule"] is None
    assert any("prevents 'agreed'" in d and "wrong planet" in d for d in record["dissent"])


@pytest.mark.parametrize("verdict", ["accept", "reject", "unclear"])
def test_agreement_of_a_pair_not_established_as_independent_keeps_todays_status(task_map, verdict):
    record = _no_check(task_map, review={"verdict": verdict, "concerns": []}, independence=NOT_INDEPENDENT)
    assert record["status"] == "inconclusive" and record["accepted_answer"] is None
    assert any("this is not 'agreed'" in lim and "same operator; same model family" in lim
               for lim in record["limitations"])


def test_agreement_under_a_weakened_assignment_is_not_agreed(task_map):
    weakened = {"mode": "random", "outcome": "assigned_weaker", "weakened": ["operator_distinct"],
                "selection_protocol": "x", "randomness_source": "x", "withdrawals": 0}
    record = _no_check(task_map, role_assignment=weakened)
    assert record["status"] == "inconclusive" and record["accepted_answer"] is None
    assert any("not 'agreed': the role assignment was weakened" in lim for lim in record["limitations"])


@pytest.mark.parametrize("hyp, der, status", [
    ("Mercury", "Venus", "disputed"),  # they disagree: as before
    ("Mercury", None, "inconclusive"),  # no derivation answer, so no agreement: as before
])
@pytest.mark.parametrize("independence", [INDEPENDENT, NOT_INDEPENDENT])
def test_a_review_acceptance_alone_never_accepts(task_map, hyp, der, status, independence):
    record = _no_check(task_map, hyp=hyp, der=der, review={"verdict": "accept"}, independence=independence)
    assert record["status"] == status and record["accepted_answer"] is None


@pytest.mark.parametrize("check", [
    CheckResult("skipped", "pytest:visible-tests", "disabled"),
    CheckResult("error", "sympy:substitute-and-solveset", "the checker could not evaluate this answer"),
])
def test_agreed_is_only_for_tasks_without_a_check(task_map, check):
    """A check that was skipped or could not decide is not a task without a check: today's status stands."""
    record = synthesize(task_map["math-005"], hypothesis={"answer": "[2, 3]"}, derivation={"answer": "[3, 2]"},
                        review={"verdict": "accept"}, hyp_check=check, der_check=check,
                        diversity_info={"pairs": [], "warnings": []}, derivation_independence=INDEPENDENT,
                        expected_models={})
    assert record["status"] == "inconclusive" and record["accepted_answer"] is None


def test_review_rejection_of_agreement_disputes_end_to_end(mock_config, tasks, task_map):
    fed, _ = scripted_fed(mock_config, tasks, hyp="Mercury", der="Mercury", verdict="reject")
    result = fed.workflow.run(task_map["general-001"])
    assert result.status == "disputed" and result.accepted_answer is None
    synthesis = fed.registry.workflow(result.workflow_id).syntheses[0]
    assert synthesis["record"] == result.record  # the ledger accepts and records the new status rule
    fed.registry.verify_log()


def test_correlated_nodes_never_agree(tasks, task_map):
    from pathlib import Path

    from dgi.config import load_config

    cfg = load_config(Path(__file__).resolve().parent.parent / "configs" / "correlated-mock.toml")
    providers = {"node-a": Scripted("Mercury"), "node-b": Scripted(None), "node-c": Scripted("Mercury")}
    result = build_federation(cfg, tasks, providers=providers).workflow.run(task_map["general-001"])
    assert result.status == "inconclusive" and result.accepted_answer is None


# Regression: on tasks with a check, statuses and accepted answers are exactly the Phase 1 rules
# (PHASE1_DESIGN §4 as it stood before 'agreed'), whatever the review says.

def _phase1_rule(hyp_check, der_check, agrees, independent):
    """The status table before ADR 0002 Part B, for tasks with a check, and one row of ADR 0007 §47."""
    if hyp_check.outcome == der_check.outcome == "passed" and agrees is False and not hyp_check.complete:
        return "disputed", None
    if hyp_check.outcome == der_check.outcome == "passed" and agrees is None and not hyp_check.complete:
        return "inconclusive", None  # since ADR 0007 §47: they may differ
    if hyp_check.outcome == "passed":
        return ("reproduced" if der_check.outcome == "passed" and independent else "supported"), "hypothesis"
    if hyp_check.outcome == "failed":
        return "refuted", ("derivation" if der_check.outcome == "passed" else None)
    return ("disputed" if agrees is False else "inconclusive"), None


_OUTCOMES = ["passed", "failed", "error", "skipped"]


@pytest.mark.parametrize("complete", [True, False])
@pytest.mark.parametrize("hyp_outcome", _OUTCOMES)
@pytest.mark.parametrize("der_outcome", _OUTCOMES)
@pytest.mark.parametrize("der", ["[3, 2]", "[2]", "not maths ]["])  # agrees: True, False, None
@pytest.mark.parametrize("independence", [INDEPENDENT, NOT_INDEPENDENT])
def test_tasks_with_a_check_keep_their_statuses(task_map, complete, hyp_outcome, der_outcome, der, independence):
    hyp_check = CheckResult(hyp_outcome, "sympy:substitute-and-solveset", "", complete=complete)
    der_check = CheckResult(der_outcome, "sympy:substitute-and-solveset", "", complete=complete)
    answers = {"hypothesis": "[2, 3]", "derivation": der}
    seen = set()
    for review in ({"verdict": "accept"}, {"verdict": "unclear"}, {"verdict": "reject", "concerns": ["no"]},
                   {"verdict": "reject", "own_answer": "[2, 3]"}):
        record = synthesize(task_map["math-005"], hypothesis={"answer": "[2, 3]"}, derivation={"answer": der},
                            review=review, hyp_check=hyp_check, der_check=der_check,
                            diversity_info={"pairs": [], "warnings": []}, derivation_independence=independence,
                            expected_models={})
        status, accepted_from = _phase1_rule(hyp_check, der_check, record["derivation_agrees"],
                                             independence["established"])
        assert record["status"] == status != "agreed"
        assert record["accepted_from"] == accepted_from
        assert record["accepted_answer"] == (answers[accepted_from] if accepted_from else None)
        seen.add((record["status"], record["accepted_answer"]))
    assert len(seen) == 1  # the review never changes the outcome where there is a check

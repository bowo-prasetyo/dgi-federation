"""Evaluation harness: does the federation beat a single model? (spec §19 Phase 1)

Four arms, so the effect of *verification* can be separated from the effect
of *model diversity*:

``single``              node A's model, one answer, always accepted.
``self_consistency_3``  node A's model, three samples, majority answer.
``verified_best_of_3``  node A's model, up to three samples, first one that
                        passes the objective check; abstains otherwise.
``federation``          the three-node workflow (three model calls).

If ``federation`` does not beat ``verified_best_of_3``, model diversity added
nothing on this task set, whatever the absolute numbers look like.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Callable

from ..config import Federation
from ..providers import ModelProvider, ProviderError
from ..tasks import Task
from ..verification import answers_equivalent, check
from .metrics import ArmOutcome, Scorer, error_correlation, summarize

ARMS = ("single", "self_consistency_3", "verified_best_of_3", "federation")


def _sample(provider: ModelProvider, task: Task, i: int) -> str | None:
    try:
        return provider.solve(task, sample=i)["answer"]
    except ProviderError:
        return None


def _majority(task: Task, answers: list[str | None]) -> str | None:
    clusters: list[list[str]] = []
    for a in answers:
        if a is None:
            continue
        for c in clusters:
            eq = answers_equivalent(task, a, c[0])
            if eq or (eq is None and a.strip() == c[0].strip()):
                c.append(a)
                break
        else:
            clusters.append([a])
    if not clusters:
        return None
    return max(clusters, key=len)[0]  # ties resolve to the earliest cluster


def run_eval(fed: Federation, tasks: list[Task], *, progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    allow = fed.config.allow_code_execution
    scorer = Scorer(allow_code_execution=allow)
    base = fed.providers[fed.by_role("hypothesis").node_id]
    outcomes: dict[str, list[ArmOutcome]] = {arm: [] for arm in ARMS}
    rows: list[dict[str, Any]] = []
    fed_pairs: list[tuple[bool, bool]] = []
    self_pairs: list[tuple[bool, bool]] = []
    same_wrong = Counter()
    skipped = [t.task_id for t in tasks if t.kind == "code" and not allow]
    tasks = [t for t in tasks if t.task_id not in skipped]

    for task in tasks:
        if progress:
            progress(task.task_id)
        samples = [_sample(base, task, i) for i in range(3)]

        single = samples[0]
        outcomes["single"].append(ArmOutcome(task.task_id, single, scorer.is_correct(task, single), 1, {}))

        maj = _majority(task, samples)
        outcomes["self_consistency_3"].append(ArmOutcome(task.task_id, maj, scorer.is_correct(task, maj), 3, {}))

        chosen, used = None, 0
        for s in samples:
            used += 1
            if check(task, s, allow_code_execution=allow).outcome == "passed":
                chosen = s
                break
        outcomes["verified_best_of_3"].append(
            ArmOutcome(task.task_id, chosen, scorer.is_correct(task, chosen) if chosen is not None else None, used, {}))

        result = fed.workflow.run(task)
        acc = result.accepted_answer
        outcomes["federation"].append(ArmOutcome(
            task.task_id, acc, scorer.is_correct(task, acc) if acc is not None else None, result.model_calls,
            {"status": result.status, "workflow_id": result.workflow_id}))

        # Error correlation between raw (pre-verification) answers.
        hyp_ok = scorer.is_correct(task, result.hypothesis_answer)
        der_ok = scorer.is_correct(task, result.derivation_answer)
        if hyp_ok is not None and der_ok is not None:
            fed_pairs.append((not hyp_ok, not der_ok))
            if not hyp_ok and not der_ok:
                same_wrong["federation_both_wrong"] += 1
                if answers_equivalent(task, result.hypothesis_answer, result.derivation_answer):
                    same_wrong["federation_same_wrong_answer"] += 1
        s0, s1 = scorer.is_correct(task, samples[0]), scorer.is_correct(task, samples[1])
        if s0 is not None and s1 is not None:
            self_pairs.append((not s0, not s1))

        rows.append({
            "task_id": task.task_id,
            "kind": task.kind,
            "federation_status": result.status,
            "workflow_id": result.workflow_id,
            "review_verdict": result.record["review"]["verdict"],
            "answers": {arm: outcomes[arm][-1].answer for arm in ARMS},
            "correct": {arm: outcomes[arm][-1].correct for arm in ARMS},
            "hypothesis_correct": hyp_ok,
            "derivation_correct": der_ok,
        })

    fed.registry.verify_log()  # every recorded checkpoint must replay cleanly
    status_counts = Counter(r["federation_status"] for r in rows)
    reviewer = Counter()
    for r in rows:
        if r["hypothesis_correct"] is not None:
            reviewer[("wrong" if not r["hypothesis_correct"] else "right") + "_hyp_" + r["review_verdict"]] += 1

    return {
        "network_id": fed.config.network_id,
        "nodes": {
            n.spec.role: {"node_id": n.node_id, "operator_id": n.spec.operator_id, "model_id": n.spec.model.model_id,
                          "family": n.spec.model.family, "provider": n.spec.model.provider}
            for n in fed.nodes.values()
        },
        "uses_mock_provider": any(n.spec.model.provider == "mock" for n in fed.nodes.values()),
        "skipped_tasks": skipped,
        "summary": {arm: summarize(outcomes[arm]) for arm in ARMS},
        "federation_status_counts": dict(sorted(status_counts.items())),
        "error_correlation": {
            "hypothesis_vs_derivation": error_correlation(fed_pairs),
            "single_model_sample0_vs_sample1": error_correlation(self_pairs),
            "federation_both_wrong": same_wrong["federation_both_wrong"],
            "federation_same_wrong_answer": same_wrong["federation_same_wrong_answer"],
        },
        "reviewer_behaviour": dict(sorted(reviewer.items())),
        "ledger": {"height": fed.registry.height, "head_hash": fed.registry.state.head_hash, "replay_verified": True},
        "tasks": rows,
    }

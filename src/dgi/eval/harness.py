"""Evaluation harness: does the federation beat a single model? (spec §19 Phase 1)

Four arms, so the effect of *verification* can be separated from the effect
of *model diversity*:

``single``              the baseline node's model, one answer, always accepted.
``self_consistency_3``  the baseline node's model, three samples, majority answer.
``verified_best_of_3``  the baseline node's model, up to three samples, first one
                        that passes the objective check; abstains otherwise.
``federation``          the workflow (three model calls), with roles assigned
                        per task (ADR 0001) or fixed by the config.

The baseline node is ``[evaluation] baseline_node``, else the node configured
with ``role = "hypothesis"`` (see :meth:`dgi.config.Federation.baseline`).

If ``federation`` does not beat ``verified_best_of_3``, model diversity added
nothing on this task set, whatever the absolute numbers look like.

Long runs (real models on a free GPU) can be cut off. With ``progress_path``,
each finished task is appended to a JSONL file and skipped on the next run, so
the evaluation resumes where it stopped; ``max_tasks`` bounds one session.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from pathlib import Path
from typing import Any, Callable

from .. import acceptance, selection
from ..affiliations import UNDECLARED
from ..config import Federation
from ..providers import ModelProvider, ProviderError
from ..replay import uses_replay
from ..reports import settlement_report
from ..tasks import Task
from ..verification import answers_equivalent, check
from .metrics import ArmOutcome, Scorer, error_correlation, paired_comparison, summarize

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


GROUP_ARMS = ("single", "verified_best_of_3", "federation")


class _CountingProvider(ModelProvider):
    """Counts every model call a node's provider receives, failed ones included."""

    def __init__(self, inner: ModelProvider) -> None:
        self.inner = inner
        self.model_id = inner.model_id
        self.calls = 0

    def solve(self, task: Task, *, sample: int = 0) -> dict[str, Any]:
        self.calls += 1
        return self.inner.solve(task, sample=sample)

    def review(self, task: Task, hypothesis: dict[str, Any]) -> dict[str, Any]:
        self.calls += 1
        return self.inner.review(task, hypothesis)


def _install_counters(fed: Federation) -> dict[str, _CountingProvider]:
    counters: dict[str, _CountingProvider] = {}
    for node_id, node in fed.nodes.items():
        counter = _CountingProvider(node.provider)
        node.provider = counter
        fed.providers[node_id] = counter
        counters[node_id] = counter
    return counters


def _remove_counters(fed: Federation, counters: dict[str, _CountingProvider]) -> None:
    for node_id, counter in counters.items():
        fed.nodes[node_id].provider = counter.inner
        fed.providers[node_id] = counter.inner


def _fingerprint(fed: Federation) -> dict[str, Any]:
    """What a resumed run must share with the earlier one for rows to be comparable."""
    sel = fed.config.selection
    return {
        "network_id": fed.config.network_id,
        "allow_code_execution": fed.config.allow_code_execution,
        "selection": [sel.mode, sel.independence, sel.insufficient_policy, sel.seed_delay, sel.beacon_seed,
                      sel.reviewer_min_reviews, sel.reviewer_max_missed_permille,
                      sel.reviewer_max_false_rejection_permille, sel.contributor_min_contributions,
                      sel.contributor_min_right_permille, sel.contributor_min_operators,
                      sel.contributor_paired_min_discordant, sel.contributor_paired_max_p_permille]
        + ([sel.acceptance] if sel.acceptance != "default" else []),  # left out by default: old progress resumes
        "baseline_node": fed.baseline().node_id,
        # Provenance ids cover prompts, inference settings, software and dependencies, so rows
        # produced under a different setup are never mixed into one report.
        "nodes": sorted([n.spec.role, n.node_id, n.spec.model.model_id, n.spec.model.provenance_id,
                         n.spec.runtime.provenance_id] for n in fed.nodes.values()),
    }


def _load_progress(path: Path, fingerprint: dict[str, Any]) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    rows: list[dict[str, Any]] = []
    for i, line in enumerate(lines):
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            if i == len(lines) - 1:
                break  # a write cut off by a disconnect; that task is simply redone
            raise ValueError(f"{path}: line {i + 1} is not valid JSON")
        if i == 0:
            if obj.get("fingerprint") != fingerprint:
                raise ValueError(f"{path} was written by a different federation setup (config, prompts, "
                                 "inference settings, software or dependency versions); results would not be "
                                 "comparable. Use another --out directory.")
            continue
        rows.append(obj)
    return rows


def _append(path: Path, obj: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())


def baseline_arms(task: Task, base: ModelProvider, scorer: Scorer,
                  allow: bool) -> tuple[list[str | None], dict[str, tuple[str | None, bool | None, int]]]:
    """The baseline node's three samples, and the three single-model arms built from them:
    each arm as (answer, correct, model calls if run alone)."""
    samples = [_sample(base, task, i) for i in range(3)]
    arms: dict[str, tuple[str | None, bool | None, int]] = {}

    arms["single"] = (samples[0], scorer.is_correct(task, samples[0]), 1)
    maj = _majority(task, samples)
    arms["self_consistency_3"] = (maj, scorer.is_correct(task, maj), 3)

    chosen, used = None, 0
    for s in samples:
        used += 1
        if check(task, s, allow_code_execution=allow).outcome == "passed":
            chosen = s
            break
    arms["verified_best_of_3"] = (chosen, scorer.is_correct(task, chosen) if chosen is not None else None, used)
    return samples, arms


def _run_task(fed: Federation, task: Task, scorer: Scorer, base: ModelProvider, allow: bool) -> dict[str, Any]:
    samples, arms = baseline_arms(task, base, scorer, allow)

    result = fed.workflow.run(task)
    acc = result.accepted_answer
    arms["federation"] = (acc, scorer.is_correct(task, acc) if acc is not None else None, result.model_calls)

    # A workflow that did not run (insufficient participants) has no node answers to score.
    hyp_ok = scorer.is_correct(task, result.hypothesis_answer) if result.ran else None
    der_ok = scorer.is_correct(task, result.derivation_answer) if result.ran else None
    same_wrong = None
    if hyp_ok is False and der_ok is False:
        same_wrong = bool(answers_equivalent(task, result.hypothesis_answer, result.derivation_answer))
    return {
        "task_id": task.task_id,
        "kind": task.kind,
        "category": task.category or task.kind,
        "difficulty": task.difficulty,
        "track": task.track,
        "federation_status": result.status,
        "workflow_id": result.workflow_id,
        "roles": result.roles,
        "assignment_outcome": result.assignment_outcome,
        "withdrawals": result.withdrawals,
        "weakened": list(result.record.get("role_assignment", {}).get("weakened", [])),
        "review_verdict": result.record["review"]["verdict"],
        "answers": {arm: arms[arm][0] for arm in ARMS},
        # What each node itself answered, before review and verification, so node-level
        # analysis (who was right where) can be done from the report alone.
        "node_answers": {"hypothesis": result.hypothesis_answer, "derivation": result.derivation_answer,
                         "sample0": samples[0], "sample1": samples[1]},
        "correct": {arm: arms[arm][1] for arm in ARMS},
        "calls": {arm: arms[arm][2] for arm in ARMS},
        "hypothesis_correct": hyp_ok,
        "derivation_correct": der_ok,
        "both_wrong_same_answer": same_wrong,
        "sample0_correct": scorer.is_correct(task, samples[0]),
        "sample1_correct": scorer.is_correct(task, samples[1]),
        # ADR 0003: the candidate the evidence named, whether the workflow's policy accepted it,
        # and what each named policy would have accepted from the same record.
        "acceptance": _acceptance_row(task, result.record, scorer) if result.ran else None,
    }


def _acceptance_row(task: Task, record: dict[str, Any], scorer: Scorer) -> dict[str, Any]:
    acc = record.get("acceptance") or {}
    candidate = acc.get("candidate_answer", record.get("accepted_answer"))
    return {"route": acc.get("route"), "accepted": acc.get("accepted", record.get("accepted_answer") is not None),
            "candidate": candidate,
            "candidate_correct": scorer.is_correct(task, candidate) if candidate is not None else None,
            "accepted_under": {name: acceptance.would_accept(record, policy)
                               for name, policy in acceptance.POLICIES.items()}}


def _rescue(rows: list[dict[str, Any]], first: str, second: str) -> dict[str, Any]:
    """How often ``second`` was right on tasks where ``first`` was wrong.

    This is the question a second opinion has to answer. Error correlation (phi)
    can look low simply because one source is wrong far more often; the rescue
    rate is read directly off the tasks the first source got wrong.
    """
    wrong = [r for r in rows if r.get(first) is False and r.get(second) is not None]
    rescued = sum(1 for r in wrong if r[second] is True)
    return {"first_wrong": len(wrong), "second_right": rescued,
            "rate": round(rescued / len(wrong), 4) if wrong else None}


def _outcomes(rows: list[dict[str, Any]], arm: str) -> list[ArmOutcome]:
    return [ArmOutcome(r["task_id"], r["answers"][arm], r["correct"][arm], r["calls"][arm], {}) for r in rows]


def _wrong_accepted(rows: list[dict[str, Any]], arm: str) -> list[bool]:
    """Per task: did this arm accept an answer that was scored wrong?"""
    return [r["answers"][arm] is not None and r["correct"][arm] is False for r in rows]


def _breakdown(rows: list[dict[str, Any]], key: str) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        if r.get(key):
            groups.setdefault(r[key], []).append(r)
    rank = {"easy": 0, "medium": 1, "hard": 2}
    ordered = sorted(groups.items(), key=lambda kv: (rank.get(kv[0], 3), kv[0]))
    return {g: {arm: summarize(_outcomes(rs, arm)) for arm in ARMS} for g, rs in ordered}


def run_eval(fed: Federation, tasks: list[Task], *, progress: Callable[[str], None] | None = None,
             progress_path: Path | None = None, max_tasks: int | None = None) -> dict[str, Any]:
    allow = fed.config.allow_code_execution
    scorer = Scorer(allow_code_execution=allow)
    skipped = [t.task_id for t in tasks if t.kind == "code" and not allow]
    tasks = [t for t in tasks if t.task_id not in skipped]

    fingerprint = _fingerprint(fed)
    wanted = {t.task_id for t in tasks}
    rows: list[dict[str, Any]] = []
    if progress_path is not None:
        rows = [r for r in _load_progress(progress_path, fingerprint) if r["task_id"] in wanted]
        if not progress_path.exists() or not progress_path.read_text(encoding="utf-8").strip():
            progress_path.parent.mkdir(parents=True, exist_ok=True)
            _append(progress_path, {"fingerprint": fingerprint})
    resumed = len(rows)
    done = {r["task_id"] for r in rows}

    counters = _install_counters(fed)
    base = counters[fed.baseline().node_id]
    try:
        ran = 0
        for task in tasks:
            if task.task_id in done:
                continue
            if max_tasks is not None and ran >= max_tasks:
                break
            if progress:
                progress(task.task_id)
            before = {n: c.calls for n, c in counters.items()}
            row = _run_task(fed, task, scorer, base, allow)
            row["actual_calls"] = {n: c.calls - before[n] for n, c in counters.items()}
            rows.append(row)
            ran += 1
            if progress_path is not None:
                _append(progress_path, row)
    finally:
        _remove_counters(fed, counters)

    order = {t.task_id: i for i, t in enumerate(tasks)}
    rows.sort(key=lambda r: order[r["task_id"]])
    return build_report(fed, rows, skipped=skipped, tasks_total=len(tasks), resumed=resumed)


def selection_summary(fed: Federation, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """How roles were assigned over these rows, and the performance records the ledger holds."""
    sel = fed.config.selection
    held: dict[str, Counter] = {}
    for r in rows:
        for role, node_id in r.get("roles", {}).items():
            held.setdefault(node_id, Counter())[role] += 1
    workflows = {wf.workflow_id: wf for wf in fed.registry.all_workflows()}  # retired ones too (Amendment 14)
    return {
        "mode": sel.mode,
        "independence": sel.independence,
        "insufficient_policy": sel.insufficient_policy,
        "randomness_source": selection.RANDOMNESS_SOURCE,
        "independence_evidence": ", ".join(sorted({wf.assignment["independence_evidence"] for wf in workflows.values()
                                                   if wf.assignment})) or UNDECLARED,
        "assignment_outcomes": dict(sorted(Counter(r.get("assignment_outcome") or "not recorded"
                                                   for r in rows).items())),
        "withdrawals": sum(r.get("withdrawals", 0) for r in rows),
        "weakened": dict(sorted(Counter(c for r in rows for c in r.get("weakened", [])).items())),
        "roles_held": {n: dict(sorted(c.items())) for n, c in sorted(held.items())},
        "records": fed.registry.state.records,
        "withdrawals_by_operator": dict(sorted(fed.registry.state.withdrawals_by_operator.items())),
        "roles_moved_on": dict(sorted(Counter(w["reason"] for wid in {r.get("workflow_id") for r in rows}
                                              if wid in workflows
                                              for w in workflows[wid].withdrawals).items())),
    }


def build_report(fed: Federation, rows: list[dict[str, Any]], *, skipped: list[str], tasks_total: int,
                 resumed: int = 0) -> dict[str, Any]:
    fed.registry.verify_log()  # every recorded checkpoint must replay cleanly
    fed_pairs = [(not r["hypothesis_correct"], not r["derivation_correct"]) for r in rows
                 if r["hypothesis_correct"] is not None and r["derivation_correct"] is not None]
    self_pairs = [(not r["sample0_correct"], not r["sample1_correct"]) for r in rows
                  if r["sample0_correct"] is not None and r["sample1_correct"] is not None]
    status_counts = Counter(r["federation_status"] for r in rows)
    accepted_by_status: dict[str, Counter] = {}
    for r in rows:
        if r["answers"]["federation"] is None:
            continue
        c = accepted_by_status.setdefault(r["federation_status"], Counter(accepted=0, right=0, wrong=0, unscored=0))
        c["accepted"] += 1
        c[{True: "right", False: "wrong", None: "unscored"}[r["correct"]["federation"]]] += 1
    # ADR 0003: candidates the evidence named that the workflow's policy did not accept, per status,
    # and what each named policy would have accepted from the same records.
    not_accepted_by_status: dict[str, Counter] = {}
    by_policy = {name: Counter(accepted=0, right=0, wrong=0, unscored=0) for name in acceptance.POLICIES}
    acc_rows = [r for r in rows if r.get("acceptance")]
    for r in acc_rows:
        a = r["acceptance"]
        label = {True: "right", False: "wrong", None: "unscored"}[a["candidate_correct"]]
        if a["candidate"] is not None and not a["accepted"]:
            c = not_accepted_by_status.setdefault(r["federation_status"],
                                                  Counter(not_accepted=0, right=0, wrong=0, unscored=0))
            c["not_accepted"] += 1
            c[label] += 1
        for name, yes in a["accepted_under"].items():
            if yes:
                by_policy[name]["accepted"] += 1
                by_policy[name][label] += 1
    reviewer = Counter()
    for r in rows:
        if r["hypothesis_correct"] is not None and r["review_verdict"] != "none":
            reviewer[("wrong" if not r["hypothesis_correct"] else "right") + "_hyp_" + r["review_verdict"]] += 1
    counted = [r for r in rows if "actual_calls" in r]
    per_node: Counter = Counter()
    for r in counted:
        per_node.update(r["actual_calls"])
    # Retired workflows count too (ADR 0007 Amendment 14).
    workflows = {wf.workflow_id: wf for wf in fed.registry.all_workflows()}
    in_ledger = sum(1 for r in rows if r["workflow_id"] in workflows and workflows[r["workflow_id"]].syntheses)
    # The registry recomputes every record from the signed contents but takes the check outcomes as
    # recorded (ADR 0006); the evaluation has the tasks, so it runs the checks again.
    from ..workflow import reproduce_checks

    tasks = next(iter(fed.nodes.values())).tasks if fed.nodes else {}
    checks = reproduce_checks(fed.registry, tasks, allow_code_execution=fed.workflow.allow_code_execution)

    return {
        "network_id": fed.config.network_id,
        "nodes": {
            n.node_id: {"node_id": n.node_id, "configured_role": n.spec.role, "capabilities": list(n.spec.capabilities),
                        "operator_id": n.spec.operator_id, "model_id": n.spec.model.model_id,
                          "family": n.spec.model.family, "provider": n.spec.model.provider,
                          "model_provenance_id": n.spec.model.provenance_id,
                          "runtime_provenance_id": n.spec.runtime.provenance_id,
                          "provenance_version": fed.registry.node(n.node_id).provenance_version}
            for n in sorted(fed.nodes.values(), key=lambda n: n.node_id)
        },
        "baseline_node": fed.baseline().node_id,
        "selection": selection_summary(fed, rows),
        "uses_mock_provider": any(n.spec.model.provider == "mock" for n in fed.nodes.values()),
        "answers_replayed": uses_replay(fed.providers),
        "skipped_tasks": skipped,
        "progress": {"tasks_done": len(rows), "tasks_total": tasks_total, "complete": len(rows) == tasks_total,
                     "resumed_from_earlier_runs": resumed},
        "summary": {arm: summarize(_outcomes(rows, arm)) for arm in ARMS},
        "paired": {other: paired_comparison([r["correct"]["federation"] for r in rows],
                                            [r["correct"][other] for r in rows])
                   for other in ("verified_best_of_3", "single")},
        # The same test on wrong answers accepted (an arm that abstains accepts none). This is what a
        # partial check is about: which arm lets fewer wrong answers through (results/partial-easy.md).
        "paired_wrong_accepted": {other: paired_comparison(_wrong_accepted(rows, "federation"),
                                                           _wrong_accepted(rows, other))
                                  for other in ("verified_best_of_3", "single")},
        "by_track": _breakdown(rows, "track"),
        "by_difficulty": _breakdown(rows, "difficulty"),
        "by_category": _breakdown(rows, "category"),
        "actual_calls": {
            # Calls the evaluation really made. The baseline arms share node A's three
            # samples, so this is less than the sum of the per-arm "if run alone" counts.
            "tasks_counted": len(counted),
            "tasks_not_counted": len(rows) - len(counted),  # recorded before calls were tracked
            "by_node": {n.node_id: {"role": n.spec.role or "-", "model_id": n.spec.model.model_id,
                                    "calls": per_node.get(n.node_id, 0)}
                        for n in sorted(fed.nodes.values(), key=lambda n: n.node_id)},
            "total": sum(per_node.values()),
        },
        "federation_status_counts": dict(sorted(status_counts.items())),
        # Accepted answers per status: "agreed" answers rest on independent agreement, not on a check
        # (ADR 0002 Part B), so their accuracy is shown apart from the checked statuses.
        "federation_accepted_by_status": {k: dict(v) for k, v in sorted(accepted_by_status.items())},
        "acceptance": {
            "policy": acceptance.policy_of(fed.config.selection.requirements("general")),
            "policy_name": fed.config.selection.acceptance,
            "not_accepted_by_status": {k: dict(v) for k, v in sorted(not_accepted_by_status.items())},
            "tasks_compared": len(acc_rows),
            "by_policy": {k: dict(v) for k, v in by_policy.items()},
            # The floor (ADR 0003): no task accepted under the workflow's policy that the default
            # would not have accepted.
            "above_default": sum(1 for r in acc_rows if r["acceptance"]["accepted"]
                                 and not r["acceptance"]["accepted_under"]["default"]),
        },
        "error_correlation": {
            "hypothesis_vs_derivation": error_correlation(fed_pairs),
            "single_model_sample0_vs_sample1": error_correlation(self_pairs),
            "federation_both_wrong": sum(1 for r in rows if r["both_wrong_same_answer"] is not None),
            "federation_same_wrong_answer": sum(1 for r in rows if r["both_wrong_same_answer"]),
        },
        "rescue": {
            # Different models: was the derivation node right where the hypothesis node was wrong?
            "derivation_when_hypothesis_wrong": _rescue(rows, "hypothesis_correct", "derivation_correct"),
            # Baseline: a second sample of the same model, on the tasks its first sample got wrong.
            "same_model_sample1_when_sample0_wrong": _rescue(rows, "sample0_correct", "sample1_correct"),
            # What the federation actually delivered on the tasks its hypothesis node got wrong
            # (abstaining is not a rescue).
            "federation_correct_when_hypothesis_wrong": _rescue(
                [{**r, "federation_correct": r["correct"]["federation"] is True} for r in rows],
                "hypothesis_correct", "federation_correct"),
        },
        "reviewer_behaviour": dict(sorted(reviewer.items())),
        "ledger": {"height": fed.registry.height, "head_hash": fed.registry.state.head_hash, "replay_verified": True,
                   "workflows_recorded": in_ledger, "checks_reproduced": checks,
                   # How each checked workflow's outcomes settled (ADR 0007 §9 item 7, §11.5.2 item 5).
                   # The checker operators the genesis lists, none in the open mode (Amendment 10).
                   "settlement": {**settlement_report(fed.registry),
                                  "checker_operators": sorted(fed.registry.machine.checker_operators)}},
        "tasks": rows,
    }

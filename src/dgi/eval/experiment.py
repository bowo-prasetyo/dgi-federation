"""The role-assignment experiment of ADR 0001 §9.1.

Four configurations over the same pool and the same tasks:

=====  ===============  ====================================================
A      ``fixed``        the config's fixed roles (the pre-ADR setup)
B      ``random``       random draw, structural constraints only
C      ``constrained``  random draw with the independence constraints
D      ``eligible``     C plus reviewer eligibility from performance records
=====  ===============  ====================================================

Each randomised configuration runs once per seed; the seed is the stand-in
beacon's seed, so it changes every draw. Beacon values do not depend on the
ledger's contents, so seed *n* gives the same randomness to workflow *i* in
B, C and D: their runs are paired, the same rankings filtered by different
constraints. One favourable draw
is not evidence, so every measure is reported with its spread across seeds,
and C vs D is also compared seed by seed. A is deterministic and runs once.

Every run is also compared task by task with the single-model baselines of the
evaluation (``single`` and ``verified_best_of_3``, both from the baseline node),
computed once from the same answers. Only tasks where exactly one side is right
carry information; the p-value is the exact two-sided sign test on them.

The mock providers make each node's answer to each task fixed, so on mock
models the differences between configurations come only from *who* was
assigned *which* role. That is the point of running it on mocks first.
"""

from __future__ import annotations

import statistics
from dataclasses import replace
from typing import Any, Callable

from .. import acceptance, selection
from ..config import FederationConfig, build_federation
from ..providers import ModelProvider
from ..tasks import Task
from .harness import baseline_arms
from .metrics import Scorer, error_correlation, paired_comparison

CONFIGURATIONS = {"A": "fixed", "B": "random", "C": "constrained", "D": "eligible", "E": "eligible_contributors",
                  "F": "paired_contributors", "G": "complementary_pairs", "H": "rescue_pairs"}
BASELINE_ARMS = ("verified_best_of_3", "single")
MEASURES = ("accuracy", "wrong_accepted", "abstained", "insufficient", "contributor_pool_short",
            "contributor_readmitted", "pair_preference_active", "roles_moved_on", "liveness_gated",
            "third_asked", "third_agreed", "default_right", "default_wrong", "reproduced", "agreed", "agreed_wrong",
            "rescue_rate",
            "error_phi", "reviewer_recall", "reviewer_false_rejections", "independent_pairs", "same_operator_pairs",
            "model_calls")


def _ratio(a: int, b: int) -> float | None:
    return round(a / b, 4) if b else None


def run_once(cfg: FederationConfig, tasks: list[Task], *, label: str,
             providers: dict[str, ModelProvider] | None = None,
             warm_tasks: list[Task] | None = None) -> dict[str, Any]:
    """One configuration, one seed: per-task rows and the run's measures.

    ``warm_tasks`` run first, in the same federation and under the same
    configuration and seed, and are not measured: the nodes' performance and
    pairing records they leave are what the measured tasks start from
    (ADR 0001 §14.7.6).
    """
    warm_tasks = warm_tasks or []
    clash = {t.task_id for t in warm_tasks} & {t.task_id for t in tasks}
    if clash:
        raise ValueError(f"warm-up tasks and measured tasks share ids: {sorted(clash)[:5]}")
    fed = build_federation(cfg, warm_tasks + tasks, run_label=label, providers=providers)
    scorer = Scorer(allow_code_execution=cfg.allow_code_execution)
    for task in warm_tasks:
        fed.workflow.run(task)
    rows = []
    for task in tasks:
        r = fed.workflow.run(task)
        correct = scorer.is_correct(task, r.accepted_answer) if r.accepted_answer is not None else None
        # What the default policy would have accepted from the same record (ADR 0003): the same draws
        # and statuses, so a stricter policy can be compared with it seed by seed.
        candidate = r.record.get("acceptance", {}).get("candidate_answer")
        default_correct = scorer.is_correct(task, candidate) if (
            r.ran and candidate is not None and acceptance.would_accept(r.record, acceptance.DEFAULT)) else None
        hyp = scorer.is_correct(task, r.hypothesis_answer) if r.ran else None
        der = scorer.is_correct(task, r.derivation_answer) if r.ran else None
        ind = r.record.get("independence", {}).get("hypothesis_vs_derivation", {})
        rows.append({"task_id": task.task_id, "status": r.status, "ran": r.ran, "correct": correct,
                     "hypothesis_correct": hyp, "derivation_correct": der,
                     "verdict": r.record["review"]["verdict"], "roles": r.roles, "calls": r.model_calls,
                     "independent": ind.get("established"), "same_operator": "same operator" in ind.get("reasons", []),
                     "contributor_pool_short": selection.C_CONTRIBUTOR_POOL in
                     r.record.get("role_assignment", {}).get("weakened", []) + r.record.get("unmet", []),
                     "contributor_readmitted": bool((fed.registry.workflow(r.workflow_id).assignment or {})
                                                    .get("readmitted")),
                     "pair_preference_active": _pair_preference_active(fed.registry.workflow(r.workflow_id).assignment,
                                                                       r.roles),
                     "roles_moved_on": r.withdrawals,
                     "default_correct": default_correct,
                     "third_asked": "corroboration" in r.record,
                     "third_agreed": bool(r.record.get("corroboration", {}).get("agrees")),
                     "liveness_gated": bool((fed.registry.workflow(r.workflow_id).assignment or {})
                                            .get("liveness_excluded"))})
    fed.registry.verify_log()

    ran = [x for x in rows if x["ran"] and x["hypothesis_correct"] is not None]
    hyp_wrong = [x for x in ran if x["hypothesis_correct"] is False]
    hyp_right = [x for x in ran if x["hypothesis_correct"] is True]
    measures = {
        "accuracy": _ratio(sum(1 for x in rows if x["correct"] is True), len(rows)),
        "wrong_accepted": sum(1 for x in rows if x["correct"] is False),
        "abstained": sum(1 for x in rows if x["correct"] is None),
        "insufficient": sum(1 for x in rows if not x["ran"]),
        "contributor_pool_short": sum(1 for x in rows if x["contributor_pool_short"]),
        "contributor_readmitted": sum(1 for x in rows if x["contributor_readmitted"]),
        "pair_preference_active": sum(1 for x in rows if x["pair_preference_active"]),
        "roles_moved_on": sum(x["roles_moved_on"] for x in rows),
        "default_right": sum(1 for x in rows if x["default_correct"] is True),
        "default_wrong": sum(1 for x in rows if x["default_correct"] is False),
        "third_asked": sum(1 for x in rows if x["third_asked"]),
        "third_agreed": sum(1 for x in rows if x["third_agreed"]),
        "liveness_gated": sum(1 for x in rows if x["liveness_gated"]),
        "reproduced": sum(1 for x in rows if x["status"] == "reproduced"),
        # Accepted on agreement alone, where the task has no check (ADR 0002 Part B). Also counted in
        # accuracy and wrong_accepted; shown apart because no check stands behind them.
        "agreed": sum(1 for x in rows if x["status"] == "agreed"),
        "agreed_wrong": sum(1 for x in rows if x["status"] == "agreed" and x["correct"] is False),
        "rescue_rate": _ratio(sum(1 for x in hyp_wrong if x["derivation_correct"]), len(hyp_wrong)),
        "error_phi": error_correlation([(not x["hypothesis_correct"], not x["derivation_correct"]) for x in ran
                                        if x["derivation_correct"] is not None]),
        "reviewer_recall": _ratio(sum(1 for x in hyp_wrong if x["verdict"] == "reject"), len(hyp_wrong)),
        "reviewer_false_rejections": sum(1 for x in hyp_right if x["verdict"] == "reject"),
        "independent_pairs": sum(1 for x in ran if x["independent"]),
        "same_operator_pairs": sum(1 for x in ran if x["same_operator"]),
        "model_calls": sum(x["calls"] for x in rows),
    }
    return {"label": label, "measures": measures, "rows": rows,
            "ledger": {"height": fed.registry.height, "head_hash": fed.registry.state.head_hash}}


def _pair_preference_active(assignment: dict[str, Any] | None, roles: dict[str, str] | None) -> bool:
    """Did G's or H's test set aside at least one partner of this workflow's hypothesis node?"""
    if not assignment or not roles or "hypothesis" not in roles:
        return False
    h = roles["hypothesis"]
    if any(p.startswith(f"{h}>") for p in assignment.get("poor_rescuers", [])):
        return True
    return any(h in p.split("|") for p in assignment.get("correlated_pairs", []))


def _spread(values: list[float | int | None]) -> dict[str, Any]:
    vals = [v for v in values if v is not None]
    if not vals:
        return {"mean": None, "min": None, "max": None, "sd": None, "runs": 0}
    return {"mean": round(statistics.fmean(vals), 4), "min": min(vals), "max": max(vals),
            "sd": round(statistics.pstdev(vals), 4) if len(vals) > 1 else 0.0, "runs": len(vals)}


def run_experiment(cfg: FederationConfig, tasks: list[Task], *, seeds: int,
                   configurations: tuple[str, ...] = ("A", "B", "C", "D", "E", "F"),
                   progress: Callable[[str], None] | None = None,
                   providers: dict[str, ModelProvider] | None = None,
                   warm_tasks: list[Task] | None = None, first_seed: int = 1) -> dict[str, Any]:
    """``providers`` replaces the config's providers, e.g. with replayed answers (``dgi.replay``).

    ``warm_tasks`` run unmeasured before the measured tasks in every run (see ``run_once``).

    The randomised configurations run seeds ``first_seed`` to ``first_seed + seeds - 1``. Each
    seed is a run of its own, drawn from its own beacon value, so a range of seeds gives exactly
    the runs a longer experiment gives for those seeds: a long experiment can be split into
    ranges, each within a job's time limit.
    """
    from ..replay import uses_replay

    if seeds < 1:
        raise ValueError("seeds must be at least 1")
    if first_seed < 1:
        raise ValueError("first_seed must be at least 1")
    tasks = [t for t in tasks if t.kind != "code" or cfg.allow_code_execution]
    warm_tasks = [t for t in (warm_tasks or []) if t.kind != "code" or cfg.allow_code_execution]
    out: dict[str, Any] = {"network_id": cfg.network_id, "tasks": len(tasks), "warm_up_tasks": len(warm_tasks),
                           "acceptance": cfg.selection.acceptance,
                           "seeds": seeds,
                           **({"first_seed": first_seed} if first_seed != 1 else {}),
                           "nodes": len(cfg.nodes), "operators": len({n.spec.operator_id for n in cfg.nodes}),
                           "uses_mock_provider": any(n.spec.model.provider == "mock" for n in cfg.nodes),
                           "answers_replayed": uses_replay(providers or {}),
                           "configurations": {}, "skipped": {}}
    base = baselines(cfg, tasks, providers=providers)
    out["baselines"] = {k: v for k, v in base.items() if k != "correct"}
    for letter in configurations:
        mode = CONFIGURATIONS[letter]
        try:
            sel = replace(cfg.selection, mode=mode)
        except ValueError as e:
            out["skipped"][letter] = str(e)
            continue
        runs = []
        for seed in ([0] if mode == "fixed" else range(first_seed, first_seed + seeds)):
            label = f"s{seed}"
            if progress:
                progress(f"{letter} ({mode}) seed {seed}")
            seeded = replace(sel, beacon_seed=f"{cfg.network_id}/experiment-seed-{seed}")
            runs.append(run_once(replace(cfg, selection=seeded), tasks, label=label, providers=providers,
                                 warm_tasks=warm_tasks))
        out["configurations"][letter] = {
            "mode": mode,
            "runs": len(runs),
            "measures": {m: _spread([r["measures"][m] for r in runs]) for m in MEASURES},
            "per_run": [{"label": r["label"], **r["measures"]} for r in runs],
            "solving_roles": _solving_roles(runs),
            "vs_baselines": {arm: _against(runs, base["correct"][arm]) for arm in BASELINE_ARMS},
        }
    out["paired"] = {f"{a}_vs_{b}": _paired(out["configurations"][a], out["configurations"][b])
                     for a, b in PAIRS if a in out["configurations"] and b in out["configurations"]}
    return out


def _solving_roles(runs: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Per node: hypotheses and derivations it held, mean over the runs."""
    out: dict[str, dict[str, float]] = {}
    for role in ("hypothesis", "derivation"):
        for r in runs:
            for x in r["rows"]:
                node = x["roles"].get(role) if x["ran"] else None
                if node:
                    out.setdefault(node, {"hypothesis": 0.0, "derivation": 0.0})[role] += 1 / len(runs)
    return {n: {k: round(v, 2) for k, v in c.items()} for n, c in sorted(out.items())}


def baselines(cfg: FederationConfig, tasks: list[Task], *,
              providers: dict[str, ModelProvider] | None = None) -> dict[str, Any]:
    """The baseline node's single-model arms on every task, from the same answers the runs see."""
    fed = build_federation(cfg, tasks, run_label="baselines", providers=providers)
    node = fed.baseline()
    scorer = Scorer(allow_code_execution=cfg.allow_code_execution)
    correct: dict[str, list[bool | None]] = {arm: [] for arm in BASELINE_ARMS}
    calls: dict[str, int] = {arm: 0 for arm in BASELINE_ARMS}
    for task in tasks:
        _, arms = baseline_arms(task, node.provider, scorer, cfg.allow_code_execution)
        for arm in BASELINE_ARMS:
            correct[arm].append(arms[arm][1])
            calls[arm] += arms[arm][2]
    return {
        "node_id": node.node_id,
        "model_id": node.spec.model.model_id,
        "arms": {arm: {"accuracy": _ratio(sum(1 for c in correct[arm] if c is True), len(tasks)),
                       "wrong_accepted": sum(1 for c in correct[arm] if c is False),
                       "abstained": sum(1 for c in correct[arm] if c is None),
                       "model_calls": calls[arm]} for arm in BASELINE_ARMS},
        "correct": correct,
    }


def _against(runs: list[dict[str, Any]], baseline: list[bool | None]) -> dict[str, Any]:
    """Each run against one baseline arm, task by task (abstaining counts as not correct)."""
    per_run = []
    for r in runs:
        mine = [x["correct"] for x in r["rows"]]
        c = paired_comparison(mine, baseline)
        per_run.append({
            "label": r["label"], "only_configuration_correct": c["only_first_correct"],
            "only_baseline_correct": c["only_second_correct"], "p_value": c["p_value"],
            "only_configuration_tasks": [x["task_id"] for x, b in zip(r["rows"], baseline)
                                         if x["correct"] is True and b is not True],
            "only_baseline_tasks": [x["task_id"] for x, b in zip(r["rows"], baseline)
                                    if b is True and x["correct"] is not True],
        })
    ahead = sum(1 for x in per_run if x["only_configuration_correct"] > x["only_baseline_correct"])
    behind = sum(1 for x in per_run if x["only_configuration_correct"] < x["only_baseline_correct"])
    ps = [x["p_value"] for x in per_run if x["p_value"] is not None]
    return {
        "per_run": per_run,
        "only_configuration_correct": _spread([x["only_configuration_correct"] for x in per_run]),
        "only_baseline_correct": _spread([x["only_baseline_correct"] for x in per_run]),
        "runs_ahead": ahead, "runs_behind": behind, "runs_tied": len(per_run) - ahead - behind,
        "p_value": {"median": round(statistics.median(ps), 4) if ps else None,
                    "min": min(ps) if ps else None, "max": max(ps) if ps else None},
    }


PAIRS = (("B", "C"), ("C", "D"), ("D", "E"), ("D", "F"), ("E", "F"), ("F", "G"), ("F", "H"))
HIGHER_IS_BETTER = {"accuracy": True, "wrong_accepted": False, "reproduced": True, "rescue_rate": True,
                    "reviewer_recall": True, "reviewer_false_rejections": False, "independent_pairs": True}


def _paired(first: dict[str, Any], second: dict[str, Any]) -> dict[str, Any]:
    """Seed by seed: in how many seeds the second configuration was better, worse or equal."""
    out = {}
    for m, higher in HIGHER_IS_BETTER.items():
        better = worse = same = 0
        for x, y in zip(first["per_run"], second["per_run"]):
            a, b = x[m], y[m]
            if a is None or b is None or a == b:
                same += 1
            elif (b > a) == higher:
                better += 1
            else:
                worse += 1
        out[m] = {"second_better": better, "second_worse": worse, "equal": same}
    return out


def _solving_roles_section(report: dict[str, Any]) -> list[str]:
    confs = {k: c for k, c in report["configurations"].items() if c.get("solving_roles")}
    if not confs:
        return []
    nodes = sorted({n for c in confs.values() for n in c["solving_roles"]})
    lines = ["", "**Solving roles per node** (hypotheses / derivations; mean over seeds).", "",
             "| Node | " + " | ".join(f"{k} ({c['mode']})" for k, c in confs.items()) + " |",
             "|---|" + "---|" * len(confs)]
    for n in nodes:
        cells = []
        for c in confs.values():
            v = c["solving_roles"].get(n, {"hypothesis": 0, "derivation": 0})
            cells.append(f"{v['hypothesis']:g} / {v['derivation']:g}")
        lines.append(f"| {n} | " + " | ".join(cells) + " |")
    return lines


_ARM_LABELS = {"verified_best_of_3": "checked best-of-3", "single": "single answer"}


def _baseline_section(report: dict[str, Any]) -> list[str]:
    base = report.get("baselines")
    if not base:
        return []
    n = report["tasks"]
    lines = ["", "## Against the single-model baselines (same tasks)", "",
             (f"The baselines use `{base['node_id']}` ({base['model_id']}) alone, on the same recorded answers: "
              "*single answer* takes its first answer; *checked best-of-3* takes the first of up to three "
              "answers that passes the objective check, and abstains otherwise. Only tasks where exactly one "
              "side is right carry information; p is the exact two-sided sign test on those tasks."), "",
             "| Baseline | Accuracy | Wrong but accepted | Abstained | Model calls |", "|---|---|---|---|---|"]
    for arm in BASELINE_ARMS:
        a = base["arms"][arm]
        lines.append(f"| {_ARM_LABELS[arm]} | {a['accuracy']:g} | {a['wrong_accepted']} | {a['abstained']} | "
                     f"{a['model_calls']} |")
    for arm in BASELINE_ARMS:
        lines += ["", (f"**Against {_ARM_LABELS[arm]}.** A runs once, so its row is one paired test. "
                       "The others show the mean over seeds (range in brackets), and in how many seeds the "
                       "configuration was ahead, behind or tied."), "",
                  ("| Configuration | Only the configuration right | Only the baseline right | p | "
                   "Seeds ahead / behind / tied |"), "|---|---|---|---|---|"]
        for letter, conf in report["configurations"].items():
            v = conf.get("vs_baselines", {}).get(arm)
            if not v:
                continue
            p = v["p_value"]
            if conf["runs"] == 1:
                p_cell = "n/a" if p["median"] is None else f"{p['median']:g}"
                seeds = "-"
            else:
                p_cell = "n/a" if p["median"] is None else f"median {p['median']:g} ({p['min']:g}–{p['max']:g})"
                seeds = f"{v['runs_ahead']} / {v['runs_behind']} / {v['runs_tied']}"
            lines.append(f"| {letter} ({conf['mode']}) | {_cell(v['only_configuration_correct'])} | "
                         f"{_cell(v['only_baseline_correct'])} | {p_cell} | {seeds} |")
        a_run = report["configurations"].get("A", {}).get("vs_baselines", {}).get(arm)
        if a_run and a_run["per_run"]:
            r = a_run["per_run"][0]
            lines += ["", f"Configuration A against {_ARM_LABELS[arm]}, task by task: only A right on "
                      + (", ".join(f"`{t}`" for t in r["only_configuration_tasks"]) or "none")
                      + "; only the baseline right on "
                      + (", ".join(f"`{t}`" for t in r["only_baseline_tasks"]) or "none") + "."]
    lines += ["", (f"Out of {n} tasks. The seeds of the randomised configurations are draws over the same tasks and answers, not "
                   "independent samples, so their p-values must not be counted or combined as separate tests.")]
    return lines


_LABELS = {
    "accuracy": "Accuracy",
    "wrong_accepted": "Wrong but accepted",
    "abstained": "Abstained",
    "insufficient": "Insufficient participants",
    "contributor_pool_short": "Too few eligible solvers (contributor threshold not applied)",
    "contributor_readmitted": "Excluded solvers re-admitted to keep the minimum pool (F, G, H)",
    "pair_preference_active": "Workflows where the pair test set aside a partner of the drawn hypothesis node (G, H)",
    "roles_moved_on": "Roles moved on without an answer (no answer, missed deadline, withdrawal; ADR 0004)",
    "liveness_gated": "Workflows whose draw left out a node by the liveness gate (ADR 0004)",
    "third_asked": "Agreed answers sent to a third independent solver (ADR 0005)",
    "third_agreed": "Agreed answers the third independent solver confirmed (ADR 0005)",
    "default_right": "Right answers the default policy would accept from the same records",
    "default_wrong": "Wrong answers the default policy would accept from the same records",
    "reproduced": "Reproduced",
    "agreed": "Agreed (no check; accepted on independent agreement)",
    "agreed_wrong": "Agreed but wrong",
    "rescue_rate": "Rescue rate (derivation right when hypothesis wrong)",
    "error_phi": "Error correlation, hypothesis vs derivation (phi)",
    "reviewer_recall": "Reviewer caught a wrong hypothesis",
    "reviewer_false_rejections": "Reviewer rejected a right hypothesis",
    "independent_pairs": "Hypothesis/derivation pairs established independent",
    "same_operator_pairs": "Hypothesis/derivation pairs under one operator",
    "model_calls": "Model calls",
}


def _cell(s: dict[str, Any]) -> str:
    if s["mean"] is None:
        return "n/a"
    if s["runs"] == 1 or s["min"] == s["max"]:
        return f"{s['mean']:g}"
    return f"{s['mean']:g} ({s['min']:g}–{s['max']:g})"


def experiment_markdown(report: dict[str, Any]) -> str:
    lines = ["# Role-assignment experiment (ADR 0001 §9.1)", ""]
    if report["uses_mock_provider"]:
        lines += ["> **Mock providers in use.** Each mock node's answer to each task is fixed, so differences",
                  "> between configurations come only from who was assigned which role. They say nothing",
                  "> about real models.", ""]
    if report.get("answers_replayed"):
        lines += ["> **Answers replayed.** Each node's answers and reviews were recorded once (`dgi record`) and",
                  "> are served from that record, so every draw sees the same answer from the same model.",
                  "> Differences between draws come only from who was assigned which role.", ""]
    lines += [f"{report['tasks']} tasks; pool of {report['nodes']} nodes under {report['operators']} declared "
              f"operators; {report['seeds']} seeds per randomised configuration"
              + (f" (seeds {report['first_seed']} to {report['first_seed'] + report['seeds'] - 1})"
                 if report.get("first_seed", 1) != 1 else "")
              + " (A is deterministic and runs once).",
              "Cells show the mean, and the range across seeds in brackets.",
              f"Every workflow registered the **{report.get('acceptance', 'default')}** acceptance policy (ADR 0003).", ""]
    if report.get("warm_up_tasks"):
        lines += [(f"**Records carried over.** Every run first worked through {report['warm_up_tasks']} warm-up "
                   "tasks under the same configuration and seed, unmeasured, so the performance and pairing records "
                   f"start from them (ADR 0001 §14.7.6). Only the {report['tasks']} tasks after them are measured, "
                   "and the baselines use only those."), ""]
    letters = list(report["configurations"])
    header = "| Measure | " + " | ".join(f"{k} ({report['configurations'][k]['mode']})" for k in letters) + " |"
    lines += [header, "|---|" + "---|" * len(letters)]
    for m in MEASURES:
        lines.append(f"| {_LABELS[m]} | "
                     + " | ".join(_cell(report["configurations"][k]["measures"][m]) for k in letters) + " |")
    for key, measures in report.get("paired", {}).items():
        a, b = key.split("_vs_")
        lines += ["", f"**{b} vs {a}, seed by seed** (the same beacon values): "
                  "in how many seeds " + b + " was better / worse / equal.", "",
                  "| Measure | Better | Worse | Equal |", "|---|---|---|---|"]
        for m, c in measures.items():
            lines.append(f"| {_LABELS[m]} | {c['second_better']} | {c['second_worse']} | {c['equal']} |")
    lines += _solving_roles_section(report)
    lines += _baseline_section(report)
    for letter, reason in report["skipped"].items():
        lines += ["", f"Configuration {letter} skipped: {reason}"]
    lines += [
        "", "## Reading this", "",
        "- **Variation across draws** is the range in brackets. A configuration whose range overlaps another's "
        "has not been shown to differ from it.",
        "- In Phase 1 synthesis the review verdict is recorded as dissent and never changes the status. "
        "Reviewer eligibility (D) changes who reviews; it changes accuracy only when no eligible reviewer "
        "exists for the drawn pair and the draw moves on to another pair.",
        ("- Contributor eligibility (E, ADR 0001 §14) keeps nodes whose record shows they rarely solve this "
         "kind of task out of the hypothesis and derivation roles. Records build up during the run, so early "
         "workflows treat every node as a newcomer. If too few operators are eligible, the threshold is not "
         "applied and the workflow is labelled weaker."),
        ("- Paired contributor eligibility (F, ADR 0001 §14.7) judges each node against its co-solvers on the "
         "same tasks and excludes it only when an exact sign test shows it is the weaker solver. If too few "
         "operators are left, the excluded nodes with the weakest evidence against them are re-admitted, and "
         "the workflow is not labelled weaker."),
        "- Operator independence is *declared*: one person runs every operator here. Configuration C's "
        "independence is simulated, not real (ADR 0001 §7, §9.1).",
        ("- **Comparisons with the baselines are exploratory** when a configuration was chosen after seeing "
         "these results: the same answers then suggest the comparison and test it. A confirmation needs tasks "
         "the comparison was not chosen on (for math-60, `benchmarks/math-60b.jsonl`)."),
        "- The seed comes from a stand-in beacon (`local-standin-beacon`): anyone who knows its seed can "
        "compute future rounds, so it is not manipulation-resistant.",
    ]
    return "\n".join(lines) + "\n"

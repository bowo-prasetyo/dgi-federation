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

The mock providers make each node's answer to each task fixed, so on mock
models the differences between configurations come only from *who* was
assigned *which* role. That is the point of running it on mocks first.
"""

from __future__ import annotations

import statistics
from dataclasses import replace
from typing import Any, Callable

from ..config import FederationConfig, build_federation
from ..providers import ModelProvider
from ..tasks import Task
from .metrics import Scorer, error_correlation

CONFIGURATIONS = {"A": "fixed", "B": "random", "C": "constrained", "D": "eligible"}
MEASURES = ("accuracy", "wrong_accepted", "abstained", "insufficient", "reproduced", "rescue_rate",
            "error_phi", "reviewer_recall", "reviewer_false_rejections", "independent_pairs", "same_operator_pairs",
            "model_calls")


def _ratio(a: int, b: int) -> float | None:
    return round(a / b, 4) if b else None


def run_once(cfg: FederationConfig, tasks: list[Task], *, label: str,
             providers: dict[str, ModelProvider] | None = None) -> dict[str, Any]:
    """One configuration, one seed: per-task rows and the run's measures."""
    fed = build_federation(cfg, tasks, run_label=label, providers=providers)
    scorer = Scorer(allow_code_execution=cfg.allow_code_execution)
    rows = []
    for task in tasks:
        r = fed.workflow.run(task)
        correct = scorer.is_correct(task, r.accepted_answer) if r.accepted_answer is not None else None
        hyp = scorer.is_correct(task, r.hypothesis_answer) if r.ran else None
        der = scorer.is_correct(task, r.derivation_answer) if r.ran else None
        ind = r.record.get("independence", {}).get("hypothesis_vs_derivation", {})
        rows.append({"task_id": task.task_id, "status": r.status, "ran": r.ran, "correct": correct,
                     "hypothesis_correct": hyp, "derivation_correct": der,
                     "verdict": r.record["review"]["verdict"], "roles": r.roles, "calls": r.model_calls,
                     "independent": ind.get("established"), "same_operator": "same operator" in ind.get("reasons", [])})
    fed.registry.verify_log()

    ran = [x for x in rows if x["ran"] and x["hypothesis_correct"] is not None]
    hyp_wrong = [x for x in ran if x["hypothesis_correct"] is False]
    hyp_right = [x for x in ran if x["hypothesis_correct"] is True]
    measures = {
        "accuracy": _ratio(sum(1 for x in rows if x["correct"] is True), len(rows)),
        "wrong_accepted": sum(1 for x in rows if x["correct"] is False),
        "abstained": sum(1 for x in rows if x["correct"] is None),
        "insufficient": sum(1 for x in rows if not x["ran"]),
        "reproduced": sum(1 for x in rows if x["status"] == "reproduced"),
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


def _spread(values: list[float | int | None]) -> dict[str, Any]:
    vals = [v for v in values if v is not None]
    if not vals:
        return {"mean": None, "min": None, "max": None, "sd": None, "runs": 0}
    return {"mean": round(statistics.fmean(vals), 4), "min": min(vals), "max": max(vals),
            "sd": round(statistics.pstdev(vals), 4) if len(vals) > 1 else 0.0, "runs": len(vals)}


def run_experiment(cfg: FederationConfig, tasks: list[Task], *, seeds: int,
                   configurations: tuple[str, ...] = ("A", "B", "C", "D"),
                   progress: Callable[[str], None] | None = None,
                   providers: dict[str, ModelProvider] | None = None) -> dict[str, Any]:
    """``providers`` replaces the config's providers, e.g. with replayed answers (``dgi.replay``)."""
    from ..replay import uses_replay

    if seeds < 1:
        raise ValueError("seeds must be at least 1")
    tasks = [t for t in tasks if t.kind != "code" or cfg.allow_code_execution]
    out: dict[str, Any] = {"network_id": cfg.network_id, "tasks": len(tasks), "seeds": seeds,
                           "nodes": len(cfg.nodes), "operators": len({n.spec.operator_id for n in cfg.nodes}),
                           "uses_mock_provider": any(n.spec.model.provider == "mock" for n in cfg.nodes),
                           "answers_replayed": uses_replay(providers or {}),
                           "configurations": {}, "skipped": {}}
    for letter in configurations:
        mode = CONFIGURATIONS[letter]
        try:
            sel = replace(cfg.selection, mode=mode)
        except ValueError as e:
            out["skipped"][letter] = str(e)
            continue
        runs = []
        for seed in ([0] if mode == "fixed" else range(1, seeds + 1)):
            label = f"s{seed}"
            if progress:
                progress(f"{letter} ({mode}) seed {seed}")
            seeded = replace(sel, beacon_seed=f"{cfg.network_id}/experiment-seed-{seed}")
            runs.append(run_once(replace(cfg, selection=seeded), tasks, label=label, providers=providers))
        out["configurations"][letter] = {
            "mode": mode,
            "runs": len(runs),
            "measures": {m: _spread([r["measures"][m] for r in runs]) for m in MEASURES},
            "per_run": [{"label": r["label"], **r["measures"]} for r in runs],
        }
    out["paired"] = {f"{a}_vs_{b}": _paired(out["configurations"][a], out["configurations"][b])
                     for a, b in PAIRS if a in out["configurations"] and b in out["configurations"]}
    return out


PAIRS = (("B", "C"), ("C", "D"))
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


_LABELS = {
    "accuracy": "Accuracy",
    "wrong_accepted": "Wrong but accepted",
    "abstained": "Abstained",
    "insufficient": "Insufficient participants",
    "reproduced": "Reproduced",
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
              f"operators; {report['seeds']} seeds per randomised configuration (A is deterministic and runs once).",
              "Cells show the mean, and the range across seeds in brackets.", ""]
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
    for letter, reason in report["skipped"].items():
        lines += ["", f"Configuration {letter} skipped: {reason}"]
    lines += [
        "", "## Reading this", "",
        "- **Variation across draws** is the range in brackets. A configuration whose range overlaps another's "
        "has not been shown to differ from it.",
        "- In Phase 1 synthesis the review verdict is recorded as dissent and never changes the status. "
        "Reviewer eligibility (D) changes who reviews; it changes accuracy only when no eligible reviewer "
        "exists for the drawn pair and the draw moves on to another pair.",
        "- Operator independence is *declared*: one person runs every operator here. Configuration C's "
        "independence is simulated, not real (ADR 0001 §7, §9.1).",
        "- The seed comes from a stand-in beacon (`local-standin-beacon`): anyone who knows its seed can "
        "compute future rounds, so it is not manipulation-resistant.",
    ]
    return "\n".join(lines) + "\n"

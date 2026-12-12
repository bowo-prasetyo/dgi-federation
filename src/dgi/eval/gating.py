"""Deciding without the check: how well each signal picks right answers (ADR 0002).

Where a task has no objective check, or only a partial one, something else has
to decide whether a hypothesis is accepted. This module measures the candidates
on a recording whose tasks *do* have complete checks: the check is hidden from
every rule and used only to score it.

The unit is a *triple*: a hypothesis node, a derivation node and a reviewer,
three distinct nodes. Every ordered triple of the pool is scored on every task,
from the recorded first answers (``solve`` sample 0) and the recorded reviews
of those answers. A rule either accepts the hypothesis node's answer or does
not. The rules:

- ``accept_all``: always accept (the base rate).
- ``review``: accept if the reviewer's recorded verdict is ``accept``.
- ``agree``: accept if the derivation's answer is equivalent to the
  hypothesis (the comparison synthesis uses; it never looks at the reference).
- ``agree_review_lowers``: accept if they agree and the reviewer did not
  ``reject``. The review can only lower a result.
- ``agree_and_review``: accept if they agree and the reviewer ``accept``\\ ed.

Verdicts are the ones the protocol records (:func:`dgi.workflow.effective_review`,
with the self-contradiction rule). A failed review counts as no rejection and
no acceptance.

For each rule: *precision* (right among accepted), *coverage* (accepted among
all) and *right kept* (accepted right answers among all right answers). The
differences named in ADR 0002 come with a bootstrap interval over tasks: all
triples of a task are resampled together, because they share the task.

The same-model comparison, ``self_agree``, accepts the baseline node's first
answer when its second sample agrees with it.

Synthesis gives *agreed* only to a hypothesis/derivation pair established as
independent (ADR 0002 §6; :func:`dgi.selection.independent`, the gate
``reproduced`` uses). ``independent_pairs`` repeats the rule table and the two
comparisons over the triples whose pair passes that gate, judged from the
config's declared node records. It is description: the comparisons fixed in
ADR 0002 §4 are the ones over every triple, and are not changed.
"""

from __future__ import annotations

import random
from itertools import combinations, permutations
from pathlib import Path
from typing import Any

from .. import selection
from ..config import FederationConfig
from ..replay import (
    AnswerCache,
    cache_path,
    check_recording_nodes,
    review_key,
    solve_key,
)
from ..tasks import Task
from ..verification import answers_equivalent
from ..workflow import effective_review
from .metrics import Scorer

RULES = ("accept_all", "review", "agree", "agree_review_lowers", "agree_and_review")

# The comparisons ADR 0002 §4 fixes before the confirmation run: (better, worse, least share of the
# second rule's accepted right answers that the first must keep, or None).
COMPARISONS = (("agree", "review", None), ("agree_review_lowers", "agree", 0.8))

RESAMPLES = 2000
SEED = 20261210
# Two one-sided tests, each at 2.5%, Bonferroni-corrected: the lower bound is the 1.25th percentile.
LOWER_PERCENTILE = 1.25


def _accepts(rule: str, agree: bool, verdict: str | None) -> bool:
    if rule == "accept_all":
        return True
    if rule == "review":
        return verdict == "accept"
    if rule == "agree":
        return agree
    if rule == "agree_review_lowers":
        return agree and verdict != "reject"
    if rule == "agree_and_review":
        return agree and verdict == "accept"
    raise ValueError(rule)


def _zero() -> dict[str, int]:
    return {"accepted": 0, "accepted_right": 0}


def pair_independence(cfg: FederationConfig) -> dict[tuple[str, str], dict[str, Any]]:
    """For every ordered pair of nodes, whether the config's declared records establish them as independent.

    The same gate synthesis applies to the hypothesis and derivation nodes (:func:`dgi.selection.independent`)."""
    entries = {n.spec.node_id: {"node_id": n.spec.node_id, "operator_id": n.spec.operator_id,
                                "model": n.spec.model.to_dict(), "runtime_provenance_id": n.spec.runtime.provenance_id,
                                "infrastructure": list(n.spec.infrastructure)} for n in cfg.nodes}
    return {(a, b): selection.independent(entries[a], entries[b]) for a, b in permutations(entries, 2)}


def gating_comparison(cfg: FederationConfig, tasks: list[Task], cache_dir: Path, *,
                      resamples: int = RESAMPLES, seed: int = SEED) -> dict[str, Any]:
    check_recording_nodes(cfg, cache_dir)
    scorer = Scorer(allow_code_execution=cfg.allow_code_execution)
    nodes = [n.spec.node_id for n in cfg.nodes]
    independence = pair_independence(cfg)
    caches = {n: AnswerCache(cache_path(cache_dir, n)) for n in nodes}
    models = {n.spec.node_id: n.spec.model.model_id for n in cfg.nodes}
    fixed = _fixed_roles(cfg)

    per_task: list[dict[str, Any]] = []  # counts per rule, per task, over all triples
    per_task_independent: list[dict[str, Any]] = []  # the same, over triples whose pair is independent
    fixed_totals = {r: _zero() for r in RULES} | {"triples": 0, "right": 0}
    self_agree = {"tasks": 0, "right": 0, "accepted": 0, "accepted_right": 0}
    missing_reviews = 0
    for t in tasks:
        answers: dict[str, str | None] = {}
        right: dict[str, bool] = {}
        for n in nodes:
            a = caches[n].get(solve_key(t, 0))
            if a is None or a["error"] is not None:
                answers[n] = None
                continue
            ok = scorer.is_correct(t, a["result"]["answer"])
            if ok is None:
                answers[n] = None  # cannot be scored in this run
                continue
            answers[n], right[n] = a["result"]["answer"], ok
        agree = {(h, d): answers_equivalent(t, answers[h], answers[d]) is True
                 for h, d in permutations(nodes, 2) if answers[h] is not None}
        counts = {r: _zero() for r in RULES} | {"triples": 0, "right": 0}
        counts_independent = {r: _zero() for r in RULES} | {"triples": 0, "right": 0}
        for h, d, r in permutations(nodes, 3):
            if answers[h] is None:
                continue  # no hypothesis: nothing to accept
            verdict = _verdict(t, caches[r], caches[h], answers[h])
            if verdict == "missing":
                missing_reviews += 1
                continue
            buckets = [counts] + ([fixed_totals] if fixed == (h, d, r) else []) + \
                ([counts_independent] if independence[(h, d)]["established"] else [])
            for b in buckets:
                b["triples"] += 1
                b["right"] += right[h]
                for rule in RULES:
                    if _accepts(rule, agree[(h, d)], verdict):
                        b[rule]["accepted"] += 1
                        b[rule]["accepted_right"] += right[h]
        per_task.append(counts)
        per_task_independent.append(counts_independent)

        base = cfg.baseline_node_id()
        if answers.get(base) is not None:
            second = caches[base].get(solve_key(t, 1))
            self_agree["tasks"] += 1
            self_agree["right"] += right[base]
            if second is not None and second["error"] is None and \
                    answers_equivalent(t, answers[base], second["result"]["answer"]) is True:
                self_agree["accepted"] += 1
                self_agree["accepted_right"] += right[base]

    totals = _sum(per_task)
    out: dict[str, Any] = {
        "cache": str(cache_dir),
        "tasks": len(tasks),
        "nodes": {n: models[n] for n in nodes},
        "all_triples": _summary(totals),
        "fixed_roles": None if fixed is None else {"hypothesis": fixed[0], "derivation": fixed[1],
                                                   "review": fixed[2], **_summary(fixed_totals)},
        "self_agree": {"node": cfg.baseline_node_id(), "model": models[cfg.baseline_node_id()],
                       **_rates(self_agree["accepted"], self_agree["accepted_right"],
                                self_agree["tasks"], self_agree["right"])},
        "comparisons": [_compare(per_task, better, worse, keep, resamples, seed) for better, worse, keep in COMPARISONS],
        "independent_pairs": {
            "pairs": [independence[(a, b)] for a, b in combinations(nodes, 2)],
            **_summary(_sum(per_task_independent)),
            "comparisons": [_compare(per_task_independent, better, worse, keep, resamples, seed)
                            for better, worse, keep in COMPARISONS],
        },
        "bootstrap": {"resamples": resamples, "seed": seed, "lower_percentile": LOWER_PERCENTILE},
        "missing_reviews": missing_reviews,
    }
    return out


def _verdict(task: Task, rcache: AnswerCache, acache: AnswerCache, answer: str) -> str:
    first = acache.get(solve_key(task, 0))
    hypothesis = {"answer": answer, "rationale": first["result"]["rationale"]}
    review = rcache.get(review_key(task, hypothesis))
    if review is None:
        return "missing"
    if review["error"] is not None:
        return "failed"
    return effective_review(task, review["result"], answer)["verdict"]


def _fixed_roles(cfg: FederationConfig) -> tuple[str, str, str] | None:
    try:
        return (cfg.node_for("hypothesis").spec.node_id, cfg.node_for("derivation").spec.node_id,
                cfg.node_for("review").spec.node_id)
    except (StopIteration, KeyError, ValueError):
        return None


def _sum(rows: list[dict[str, Any]]) -> dict[str, Any]:
    total = {r: _zero() for r in RULES} | {"triples": 0, "right": 0}
    for row in rows:
        total["triples"] += row["triples"]
        total["right"] += row["right"]
        for r in RULES:
            total[r]["accepted"] += row[r]["accepted"]
            total[r]["accepted_right"] += row[r]["accepted_right"]
    return total


def _rates(accepted: int, accepted_right: int, n: int, right: int) -> dict[str, Any]:
    return {"accepted": accepted, "accepted_right": accepted_right, "total": n, "right": right,
            "precision": round(accepted_right / accepted, 4) if accepted else None,
            "coverage": round(accepted / n, 4) if n else None,
            "right_kept": round(accepted_right / right, 4) if right else None}


def _summary(c: dict[str, Any]) -> dict[str, Any]:
    return {"triples": c["triples"], "right": c["right"],
            "rules": {r: _rates(c[r]["accepted"], c[r]["accepted_right"], c["triples"], c["right"]) for r in RULES}}


def _precision(c: dict[str, Any], rule: str) -> float | None:
    return c[rule]["accepted_right"] / c[rule]["accepted"] if c[rule]["accepted"] else None


def _compare(per_task: list[dict[str, Any]], better: str, worse: str, min_kept: float | None,
             resamples: int, seed: int) -> dict[str, Any]:
    """Precision of ``better`` minus precision of ``worse``, with a bootstrap over tasks.

    Confirmed when the lower bound is above 0 and, if ``min_kept`` is set, ``better`` keeps at least
    that share of the right answers ``worse`` accepts."""
    total = _sum(per_task)
    pb, pw = _precision(total, better), _precision(total, worse)
    diff = None if pb is None or pw is None else pb - pw
    rng = random.Random(seed)
    draws: list[float] = []
    for _ in range(resamples if per_task else 0):
        sample = _sum([per_task[rng.randrange(len(per_task))] for _ in per_task])
        b, w = _precision(sample, better), _precision(sample, worse)
        if b is not None and w is not None:
            draws.append(b - w)
    draws.sort()
    lower = draws[int(len(draws) * LOWER_PERCENTILE / 100)] if draws else None
    kept_b, kept_w = total[better]["accepted_right"], total[worse]["accepted_right"]
    kept = round(kept_b / kept_w, 4) if kept_w else None
    keeps_enough = min_kept is None or (kept is not None and kept >= min_kept)
    return {"better": better, "worse": worse,
            "precision_difference": None if diff is None else round(diff, 4),
            "lower_bound": None if lower is None else round(lower, 4),
            "right_kept_ratio": kept, "min_right_kept_ratio": min_kept,
            "confirmed": lower is not None and lower > 0 and keeps_enough}


def _pct(x: float | None) -> str:
    return "-" if x is None else f"{100 * x:.1f}%"


def _pts(x: float | None) -> str:
    return "-" if x is None else f"{100 * x:+.1f}"


LABELS = {
    "accept_all": "Accept every hypothesis",
    "review": "Reviewer accepts",
    "agree": "Hypothesis and derivation agree",
    "agree_review_lowers": "They agree, and the reviewer did not reject",
    "agree_and_review": "They agree, and the reviewer accepts",
}


def render_gating(g: dict[str, Any]) -> str:
    lines = [
        "# Deciding without the check (ADR 0002)", "",
        (f"Recording: `{g['cache']}`, {g['tasks']} tasks. Each rule decides whether to accept a hypothesis "
         "without the objective check; the check is used only to score the rule. *Precision* is right among "
         "accepted, *coverage* accepted among all, *right kept* accepted right answers among all right answers."),
        "",
    ]
    a = g["all_triples"]
    lines += [f"## Every ordered triple of distinct nodes ({a['triples']} hypotheses, {a['right']} of them right)", ""]
    lines += _rule_table(a["rules"])
    if g["fixed_roles"]:
        f = g["fixed_roles"]
        lines += ["", (f"## Configuration A's roles: {f['hypothesis']} proposes, {f['derivation']} derives, "
                       f"{f['review']} reviews ({f['triples']} hypotheses, {f['right']} right)"), ""]
        lines += _rule_table(f["rules"])
    s = g["self_agree"]
    lines += ["", "## The same model twice", "",
              (f"{s['node']} ({s['model']}): its first answer accepted when its second sample agrees. "
               f"Precision {_pct(s['precision'])}, coverage {_pct(s['coverage'])}, "
               f"right kept {_pct(s['right_kept'])} ({s['accepted_right']} right of {s['accepted']} accepted, "
               f"{s['total']} tasks).")]
    b = g["bootstrap"]
    ind = g.get("independent_pairs")
    if ind:
        established = [p for p in ind["pairs"] if p["established"]]
        lines += ["", (f"## Pairs established as independent ({ind['triples']} hypotheses, {ind['right']} right)"), "",
                  ("Synthesis gives *agreed* only when the hypothesis and derivation nodes are established as "
                   "independent (ADR 0002 §6), from the declared records in the config. These are the triples whose "
                   f"pair passes that gate: {len(established)} of {len(ind['pairs'])} pairs of nodes. Description, "
                   "not part of the test fixed in ADR 0002 §4."), "",
                  "| Pair | Established | Reasons |", "|---|---|---|"]
        lines += [f"| {p['a']} / {p['b']} | {'yes' if p['established'] else 'no'} | {'; '.join(p['reasons']) or '-'} |"
                  for p in ind["pairs"]]
        lines += [""] + _rule_table(ind["rules"])
        lines += ["", "The two comparisons of ADR 0002 §4, over these triples only (description):", ""]
        lines += _comparison_table(ind["comparisons"])
    lines += ["", "## The comparisons fixed in ADR 0002 §4", "",
              (f"Precision difference, every triple. Lower bound: the {b['lower_percentile']}th percentile of "
               f"{b['resamples']} bootstrap resamples of the tasks (seed {b['seed']}), all triples of a task "
               "together. Confirmed when the lower bound is above 0 and the first rule keeps at least the "
               "required share of the second rule's right answers, where one is required."), "",
              ]
    lines += _comparison_table(g["comparisons"])
    if g["missing_reviews"]:
        lines += ["", f"{g['missing_reviews']} triples had no recorded review (an incomplete recording) and are left out."]
    return "\n".join(lines) + "\n"


def _comparison_table(comparisons: list[dict[str, Any]]) -> list[str]:
    lines = ["| Comparison | Precision difference | Lower bound | Right kept, first / second (required) | Confirmed |",
             "|---|---|---|---|---|"]
    for c in comparisons:
        lines.append(f"| {LABELS[c['better']]} vs {LABELS[c['worse']].lower()} | {_pts(c['precision_difference'])} "
                     f"| {_pts(c['lower_bound'])} | {_pct(c['right_kept_ratio'])} "
                     f"({'-' if c['min_right_kept_ratio'] is None else _pct(c['min_right_kept_ratio'])}) "
                     f"| {'yes' if c['confirmed'] else 'no'} |")
    return lines


def _rule_table(rules: dict[str, Any]) -> list[str]:
    lines = ["| Rule | Accepted (right) | Precision | Coverage | Right kept |", "|---|---|---|---|---|"]
    for r in RULES:
        x = rules[r]
        lines.append(f"| {LABELS[r]} | {x['accepted']} ({x['accepted_right']}) | {_pct(x['precision'])} "
                     f"| {_pct(x['coverage'])} | {_pct(x['right_kept'])} |")
    return lines

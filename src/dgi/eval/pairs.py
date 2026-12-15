"""How much could choosing the derivation partner gain? The ceiling analysis for configuration H (ADR 0001 §19).

On tasks with a complete check, a workflow's answer is right when the hypothesis is
right, or when it is wrong and the derivation is right (it is then refuted, and the
derivation's answer, which passed the check, is accepted). So for an ordered pair
(hypothesis node h, derivation node d) the workflow is right on a task when either
is right. What the choice of d can add is *rescue*: d right where h is wrong.

From a recording where every node answered every task (``dgi record``), this module
scores every ordered pair of nodes under different operators on every task and
compares ways of choosing the pair. The hypothesis node is drawn uniformly in all of
them except the fixed pair and the best pair, so they differ only in how d is chosen:

* ``uniform``: d uniform among the other nodes;
* ``fixed``: the configuration's fixed pair (A), if it has one;
* ``h_rule``: H's rule. d is uniform among the nodes whose rescue of h, learned on
  another recording, is not significantly below the other partners' (a one-sided
  exact test, :func:`dgi.selection.rescue_p`);
* ``learned_best``: d is h's best rescuer on the learning recording. This ranks
  partners, which H does not do; it is shown for reference;
* ``hindsight_best``: d is h's best rescuer on these tasks themselves. Not
  attainable: it is the ceiling for any way of choosing d;
* ``best_pair``: the single best ordered pair on these tasks, in hindsight;
* ``oracle``: any node right. The ceiling for any federation of these nodes.

The learning recording plays the part of records carried over (ADR 0001 §14.7.6),
but holds more than a federation would have: every node answered every task, where
real records grow only when two nodes are paired. So ``h_rule`` and
``learned_best`` are optimistic about how much evidence H would have.
"""

from __future__ import annotations

from itertools import permutations
from pathlib import Path
from typing import Any

from ..config import FederationConfig
from ..replay import AnswerCache, cache_path, check_recording_nodes, solve_key
from ..selection import rescue_p
from ..tasks import Task
from .metrics import Scorer


def right_answers(cfg: FederationConfig, tasks: list[Task], cache_dir: Path) -> dict[str, dict[str, bool]]:
    """Per task, per node: was its first answer right? A missing or failed answer counts as wrong."""
    check_recording_nodes(cfg, cache_dir)
    scorer = Scorer(allow_code_execution=cfg.allow_code_execution)
    nodes = [n.spec.node_id for n in cfg.nodes]
    caches = {n: AnswerCache(cache_path(cache_dir, n)) for n in nodes}
    out: dict[str, dict[str, bool]] = {}
    for t in tasks:
        row = {}
        for n in nodes:
            a = caches[n].get(solve_key(t, 0))
            ok = None if a is None or a["error"] is not None else scorer.is_correct(t, a["result"]["answer"])
            row[n] = ok is True
        out[t.task_id] = row
    return out


def rescue_counts(right: dict[str, dict[str, bool]], pairs: list[tuple[str, str]]) -> dict[tuple[str, str], list[int]]:
    """Per ordered pair (h, d): [tasks where h was wrong, of those where d was right]."""
    out = {p: [0, 0] for p in pairs}
    for row in right.values():
        for h, d in pairs:
            if not row[h]:
                out[(h, d)][0] += 1
                out[(h, d)][1] += row[d]
    return out


def h_allowed(counts: dict[tuple[str, str], list[int]], h: str, partners: list[str], *, min_failures: int,
              max_p_permille: int) -> list[str]:
    """H's rule for one hypothesis node: the partners not shown to rescue it worse than the others."""
    allowed = []
    for d in partners:
        n_d, s_d = counts[(h, d)]
        rest = [counts[(h, e)] for e in partners if e != d]
        n_rest, s_rest = sum(x[0] for x in rest), sum(x[1] for x in rest)
        poor = n_d >= min_failures and rescue_p(n_d, s_d, n_rest, s_rest) * 1000 <= max_p_permille
        if not poor:
            allowed.append(d)
    return allowed or list(partners)  # never leave a hypothesis node without a partner


def pair_ceiling(cfg: FederationConfig, tasks: list[Task], cache_dir: Path, *, learn_tasks: list[Task] | None = None,
                 learn_cache: Path | None = None, min_failures: int = 5, max_p_permille: int = 50) -> dict[str, Any]:
    nodes = [n.spec.node_id for n in cfg.nodes]
    operator = {n.spec.node_id: n.spec.operator_id for n in cfg.nodes}
    pairs = [(h, d) for h, d in permutations(nodes, 2) if operator[h] != operator[d]]
    partners = {h: [d for x, d in pairs if x == h] for h in nodes}
    right = right_answers(cfg, tasks, cache_dir)
    n = len(right)
    success = {p: sum(1 for row in right.values() if row[p[0]] or row[p[1]]) for p in pairs}
    here = rescue_counts(right, pairs)

    def per_h(choose) -> float:
        """Accuracy with h uniform and d chosen by ``choose(h)`` (a list: uniform among it)."""
        total = 0.0
        for h in nodes:
            ds = choose(h)
            total += sum(success[(h, d)] for d in ds) / len(ds)
        return total / (len(nodes) * n) if n else 0.0

    def best(counts, h):
        return [max(partners[h], key=lambda d: (counts[(h, d)][1], d))]

    out: dict[str, Any] = {"tasks": n, "nodes": nodes, "pairs": len(pairs),
                           "rules": {"min_failures": min_failures, "max_p_permille": max_p_permille}}
    rows: dict[str, Any] = {"uniform": per_h(lambda h: partners[h])}
    fixed = _fixed(cfg)
    if fixed:
        p = (fixed["hypothesis"], fixed["derivation"])
        rows["fixed"] = success[p] / n if n else 0.0
        out["fixed_pair"] = list(p)
    learned = None
    if learn_tasks is not None and learn_cache is not None:
        learned = rescue_counts(right_answers(cfg, learn_tasks, learn_cache), pairs)
        allowed = {h: h_allowed(learned, h, partners[h], min_failures=min_failures, max_p_permille=max_p_permille)
                   for h in nodes}
        rows["h_rule"] = per_h(lambda h: allowed[h])
        rows["learned_best"] = per_h(lambda h: best(learned, h))
        out["h_excluded"] = {h: sorted(set(partners[h]) - set(allowed[h])) for h in nodes}
        out["learn_tasks"] = len(learn_tasks)
    rows["hindsight_best"] = per_h(lambda h: best(here, h))
    # Complementarity by kind of task within the set (the category): does choosing h's partner per
    # category beat choosing it once? Learned on the other recording (out of sample) and in hindsight.
    cat = {t.task_id: t.category or t.kind for t in tasks}
    cats = sorted(set(cat.values()))

    def by_category(counts_for) -> float:
        total = 0.0
        for h in nodes:
            for c in cats:
                d = max(partners[h], key=lambda x: (counts_for(c)[(h, x)][1], x))
                total += sum(1 for tid, row in right.items() if cat[tid] == c and (row[h] or row[d]))
        return total / (len(nodes) * n) if n else 0.0

    here_by_cat = {c: rescue_counts({k: v for k, v in right.items() if cat[k] == c}, pairs) for c in cats}
    rows["hindsight_category_best"] = by_category(lambda c: here_by_cat[c])
    if learn_tasks is not None and learn_cache is not None:
        lcat = {t.task_id: t.category or t.kind for t in learn_tasks}
        lright = right_answers(cfg, learn_tasks, learn_cache)
        learned_by_cat = {c: rescue_counts({k: v for k, v in lright.items() if lcat[k] == c}, pairs) for c in cats}
        rows["learned_category_best"] = by_category(lambda c: learned_by_cat[c])
        out["categories"] = {c: [sum(1 for v in cat.values() if v == c), sum(1 for v in lcat.values() if v == c)]
                             for c in cats}
    bp = max(pairs, key=lambda p: (success[p], p))
    rows["best_pair"] = success[bp] / n if n else 0.0
    out["best_pair"] = list(bp)
    rows["oracle"] = sum(1 for row in right.values() if any(row.values())) / n if n else 0.0
    out["accuracy"] = rows
    out["node_accuracy"] = {x: sum(row[x] for row in right.values()) / n if n else 0.0 for x in nodes}
    out["rescue"] = {f"{h}>{d}": {"h_wrong": c[0], "d_right": c[1],
                                  "learned": None if learned is None else learned[(h, d)]}
                     for (h, d), c in here.items()}
    return out


def _fixed(cfg: FederationConfig) -> dict[str, str] | None:
    roles = {n.spec.role: n.spec.node_id for n in cfg.nodes if n.spec.role}
    roles = {("derivation" if r == "synthesis" else r): v for r, v in roles.items()}
    return roles if {"hypothesis", "derivation"} <= set(roles) else None


LABELS = {
    "uniform": "Derivation uniform among the other nodes",
    "fixed": "The fixed pair (configuration A)",
    "h_rule": "H's rule: derivation uniform among partners not shown to rescue worse (learned)",
    "learned_best": "Derivation is the hypothesis node's best rescuer (learned; ranks partners)",
    "hindsight_best": "Derivation is the hypothesis node's best rescuer on these tasks (hindsight)",
    "learned_category_best": "Derivation is the hypothesis node's best rescuer per category (learned; ranks partners)",
    "hindsight_category_best": "Derivation is the hypothesis node's best rescuer per category on these tasks (hindsight)",
    "best_pair": "The best single ordered pair on these tasks (hindsight)",
    "oracle": "Any node right (no pair choice can do better)",
}


def render_pair_ceiling(c: dict[str, Any]) -> str:
    intro = (f"{c['tasks']} tasks, {len(c['nodes'])} nodes, {c['pairs']} ordered pairs under different operators. "
             "A pair is right on a task when its hypothesis or its derivation is right (a complete check accepts the "
             "derivation when the hypothesis fails). The hypothesis node is uniform except in the fixed and best "
             "pairs.")
    lines = ["# Pair ceiling (ADR 0001 §19)", "", intro]
    if "learn_tasks" in c:
        lines.append(f"Learned on {c['learn_tasks']} other tasks (every node on every task: more evidence than a "
                     f"federation's records would hold). H's test: at least {c['rules']['min_failures']} failures of "
                     f"the hypothesis node, p <= {c['rules']['max_p_permille']}/1000.")
    lines += ["", "| Choice | Accuracy |", "|---|---|"]
    for k, v in c["accuracy"].items():
        extra = ""
        if k == "fixed":
            extra = f" ({' → '.join(c['fixed_pair'])})"
        elif k == "best_pair":
            extra = f" ({' → '.join(c['best_pair'])})"
        lines.append(f"| {LABELS[k]}{extra} | {100 * v:.1f}% |")
    lines += ["", "Each node alone: " + ", ".join(f"{k} {100 * v:.1f}%" for k, v in c["node_accuracy"].items()) + "."]
    if "h_excluded" in c:
        ex = [f"{h}: {', '.join(v)}" for h, v in c["h_excluded"].items() if v]
        lines += ["", "Partners H's rule excludes, per hypothesis node: " + ("; ".join(ex) if ex else "none") + "."]
    rescue = ("Rescue: when the hypothesis node was wrong, how often the derivation node was right "
              "(these tasks; learned in brackets).")
    lines += ["", rescue, "",
              "| Hypothesis → derivation | Hypothesis wrong | Derivation right | Rate |", "|---|---|---|---|"]
    for k, r in c["rescue"].items():
        rate = f"{100 * r['d_right'] / r['h_wrong']:.0f}%" if r["h_wrong"] else "-"
        learned = f" ({r['learned'][1]}/{r['learned'][0]})" if r["learned"] else ""
        lines.append(f"| {k.replace('>', ' → ')} | {r['h_wrong']} | {r['d_right']}{learned} | {rate} |")
    return "\n".join(lines) + "\n"

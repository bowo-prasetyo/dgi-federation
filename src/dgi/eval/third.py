"""Would a third independent solver make agreement safer? The analysis behind ADR 0003 §7.

Without an objective check, an answer is ``agreed`` when two independent nodes give
equivalent answers (ADR 0002 Part B). Two nodes can share the same error, so some agreed
answers are wrong. The question is whether asking a third node, independent of both and
blind to their answers, catches those, and at what cost in right answers given up.

From a recording where every node answered every task (``dgi record``), this module looks
at every pair of nodes established as independent that agree on a task, and at every third
node established as independent of both:

* **two-way**: the pair agrees. Right or wrong is scored against the task's reference.
* **three-way**: a third node, drawn uniformly from those independent of both that gave an
  answer, agrees too. A pair with ``k`` such third nodes, ``m`` of which agree, counts
  ``m / k`` three-way agreements: the chance that the drawn third node confirms it.

A node whose call failed gave no answer. It is neither in a pair nor a third node: under
ADR 0004 its role would move on to another node, so it is left out, not counted as
disagreeing. Agreement is the same comparison synthesis uses (``answers_equivalent``);
pairs and third nodes whose agreement cannot be determined are left out.

Every pair and every third node is weighed the same, whatever a draw would choose. The
pool is small (five or six nodes), so this is close to what a uniform draw would see.
"""

from __future__ import annotations

from fractions import Fraction
from itertools import combinations
from pathlib import Path
from typing import Any

from .. import diversity
from ..config import FederationConfig, build_federation
from ..replay import AnswerCache, cache_path, check_recording_nodes, solve_key
from ..tasks import Task
from ..verification import answers_equivalent
from .metrics import Scorer


def _answers(cfg: FederationConfig, tasks: list[Task], cache_dir: Path) -> dict[str, dict[str, str]]:
    """Per task, per node: its first answer, for nodes whose call gave one."""
    check_recording_nodes(cfg, cache_dir)
    caches = {n.spec.node_id: AnswerCache(cache_path(cache_dir, n.spec.node_id)) for n in cfg.nodes}
    out: dict[str, dict[str, str]] = {}
    for t in tasks:
        row = {}
        for node, cache in caches.items():
            a = cache.get(solve_key(t, 0))
            if a is not None and a["error"] is None and a["result"].get("answer") is not None:
                row[node] = a["result"]["answer"]
        out[t.task_id] = row
    return out


def independent_pairs(cfg: FederationConfig) -> set[frozenset[str]]:
    """Pairs of nodes the registry establishes as independent (the same test synthesis uses)."""
    fed = build_federation(cfg, [])
    ids = [n.spec.node_id for n in cfg.nodes]
    nodes = {i: fed.registry.node(i) for i in ids}
    return {frozenset((a, b)) for a, b in combinations(ids, 2)
            if diversity.independence(diversity.pair_relationships(nodes[a], nodes[b]))["established"]}


def third_solver(cfg: FederationConfig, tasks: list[Task], cache_dir: Path) -> dict[str, Any]:
    answers = _answers(cfg, tasks, cache_dir)
    ind = independent_pairs(cfg)
    scorer = Scorer(allow_code_execution=cfg.allow_code_execution)
    by_task = {t.task_id: t for t in tasks}
    groups: dict[str, dict[str, Any]] = {}

    def bucket(name: str) -> dict[str, Any]:
        return groups.setdefault(name, {"tasks": 0, "tasks_with_agreement": 0, "two_way": {"right": 0, "wrong": 0,
                                        "unscored": 0}, "three_way": {"right": Fraction(0), "wrong": Fraction(0),
                                        "unscored": Fraction(0)}, "no_third": {"right": 0, "wrong": 0, "unscored": 0}})

    for task_id, row in answers.items():
        task = by_task[task_id]
        names = ["all", f"difficulty:{task.difficulty}"] if task.difficulty else ["all"]
        for name in names:
            bucket(name)["tasks"] += 1
        agreed_any = False
        for a, b in combinations(sorted(row), 2):
            if frozenset((a, b)) not in ind or answers_equivalent(task, row[a], row[b]) is not True:
                continue
            agreed_any = True
            ok = scorer.is_correct(task, row[a])
            score = "unscored" if ok is None else ("right" if ok else "wrong")
            thirds = [c for c in sorted(row) if c not in (a, b)
                      and frozenset((a, c)) in ind and frozenset((b, c)) in ind]
            verdicts = [answers_equivalent(task, row[a], row[c]) for c in thirds]
            decided = [v for v in verdicts if v is not None]
            for name in names:
                g = bucket(name)
                g["two_way"][score] += 1
                if decided:
                    g["three_way"][score] += Fraction(sum(1 for v in decided if v), len(decided))
                else:
                    g["no_third"][score] += 1
        if agreed_any:
            for name in names:
                bucket(name)["tasks_with_agreement"] += 1

    return {"recording": str(cache_dir), "tasks": len(tasks), "nodes": [n.spec.node_id for n in cfg.nodes],
            "independent_pairs": sorted(sorted(p) for p in ind),
            "groups": {k: _summary(v) for k, v in sorted(groups.items(), key=lambda kv: (kv[0] != "all", kv[0]))}}


def _rate(w: Any, n: Any) -> float | None:
    return None if not n else float(Fraction(w) / n)


def _summary(g: dict[str, Any]) -> dict[str, Any]:
    two, three = g["two_way"], g["three_way"]
    scored2 = two["right"] + two["wrong"]
    scored3 = three["right"] + three["wrong"]
    return {
        "tasks": g["tasks"], "tasks_with_agreement": g["tasks_with_agreement"],
        "two_way": dict(two), "three_way": {k: float(v) for k, v in three.items()}, "no_third": dict(g["no_third"]),
        "two_way_wrong_rate": _rate(two["wrong"], scored2),
        "three_way_wrong_rate": _rate(three["wrong"], scored3),
        # Of the right two-way agreements, the share a third node would also confirm.
        "right_kept": _rate(three["right"], two["right"]),
        # Of the wrong two-way agreements, the share a third node would not confirm.
        "wrong_caught": None if not two["wrong"] else 1 - float(Fraction(three["wrong"]) / two["wrong"]),
    }


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def render_third_solver(r: dict[str, Any]) -> str:
    header = ("| Group | Tasks | Two-way agreements: right / wrong / unscored | Two-way wrong | "
              "Three-way: right / wrong | Three-way wrong | Right kept | Wrong caught | No third node |")
    about = ("*Two-way*: two independent nodes agree. *Three-way*: a third node, drawn uniformly from those "
             "independent of both, agrees too (counted as the chance that it does). A node whose call failed gave no "
             "answer and is left out (ADR 0004). Right and wrong are scored against the reference.")
    source = (f"Recording: `{r['recording']}`, {r['tasks']} tasks, nodes {', '.join(r['nodes'])}; "
              f"{len(r['independent_pairs'])} pairs established as independent.")
    lines = ["# Would a third independent solver make agreement safer? (ADR 0003 §7)", "", source, "", about, "",
             header, "|---|---|---|---|---|---|---|---|---|"]
    for name, g in r["groups"].items():
        two, three = g["two_way"], g["three_way"]
        lines.append(f"| {name} | {g['tasks']} | {two['right']} / {two['wrong']} / {two['unscored']} | "
                     f"{_pct(g['two_way_wrong_rate'])} | {three['right']:.1f} / {three['wrong']:.1f} | "
                     f"{_pct(g['three_way_wrong_rate'])} | {_pct(g['right_kept'])} | {_pct(g['wrong_caught'])} | "
                     f"{sum(g['no_third'].values())} |")
    note = ("*Right kept*: of the right two-way agreements, the share a third node also confirms. *Wrong caught*: "
            "of the wrong two-way agreements, the share it does not. Every pair and third node is weighed the same, "
            "whatever a draw would choose.")
    lines += ["", note, ""]
    return "\n".join(lines)

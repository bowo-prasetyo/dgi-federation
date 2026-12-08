"""Every recorded review, scored: how each reviewer treats right and wrong answers.

The experiment and the evaluation count only the reviews that their role
draws used. A recording (``dgi record``) holds more: each node's review of
every other node's answer to every task. ``dgi reviews`` scores all of them
against the objective check, so two recordings of the same answers under
different review prompts (``dgi record --answers-from``) can be compared on
exactly the same hypotheses.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..config import FederationConfig
from ..replay import AnswerCache, cache_path, review_key, solve_key
from ..tasks import Task
from .metrics import Scorer

VERDICTS = ("accept", "reject", "unclear", "failed")


def _share(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def _discrimination(caught: float | None, right_rejected: float | None) -> float | None:
    """Wrong caught minus right rejected: 0 for a reviewer whose verdict ignores the answer, 1 for a perfect one."""
    if caught is None or right_rejected is None:
        return None
    return round(caught - right_rejected, 4)


def review_audit(cfg: FederationConfig, tasks: list[Task], cache_dir: Path) -> dict[str, Any]:
    """Score every recorded review of another node's first answer, reviewer by reviewer."""
    scorer = Scorer(allow_code_execution=cfg.allow_code_execution)
    caches = {n.spec.node_id: AnswerCache(cache_path(cache_dir, n.spec.node_id)) for n in cfg.nodes}
    models = {n.spec.node_id: n.spec.model.model_id for n in cfg.nodes}
    reviewers: dict[str, Any] = {}
    for reviewer, rcache in caches.items():
        counts = {"right": dict.fromkeys(VERDICTS, 0), "wrong": dict.fromkeys(VERDICTS, 0)}
        own_given = own_right = rejected_right_own_right = not_recorded = 0
        for t in tasks:
            for author, acache in caches.items():
                if author == reviewer:
                    continue
                answer = acache.get(solve_key(t, 0))
                if answer is None or answer["error"] is not None:
                    continue  # no answer to review: the workflow would not ask
                ok = scorer.is_correct(t, answer["result"]["answer"])
                if ok is None:
                    continue  # cannot be scored in this run (code without execution)
                hypothesis = {"answer": answer["result"]["answer"], "rationale": answer["result"]["rationale"]}
                review = rcache.get(review_key(t, hypothesis))
                if review is None:
                    not_recorded += 1
                    continue
                side = "right" if ok else "wrong"
                if review["error"] is not None:
                    counts[side]["failed"] += 1
                    continue
                verdict = review["result"]["verdict"]
                counts[side][verdict] += 1
                own = review["result"].get("own_answer") or ""
                if own:
                    own_given += 1
                    own_ok = bool(scorer.is_correct(t, own))
                    own_right += own_ok
                    if ok and verdict == "reject" and own_ok:
                        rejected_right_own_right += 1
        right, wrong = counts["right"], counts["wrong"]
        reviewers[reviewer] = {
            "model": models[reviewer],
            "right_answers": right,
            "wrong_answers": wrong,
            "right_rejected_share": _share(right["reject"], sum(right.values())),
            "wrong_caught_share": _share(wrong["reject"], sum(wrong.values())),
            "own_answer_given": own_given,
            "own_answer_right": own_right,
            "rejected_right_answer_with_own_answer_right": rejected_right_own_right,
            "not_recorded": not_recorded,
        }
        r = reviewers[reviewer]
        r["discrimination"] = _discrimination(r["wrong_caught_share"], r["right_rejected_share"])
    totals = {side: {v: sum(r[f"{side}_answers"][v] for r in reviewers.values()) for v in VERDICTS}
              for side in ("right", "wrong")}
    right_rejected = _share(totals["right"]["reject"], sum(totals["right"].values()))
    wrong_caught = _share(totals["wrong"]["reject"], sum(totals["wrong"].values()))
    return {
        "cache": str(cache_dir),
        "tasks": len(tasks),
        "reviewers": reviewers,
        "totals": {
            **{f"{side}_answers": totals[side] for side in totals},
            "right_rejected_share": right_rejected,
            "wrong_caught_share": wrong_caught,
            "discrimination": _discrimination(wrong_caught, right_rejected),
        },
    }


def _pct(x: float | None) -> str:
    return "-" if x is None else f"{100 * x:.1f}%"


def _pts(x: float | None) -> str:
    return "-" if x is None else f"{100 * x:+.1f}"


def render_review_audit(audit: dict[str, Any]) -> str:
    lines = [
        "# Every recorded review, scored",
        "",
        (f"Recording: `{audit['cache']}`, {audit['tasks']} tasks. Each node's review of every other node's first "
         "answer, scored against the objective check. *Right rejected* should be low and *wrong caught* high. "
         "*Discrimination* is wrong caught minus right rejected: 0 when the verdict does not depend on whether "
         "the answer is right, 100 for a perfect reviewer."),
        "",
        ("| Reviewer | Model | Right answers: accepted / rejected / unclear / failed | Right rejected "
         "| Wrong answers: caught / missed / unclear / failed | Wrong caught | Discrimination "
         "| Own answer right (of given) | Rejected a right answer, own answer also right |"),
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for node, r in audit["reviewers"].items():
        right, wrong = r["right_answers"], r["wrong_answers"]
        own = f"{r['own_answer_right']} of {r['own_answer_given']}" if r["own_answer_given"] else "-"
        lines.append(
            f"| {node} | {r['model']} | {right['accept']} / {right['reject']} / {right['unclear']} / {right['failed']} "
            f"| {_pct(r['right_rejected_share'])} "
            f"| {wrong['reject']} / {wrong['accept']} / {wrong['unclear']} / {wrong['failed']} "
            f"| {_pct(r['wrong_caught_share'])} | {_pts(r['discrimination'])} | {own} | {r['rejected_right_answer_with_own_answer_right']} |")
    t = audit["totals"]
    right, wrong = t["right_answers"], t["wrong_answers"]
    lines.append(f"| all | | {right['accept']} / {right['reject']} / {right['unclear']} / {right['failed']} "
                 f"| {_pct(t['right_rejected_share'])} "
                 f"| {wrong['reject']} / {wrong['accept']} / {wrong['unclear']} / {wrong['failed']} "
                 f"| {_pct(t['wrong_caught_share'])} | {_pts(t['discrimination'])} | | |")
    missing = sum(r["not_recorded"] for r in audit["reviewers"].values())
    if missing:
        lines += ["", f"{missing} reviews were not in the recording (an incomplete recording) and are left out."]
    return "\n".join(lines) + "\n"

from __future__ import annotations

from typing import Any

from .harness import ARMS


def _pct(v: float | None) -> str:
    return "n/a" if v is None else f"{v * 100:.1f}%"


def _num(v: Any) -> str:
    return "n/a" if v is None else str(v)


def to_markdown(report: dict[str, Any]) -> str:
    lines = ["# DGI Phase 1 evaluation", ""]
    if report["uses_mock_provider"]:
        lines += ["> **Mock providers in use.** These numbers exercise the pipeline and the metrics.",
                  "> They say nothing about how real models perform.", ""]
    lines += ["## Nodes", "", "| Role | Node | Operator | Model | Family | Provider |", "|---|---|---|---|---|---|"]
    for role, n in sorted(report["nodes"].items()):
        lines.append(f"| {role} | {n['node_id']} | {n['operator_id']} | {n['model_id']} | {n['family']} | {n['provider']} |")
    lines += ["", "## Arms", "",
              "| Arm | Accuracy | Precision (correct / accepted) | Coverage | Wrong but accepted | Abstained | Model calls |",
              "|---|---|---|---|---|---|---|"]
    for arm in ARMS:
        s = report["summary"][arm]
        lines.append(f"| {arm} | {_pct(s['accuracy'])} | {_pct(s['precision'])} | {_pct(s['coverage'])} | "
                     f"{s['wrong_but_accepted']} | {s['abstained']} | {s['model_calls']} |")
    if report["skipped_tasks"]:
        lines += ["", f"Skipped {len(report['skipped_tasks'])} code task(s): code execution is disabled in this config."]
    ec = report["error_correlation"]
    lines += ["", "## Error correlation (raw answers, before verification)", "",
              f"- Hypothesis node vs derivation node (phi): {_num(ec['hypothesis_vs_derivation'])}",
              f"- Same model, sample 0 vs sample 1 (phi): {_num(ec['single_model_sample0_vs_sample1'])}",
              f"- Tasks where both federation nodes were wrong: {ec['federation_both_wrong']} "
              f"(same wrong answer: {ec['federation_same_wrong_answer']})",
              "", "## Federation status counts", ""]
    lines += [f"- {k}: {v}" for k, v in report["federation_status_counts"].items()]
    lines += ["", "## Reviewer behaviour", ""]
    lines += [f"- {k}: {v}" for k, v in report["reviewer_behaviour"].items()] or ["- none"]
    led = report["ledger"]
    lines += ["", "## Ledger", "", f"- Height: {led['height']}", f"- Head: `{led['head_hash']}`",
              f"- Replay verified: {led['replay_verified']}", ""]
    return "\n".join(lines)

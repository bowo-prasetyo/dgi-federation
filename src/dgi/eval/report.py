from __future__ import annotations

from typing import Any

from .harness import ARMS, GROUP_ARMS


def _pct(v: float | None) -> str:
    return "n/a" if v is None else f"{v * 100:.1f}%"


def _short(h: str) -> str:
    return h.split(":", 1)[-1][:12]


def _num(v: Any) -> str:
    return "n/a" if v is None else str(v)


def _selection_section(sel: dict[str, Any] | None) -> list[str]:
    if not sel:
        return []
    lines = ["", "## Role assignment (ADR 0001)", "",
             f"Mode **{sel['mode']}**, independence `{sel['independence']}`, insufficient-participants policy "
             f"`{sel['insufficient_policy']}`. Seed source: `{sel['randomness_source']}` (a Phase 1 stand-in: anyone "
             "who knows its beacon seed can compute future rounds, so it is not manipulation-resistant). What is "
             f"known of who controls the operators (ADR 0014): **{sel['independence_evidence']}**. One person may run every "
             "operator in a local pool.", "",
             "Assignment outcomes: " + ", ".join(f"{k} {v}" for k, v in sel["assignment_outcomes"].items())
             + f"; roles moved on without an answer (ADR 0004): {sel['withdrawals']}"
             + (" (" + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in sel.get("roles_moved_on", {}).items()) + ")"
                if sel.get("roles_moved_on") else "") + "."]
    if sel.get("weakened"):
        lines += ["", "Constraints broken in workflows that ran weaker: "
                  + ", ".join(f"`{c}` {n}" for c, n in sel["weakened"].items()) + "."]
    lines += [""]
    if sel["roles_held"]:
        lines += ["| Node | Hypothesis | Derivation | Review |", "|---|---|---|---|"]
        for node_id, c in sel["roles_held"].items():
            lines.append(f"| {node_id} | {c.get('hypothesis', 0)} | {c.get('derivation', 0)} | {c.get('review', 0)} |")
    reviews = sel.get("records", {}).get("review", {})
    if reviews:
        lines += ["", "Reviewer records (counts, not scores; *calibrated* = the hypothesis got a definitive "
                  "objective result):", "",
                  "| Node | Kind | Reviews | Calibrated | Wrong hypotheses: caught / missed / unclear "
                  "| Right hypotheses: accepted / rejected / unclear |", "|---|---|---|---|---|---|"]
        for node_id, kinds in sorted(reviews.items()):
            for kind, c in sorted(kinds.items()):
                lines.append(f"| {node_id} | {kind} | {c['reviews']} | {c['calibrated']} | {c['correct_rejections']} / "
                             f"{c['missed_errors']} / {c['unclear_on_wrong']} | {c['correct_accepts']} / "
                             f"{c['false_rejections']} / {c['unclear_on_right']} |")
    return lines


def to_markdown(report: dict[str, Any]) -> str:
    lines = ["# DGI Phase 1 evaluation", ""]
    if report["uses_mock_provider"]:
        lines += ["> **Mock providers in use.** These numbers exercise the pipeline and the metrics.",
                  "> They say nothing about how real models perform.", ""]
    if report.get("answers_replayed"):
        lines += ["> **Answers replayed.** Each node's answers and reviews were recorded once (`dgi record`) and",
                  "> are served from that record, so every draw sees the same answer from the same model.",
                  "> Differences between draws come only from who was assigned which role.", ""]
    prog = report.get("progress")
    if prog and not prog["complete"]:
        lines += [f"> **Partial run: {prog['tasks_done']} of {prog['tasks_total']} tasks.** "
                  "Run the same command again to continue.", ""]
    lines += ["## Nodes", "", "| Node | Configured role | Operator | Model | Family | Provider | "
              "Provenance (model / runtime) |", "|---|---|---|---|---|---|---|"]
    for key, n in sorted(report["nodes"].items()):
        prov = "n/a"
        if "model_provenance_id" in n:
            prov = (f"v{n['provenance_version']}: `{_short(n['model_provenance_id'])}` / "
                    f"`{_short(n['runtime_provenance_id'])}`")
        role = n.get("configured_role", key) or "-"  # reports written before ADR 0001 were keyed by role
        lines.append(f"| {n['node_id']} | {role} | {n['operator_id']} | {n['model_id']} | {n['family']} | "
                     f"{n['provider']} | {prov} |")
    lines += ["", "Provenance ids cover the declared model record and what actually ran: system prompts, "
              "inference settings, endpoint, DGI source, dependency versions and verification policy."]
    if report.get("baseline_node"):
        lines.append(f"Single-model baselines use `{report['baseline_node']}`.")
    lines += _selection_section(report.get("selection"))
    lines += ["", "## Arms", "",
              "| Arm | Accuracy | Precision (correct / accepted) | Coverage | Wrong but accepted | Abstained "
              "| Model calls (if run alone) |",
              "|---|---|---|---|---|---|---|"]
    for arm in ARMS:
        s = report["summary"][arm]
        lines.append(f"| {arm} | {_pct(s['accuracy'])} | {_pct(s['precision'])} | {_pct(s['coverage'])} | "
                     f"{s['wrong_but_accepted']} | {s['abstained']} | {s['model_calls']} |")
    lines += ["", "\"If run alone\" is what each arm would cost on its own, which is the fair basis for comparing "
              "arms. The evaluation itself shares node A's three samples between the three baseline arms, so it "
              "makes fewer calls than the column adds up to; see *Model calls actually made*."]
    if report["skipped_tasks"]:
        lines += ["", f"Skipped {len(report['skipped_tasks'])} code task(s): code execution is disabled in this config."]
    paired = report.get("paired", {})
    if paired:
        lines += ["", "## Paired comparison (same tasks)", "",
                  "Only tasks where exactly one of the two arms is correct carry information. "
                  "p is the exact two-sided sign test; a large p means the difference could be chance.", "",
                  "| Federation vs | Only federation correct | Only the other arm correct | p |", "|---|---|---|---|"]
        for other, c in paired.items():
            lines.append(f"| {other} | {c['only_first_correct']} | {c['only_second_correct']} | {_num(c['p_value'])} |")
    wrong = report.get("paired_wrong_accepted", {})
    if wrong:
        lines += ["", ("Wrong answers accepted, task by task: only tasks where exactly one of the two arms accepted a "
                       "wrong answer carry information (an arm that abstains accepts none)."), "",
                  "| Federation vs | Only federation accepted a wrong answer | Only the other arm did | p |",
                  "|---|---|---|---|"]
        for other, c in wrong.items():
            lines.append(f"| {other} | {c['only_first_correct']} | {c['only_second_correct']} | {_num(c['p_value'])} |")
    for title, key in (("By track", "by_track"), ("By difficulty", "by_difficulty"), ("By category", "by_category")):
        groups = report.get(key) or {}
        if len(groups) < 2:
            continue
        lines += ["", f"## {title}", "", "Each cell: correct / wrong but accepted, out of n.", "",
                  "| Group | n | " + " | ".join(GROUP_ARMS) + " |", "|---|---|" + "---|" * len(GROUP_ARMS)]
        for g, arms in groups.items():
            cells = [f"{arms[a]['correct']} / {arms[a]['wrong_but_accepted']}" for a in GROUP_ARMS]
            lines.append(f"| {g} | {arms[GROUP_ARMS[0]]['tasks']} | " + " | ".join(cells) + " |")
    ac = report.get("actual_calls")
    if ac:
        lines += ["", "## Model calls actually made", "",
                  "Every call a node's provider received, failed calls included.", "",
                  "| Node | Role | Model | Calls |", "|---|---|---|---|"]
        for node_id, c in ac["by_node"].items():
            lines.append(f"| {node_id} | {c['role']} | {c['model_id']} | {c['calls']} |")
        per_task = f", {ac['total'] / ac['tasks_counted']:.1f} per task" if ac["tasks_counted"] else ""
        lines += ["", f"Total: {ac['total']} over {ac['tasks_counted']} tasks{per_task}."]
        if ac["tasks_not_counted"]:
            lines.append(f"Not counted: {ac['tasks_not_counted']} task(s) recorded by an earlier version "
                         "that did not track calls.")
    ec = report["error_correlation"]
    lines += ["", "## Error correlation (raw answers, before verification)", "",
              f"- Hypothesis node vs derivation node (phi): {_num(ec['hypothesis_vs_derivation'])}",
              f"- Same model, sample 0 vs sample 1 (phi): {_num(ec['single_model_sample0_vs_sample1'])}",
              f"- Tasks where both federation nodes were wrong: {ec['federation_both_wrong']} "
              f"(same wrong answer: {ec['federation_same_wrong_answer']})",
              ""]
    rescue = report.get("rescue")
    if rescue:
        def _rate(c: dict[str, Any]) -> str:
            return f"{c['second_right']} of {c['first_wrong']} ({_pct(c['rate'])})"
        lines += ["## Second opinion: rescue rate", "",
                  "On the tasks the first source got wrong, how often was the second right? This is what a "
                  "second model has to add. Unlike phi it does not depend on how often each source is wrong.", "",
                  "| First source wrong | Second source | Second right |", "|---|---|---|",
                  f"| Hypothesis node | Derivation node (other model) | "
                  f"{_rate(rescue['derivation_when_hypothesis_wrong'])} |",
                  f"| Single model, sample 0 | Same model, sample 1 | "
                  f"{_rate(rescue['same_model_sample1_when_sample0_wrong'])} |",
                  f"| Hypothesis node | Federation's accepted answer | "
                  f"{_rate(rescue['federation_correct_when_hypothesis_wrong'])} |", ""]
        if rescue["derivation_when_hypothesis_wrong"]["first_wrong"] < 10:
            lines += ["Fewer than 10 tasks where the hypothesis node was wrong: too few to say whether the second "
                      "model helps. A harder benchmark is needed for that.", ""]
    lines += ["## Federation status counts", ""]
    lines += [f"- {k}: {v}" for k, v in report["federation_status_counts"].items()]
    accepted = report.get("federation_accepted_by_status")
    if accepted:
        lines += ["", ("Accepted answers by status. *agreed* answers have no objective check behind them: they "
                       "were accepted because an independent derivation reproduced them (ADR 0002 Part B), which "
                       "is a signal, not proof."), "",
                  "| Status | Accepted | Right | Wrong | Unscored |", "|---|---|---|---|---|"]
        lines += [f"| {k} | {c['accepted']} | {c['right']} | {c['wrong']} | {c['unscored']} |"
                  for k, c in accepted.items()]
    acc = report.get("acceptance")
    if acc:
        rules = ", ".join(f"{k} {v}" for k, v in acc["policy"].items())
        intro = (f"The workflows registered the **{acc['policy_name']}** acceptance policy ({rules}; a complete "
                 "check is always accepted). The status records the evidence; the policy decides whether the "
                 "candidate answer it names is accepted.")
        lines += ["", "## Acceptance (ADR 0003)", "", intro, ""]
        if acc["not_accepted_by_status"]:
            lines += ["Candidates the policy did not accept, by status:", "",
                      "| Status | Not accepted | Right | Wrong | Unscored |", "|---|---|---|---|---|"]
            lines += [f"| {k} | {c['not_accepted']} | {c['right']} | {c['wrong']} | {c['unscored']} |"
                      for k, c in acc["not_accepted_by_status"].items()]
            lines.append("")
        n = acc["tasks_compared"]
        compare = (f"What each named policy would have accepted from the same {n} synthesis records (the same "
                   "draws and statuses; only the acceptance differs). Precision is right among accepted with a "
                   "score; coverage is accepted among all tasks.")
        lines += [compare, "", "| Policy | Rules | Accepted | Right | Wrong | Unscored | Precision | Coverage |",
                  "|---|---|---|---|---|---|---|---|"]
        from ..acceptance import POLICIES
        for name, c in acc["by_policy"].items():
            scored = c["right"] + c["wrong"]
            prec = f"{100 * c['right'] / scored:.1f}%" if scored else "n/a"
            cov = f"{100 * c['accepted'] / n:.1f}%" if n else "n/a"
            r = ", ".join(f"{k} {v}" for k, v in POLICIES[name].items())
            lines.append(f"| {name} | {r} | {c['accepted']} | {c['right']} | {c['wrong']} | {c['unscored']} | "
                         f"{prec} | {cov} |")
        floor = f"Accepted under the workflow's policy but not under the default (must be 0): {acc['above_default']}."
        lines += ["", floor]
    lines += ["", "## Reviewer behaviour", ""]
    lines += [f"- {k}: {v}" for k, v in report["reviewer_behaviour"].items()] or ["- none"]
    led = report["ledger"]
    lines += ["", "## Ledger", "", f"- Height: {led['height']}", f"- Head: `{led['head_hash']}`",
              f"- Replay verified: {led['replay_verified']}"]
    if "workflows_recorded" in led:
        n = len(report.get("tasks", []))
        lines.append(f"- Workflows of this report recorded in this ledger: {led['workflows_recorded']} of {n}")
        if led["workflows_recorded"] < n:
            lines.append("  (the others were recorded in an earlier ledger, e.g. on a Colab machine that was reset)")
    if "checks_reproduced" in led:
        cr = led["checks_reproduced"]
        lines.append(f"- Objective checks run again from the signed answers (ADR 0006): {cr['workflows']} workflows, "
                     f"{len(cr['mismatches'])} recorded outcomes that differ (must be 0)")
    if "settlement" in led:
        st = led["settlement"]
        o = st["outcomes"]
        lines.append(f"- Workflows with a real check (ADR 0007 §11.5.2): {st['workflows']}; revealed {st['revealed']}, "
                     f"settled {st['settled']}, synthesized {st['synthesized']}; missed reveals "
                     f"{st['missed_reveals']}, missed syntheses {st['missed_syntheses']}")
        lines.append(f"- Their outcomes: recomputed `exact` {o['recomputed_exact']}, recomputed `identity_test` "
                     f"{o['recomputed_identity_test']}, attested {o['attested']}")
        for kind, c in st["outcomes_by_comparison"].items():
            lines.append(f"  - `{kind}`: recomputed `exact` {c['recomputed_exact']}, `identity_test` "
                         f"{c['recomputed_identity_test']}, attested {c['attested']}")
        if "checker_operators" in st:
            listed = st["checker_operators"]
            lines.append("- Who may attest (ADR 0007 Amendment 10): "
                         + (f"the checkers of the operators the genesis lists, {', '.join(listed)}" if listed
                            else "any operator's checkers (the open mode: an attested outcome rests on the "
                                 "assumption that its operators are independent)"))
    lines.append("")
    return "\n".join(lines)

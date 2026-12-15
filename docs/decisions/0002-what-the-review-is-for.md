# ADR 0002: What the adversarial review is for

- **Status:** Part A **accepted** (2026-12-10). Part B **accepted** (2026-12-10), by the test fixed in §4: both comparisons confirmed on math-confirm2 ([results](../results/review-gating.md#results)). Part B **implemented** in synthesis (§6), and **confirmed on tasks that really have no check** (2026-12-11): both comparisons and the 80% floor hold on nocheck-confirm ([results](../results/nocheck-agreement.md#confirmation-nocheck-confirm)), and on harder questions (2026-12-12): both comparisons and the floor hold on nocheck-targeted ([results](../results/nocheck-targeted.md#results)), where 85.5% of `agreed` answers are right. Refined by [ADR 0003](0003-status-and-acceptance.md) (proposed): whether an *agreed* answer is accepted is now the workflow's acceptance policy; the default keeps Part B's behaviour, and what *agreed* means is unchanged.
- **Date:** 2026-12-10
- **Spec sections:** §4.7 (statuses), §4.8, §9.5–9.8 (performance records)
- **Related:** [ADR 0001](0001-task-scoped-role-assignment.md) §6 (reviewer records) and §14.8 (calibration tasks), [Phase 1 results](../phase1/PHASE1_RESULTS.md)

## 1. Context

Every Phase 1 workflow has three contributions: a hypothesis, an independent derivation and an adversarial review. The review is one of the three model calls, so it costs a third of the federation's compute. Its verdict is recorded as dissent and has never changed a status ([design §4](../phase1/PHASE1_DESIGN.md#4-status-rules-spec-47)). Design §9 asked whether it is worth that cost.

What the real pool showed (five models from 2B to 8B, generated maths tasks with complete checks):

- **No configuration accepted a wrong answer**, in any run or seed. Where the check is complete, it already rejects every wrong answer, so a reviewer has nothing left to catch.
- **Reviewers reject right answers.** With the first review prompt they rejected 69.5% of right answers. With `dgi-prompts/2` and the self-contradiction rule they reject 11.3% (math-confirm) and 14.4% (math-confirm2) ([reviewer prompt](../results/reviewer-prompt.md)). If the verdict could change a status, it would turn about one right answer in eight into a rejected one, and gain nothing.
- **Reviewers catch about 55% of wrong answers.** That is useful only where nothing else catches them.
- **The reviewer records depend on the check.** A verdict can be scored only against a definitive check. Those records are what ADR 0001 uses to choose reviewers (configuration D) and what a federation would need to trust a reviewer on tasks without a check.

So the question splits in two. Where the check is complete, the review cannot improve the result. Where the check is partial or missing, something other than the check must decide, and the review is one candidate.

## 2. Decision, Part A: tasks with a complete check (accepted)

1. **The verdict never changes the status** where the objective check is complete. This is today's rule; it is now a decision, not a Phase 1 simplification.
2. **The review's purpose there is calibration.** Each verdict is scored against the check and goes into the reviewer's record (ADR 0001 §6). Its concerns stay in the record as dissent.
3. **The cost stays for now.** Every workflow is still reviewed, so the records grow as fast as possible while the pool is small. Reviewing only a random share of complete-check workflows is the obvious saving; when and how much is an open question (§7, item 1).

## 3. Decision, Part B: tasks without a check (accepted)

Accepted 2026-12-10, after the test in §4 confirmed both comparisons on math-confirm2 (§4.1):

1. **The review alone never accepts an answer.** A reviewer's acceptance is not evidence enough without a check.
2. **The main signal is agreement.** Where no objective check is possible, a hypothesis whose answer an independent derivation reproduces may be recorded as *agreed*: a status below `supported`, which stays reserved for answers that passed a check. Agreement is recorded as a signal, never as proof (as synthesis already says: "model agreement is not verification").
3. **The review can only lower.** If the reviewer rejects an agreed answer (after the self-contradiction rule), it is not recorded as agreed; it is `disputed`. A reviewer's acceptance never raises a status.

Before Part B, a task with no check ended `inconclusive` or `disputed` and nothing was accepted. Part B lets agreement accept some answers there, and the review remove some of those, through the *agreed* status (§6).

**Partial checks are not covered yet.** A hypothesis that passes a partial check is `supported`, with a limitation. Whether a reviewer's rejection should lower that is the same question on different tasks, and needs a recording of tasks whose checks really are partial (hard-60's partial-check track). Part B does not decide it.

## 4. The test

Fixed before the confirmation run, in [docs/results/review-gating.md](../results/review-gating.md), and not changed afterwards. In short:

- **Method.** `dgi gating` replays a recording of tasks with complete checks and hides the check from every rule. Each rule decides whether to accept the hypothesis node's answer: the reviewer alone, agreement alone, agreement unless the reviewer rejects, and agreement plus the reviewer's acceptance. The check is used only to score the rules. Every ordered triple of distinct nodes (hypothesis, derivation, reviewer) is scored on every task.
- **Exploratory:** math-confirm. **Confirmation:** math-confirm2.
- **Comparison 1, agreement against the review alone:** Part B item 1–2 needs agreement's precision to be higher, with the bootstrap lower bound above zero.
- **Comparison 2, agreement with the review lowering against agreement alone:** Part B item 3 needs the lowering to raise precision, with the lower bound above zero, while keeping at least 80% of the right answers agreement accepts.
- **Outcomes:** both confirmed: Part B is accepted. Only comparison 1: B is accepted without item 3, and the review stays advice-only everywhere. Neither: B is rejected, and tasks without a check keep today's statuses.

### 4.1 Result

Run 2026-12-10 ([details](../results/review-gating.md#results)). On math-confirm2, the confirmation set:

- **Comparison 1 confirmed.** Agreement's precision was 92.8%, the review alone's 50.7%: +42.1 points, lower bound +36.6.
- **Comparison 2 confirmed.** Agreement unless the reviewer rejects reached 95.1%: +2.4 points over agreement alone, lower bound +1.1, keeping 89.0% of agreement's right answers.

math-confirm, exploratory, came out the same way (+36.5 and +2.3 points). Part B is accepted with item 3.

Limits of the result, carried into the consequences (§6) and open questions (§7):

- The review's gain is about two points of precision. The veto is kept because it is cheap to apply and costs no extra call (the review runs anyway for Part A), not because it is large.
- Agreement accepted about one hypothesis in five (coverage 22.6%).
- The test counted every pair of nodes. Agreement between a pair not established as independent was not separated out (§7, item 3).

**What this test can and cannot show.** Maths tasks with the check hidden stand in for tasks without a check. They are tasks these models were *able* to check, and agreement on them may be more meaningful than on open questions. A confirmation supports Part B for tasks like these. Tasks whose checks really are missing or partial need their own recording. The test on tasks with no check was fixed in [nocheck-agreement.md](../results/nocheck-agreement.md) (factual questions, six-model pool) before its recording. On its confirmation set both comparisons were confirmed (+2.6 points, lower bound +1.6; +0.3 points, lower bound +0.1) and agreement with the review lowering was right 99.6% of the time, above the 80% floor: Part B stands on those tasks. The questions were easy for this pool, so this does not show how `agreed` behaves where models are often wrong. The same rule on harder questions, with a difficulty condition fixed before recording, is [nocheck-hard.md](../results/nocheck-hard.md). That set did not meet its difficulty condition (84.5% of hypotheses right, above the 75% limit), so its result is description only and Part B is unchanged; how `agreed` behaves where models are often wrong is still untested. A test on questions only of the kinds the pool got wrong, with the same rule and a last-attempt clause, is [nocheck-targeted.md](../results/nocheck-targeted.md). That set met the difficulty condition (34.6% of hypotheses right), both comparisons were confirmed (+31.5 points, lower bound +25.8; +4.2 points, lower bound +2.6) and agreement with the review's veto was right 85.5% of the time, above the 80% floor: Part B stands on harder questions too. On those questions about one `agreed` answer in seven is wrong and coverage is 18.9% ([results](../results/nocheck-targeted.md#results)).

## 5. Alternatives considered

| Alternative | Why not |
|---|---|
| Let the verdict change the status everywhere | Where the check is complete, it can only reject right answers (§1). |
| Drop the review | It saves a third of the calls, but the reviewer records would stop growing, and there would be no reviewer for tasks without a check. |
| Let a reviewer's acceptance raise a status | A reviewer accepts about 40% of wrong answers (896 of 2,280 on math-confirm). An acceptance that could raise a status would be a target for anyone who controls a reviewer. |
| Weight each verdict by the reviewer's record | Possible later, when records are larger. It needs the records Part A keeps building, and adds a ranking that ADR 0001 §6.1 avoids. |
| Majority vote of three answers | Self-consistency with three models. The review's job is to find a specific error; a vote does not. Agreement between two independent solvers (Part B) is the version the federation can establish as independent. |

## 6. Consequences

- Part A changes no code: it records the purpose of what Phase 1 already does.
- `dgi gating` is added for the test, and runs in the Kaggle replay cell. It makes no model calls.
- Part B is accepted, so synthesis has the *agreed* status for tasks without a check ([design §4](../phase1/PHASE1_DESIGN.md#4-status-rules-spec-47)). As built:
  - It applies only where the task has no objective check (outcome `not_applicable`). A check that was skipped or could not evaluate an answer keeps the Phase 1 rule.
  - The status is `agreed` when the derivation's answer is equivalent to the hypothesis, the hypothesis and derivation nodes are established as independent by the same gate as `reproduced` (ADR 0001 §7), and the effective verdict (after the self-contradiction rule) is not `reject`. The hypothesis's answer is accepted, with the limitation that model agreement is not verification and that the independence is declared, not attested.
  - If the reviewer rejects, the status is `disputed` and nothing is accepted. A reviewer's acceptance never raises a status.
  - If the pair is not established as independent, or the role assignment was weakened (ADR 0001 §4.5), the status stays `inconclusive`, and the record says why. This answers §7, item 3 for the federation: the filter the test in §4 did not apply is applied here.
  - Tasks with a check are unchanged: the same statuses and accepted answers as before, whatever the review says. A test checks every combination of check outcomes, agreement, independence and verdict against the Phase 1 rules.
  - Eval reports count accepted answers per status, so agreed answers are not mixed into the checked ones without a trace; the role-assignment experiment reports `agreed` and `agreed_wrong`.
  - The method reference in every synthesis record and checkpoint is now `dgi-phase1/hypothesis-review-derivation-synthesis@0.2`. Records marked `@0.1` were made under the rules before *agreed*, so recomputing one with the current code can differ on a task without a check, and the version says why. On tasks with a check, `@0.1` and `@0.2` records differ only in that string. Recorded answers still replay: the replay cache is keyed on the prompts, which do not contain the version.
- Tasks without a check can declare an `answer_type` (number, year, choice, name), so that agreement is judged on the value rather than the wording ([design §5](../phase1/PHASE1_DESIGN.md#5-objective-verification-adapters)). This is for the benchmark of tasks that really have no check (§4, *What this test can and cannot show*). Tasks without it keep the text comparison.
- `dgi gating` also reports the triples whose hypothesis and derivation nodes are established as independent, the gate *agreed* uses (§7, item 3), with the same rules and the two comparisons over that subset. It is description: the test in §4 and its result are unchanged.
- Spec v0.4 should say what the review is for. Written into [spec v0.4](../architecture/DGI_Architecture_System_Design_Specification_v0.4.md) §4.5 and §4.7, approved 2026-12-14. Proposed wording, for Part A: *"Where a task has a complete objective check, the adversarial review does not affect the status. Its verdicts are scored against the check and form the reviewer's performance record."* For Part B: *"Where a task has no objective check, an answer reproduced by a derivation whose contributor is established as independent may be recorded as agreed, a status below supported. Agreement is a signal, not proof. A reviewer's rejection prevents it, and the status is then disputed; a reviewer's acceptance never raises a status."* Spec §4.7 would list *Agreed* between *Reproduced* and *Disputed*: *"Agreed: no objective check was possible, and an independent contributor reached the same answer."*

## 7. Open questions

1. **Reviewing a share of workflows.** How large must the reviewer records be before complete-check tasks can be reviewed only in part, and how is the share drawn so that a reviewer cannot tell a calibrated review from another?
2. **Partial checks** (§3): the same test on hard-60's partial-check track.
3. **What counts as independent agreement.** Agreement between two models that share a lineage or an operator is weaker. Synthesis now requires the pair to be established as independent (ADR 0001 §7), as `reproduced` does (§6). The test in §4 did not apply this filter. `dgi gating` now reports the independent pairs separately. Replayed on both recordings ([results](../results/review-gating.md#after-the-result-the-independence-filter)): both comparisons still hold over independent pairs only, the filter adds little or no precision on these tasks (math-confirm2: 92.8% either way), and it halves what is accepted (10.6% of hypotheses instead of 19.6% on math-confirm2, with the review lowering). Every excluded pair is excluded because phi4-mini's lineage is not fully declared, so the remedy is a full lineage declaration, not a weaker gate. For the benchmark of tasks without a check, `configs/colab-pool6.example.toml` adds OLMo 2 7B, whose lineage is declared, as a sixth node: 10 of its 15 pairs can be established as independent.
4. **Reviewers whose records are poor.** Whether a lowering verdict should count only from reviewers whose records show they discriminate, and how that avoids becoming a ranking.

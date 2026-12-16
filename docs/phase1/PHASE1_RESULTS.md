# Phase 1 results: where the question stands

Phase 1 asks one question ([design §1](PHASE1_DESIGN.md#1-purpose)):

> Do several independently operated, diverse AI nodes, combined with objective verification, produce better results than a single model given the same compute?

This page summarises the answer so far, what it rests on, and what is still open. The detailed records, each with its rule set before the run, are in [`docs/results`](../results/). Numbers here are copied from those pages. Where they differ, the results pages are right.

Written 2026-12-10, after configuration F was adopted ([ADR 0001 §14.8](../decisions/0001-task-scoped-role-assignment.md#148-adoption)). Updated 2026-12-12 with the tests on tasks that really have no check, and 2026-12-14 with the test on partial checks.

## Short answer

**Yes, in one setting, and only when the right model takes the right role.** In a pool of five small open models (2–8B) on generated maths tasks with complete objective checks:

- **Confirmed:** fixed roles (configuration A: qwen2.5:7b proposes, gemma3:4b derives) found more checked answers than qwen's own checked best-of-3. A makes three model calls per task. Best-of-3 makes at most three, and fewer when an early answer passes (374 calls over 201 tasks). The result was 15 to 2 on the tasks where exactly one side was right, p = 0.0023, under a rule fixed before the run ([details](../results/a-vs-best-of-3.md)).
- **Not shown:** that mixing models helps *as such*. Random and constrained assignment (B, C) and reviewer eligibility (D) were behind checked best-of-3 in every seed on both new task sets.
- **Kept, under its own pre-set rule:** paired contributor eligibility (F), with records carried over from earlier work. It beat D in 20 of 20 seeds and was behind checked best-of-3 in 4 of 20 ([details](../results/contributor-eligibility.md#f-with-records-carried-over-warm-start)). It is now the default. It is still below A (56.5% against 59.2% on math-confirm2).
- **No configuration accepted a wrong answer**, in any maths run or seed. The objective check, not the federation, is what guarantees that. The single answer accepted 88–92 wrong ones per 201 tasks.
- **The review's role is decided** ([ADR 0002](../decisions/0002-what-the-review-is-for.md)): with a complete check it never changes a status; without one, agreement between two different models decides, and the review can only veto. With the check hidden, agreed answers were right 92.8% of the time on math-confirm2, the review's acceptances 50.7%, and the same model agreeing with itself 66.1% ([details](../results/review-gating.md#results)).

On short factual questions that really have no check, with a sixth model added (OLMo 2 7B), each under a rule fixed before its recording:

- **Confirmed on easy questions:** agreement between independent nodes, with the review's veto, was right 99.6% of the time, and both comparisons with the review held ([details](../results/nocheck-agreement.md#confirmation-nocheck-confirm)). The questions were easy for the pool: 92.9% of hypotheses were right before any rule.
- **Confirmed on hard questions, with a lower bar met:** on questions of only the kinds the pool got wrong (65.4% of hypotheses wrong), both comparisons held and the 80% floor was met, at 85.5%. About one `agreed` answer in seven was wrong, and the rule accepted 18.9% of hypotheses ([details](../results/nocheck-targeted.md#results)). A set written to be harder in general did not meet its difficulty condition and counts as description only ([details](../results/nocheck-hard.md#results)).

On maths tasks whose check is only partial (it confirms a condition, not that the answer is the smallest, or that each listed root is a root, not that none is missing), under a rule fixed before the recording:

- **Not confirmed:** the federation let fewer wrong answers through than checked best-of-3, 1 task against 6, but p = 0.125. **Kept:** accepting the derivation's answer when the hypothesis fails the check was right 19 times in 20 ([details](../results/partial-easier.md#confirmation-partial-easier-confirm)).

Nothing here has been tested on code with hidden edge cases, beyond these pools, or with operators who are really independent.

## What it rests on

The maths runs used `configs/colab-pool.example.toml`: five models from five families, one per declared operator, namely qwen2.5:7b, llama3.1:8b, gemma3:4b, phi4-mini and granite3.3:2b. The runs without a check used `configs/colab-pool6.example.toml`, the same five with OLMo 2 7B as a sixth, with the weights checked at recording time. All ran under Ollama on a Kaggle T4. Each run was recorded once (`dgi record`) and replayed on a CPU, so every configuration and seed sees the same answers.

| Run | Tasks | What it settled |
|---|---|---|
| hard-60 (first recording) | 40 maths tasks | Nothing about the question: 4 of 200 answers were right. It found and fixed parsing, sampling and reviewer problems ([notes](../colab/real-pool-experiment.md#the-first-run-hard-60)). |
| 1 | math-60 | Suggested A against checked best-of-3 (5 to 0, exploratory). |
| 2 | math-60b | Not confirmed: 5 to 0, p = 0.0625. The run was too small to confirm anything. |
| 3 | math-confirm (201) | **A confirmed** against checked best-of-3. |
| 3, reviews again | math-confirm | **Review prompt `dgi-prompts/2` kept**, then the self-contradiction rule ([details](../results/reviewer-prompt.md)). |
| 3, replays | math-confirm | E and F, exploratory: neither met the bar for confirmation with empty records. |
| 4 | math-confirm2 (201), warm-up on math-confirm | **F kept with records carried over.** |
| 5 | nocheck-explore (200), six models | Exploratory: agreement 99.4% precise on easy factual questions. |
| 6 | nocheck-confirm (200), six models | **`agreed` confirmed on tasks without a check** (easy questions). |
| 7 | nocheck-hard (200), six models | Description only: the set did not meet its difficulty condition (84.5% of hypotheses right, limit 75%). |
| 8 | nocheck-targeted (200), six models | **`agreed` confirmed on hard questions** (34.6% of hypotheses right), precision 85.5%. |

Earlier, on math-120 with `configs/live.example.toml`, Qwen3 8B alone was right on 118 of 120. A second model had nothing to add there (design §9).

## What the runs showed besides the tests

These are described, not confirmed:

- **A second model rescues what extra samples do not.** On the tasks qwen got wrong, a second qwen sample was right in 1–3.4% of cases. A derivation by another model was right in 19–28% (gemma3:4b in A: 19.3% on math-confirm).
- **Which model takes which role matters more than mixing.** Constrained assignment was less accurate than random in most seeds on both new task sets, probably because it spreads the solving roles evenly, weak solvers included. E and F recover much of that by keeping nodes with a poor record out of the solving roles. They still do not reach A, which pairs a strong proposer with a model that often rescues it.
- **Records need time.** F with empty records was behind checked best-of-3 in 17 of 20 seeds on math-confirm2. With records carried over, it was behind in 4 of 20. A new federation needs calibration tasks before F is worth its cost (ADR 0001 §14.8.3).
- **F costs independence.** Of 201 hypothesis/derivation pairs, D established 201 as independent and F 112 per seed, partly because phi4-mini's lineage is declared only `partial`. Fewer answers were `reproduced` (25.8 per seed against 34.6 for D).
- **Agreement filters wrong answers at a steady rate, so its precision depends on how often the models are wrong.** On all three factual sets, about 4% of wrong hypotheses survived agreement and the review's veto (3.9–4.4%). With 7% of hypotheses wrong that left 0.4% of accepted answers wrong; with 65% wrong, 14.5%.
- **Reviewers were close to useless at first, and are better now.** With `dgi-prompts/1`, reviewers rejected 69.5% of right answers. With `dgi-prompts/2` they rejected 21.9%, and 11.3% after the self-contradiction rule. On math-confirm2, which was not used to choose either change, the figures were 25.7% and 14.4%. They still catch only 55–60% of wrong answers, and in Phase 1 the verdict never changes a status.

## What is still open in Phase 1

| Item | State | Where |
|---|---|---|
| **What the review is for.** Should a verdict ever change a status, and is the reviewer worth its call? | Decided, and run on tasks that really have no check. Where the check is complete, the review calibrates reviewer records and never changes a status. Without a check, agreement between two independent models is the signal and the review can only lower it. Synthesis records it as the *agreed* status (design §4). It held on easy factual questions (99.6% precise) and on hard ones (85.5%). | [ADR 0002](../decisions/0002-what-the-review-is-for.md), [nocheck-agreement](../results/nocheck-agreement.md), [nocheck-targeted](../results/nocheck-targeted.md) |
| **How strict `agreed` should be where models are often wrong.** On hard questions about one agreed answer in seven was wrong. A higher floor or a third independent solver would each be a new decision. | Reframed by [ADR 0003](../decisions/0003-status-and-acceptance.md) (accepted, built): the status records the evidence, and the requester's acceptance policy, fixed in the ledger before the run, decides whether to accept it. `agreed` keeps its meaning. A stricter requester can register `strict`. Tested on four replays of real recordings: statuses unchanged, nothing accepted above the default; accepted by the owner ([results](../results/acceptance-policy.md#results)). On these recordings `strict` changed nothing without a check, and accepted nothing on partial checks (67 answers given up, 4 of them wrong). Which policy to recommend: risk-based profiles, accepted in ADR 0003 §7 (`default` for low stakes, `reviewed` for most work, `high_stakes` accepting nothing without a complete check). A third independent solver, the intended route for `high_stakes`, passed its test on the recordings, narrowly: on hard factual questions it cut the wrong share of agreements from 20.2% to 9.5% and kept 53.3% of the right ones ([acceptance-profiles.md](../results/acceptance-profiles.md)). | [nocheck-targeted](../results/nocheck-targeted.md#what-it-means) |
| **Other kinds of task.** Code, and checks that are only partial. | Run once, exploratory, on hard-60 ([results](../results/partial-checks.md#results)). Nothing to confirm yet: the partial-check maths was beyond the pool (node-a right on 0 of 20), and on code the visible tests let through only 1 wrong answer in 20 tasks. A test needs easier partial-check tasks, or code tasks with harder hidden edge cases. The test on easier partial-check tasks is fixed in [partial-easy.md](../results/partial-easy.md). Its exploratory set was also beyond the pool, by one answer (node-a right on 24 of 100, limit 25). The one easier set allowed, [partial-easier.md](../results/partial-easier.md), was within the pool (51 of 100) and was confirmed on 134 tasks. Fewer wrong answers through a partial check than checked best-of-3: **not confirmed** (1 task against 6, p = 0.125), and open in Phase 1. `refuted` with a partial check: **the rule stays** (19 of 20 accepted answers right). | design §9 items 2, 3 |
| **Code checker sandbox** | Done: bubblewrap by default, with no network, a read-only system and only its working directory writable. It shares the host kernel, so it does not stop kernel exploits. Kaggle cannot run it, so code is checked on GitHub Actions instead. | design §5, §9 item 2 |
| **Spec v0.4** | Done, approved 2026-12-14: ADR 0001's and ADR 0002's wording, the new status *Agreed*, complete and partial checks, task-scoped role assignment (new §6.5) and the Phase 1 results. | [spec v0.4](../architecture/DGI_Architecture_System_Design_Specification_v0.4.md), design §9 item 4 |
| **Pair complementarity.** Can the draw prefer pairs like A's without a fixed assignment? | Tried and not adopted: configuration G avoids pairs whose errors coincide beyond chance, and on the exploratory replay it matched F (more accurate in 4 seeds, less in 7; 54.65% against 54.63%), so no confirmation was recorded ([results](../results/complementary-pairs.md#results)). Preferring pairs that rescue each other without ranking pairs was tried as configuration H ([ADR 0001 §19](../decisions/0001-task-scoped-role-assignment.md#19-amendment-6-derivation-partners-that-rescue-configuration-h)). A ceiling analysis run first found that on this pool rescue mostly tracks a partner's strength, which F already uses, and that no complementarity by category of task carries over to new tasks. So H is expected to change little. Stage 1 met both its conditions, with a small gain (H above F in 7 seeds, below in 1, equal in 12; 55.02% against 54.63%). The confirmation on the new set math-confirm3 met neither (H above F in 4 seeds, below in 0, equal in 16; behind checked best-of-3 in 16), so H is not adopted and F stays the default ([rescue-pairs.md](../results/rescue-pairs.md#results)). | ADR 0001 §14.8.6 item 1, §16 |
| **Hidden calibration tasks**, and proving they were unseen | Accepted and built ([ADR 0001 §17](../decisions/0001-task-scoped-role-assignment.md#17-amendment-4-hidden-calibration-sets-committed-before-they-run)): a supplier commits to a set before it runs and reveals it after; the ledger shows the set was fixed first, had not run before, and was not revealed until all of it had run (`dgi calibration`). On tasks without a check, a set can seal its answers, and the nodes are scored against them after the reveal ([§18](../decisions/0001-task-scoped-role-assignment.md#18-amendment-5-sealed-answers-for-tasks-without-a-check), built, and tested on the real recordings of both no-check sets: the scores matched the evaluation on all 795 scored answers and the records matched exactly; accepted, [results](../results/sealed-answers.md#results)). Open: leaks outside the ledger, and trust in the supplier's answers. | ADR 0001 §10 item 2, §14.8.6 item 2, §17, §18 |
| **Full lineage declarations**, to measure F's own independence cost | Done (2026-12-14). Every node declares its lineage from its model card, so all pairs can be established as independent. The replay of math-confirm2 with records carried over confirmed F's own independence cost on this pool is zero: 201 of 201 pairs independent in every seed of every configuration. Reproduced under F rose from 25.8 to 52.4 per seed; accuracy 54.6% (was 56.5%), behind checked best-of-3 in 8 seeds (was 4) ([results](../results/f-independence-cost.md#results)). | ADR 0001 §14.8.6 item 3 |
| **Withdrawals and silent nodes** | Decided by [ADR 0004](../decisions/0004-liveness.md) (accepted, built): silence is a liveness event, not an epistemic result. A withdrawal, a reply without an answer and a missed deadline each move the role on to the next node of the same draw, are never checked or scored, and count only in a liveness record. A missed deadline is checked by the registry against its own height, so the requester's unverifiable claim of unavailability is no longer accepted. A liveness gate keeps out of draws a node whose roles often move on, and a review with no verdict never counts as no rejection. This replaces ADR 0001 §15's lost pair. Checked on math-confirm3: all three conditions met; model timeouts no longer count as wrong answers, so F gained about a point and A, which cannot move a role on, lost six ([results](../results/liveness.md)). | ADR 0001 §10 item 4, §15; ADR 0004 |
| **Attested operator independence** | Open. Probably beyond Phase 1. | ADR 0001 §7, §10 item 1 |

The randomness beacon, consensus, gateways and the other items of [design §7](PHASE1_DESIGN.md#7-deliberately-out-of-scope-for-phase-1) belong to later phases.

## Limits that apply to everything above

- **One pool of five small models (six for the tasks without a check), one person running all of them.** Operator independence is declared only, and configuration C's independence is simulated.
- **Generated maths tasks with complete checks, and short factual questions with no check.** On the maths, an answer that passes is right. The factual questions were scored against hand-written reference answers, with names compared after normalisation, so a right answer in an unexpected form counts as wrong. Where a check is partial, "verified" and "correct" can differ, and none of this has been measured there.
- **The seed comes from a stand-in beacon** (`local-standin-beacon`), which is not manipulation-resistant.
- **Only the pre-set tests are confirmations.** Everything else on this page and in the reports is description, and several comparisons were chosen after seeing the data that suggested them.

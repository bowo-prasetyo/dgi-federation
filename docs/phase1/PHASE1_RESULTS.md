# Phase 1 results: where the question stands

Phase 1 asks one question ([design §1](PHASE1_DESIGN.md#1-purpose)):

> Do several independently operated, diverse AI nodes, combined with objective verification, produce better results than a single model given the same compute?

This page summarises the answer so far, what it rests on, and what is still open. The detailed records, each with its rule set before the run, are in [`docs/results`](../results/). Numbers here are copied from those pages. Where they differ, the results pages are right.

Written 2026-12-10, after configuration F was adopted ([ADR 0001 §14.8](../decisions/0001-task-scoped-role-assignment.md#148-adoption)).

## Short answer

**Yes, in one setting, and only when the right model takes the right role.** In a pool of five small open models (2–8B) on generated maths tasks with complete objective checks:

- **Confirmed:** fixed roles (configuration A: qwen2.5:7b proposes, gemma3:4b derives) found more checked answers than qwen's own checked best-of-3. A makes three model calls per task. Best-of-3 makes at most three, and fewer when an early answer passes (374 calls over 201 tasks). The result was 15 to 2 on the tasks where exactly one side was right, p = 0.0023, under a rule fixed before the run ([details](../results/a-vs-best-of-3.md)).
- **Not shown:** that mixing models helps *as such*. Random and constrained assignment (B, C) and reviewer eligibility (D) were behind checked best-of-3 in every seed on both new task sets.
- **Kept, under its own pre-set rule:** paired contributor eligibility (F), with records carried over from earlier work. It beat D in 20 of 20 seeds and was behind checked best-of-3 in 4 of 20 ([details](../results/contributor-eligibility.md#f-with-records-carried-over-warm-start)). It is now the default. It is still below A (56.5% against 59.2% on math-confirm2).
- **No configuration accepted a wrong answer**, in any run or seed. The objective check, not the federation, is what guarantees that. The single answer accepted 88–92 wrong ones per 201 tasks.
- **The review's role is decided** ([ADR 0002](../decisions/0002-what-the-review-is-for.md)): with a complete check it never changes a status; without one, agreement between two different models decides, and the review can only veto. With the check hidden, agreed answers were right 92.8% of the time on math-confirm2, the review's acceptances 50.7%, and the same model agreeing with itself 66.1% ([details](../results/review-gating.md#results)).

Nothing here has been tested beyond maths, beyond this pool, or with operators who are really independent.

## What it rests on

All real runs used `configs/colab-pool.example.toml`. Five models from five families, one per declared operator: qwen2.5:7b, llama3.1:8b, gemma3:4b, phi4-mini and granite3.3:2b. They ran under Ollama on a Kaggle T4. Each run was recorded once (`dgi record`) and replayed on a CPU, so every configuration and seed sees the same answers.

| Run | Tasks | What it settled |
|---|---|---|
| hard-60 (first recording) | 40 maths tasks | Nothing about the question: 4 of 200 answers were right. It found and fixed parsing, sampling and reviewer problems ([notes](../colab/real-pool-experiment.md#the-first-run-hard-60)). |
| 1 | math-60 | Suggested A against checked best-of-3 (5 to 0, exploratory). |
| 2 | math-60b | Not confirmed: 5 to 0, p = 0.0625. The run was too small to confirm anything. |
| 3 | math-confirm (201) | **A confirmed** against checked best-of-3. |
| 3, reviews again | math-confirm | **Review prompt `dgi-prompts/2` kept**, then the self-contradiction rule ([details](../results/reviewer-prompt.md)). |
| 3, replays | math-confirm | E and F, exploratory: neither met the bar for confirmation with empty records. |
| 4 | math-confirm2 (201), warm-up on math-confirm | **F kept with records carried over.** |

Earlier, on math-120 with `configs/live.example.toml`, Qwen3 8B alone was right on 118 of 120. A second model had nothing to add there (design §9).

## What the runs showed besides the tests

These are described, not confirmed:

- **A second model rescues what extra samples do not.** On the tasks qwen got wrong, a second qwen sample was right in 1–3.4% of cases. A derivation by another model was right in 19–28% (gemma3:4b in A: 19.3% on math-confirm).
- **Which model takes which role matters more than mixing.** Constrained assignment was less accurate than random in most seeds on both new task sets, probably because it spreads the solving roles evenly, weak solvers included. E and F recover much of that by keeping nodes with a poor record out of the solving roles. They still do not reach A, which pairs a strong proposer with a model that often rescues it.
- **Records need time.** F with empty records was behind checked best-of-3 in 17 of 20 seeds on math-confirm2. With records carried over, it was behind in 4 of 20. A new federation needs calibration tasks before F is worth its cost (ADR 0001 §14.8.3).
- **F costs independence.** Of 201 hypothesis/derivation pairs, D established 201 as independent and F 112 per seed, partly because phi4-mini's lineage is declared only `partial`. Fewer answers were `reproduced` (25.8 per seed against 34.6 for D).
- **Reviewers were close to useless at first, and are better now.** With `dgi-prompts/1`, reviewers rejected 69.5% of right answers. With `dgi-prompts/2` they rejected 21.9%, and 11.3% after the self-contradiction rule. On math-confirm2, which was not used to choose either change, the figures were 25.7% and 14.4%. They still catch only 55–60% of wrong answers, and in Phase 1 the verdict never changes a status.

## What is still open in Phase 1

| Item | State | Where |
|---|---|---|
| **What the review is for.** Should a verdict ever change a status, and is the reviewer worth its call? | Decided. Where the check is complete, the review calibrates reviewer records and never changes a status. Without a check, agreement between two models is the signal (about 93% precise with the check hidden, against about 51–57% for the review alone), and the review can only lower (+2 points). Synthesis records it as the *agreed* status (design §4); not yet run on tasks that really have no check. | [ADR 0002](../decisions/0002-what-the-review-is-for.md) |
| **Other kinds of task.** Code, and checks that are only partial. | Not run on the real pool. Needs the code checker sandboxed first. | design §9 items 1, 3 |
| **Code checker sandbox** | Open: a subprocess with resource limits, not a security sandbox. | design §9 item 3 |
| **Spec v0.4** | ADR 0001 proposes wording; nothing is written into the spec yet. | design §9 item 2 |
| **Pair complementarity.** Can the draw prefer pairs like A's without a fixed assignment? | Open | ADR 0001 §14.8.6 item 1 |
| **Hidden calibration tasks**, and proving they were unseen | Open | ADR 0001 §10 item 2, §14.8.6 item 2 |
| **Full lineage declarations**, to measure F's own independence cost | Open | ADR 0001 §14.8.6 item 3 |
| **Withdrawals** in eligibility and pairing records | Open | ADR 0001 §10 item 4, §14.8.6 item 4 |
| **Attested operator independence** | Open. Probably beyond Phase 1. | ADR 0001 §7, §10 item 1 |

The randomness beacon, consensus, gateways and the other items of [design §7](PHASE1_DESIGN.md#7-deliberately-out-of-scope-for-phase-1) belong to later phases.

## Limits that apply to everything above

- **One pool of five small models, one person running all of them.** Operator independence is declared only, and configuration C's independence is simulated.
- **Generated maths tasks with complete checks.** An answer that passes is right. Where a check is partial, "verified" and "correct" can differ, and none of this has been measured there.
- **The seed comes from a stand-in beacon** (`local-standin-beacon`), which is not manipulation-resistant.
- **Only the pre-set tests are confirmations.** Everything else on this page and in the reports is description, and several comparisons were chosen after seeing the data that suggested them.

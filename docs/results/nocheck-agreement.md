# Agreement on tasks that really have no check

[ADR 0002](../decisions/0002-what-the-review-is-for.md) Part B was accepted on a stand-in: maths tasks whose check was hidden ([review-gating.md](review-gating.md)). There, an answer two independent models agreed on was right about 93% of the time, and about 95% when the reviewer had not rejected it. The ADR says what that cannot show: tasks these models were *able* to check may be easier to agree on correctly than tasks that have no check. This page fixes, before any recording, the test on tasks that really have none. Results are added below when they are in, and the rule is not changed afterwards.

**Status: fixed 2026-12-10, before any recording, with the owner's approval** (the 80% floor included). It is not changed once a recording exists.

## The tasks and the pool

- **Tasks:** `benchmarks/nocheck-explore.jsonl` (exploratory) and `benchmarks/nocheck-confirm.jsonl` (confirmation), 200 short factual questions each: 60 years, 45 numbers, 55 names, 40 multiple choice. They share no question. No checker can verify a fact, so every task has `verifier.type = "none"`. Answers are compared by their declared `answer_type` ([design §5](../phase1/PHASE1_DESIGN.md#5-objective-verification-adapters)). The reference answers were written by hand and are used only to score.
- **Pool:** `configs/colab-pool6.example.toml`, the five models of the maths recordings plus OLMo 2 7B. By the declared node records, 10 of its 15 pairs of nodes can be established as independent: all pairs without phi4-mini, whose lineage is declared only as partial.

## The comparison

`dgi gating` replays each recording. For every task and every ordered triple of distinct nodes (hypothesis, derivation, reviewer), each rule accepts the hypothesis node's first answer or does not, exactly as in [review-gating.md](review-gating.md#the-comparison): the same five rules, the same equivalence (now by answer type), the self-contradiction rule, the same bootstrap (2,000 resamples of whole tasks, seed 20261210).

One thing differs: **the test is over the triples whose hypothesis and derivation nodes are established as independent.** Synthesis gives `agreed` only to such a pair (ADR 0002 §6), so these triples are the rule as built. `dgi gating` reports them in its section *Pairs established as independent*, which describes itself as "not part of the test fixed in ADR 0002 §4"; that remains true of the maths test, and for this test that section is the one that counts. The figures over every triple are reported as description.

## The rule, fixed before any recording

- **Confirmation set:** `nocheck-confirm`, recorded with `POOL = 6`.
- **Comparison 1 (Part B, items 1–2, again).** Precision of *Hypothesis and derivation agree* minus precision of *Reviewer accepts*, over the independent triples. **Confirmed** if the lower bound (the 1.25th percentile of the bootstrap differences) is above 0.
- **Comparison 2 (Part B, item 3, again).** Precision of *They agree, and the reviewer did not reject* minus precision of *Hypothesis and derivation agree*, over the independent triples. **Confirmed** if the lower bound is above 0 **and** the first rule keeps at least 80% of the right answers the second accepts.
- **The floor.** Precision of *They agree, and the reviewer did not reject* over the independent triples, which is the rule synthesis applies, is **at least 80%**: four agreed answers in five must be right for `agreed` to mean something on these tasks. This is a point estimate, like the right-kept condition, not a third test.
- **Two tests, one data set.** As before, each lower bound is one-sided at 2.5%, halved for the two tests (Bonferroni).
- **Decision:**

  | Comparison 1 | Comparison 2 | Floor | What follows for ADR 0002 Part B |
  |---|---|---|---|
  | confirmed | confirmed | met | It stands on tasks that really have no check. |
  | confirmed | not confirmed | met | Agreement stands; item 3, the review's veto, is reopened for tasks without a check. |
  | confirmed | either | not met | `agreed` is reopened: agreement picks right answers better than the review, but not well enough to accept them. |
  | not confirmed | either | either | Part B is reopened: on these tasks agreement is not shown to beat the review. |

  "Reopened" means a new decision in ADR 0002 before synthesis keeps the behaviour in question; it does not change any code by itself.

- **Exploratory:** `nocheck-explore` is recorded and reported first, as description. Nothing in the rule depends on it.
- **Not part of the test:** the other rules, every-triple figures, configuration A's triple, the same model twice, coverage, and anything per node or per answer type.
- **No retuning.** Another threshold or another rule would be a new test on new tasks.

## Why these choices

- **The same two comparisons as the maths test,** so the two results can be read side by side, and a difference between them is a difference between the tasks.
- **Independent triples only,** because that is what synthesis does. The maths replay showed that, there, the filter changed precision little and halved coverage ([review-gating.md](review-gating.md#after-the-result-the-independence-filter)); it may matter more here, where models trained on similar text may share the same wrong facts.
- **An absolute floor,** because a confirmed comparison only says agreement is better than the review. On the stand-in, the review's acceptances were right about half the time, so agreement could beat it by a wide margin and still accept many wrong answers. 80% is below what the stand-in showed (95%) and leaves room for harder tasks, but rules out a status that is wrong one time in four or more.

## What a confirmation would and would not show

It would show that on short factual questions, with these six models, an answer two independent models agree on is right at least four times in five, and that the review's veto still helps. It would not show the same for open questions with long answers, for models that share training data in ways their records do not declare, or for a pool whose independence is attested rather than declared ([ADR 0001](../decisions/0001-task-scoped-role-assignment.md) §7).

## How to run it

1. **Record**, on a Kaggle GPU: the [recording cell](../kaggle/real-pool-experiment.md#the-cell) with `SET = "nocheck-explore"` and `POOL = 6`; then the same with `SET = "nocheck-confirm"`. Outputs: `dgi-nocheckexplore-pool6.zip` and `dgi-nocheckconfirm-pool6.zip`. See [the six-model pool](../kaggle/real-pool-experiment.md#the-six-model-pool), including the checks to make before the first run.
2. **Replay**, on a CPU: the [replay cell](../kaggle/real-pool-experiment.md#replaying-a-recording-no-gpu) with `CONFIGURATIONS = ""` and `POOL = 6`, once per recording:

   ```python
   SET, RECORDING = "nocheck-explore", "pool-cache-nocheckexplore-pool6"   # exploratory
   SET, RECORDING = "nocheck-confirm", "pool-cache-nocheckconfirm-pool6"   # the confirmation
   ```

   The figures are in `gating/gating.md`, section *Pairs established as independent*.

Locally:

```bash
dgi gating --config configs/colab-pool6.example.toml --tasks benchmarks/nocheck-confirm.jsonl \
    --cache pool-cache-nocheckconfirm-pool6 --out gating-nocheckconfirm
```

## Results

### Exploratory: nocheck-explore

Recorded 2026-12-10 from main at `b68834a` in notebook `notebook3a29602517` (GPU T4 x2; 7,600 calls, all recorded), and replayed on a CPU in notebook `notebook692c9a5eec`. Description only: nothing in the rule depends on it.

Over the triples whose pair is established as independent (15,984 hypotheses, 14,832 right; 10 of 15 pairs pass, as expected):

| | Result | Threshold in the rule |
|---|---|---|
| Comparison 1: agree − reviewer accepts | +3.0 points, lower bound +2.0 | above 0 |
| Comparison 2: agree, reviewer did not reject − agree | +0.2 points, lower bound +0.0 (above 0 before rounding); right kept 99.5% | above 0, and at least 80% kept |
| Floor: precision of *agree, reviewer did not reject* | 99.6% | at least 80% |

| Rule (independent triples) | Precision | Coverage | Right kept |
|---|---|---|---|
| Accept every hypothesis | 92.8% | 100.0% | 100.0% |
| Reviewer accepts | 96.5% | 95.3% | 99.1% |
| Hypothesis and derivation agree | 99.4% | 87.1% | 93.3% |
| They agree, and the reviewer did not reject | 99.6% | 86.5% | 92.8% |
| They agree, and the reviewer accepts | 99.6% | 86.2% | 92.6% |

Over every triple (23,980 hypotheses): comparison 1 +3.2 (lower bound +2.1), comparison 2 +0.2 (lower bound +0.0). The same model twice (qwen2.5:7b's two samples agreeing) gave 98.0% at full coverage: with short factual answers, its second sample always matched its first.

What it shows, before the confirmation run:

- **These questions are easy for this pool.** Accepting every hypothesis is right 92.8% of the time, against 36–40% on the maths stand-in. Agreement still cuts the wrong acceptances about twelvefold (from 7.2% to 0.6%), keeping 87% of the hypotheses.
- **The review's veto barely matters here.** With so few wrong answers left after agreement, it adds 0.2 points, and its lower bound is only just above zero. On the confirmation set, comparison 2 may go either way. This was noted here before the confirmation run; the rule is not changed for it.
- **Reviewers almost never reject a right answer** on these tasks (0.7% after the self-contradiction rule, against 11–14% on maths), and catch about half the wrong ones (48%).

### Confirmation: nocheck-confirm

Recorded 2026-12-10 from main at `704436e` in notebook `notebook3d25191a82` (GPU T4 x2; 7,600 calls, all recorded), and replayed on a CPU in notebook `notebook6375b2035f` on 2026-12-11. This is the run the rule decides on.

Over the triples whose pair is established as independent (15,984 hypotheses, 14,848 right; 10 of 15 pairs pass, as expected):

| | Result | Threshold in the rule | Outcome |
|---|---|---|---|
| Comparison 1: agree − reviewer accepts | +2.6 points, lower bound +1.6 | above 0 | **confirmed** |
| Comparison 2: agree, reviewer did not reject − agree | +0.3 points, lower bound +0.1; right kept 99.2% | above 0, and at least 80% kept | **confirmed** |
| Floor: precision of *agree, reviewer did not reject* | 99.6% | at least 80% | **met** |

**Decision, by the table above: ADR 0002 Part B stands on tasks that really have no check.**

| Rule (independent triples) | Precision | Coverage | Right kept |
|---|---|---|---|
| Accept every hypothesis | 92.9% | 100.0% | 100.0% |
| Reviewer accepts | 96.7% | 94.8% | 98.7% |
| Hypothesis and derivation agree | 99.3% | 88.0% | 94.1% |
| They agree, and the reviewer did not reject | 99.6% | 87.0% | 93.3% |
| They agree, and the reviewer accepts | 99.7% | 86.6% | 93.0% |

Description, not part of the test:

- **Every triple** (23,980 hypotheses): comparison 1 +2.9 (lower bound +1.8), comparison 2 +0.4 (lower bound +0.1). The same model twice gave 99.0% at full coverage.
- **The federation as run** (configuration F, one draw): 169 answers accepted as `agreed`, 168 right and 1 wrong; 29 tasks `disputed`. One task was `refuted` because the hypothesis node returned no answer.
- **Wrong acceptances:** accepting every hypothesis is wrong 7.1% of the time; agreement with the review lowering is wrong 0.4% of the time (50 of 13,908), keeping 87% of the hypotheses.

What the result does and does not support:

- **It confirms what the exploratory run suggested, on separate questions.** Both comparisons and the floor hold.
- **Comparison 2 passed narrowly.** Its lower bound is +0.1 point: the review's veto adds little on these tasks because agreement leaves few wrong answers for it to remove. It is confirmed by the rule as fixed; how much it matters is a separate question.
- **The questions were easy for this pool** (92.9% of hypotheses right before any rule), as noted before this run. The floor is met by a wide margin, so the result says `agreed` is reliable on stable factual questions like these. It does not show that it stays reliable where models are often wrong.
- **One person runs every node**, so operator independence is declared, not real, as in every recording so far.

The follow-up on harder questions, with the same rule and a difficulty condition fixed in advance, is [nocheck-hard.md](nocheck-hard.md).

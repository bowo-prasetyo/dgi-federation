# Agreement on tasks that really have no check

[ADR 0002](../decisions/0002-what-the-review-is-for.md) Part B was accepted on a stand-in: maths tasks whose check was hidden ([review-gating.md](review-gating.md)). There, an answer two independent models agreed on was right about 93% of the time, and about 95% when the reviewer had not rejected it. The ADR says what that cannot show: tasks these models were *able* to check may be easier to agree on correctly than tasks that have no check. This page fixes, before any recording, the test on tasks that really have none. Results are added below when they are in, and the rule is not changed afterwards.

**Status: a draft for the owner's approval.** The rule below, and the 80% floor in particular, must be confirmed before the first recording. Once a recording exists, it is not changed.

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

None yet.

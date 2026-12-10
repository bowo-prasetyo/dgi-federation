# Deciding without the check: agreement and the review

Where a task has no objective check, what should decide whether an answer is accepted? [ADR 0002](../decisions/0002-what-the-review-is-for.md) Part B proposes agreement between two independent solvers, with the review able only to lower. This page fixes the test that decides it, before the confirmation run. Results are added below when they are in, and the rule is not changed afterwards.

## The comparison

`dgi gating` (`dgi.eval.gating`) replays a recording of tasks that do have complete checks. It hides the check from every rule and uses it only to score them. For every task and every ordered triple of distinct nodes (hypothesis, derivation, reviewer), each rule accepts the hypothesis node's first answer or does not:

| Rule | Accepts when |
|---|---|
| Accept every hypothesis | always (the base rate) |
| Reviewer accepts | the reviewer's verdict is `accept` |
| Hypothesis and derivation agree | the derivation node's first answer is equivalent to the hypothesis |
| They agree, and the reviewer did not reject | as above, and the verdict is not `reject` |
| They agree, and the reviewer accepts | as above, and the verdict is `accept` |

- Verdicts are those the protocol records: the self-contradiction rule applies. A failed review is neither an acceptance nor a rejection.
- Equivalence is the comparison synthesis uses: antiderivatives up to a constant, roots as a set. It never looks at the reference answer.
- *Precision* is right answers among those accepted; *right kept* is accepted right answers among all right hypotheses.
- Five nodes give 60 triples per task, so 201 tasks give up to 12,060 hypotheses. Triples of one task share answers, so the interval resamples whole tasks: 2,000 bootstrap resamples with seed 20261210, all triples of a task together.
- The same model twice (`node-a`'s first answer, accepted when its second sample agrees) is reported for comparison and is not part of the test.

## The rule, fixed before the confirmation run

Fixed 2026-12-10, before `dgi gating` has been run on any real recording.

- **Confirmation set:** math-confirm2, the recording `pool-cache-mathconfirm2` (notebook `notebook9f164174c8`), with `configs/colab-pool.example.toml`.
- **Comparison 1 (ADR 0002 Part B, items 1–2).** Precision of *Hypothesis and derivation agree* minus precision of *Reviewer accepts*, over every triple. **Confirmed** if the lower bound (the 1.25th percentile of the bootstrap differences) is above 0.
- **Comparison 2 (Part B, item 3).** Precision of *They agree, and the reviewer did not reject* minus precision of *Hypothesis and derivation agree*. **Confirmed** if the lower bound is above 0 **and** the first rule keeps at least 80% of the right answers the second accepts.
- **Two tests, one data set.** Each lower bound is one-sided at 2.5%, halved for the two tests (Bonferroni), hence the 1.25th percentile.
- **Decision:**

  | Comparison 1 | Comparison 2 | ADR 0002 Part B |
  |---|---|---|
  | confirmed | confirmed | accepted |
  | confirmed | not confirmed | accepted without item 3: the review stays advice-only everywhere |
  | not confirmed | either | rejected: tasks without a check keep today's statuses |

- **Exploratory:** math-confirm (`pool-cache-mathconfirm-reviews`, notebook `notebookd3593730b2`) is run too, and reported as description. Nothing in the rule depends on it.
- **Not part of the test:** the other rules, configuration A's triple, the same-model figure, coverage, and anything per node.
- **No retuning.** Another threshold or another rule would be a new test on new tasks.

**What is already known.** The review-alone rule is close to what `dgi reviews` reported for both recordings, since it scores the same reviews: with the self-contradiction rule, its precision was about 57% on math-confirm (1,190 right of 2,086 accepted) and about 51% on math-confirm2 (995 of 1,963). Each counted each review once, where `dgi gating` counts it once per derivation node, so the figures will differ slightly. Agreement and the combined rules have not been measured on either recording.

**What a confirmation would and would not show.** It would show that on these maths tasks, with the check hidden, agreement picks right answers better than the review does, and (for comparison 2) that the review's rejections remove more wrong agreed answers than right ones. It would not show the same for tasks that really have no check, which may be harder to agree on by chance and harder to review.

## How to run it

The [Kaggle replay cell](../kaggle/real-pool-experiment.md#replaying-a-recording-no-gpu), with `CONFIGURATIONS = ""`, once per recording. It runs on a CPU and makes no model calls. Locally:

```bash
dgi gating --config configs/colab-pool.example.toml --tasks benchmarks/math-confirm2.jsonl --cache pool-cache-mathconfirm2 --out gating-mathconfirm2
```

## Results

*Not run yet.*

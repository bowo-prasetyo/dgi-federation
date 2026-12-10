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

Both recordings were replayed on 2026-12-10 from main at `11ca5e8`, on a CPU with no model calls: math-confirm in notebook `notebookaeb88cd03b`, math-confirm2 in notebook `notebook2f7319556c`.

### Confirmation: math-confirm2

11,376 hypotheses scored (201 tasks, up to 60 triples each), 4,092 of them right.

| Comparison | Precision difference | Lower bound (1.25th percentile) | Right kept, first rule / second | Confirmed |
|---|---|---|---|---|
| 1. Agree − reviewer accepts | +42.1 points | +36.6 | (not part of the rule) | **yes** |
| 2. Agree, reviewer did not reject − agree | +2.4 points | +1.1 | 89.0% (at least 80% needed) | **yes** |

**Decision, by the table above: ADR 0002 Part B is accepted**, with item 3.

### Every rule, both recordings

Precision is right answers among those accepted. Coverage is the share of all hypotheses accepted; right kept is the share of right hypotheses accepted.

| Rule | math-confirm2 (confirmation) | math-confirm (exploratory) |
|---|---|---|
| Accept every hypothesis | 36.0% | 40.4% |
| Reviewer accepts | 50.7% (coverage 51.8%) | 57.0% (coverage 54.5%) |
| Hypothesis and derivation agree | 92.8% (coverage 22.6%, right kept 58.2%) | 93.5% (coverage 25.8%, right kept 59.7%) |
| They agree, and the reviewer did not reject | 95.1% (coverage 19.6%, right kept 51.8%) | 95.8% (right kept 55.3%) |
| They agree, and the reviewer accepts | 94.8% | 96.0% |
| *Not part of the test:* the same model twice (`node-a`) | 66.1% (coverage 82.1%) | 62.6% |

On math-confirm the two comparisons came out the same way: +36.5 points (lower bound +31.7) and +2.3 points (lower bound +1.2, right kept 92.6%).

Configuration A's own triple (qwen2.5:7b proposes, gemma3:4b derives, llama3.1:8b reviews), reported as description: on math-confirm2, agreement accepted 51 answers and all 51 were right; with the review lowering, 42 of 42. On math-confirm, 58 of 60 and 49 of 49.

### What this shows, and what it does not

- **The review is not evidence enough on its own.** Its acceptances were right about half the time, against a base rate of 36–40%.
- **Agreement between two different models is the strong signal.** Agreed answers were right about 93% of the time. The same model agreeing with itself was right about 64%: the second model adds what a second sample does not.
- **The review's veto is real but small.** It adds about two points of precision, at the cost of about one right agreed answer in ten.
- **Agreement accepts only about one hypothesis in five.** Most tasks without a check would still end `inconclusive` or `disputed`.
- **A stand-in, not the real case.** These are maths tasks with the check hidden. Tasks that really have no check may be harder to agree on by chance and harder to review. Partial checks were not tested. The test on tasks that really have no check is [nocheck-agreement.md](nocheck-agreement.md).
- **No independence filter.** Every ordered pair of nodes was counted as an agreeing pair. Part B requires the pair to be established as independent (ADR 0002 §7, item 3), which this test did not apply.

### After the result: the independence filter

Added 2026-12-10, after the results above, and not part of the test. Synthesis gives *agreed* only to a hypothesis/derivation pair established as independent ([ADR 0002](../decisions/0002-what-the-review-is-for.md) §6), which the test did not apply. `dgi gating` now also reports, as description, the same rules and the two comparisons over the triples whose pair passes that gate, judged from the declared node records in the config: section *Pairs established as independent* in its report, `independent_pairs` in its JSON. The rule fixed above and the decision it gave are unchanged.

Both recordings were replayed with it on 2026-12-10 from main at `829eb33`, on a CPU with no model calls: math-confirm in notebook `notebookcb009f020b`, math-confirm2 in notebook `notebook1eb899c667`. The comparisons over every triple came out exactly as in the results above, so the change left the test alone.

**Which pairs pass.** 6 of the 10 pairs of nodes. The four that do not are every pair with phi4-mini (`node-d`), and the only reason given is "lineage not fully declared": its lineage is declared `partial` in `configs/colab-pool.example.toml`. No pair was excluded for a shared operator, family or ancestry.

| | math-confirm2 (confirmation set) | | math-confirm (exploratory) | |
|---|---|---|---|---|
| | Every triple | Independent pairs only | Every triple | Independent pairs only |
| Hypotheses scored | 11,376 | 6,723 | 11,472 | 6,804 |
| Agree: precision | 92.8% | 92.8% | 93.5% | 94.6% |
| Agree, reviewer did not reject: precision | 95.1% | 95.0% | 95.8% | 96.5% |
| Agree, reviewer did not reject: accepted | 2,228 | 1,205 | 2,673 | 1,416 |
| The same, as a share of every triple | 19.6% | 10.6% | 23.3% | 12.3% |
| Comparison 1 (agree − reviewer accepts) | +42.1 (lower bound +36.6) | +43.4 (+37.3) | +36.5 (+31.7) | +39.1 (+34.0) |
| Comparison 2 (did not reject − agree) | +2.4 (+1.1), right kept 89.0% | +2.2 (+0.9), right kept 87.1% | +2.3 (+1.2), right kept 92.6% | +1.9 (+0.7), right kept 92.6% |

Precision within the independent pairs; "as a share of every triple" divides the accepted answers by all hypotheses scored, so the two columns can be compared.

What it shows:

- **Both comparisons also hold over the independent pairs only**, on both recordings.
- **The filter adds little or no precision on these tasks.** On math-confirm2 it changed nothing (92.8% either way; 95.0% against 95.1% with the review lowering); on math-confirm it added about one point.
- **It halves what is accepted.** With the review lowering, the rule as built accepts 10.6% of the hypotheses on math-confirm2 instead of 19.6%, because the four excluded pairs are 40% of the triples.
- **The exclusion here comes from a declaration, not from evidence.** Every excluded pair is excluded because phi4-mini's lineage is not fully declared, and its agreements were about as reliable as the others'. That is the gate working as specified (unknown lineage is never assumed independent, spec §4.4), and the remedy is a full lineage declaration, not a weaker gate (ADR 0001 §14.8.6, item 3). The same declaration costs configuration F independent pairs.
- **The usual limits apply.** Maths tasks with the check hidden, five small models, and an independence judged from declared records only.

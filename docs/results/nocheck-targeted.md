# Agreement on questions of the kinds the pool gets wrong

The [first no-check test](nocheck-agreement.md) confirmed [ADR 0002](../decisions/0002-what-the-review-is-for.md) Part B on short factual questions, but those questions were easy for the pool (92.9% of hypotheses right before any rule). The [test on harder questions](nocheck-hard.md) was meant to fix that, but its set did not meet the difficulty condition fixed in advance: 84.5% of hypotheses were right, above the 75% limit. So it is still untested whether `agreed` stays reliable where the models are often wrong.

That set's wrong answers sat in a few kinds of question. Node-a, the strongest model, was right on only 5 of 10 authors, 4 of 8 chromosome counts, 5 of 9 scientists, 5 of 7 composers and 4 of 6 polyhedra, against 59 of 60 years, all 25 atomic numbers, all 15 capitals and 39 of 40 multiple choice. This page fixes, before any recording, a test on a new set made only of the hard kinds. The rule is the same; only the questions change.

**Status: proposed.** It is fixed when this page is merged, before any recording, with the owner's approval (including the last-attempt clause below). It is not changed once a recording exists.

## The tasks and the pool

- **Tasks:** `benchmarks/nocheck-targeted.jsonl`, made by `benchmarks/generate_nocheck_targeted.py`. It has 200 questions, `nocheck-t001` to `nocheck-t200`:

  | Kind | Answer type | Questions | In the hard set, node-a right on |
  |---|---|---|---|
  | Author of a novel | name | 45 | 5 of 10 |
  | Scientist behind a discovery | name | 40 | 5 of 9 |
  | Composer of a work | name | 35 | 5 of 7 |
  | Chromosome count of a species | number | 30 | 4 of 8 |
  | Faces, edges or vertices of a polyhedron | number | 25 | 4 of 6 |
  | Carbon or hydrogen atoms in a named molecule | number | 25 | new kind, like the hard set's counts (3 of 6) |

  - **How the kinds were chosen:** from the hard-set recording, by kind only. No question is taken from that recording or from any other benchmark, and no question was chosen because a model was seen to get it wrong. Picking items the models failed would make the set hard by construction and would test agreement on exactly those items, not on hard questions in general.
  - **What is left out:** years, capitals, atomic numbers, element symbols and multiple choice, which were easy.
  - **Checks on the references:** every polyhedron answer satisfies Euler's formula with the other two counts of the same solid, checked by the generator, and every atom count is read from the molecular formula written next to it. The rest were written by hand and need a human spot-check before recording, as before.
  - **Spelling variants:** names with common variants accept each of them (for example Ørsted, Oersted or Orsted; Schoenberg or Schönberg; Tomasi di Lampedusa or Lampedusa). Accents are ignored. As before, two models that write different variants are not counted as agreeing, which can lower coverage, never precision.
- **Pool:** `configs/colab-pool6.example.toml`, unchanged, with the same 10 of 15 pairs established as independent, and the weights checked at recording time ([Model weights](../kaggle/real-pool-experiment.md#model-weights)).

## The rule, fixed before any recording

The same rule as [nocheck-hard.md](nocheck-hard.md#the-rule-fixed-before-any-recording), applied to `nocheck-targeted` over the triples whose hypothesis and derivation nodes are established as independent:

- **The difficulty condition, checked first.** Precision of *Accept every hypothesis* is **at most 75%**.
- **Comparison 1.** Precision of *Hypothesis and derivation agree* minus precision of *Reviewer accepts*. **Confirmed** if the lower bound is above 0.
- **Comparison 2.** Precision of *They agree, and the reviewer did not reject* minus precision of *Hypothesis and derivation agree*. **Confirmed** if the lower bound is above 0 **and** the first rule keeps at least 80% of the right answers the second accepts.
- **The floor.** Precision of *They agree, and the reviewer did not reject* is **at least 80%**.
- **Statistics:** as before. Each lower bound is the 1.25th percentile of 2,000 bootstrap resamples of whole tasks (seed 20261210), one-sided at 2.5% and halved for the two tests.
- **Decision:**

  | Difficulty | Comparison 1 | Comparison 2 | Floor | What follows for ADR 0002 Part B |
  |---|---|---|---|---|
  | not met | any | any | any | The set was not hard enough. The result is reported as description and says nothing about hard questions. Part B is unchanged. |
  | met | confirmed | confirmed | met | It stands on harder questions too. |
  | met | confirmed | not confirmed | met | Agreement stands; item 3, the review's veto, is reopened for tasks without a check. |
  | met | confirmed | either | not met | `agreed` is reopened: on harder questions, agreement picks right answers better than the review, but not well enough to accept them. |
  | met | not confirmed | either | either | Part B is reopened: on harder questions, agreement is not shown to beat the review. |

  "Reopened" means a new decision in ADR 0002 before synthesis keeps the behaviour in question. It does not change any code by itself.

- **One run, no exploratory set,** as before.
- **Not part of the test:** the other rules, every-triple figures, configuration A's triple, the same model twice, coverage, and anything per node or per kind.
- **No retuning.** The questions are not replaced and the test is not run again on a subset.
- **Last attempt.** If the difficulty condition is not met again, no further set is written for this question in Phase 1. The result is then recorded as: these six models are not wrong often enough on short factual questions for this test to apply, and how `agreed` behaves where they are often wrong stays open. A third set chosen after seeing two would be fitted to the pool rather than fixed in advance.

## Why these choices

- **The same rule and limits,** so the three no-check results can be read side by side.
- **Kinds, not items, from the earlier recording.** Choosing kinds uses what was learned about where these models are weak; choosing items would make the set fit the earlier answers.
- **Two answer types only.** Years and multiple choice were the easiest kinds, so the mix of answer types changes. Comparison between kinds is not part of the test.
- **The last-attempt clause,** so the condition cannot be met by trying sets until one passes.

## Known limits

- **Answer format.** Names are compared word for word after normalisation, so an answer such as "Hans Christian Ørsted" where "the surname only" was asked is scored wrong and does not agree with "Ørsted". On these kinds, more of the measured difficulty may come from format than on the earlier sets. This lowers precision of *Accept every hypothesis* and coverage of agreement, both in the same direction as real errors; it does not make two wrong answers agree.
- **Shared wrong beliefs.** Some questions have a widespread wrong answer (for example, the scientist usually but wrongly credited). If several models share it, agreement accepts it. The test measures how often that happens on this set; it does not exclude it.
- What a confirmation would not show is as in [nocheck-hard.md](nocheck-hard.md#what-a-confirmation-would-and-would-not-show).

## How to run it

1. **Check the questions first.** Spot-check a sample of the reference answers before recording.
2. **Record**, on a Kaggle GPU: the [recording cell](../kaggle/real-pool-experiment.md#the-cell) with `SET = "nocheck-targeted"`, `POOL = 6` and `CHECK_WEIGHTS = True`. The hard set took about 1h55m on a T4, so set `RECORD_MINUTES = 130` or more. The output is `dgi-nochecktargeted-pool6.zip`.
3. **Replay**, on a CPU: the [replay cell](../kaggle/real-pool-experiment.md#replaying-a-recording-no-gpu) with `CONFIGURATIONS = ""` and `POOL = 6`:

   ```python
   SET, RECORDING = "nocheck-targeted", "pool-cache-nochecktargeted-pool6"
   ```

   The figures are in `gating/gating.md`, section *Pairs established as independent*. The difficulty condition is the *Accept every hypothesis* row of that section.

## Results

Not recorded yet.

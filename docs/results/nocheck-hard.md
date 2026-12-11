# Agreement on harder questions that have no check

The [first no-check test](nocheck-agreement.md) confirmed [ADR 0002](../decisions/0002-what-the-review-is-for.md) Part B on short factual questions: an answer two independent models agreed on, with no reviewer rejecting it, was right 99.6% of the time. But those questions were easy for the pool. 92.9% of all answers were right before any rule was applied, so agreement had few wrong answers to filter out. That result cannot show whether `agreed` stays reliable where the models are often wrong, which is where it matters most.

This page fixes, before any recording, a test on harder questions. It reuses the earlier rule unchanged and adds one condition fixed in advance: the set must turn out hard enough for the result to speak to hard questions. Results are added below when they are in, and the rule is not changed afterwards.

**Status: proposed.** It is fixed when this page is merged, before any recording, with the owner's approval (the 75% difficulty condition included). It is not changed once a recording exists.

## The tasks and the pool

- **Tasks:** `benchmarks/nocheck-hard.jsonl`, made by `benchmarks/generate_nocheck_hard.py`. It has 200 questions, `nocheck-h001` to `nocheck-h200`, with the same mix as before: 60 years, 45 numbers, 55 names and 40 multiple choice.
  - **What makes them harder:** they ask about facts that are just as stable and well documented as before, but less often repeated. They include lesser-known battles and treaties, atomic numbers and symbols of heavier elements, chromosome counts, polyhedra, capitals of smaller countries, less-read novels and multiple choice with plausible wrong options.
  - **Shared questions:** none with any other benchmark.
  - **Comparison and scoring:** answers are compared by their declared `answer_type`, as before. The reference answers were written by hand and are used only to score.
  - **Spelling variants:** six questions have a name commonly written two ways (Ulaanbaatar or Ulan Bator, Mussorgsky or Musorgsky, Röntgen or Roentgen, Wöhler or Woehler, Yangtze or Chang Jiang, Bosporus or Bosphorus). Either spelling scores right. But two models that write different spellings are not counted as agreeing, so these questions can lower coverage, never precision.
- **Pool:** `configs/colab-pool6.example.toml`, unchanged: the same six models, with the same 10 of 15 pairs established as independent. A recording made with it also checks that Ollama still serves the declared weights ([Model weights](../kaggle/real-pool-experiment.md#model-weights)), so these answers come from the same models as the first test's.

## The rule, fixed before any recording

The rule is the one in [nocheck-agreement.md](nocheck-agreement.md#the-rule-fixed-before-any-recording), applied to `nocheck-hard` and computed over the triples whose hypothesis and derivation nodes are established as independent.

- **Comparison 1.** Precision of *Hypothesis and derivation agree* minus precision of *Reviewer accepts*. **Confirmed** if the lower bound is above 0.
- **Comparison 2.** Precision of *They agree, and the reviewer did not reject* minus precision of *Hypothesis and derivation agree*. **Confirmed** if the lower bound is above 0 **and** the first rule keeps at least 80% of the right answers the second accepts.
- **The floor.** Precision of *They agree, and the reviewer did not reject* is **at least 80%**.
- **New, the difficulty condition.** Precision of *Accept every hypothesis* is **at most 75%**: at least one answer in four is wrong before any rule is applied. This is checked first.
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

- **One run, no exploratory set.** The rule already exists and was tried on easy questions. A second, exploratory recording would cost another two hours of GPU quota and would not change the rule. The run below is therefore the test.
- **Not part of the test:** the other rules, every-triple figures, configuration A's triple, the same model twice, coverage, and anything per node or per answer type.
- **No retuning.** If the difficulty condition is not met, the questions are not replaced and the test is not run again on a subset. Another set would be a new test on a new page.

## Why these choices

- **The same rule,** so this result and the first can be read side by side, and a difference between them is a difference in difficulty.
- **The same floor,** because what `agreed` promises must not depend on how hard the question was. Synthesis cannot tell whether a question is easy, so a status that holds only on easy questions holds nowhere.
- **A difficulty condition fixed in advance,** because "harder" is a judgement made when writing the questions, not a measurement. Without the condition, a set that again turned out easy could be read as confirming Part B on hard questions.
- **Why 75%:** the easy sets were at 92.8–92.9%, and the maths stand-in at 35–40%. At 75%, wrong answers are more than three times as common as on the easy sets, enough to test whether agreement filters them, while leaving the set close enough to the first that the two can be compared.

## What a confirmation would and would not show

It would show that, on factual questions where these six models are wrong often, an answer two independent models agree on is still right at least four times in five, and that the review's veto still helps.

It would not show the same for:
- open questions with long answers;
- questions where models share a wrong belief from common training text, beyond what this set happens to contain;
- a pool whose independence is attested rather than declared ([ADR 0001](../decisions/0001-task-scoped-role-assignment.md) §7).

## How to run it

1. **Check the questions first.** The reference answers were written by hand, and a wrong one scores every right answer to that question as wrong. Spot-check a sample before recording.
2. **Record**, on a Kaggle GPU: the [recording cell](../kaggle/real-pool-experiment.md#the-cell) with `SET = "nocheck-hard"`, `POOL = 6` and `CHECK_WEIGHTS = True`. A 200-task six-model recording took about 1h45m on a T4, so `RECORD_MINUTES = 120` is enough if the weekly quota is short. The output is `dgi-nocheckhard-pool6.zip`.
3. **Replay**, on a CPU: the [replay cell](../kaggle/real-pool-experiment.md#replaying-a-recording-no-gpu) with `CONFIGURATIONS = ""` and `POOL = 6`:

   ```python
   SET, RECORDING = "nocheck-hard", "pool-cache-nocheckhard-pool6"
   ```

   The figures are in `gating/gating.md`, section *Pairs established as independent*. The difficulty condition is the *Accept every hypothesis* row of that section.

Locally:

```bash
dgi gating --config configs/colab-pool6.example.toml --tasks benchmarks/nocheck-hard.jsonl \
    --cache pool-cache-nocheckhard-pool6 --out gating-nocheckhard
```

## Results

Not recorded yet.

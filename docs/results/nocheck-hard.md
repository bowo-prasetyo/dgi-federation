# Agreement on harder questions that have no check

The [first no-check test](nocheck-agreement.md) confirmed [ADR 0002](../decisions/0002-what-the-review-is-for.md) Part B on short factual questions: an answer two independent models agreed on, with no reviewer rejecting it, was right 99.6% of the time. But those questions were easy for the pool. 92.9% of all answers were right before any rule was applied, so agreement had few wrong answers to filter out. That result cannot show whether `agreed` stays reliable where the models are often wrong, which is where it matters most.

This page fixes, before any recording, a test on harder questions. It reuses the earlier rule unchanged and adds one condition fixed in advance: the set must turn out hard enough for the result to speak to hard questions. Results are added below when they are in, and the rule is not changed afterwards.

**Status: fixed, and run.** The rule was merged on 2026-12-11 with the owner's approval (the 75% difficulty condition included), before any recording, and was not changed afterwards. **Result: the difficulty condition was not met** (84.5%, above 75%), so the result is description only and ADR 0002 Part B is unchanged. See [Results](#results).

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

**Recording:** Kaggle notebook `notebook264c28150f`, T4, at commit `0adc036`, 7,600 of 7,600 calls, all six weights matching (`dgi check-weights`: six `ok`). **Replay:** CPU notebook `notebook28937b231f`, same commit.

### The decision

Over the 15,984 triples whose hypothesis and derivation nodes are established as independent (10 of 15 pairs):

| Check | Fixed in advance | Result | |
|---|---|---|---|
| Difficulty: precision of *Accept every hypothesis* | at most 75% | **84.5%** (13,504 right of 15,984) | **not met** |

The difficulty condition is checked first and is not met. By the [decision table](#the-rule-fixed-before-any-recording), the set was not hard enough: the result is reported as description and says nothing about hard questions. **ADR 0002 Part B is unchanged.** Per the rule, the questions are not replaced and the test is not run again on a subset.

### Description (not part of the test)

The same rules, over the same triples:

| Rule | Accepted (right) | Precision | Coverage | Right kept |
|---|---|---|---|---|
| Accept every hypothesis | 15,984 (13,504) | 84.5% | 100.0% | 100.0% |
| Reviewer accepts | 14,252 (13,205) | 92.7% | 89.2% | 97.8% |
| Hypothesis and derivation agree | 11,960 (11,800) | 98.7% | 74.8% | 87.4% |
| They agree, and the reviewer did not reject | 11,715 (11,619) | 99.2% | 73.3% | 86.0% |
| They agree, and the reviewer accepts | 11,668 (11,576) | 99.2% | 73.0% | 85.7% |

| Comparison | Precision difference | Lower bound | Right kept, first / second (required) | Would have been |
|---|---|---|---|---|
| Hypothesis and derivation agree vs reviewer accepts | +6.0 | +4.4 | 89.4% (-) | confirmed |
| They agree, and the reviewer did not reject vs hypothesis and derivation agree | +0.5 | +0.2 | 98.5% (80.0%) | confirmed |

Had the set been hard enough, both comparisons would have been confirmed and the floor met (99.2%). This is written down so it is not read later as a near-miss in either direction. It is not a result on hard questions.

What the set did show, side by side with the [confirmation set](nocheck-agreement.md):

| Over independent triples | Easy set (`nocheck-confirm`) | This set (`nocheck-hard`) |
|---|---|---|
| Wrong hypotheses, before any rule | 7.1% (1,136 of 15,984) | 15.5% (2,480 of 15,984) |
| Wrong hypotheses that two models still agreed on | 96 (8.5% of wrong) | 160 (6.5% of wrong) |
| ... and that no reviewer rejected | 50 (4.4% of wrong) | 96 (3.9% of wrong) |
| Precision of *they agree, and the reviewer did not reject* | 99.6% | 99.2% |
| Coverage of the same rule | 87.0% | 73.3% |

- **The set was harder, but only about twice as error-prone as the easy one,** not the three times or more that 75% asked for. Writing "less often repeated" facts by hand did not move these models far enough.
- **Agreement filtered a similar share of the wrong answers on both sets** (about 92–94% of them rejected by disagreement, about 96% with the review's veto). With twice as many wrong answers to start with, precision fell by less than half a point, and coverage fell by 14 points: the extra difficulty showed up mostly as fewer answers accepted, not as more wrong answers accepted.
- **The wrong answers sat in a few groups.** In the single run of the evaluation (`eval/report.md`), node-a was right on every atomic number and capital, and on 59 of 60 years, but on only 5 of 10 authors, 4 of 8 chromosome counts and 5 of 9 scientists. The federation's three accepted wrong answers were one chromosome count, one polyhedron and one scientist.

These are observations on a set that did not meet the condition, not a test. A test on hard questions needs a new set, fixed on a new page before its recording; the points above suggest building it from the groups where these models were actually wrong rather than writing "harder" questions across the board.

That test is [nocheck-targeted.md](nocheck-targeted.md). It met the difficulty condition, and Part B stood.

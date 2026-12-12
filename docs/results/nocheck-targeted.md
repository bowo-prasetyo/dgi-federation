# Agreement on questions of the kinds the pool gets wrong

The [first no-check test](nocheck-agreement.md) confirmed [ADR 0002](../decisions/0002-what-the-review-is-for.md) Part B on short factual questions, but those questions were easy for the pool (92.9% of hypotheses right before any rule). The [test on harder questions](nocheck-hard.md) was meant to fix that, but its set did not meet the difficulty condition fixed in advance: 84.5% of hypotheses were right, above the 75% limit. So it is still untested whether `agreed` stays reliable where the models are often wrong.

That set's wrong answers sat in a few kinds of question. Node-a, the strongest model, was right on only 5 of 10 authors, 4 of 8 chromosome counts, 5 of 9 scientists, 5 of 7 composers and 4 of 6 polyhedra, against 59 of 60 years, all 25 atomic numbers, all 15 capitals and 39 of 40 multiple choice. This page fixes, before any recording, a test on a new set made only of the hard kinds. The rule is the same; only the questions change.

**Status: fixed, and run.** Fixed before any recording, with the owner's approval (including the last-attempt clause below), and not changed since. Result: the difficulty condition is met, both comparisons are confirmed and the floor is met, so ADR 0002 Part B stands on harder questions too ([Results](#results)).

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

**Recording:** Kaggle notebooks `notebook605494cab8` (stopped at its time budget, 4,726 calls) and `notebook63f0a7c380` (continued from it), T4, at commit `5857f8c`, 7,600 of 7,600 calls, all six weights matching (`dgi check-weights`: six `ok` in both runs). **Replay:** CPU notebook `notebooka3d24b5bec`, same commit, with `POOL = 6`. (A first replay, `notebookc915ba543a`, was run by mistake with the five-model config and left node-f out; it is not the test and is not used here.)

### The decision

Over the 15,760 triples whose hypothesis and derivation nodes are established as independent (10 of 15 pairs):

| Check | Fixed in advance | Result | |
|---|---|---|---|
| Difficulty: precision of *Accept every hypothesis* | at most 75% | **34.6%** (5,456 right of 15,760) | **met** |
| Comparison 1: *agree* minus *reviewer accepts* | lower bound above 0 | **+31.5** points, lower bound **+25.8** | **confirmed** |
| Comparison 2: *agree, reviewer did not reject* minus *agree* | lower bound above 0, and at least 80% of right answers kept | **+4.2** points, lower bound **+2.6**; 96.1% kept | **confirmed** |
| Floor: precision of *agree, reviewer did not reject* | at least 80% | **85.5%** (2,544 right of 2,974) | **met** |

By the [decision table](#the-rule-fixed-before-any-recording): **ADR 0002 Part B stands on harder questions too.** Nothing is reopened and no code changes.

### Description (not part of the test)

The same rules, over the same triples:

| Rule | Accepted (right) | Precision | Coverage | Right kept |
|---|---|---|---|---|
| Accept every hypothesis | 15,760 (5,456) | 34.6% | 100.0% | 100.0% |
| Reviewer accepts | 10,086 (5,026) | 49.8% | 64.0% | 92.1% |
| Hypothesis and derivation agree | 3,256 (2,648) | 81.3% | 20.7% | 48.5% |
| They agree, and the reviewer did not reject | 2,974 (2,544) | 85.5% | 18.9% | 46.6% |
| They agree, and the reviewer accepts | 2,880 (2,469) | 85.7% | 18.3% | 45.2% |

Side by side with the two earlier sets:

| Over independent triples | Easy set (`nocheck-confirm`) | Harder set (`nocheck-hard`) | This set (`nocheck-targeted`) |
|---|---|---|---|
| Wrong hypotheses, before any rule | 7.1% (1,136 of 15,984) | 15.5% (2,480 of 15,984) | 65.4% (10,304 of 15,760) |
| Wrong hypotheses that two models still agreed on | 96 (8.5% of wrong) | 160 (6.5% of wrong) | 608 (5.9% of wrong) |
| ... and that no reviewer rejected | 50 (4.4% of wrong) | 96 (3.9% of wrong) | 430 (4.2% of wrong) |
| Precision of *they agree, and the reviewer did not reject* | 99.6% | 99.2% | 85.5% |
| Coverage of the same rule | 87.0% | 73.3% | 18.9% |

- **The test passed, but `agreed` is much less reliable here than on the earlier sets.** About one accepted answer in seven is wrong (430 of 2,974), against fewer than one in a hundred before. The floor is met by 5.5 points; it is a point estimate, as the rule fixed, with no lower bound of its own.
- **Agreement lets through about the same share of wrong answers on all three sets:** about 4% of wrong hypotheses (3.9–4.4%) survive agreement and the review's veto. What changed is how many wrong hypotheses there are to start with. When two thirds of hypotheses are wrong, the same filter leaves about 14% of what it accepts wrong.
- **Coverage fell to 18.9%.** Agreement and the veto keep fewer than half of the right answers (46.6%) and abstain on the other four fifths of hypotheses. On questions like these, the federation mostly says nothing, and is wrong about one time in seven when it does accept.
- **The review's veto helps more here** (+4.2 points, against +0.3 and +0.5 before), because there are many more wrong answers for a reviewer to catch.
- **In the single run of the evaluation** (`eval/report.md`, one draw of roles), 44 answers were `agreed` and 7 of them wrong (84.1%): two authors, two composers, one atom count, one polyhedron and one scientist. Ten tasks had both solvers give the same wrong answer.

### What it means

The decision table says Part B stands, and it does: agreement between independent nodes picks right answers far better than the review alone (+31.5 points), the review's veto adds to it, and what is accepted is right at least 80% of the time. That was the bar fixed in advance.

The bar is not high. An `agreed` answer on questions like these is wrong about one time in seven. Synthesis already labels `agreed` as accepted without an objective check (ADR 0002 Part B); this result is the measurement of what that label means where the models are often wrong. Raising the floor, or adding a third independent solver before `agreed`, would be a new decision in ADR 0002, not a change this test calls for.

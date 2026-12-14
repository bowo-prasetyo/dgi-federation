# Code and partial checks: an exploratory run on hard-60

Every Phase 1 result so far is on tasks whose check either decides correctness (the maths sets) or is missing (the factual questions). On a **partial** check, "verified" and "correct" can differ: a plausible wrong answer passes. That is where a federation could add something a check cannot, and it has not been measured on the real pool ([PHASE1_RESULTS.md](../phase1/PHASE1_RESULTS.md#what-is-still-open-in-phase-1), design §9 item 3).

This page fixes, before the recording, what the run on `benchmarks/hard-60.jsonl` measures and what each outcome leads to. **It is exploratory, not a confirmation**, and says so in advance: the set is too small to confirm anything, and part of it was beyond these models the last time it was run.

**Status: fixed, and run.** Fixed before the recording, with the owner's approval, and not changed since. Result: the partial-check maths track was beyond the pool, and on the code track the visible tests let through only one wrong answer, so neither track leads to a confirmation ([Results](#results)).

## The tasks and the pool

- **Tasks:** `benchmarks/hard-60.jsonl` (made by `benchmarks/generate_hard.py`, seed fixed), three tracks of 20:

  | Track | Check | What it misses | Difficulty |
  |---|---|---|---|
  | complete-check | SymPy: antiderivatives, equivalence, all roots | nothing: what passes is right | 20 hard |
  | partial-check | `integer_condition` ("the smallest n such that …"): the condition, not minimality (10); `sympy_roots` with `complete = false` ("all real roots"): each listed value is a root, missing roots are not detected (10) | a plausible wrong answer passes | 11 medium, 9 hard |
  | code | a few visible tests that the nodes see; hidden edge-case tests decide the score | a program that passes the visible tests but fails an edge case | 9 easy, 11 medium |

  Every task was validated when it was generated: the reference passes the check and the hidden scoring, and on the partial-check and code tracks at least one plausible wrong answer passes the check.
- **Pool:** `configs/colab-pool.example.toml`, the five models of the maths runs, unchanged, with the weights checked at recording time.
- **Where code runs:** nowhere on Kaggle. The answers are recorded there with `CODE_TASKS = True` and checked on GitHub Actions in the bubblewrap sandbox ([Code tasks](../kaggle/real-pool-experiment.md#code-tasks)).

## Why it is exploratory

- **Too few tasks.** 20 per track. On the maths sets, the confirmation of configuration A against checked best-of-3 took 201 tasks to reach 17 discordant tasks (15 to 2).
- **The maths tracks may be beyond the pool.** In the [first hard-60 recording](../colab/real-pool-experiment.md#the-first-run-hard-60), 4 of 200 answers to its 40 maths tasks were right. Parsing and sampling have been fixed since, but the mathematics was wrong, not the format. If that holds again, the complete-check and partial-check tracks can show nothing, and that is itself the result for them.
- **On code, the federation's partial-check rule cannot fire.** Synthesis marks a task `disputed` when the hypothesis and the derivation both pass a partial check with *different* answers (design §4). Two programs cannot be compared for equivalence, so on the code track two passing programs never dispute, and the federation accepts the hypothesis just as a check would. It can differ from checked best-of-3 only in which model solves the task. This is a known gap in the design, and the run measures what it costs.

## What is measured

Fixed now, so that nothing is chosen after seeing the answers. All figures come from the recording replayed on GitHub Actions with code execution on. The evaluation (`eval/report.md`, and the task rows of `eval/report.json`) gives each figure by track. "The federation" is the evaluation's federation arm: the pool as configured, with configuration F (the default) in one draw of roles.

Per track:

1. **How often the check is fooled.** The wrong answers that checked best-of-3 accepts: answers by node-a that pass the check but are wrong by the reference or the hidden tests. On the complete-check track this is 0 by construction.
2. **Wrong answers accepted by the federation.**
3. **Disputes that caught a wrong answer** (partial-check track only). Tasks where the hypothesis passed the check but was wrong, and the federation marked them `disputed` because the derivation passed with a different answer.
4. **Accuracy** of single, checked best-of-3 and the federation.
5. **How many answers are right at all**, per node and per track, from the recorded answers, to tell whether a track was within the pool's reach.

The comparison read first is **the federation against checked best-of-3 on wrong answers accepted, partial-check track**: the counts of tasks where only one of them accepted a wrong answer, with the exact sign test, as description.

Description only, not by track: the experiment for configurations A (qwen2.5:7b proposes, gemma3:4b derives) and F over 20 seeds (`experiment/experiment.md`), for accuracy and wrong answers accepted over all 60 tasks.

## What follows, fixed before the recording

Each track is read on its own, in this order:

| What the run shows on a track | What follows |
|---|---|
| Fewer than 5 of node-a's 20 first answers right (scored by the reference or hidden tests) | The track is beyond the pool. Nothing about partial checks can be read from it. A later test needs easier tasks of the same kind, written and fixed on a new page. |
| Checked best-of-3 accepts at most 2 wrong answers | The check is fooled too rarely here to matter for this pool. On the code track: the visible tests are nearly complete for these models, so a confirmation needs harder hidden edge cases. On the partial-check track: nothing to confirm. |
| Checked best-of-3 accepts 3 or more wrong answers, **partial-check track** | A confirmation is worth fixing: does the federation accept fewer wrong answers than checked best-of-3 on a new partial-check set? The new set is generated with a new seed and fixed on its own page before its recording. Its size is set by this rule, now: if a share *d* of the 20 tasks were discordant on wrong answers accepted (exactly one of the federation and checked best-of-3 accepted a wrong answer), the set has ⌈12 / *d*⌉ tasks, and at least 100. That aims at about 12 discordant tasks, roughly what a sign test needs for a clear result. With 20 tasks *d* moves in steps of 0.05: one discordant task gives 240 tasks, two give 120, three or more give 100. If *d* is 0, there is nothing to size and nothing to confirm. |
| Checked best-of-3 accepts 3 or more wrong answers, **code track** | The federation cannot help there as designed, because the dispute rule cannot fire. The remedy is a design change, not a confirmation: differential testing, where the two programs are run on generated inputs and a disagreement counts as a dispute. That would be a new decision, written and tested on its own. |
| The complete-check track accepts any wrong answer, in any arm | A bug in a check or in synthesis. It is fixed before anything else is read. |

**One run.** The recording is not repeated and no task is replaced. As before, everything else in the reports is description.

## What the run will and will not show

- It shows, for these five models, how often visible tests and necessary-condition checks let a wrong answer through, and whether two models disagreeing catches some of those.
- It does not confirm anything. It also does not measure other kinds of partial check (for example, property tests or tests written by a model) or larger models, which may fool the checks less or more often.

## How to run it

1. **Record**, on a Kaggle GPU: the [recording cell](../kaggle/real-pool-experiment.md#the-cell) with `SET = "hard-60"`, `POOL = 5`, `CODE_TASKS = True` and `CHECK_WEIGHTS = True`. hard-60 has 60 tasks, so the default `RECORD_MINUTES` is far more than enough. The reports the cell prints leave out the code tasks; they are not the results of this page. The output is `dgi-hard60.zip`.
2. **Check**, on GitHub Actions: **Actions → Replay code tasks in the sandbox → Run workflow** (since renamed **Replay a recording**, with `code_execution` on), with:

   ```
   kaggle_notebook  <owner>/<the recording notebook>
   recording        pool-cache-hard60
   set              hard-60
   pool             5
   configurations   A,F
   ```

   The reports are in the run's summary and in its artifact `replay-code-pool-cache-hard60`.

## Results

**Recording:** Kaggle notebook `notebook79b9553302`, T4, at commit `5b1eebc`, 1,620 of 1,620 calls, all five weights matching (`dgi check-weights`: five `ok`), with `CODE_TASKS = True`. **Replay with code execution on:** GitHub Actions run 3 of *Replay code tasks in the sandbox*, at commit `9d0c39b`, in the bubblewrap sandbox, with configurations A and F. (The reports the recording notebook printed left out the code tasks, as planned, and are not used here.)

### By track

From the evaluation, all 60 tasks. Each cell: right / wrong but accepted, out of 20.

| Track | single (node-a's first answer) | checked best-of-3 | federation |
|---|---|---|---|
| code | 16 / 4 | 17 / 1 | 15 / 1 |
| complete-check | 2 / 18 | 2 / 0 | 1 / 0 |
| partial-check | 0 / 20 | 0 / 2 | 0 / 2 |

### The decision, track by track

The [table fixed before the recording](#what-follows-fixed-before-the-recording), read in its order:

| Track | What the run shows | Row that applies | What follows |
|---|---|---|---|
| partial-check | node-a right on **0 of 20** | fewer than 5 right | **Beyond the pool.** Nothing about partial checks can be read from it. A later test needs easier partial-check tasks, written and fixed on a new page. |
| code | node-a right on 16 of 20; checked best-of-3 accepted **1** wrong answer | at most 2 wrong accepted | **The check is fooled too rarely to matter here.** The visible tests are nearly complete for these models on these tasks. A confirmation would need harder hidden edge cases. |
| complete-check | no arm accepted a wrong answer | (the bug check) | **No bug.** node-a was right on only 2 of 20, so this track was also beyond the pool, as in the [first hard-60 run](../colab/real-pool-experiment.md#the-first-run-hard-60). |

The test on easier partial-check tasks is [partial-easy.md](partial-easy.md).

**So no track leads to a confirmation.** With this pool, Phase 1 still cannot say whether a federation catches wrong answers that a partial check lets through. On the maths, the models are too rarely right for the question to arise. On the code, the visible tests let through only one wrong answer in 20 tasks.

### Description (not part of the test)

- **The comparison read first** (federation against checked best-of-3, wrong answers accepted, partial-check track): 2 against 2. On a track where every answer was wrong, it says nothing.
- **Over all 60 tasks:** the federation was right on 16 (26.7%) and checked best-of-3 on 19 (31.7%); each accepted 3 wrong answers. On the tasks where only one was right it was 1 to 4 (p = 0.375). Configuration A was right on 18, behind checked best-of-3 only on `code-007`. F, over 20 seeds, was right on 28.8% on average and behind checked best-of-3 in 17 of 20 seeds. F started from empty records here, as in the runs where it trailed for the same reason.
- **Every wrong answer the federation accepted came through `refuted`:** the hypothesis failed the check, and the derivation's answer, which passed, was accepted (flagged as not reviewed). Of the 8 answers accepted that way, 5 were right and 3 wrong (2 partial-check, 1 code). The 11 answers accepted as `supported` or `reproduced` were all right. On a partial check, the derivation passing is not proof either. Whether `refuted` should accept the derivation's answer when the check is partial is a design question this run raises, not one it settles.
- **A second model rescued more than a second sample:** on the tasks the hypothesis node got wrong, the derivation node was right on 5 of 49 (10.2%), and node-a's second sample on 2 of 42 (4.8%).
- **Reviewers discriminated on code, not on the maths.** Over all reviews, discrimination was +34.1 points (wrong caught 44.8%, right rejected 10.7%). In the recording notebook's own report, which covers only the 40 maths tasks, it was +5.2.
- **How many answers were right at all:** node-a's first answers were right on 16 code tasks, 2 complete-check and 0 partial-check. Over all 60 tasks, each node's own answer was right on 46–62 of about 215 answers given (`reviews/reviews.md`, *Own answer right*). The summary does not split these by track.

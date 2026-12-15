# Sealed answers on real recordings

[ADR 0001 §18](../decisions/0001-task-scoped-role-assignment.md#18-amendment-5-sealed-answers-for-tasks-without-a-check) lets a hidden calibration set seal its reference answers. After the reveal, the nodes are scored on tasks without a check against those answers, and the result goes into their records. It is built and tested on the mock pool only. This page fixes, before the run, how it is tried on the real six-model recordings of the no-check tests, and what result lets §18 be accepted.

**Status: done. Both repeated runs met all four conditions, and the owner accepted §18 on this result (2026-12-15).** Written 2026-12-15, before either replay, and not changed since. The first runs found a fault in the code, which was fixed and the runs repeated, as the rule requires ([Results](#results)).

## What runs

Each recording is run as **one hidden calibration set**, through the replay workflow with `sealed_answers` on (`SEALED=true` in `.github/scripts/replay.sh`):

1. `dgi calibration commit --sealed`: the whole task set, reference answers included, committed in a fresh ledger before any of it runs.
2. `dgi run --replay`: every task once, through the workflow, with the pool's default configuration (F, `paired_contributors`), from the recording. No model is called.
3. `dgi calibration score`, before the reveal: it must score nothing.
4. `dgi calibration reveal`, then `dgi calibration score`.
5. `dgi verify-ledger`, then `dgi calibration audit`, which re-scores every answer with the evaluation harness (`dgi.eval.metrics.Scorer`, which never reads the ledger) and recounts the records.

| Run | Recording | Set | Pool | Why |
|---|---|---|---|---|
| 1 | `pool-cache-nocheckconfirm-pool6`, Kaggle notebook `notebook3d25191a82` | `nocheck-confirm` (200) | 6 | easy questions: mostly right answers |
| 2 | `pool-cache-nochecktargeted-pool6`, Kaggle notebook `notebook63f0a7c380` | `nocheck-targeted` (200) | 6 | hard questions: many wrong answers, so the wrong-answer path and the review calibration get real counts |

## The test

§18 is a scoring rule, not a hypothesis about the models, so the test checks the implementation on real answers. Both runs must meet all four conditions:

| Condition | How it is read |
|---|---|
| 1. The ledger replays | `dgi verify-ledger` and the audit's `verify_log` succeed |
| 2. Every finished workflow is scored | every workflow of the set with a synthesis has a sealed score; workflows without enough participants are listed, not scored |
| 3. No scored answer disagrees with the harness | for every answer §18 scored, its right or wrong equals the harness's |
| 4. The records hold exactly what the scores add | per node: answers right and wrong, reviews calibrated and their outcomes, and pairs, recounted from the scores, equal what the ledger's records hold. (Since the fix below, the audit rebuilds the whole review, contribution, pairing and co-failure records from the syntheses and the scores and compares them with the ledger's; the condition is the same, checked more completely.) |

The audit also counts answers §18 left unscored: no answer (a provider error), or an answer the typed comparison could not tell right or wrong. The harness counts both as wrong, so they are not compared. They are reported, not tested.

**If both runs meet all four:** §18 is ready for the owner to accept. **If any is missed:** the cause is found, fixed and recorded here before anything else is read, and the run is repeated. A miss is a fault in the code, not a finding about the models.

## Description (not a test)

The audit's table per node: answers right and wrong under the sealed scores, and how each node did as a reviewer once its reviews became calibrated. The rates can be set beside the evaluation reports of the same recordings ([nocheck-agreement](nocheck-agreement.md), [nocheck-targeted](nocheck-targeted.md)), but they will differ: here each task runs once, under one draw, while the evaluation scores every node on every task.

## How to run

Actions tab, workflow **Replay a recording**, **Run workflow**, with `sealed_answers` on:

| Input | Run 1 | Run 2 |
|---|---|---|
| `kaggle_notebook` | `bowoprasetyo/notebook3d25191a82` | `bowoprasetyo/notebook63f0a7c380` |
| `recording` | `pool-cache-nocheckconfirm-pool6` | `pool-cache-nochecktargeted-pool6` |
| `set` | `nocheck-confirm` | `nocheck-targeted` |
| `pool` | `6` | `6` |
| `configurations` | empty | empty |

The run fails if the audit fails. The audit is at the top of the run's summary and in the artifact, `sealed/sealed.md` and `sealed/sealed.json`.

## Results

### First runs (2026-12-15): condition 4 missed, a fault in the code

Both runs were made on GitHub Actions from main at `00f0713` (runs 5 and 6 of **Replay a recording**). Two earlier runs that day (3 and 4) had `sealed_answers` off and both used the first recording. They ran no part of this test and are not counted.

| Run | Conditions 1–3 | Condition 4 | Answers scored | Agreeing with the harness | Not scored |
|---|---|---|---|---|---|
| 1, nocheck-confirm | met | **missed** | 398 | 398 | 1 with no answer, 1 undecided |
| 2, nocheck-targeted | met | **missed** | 397 | 397 | 3 with no answer |

**Cause.** A missing answer (the provider failed) fails its check even on a task without a check (`dgi.verification.check`: "no answer produced"). A failed check is definitive (`dgi.records.definitive`), so the synthesis had already counted those workflows: where the hypothesis was missing, the reviewer's review was calibrated (node-d in run 1; node-d and node-e in run 2, behind the `refuted` workflows). §18 instead treated a missing answer as unscored. The audit expected the syntheses to add nothing definitive, so the review records differed. The same disagreement had a second effect that the audit did not see: in those workflows the pair (a missing hypothesis, a scored derivation) was counted by neither, although a complete check would have counted it.

**Fix.** The sealed score now settles only what the synthesis left unsettled, and counts the pair from both together (ADR 0001 §18.2 item 4, corrected). The audit now rebuilds the whole review, contribution, pairing and co-failure records from the syntheses and the scores, and compares them, whole, with the ledger's, so a difference anywhere in them shows. A test reproduces the case with a node whose provider always fails (`tests/test_sealed_answers.py`, `test_a_missing_answer_is_settled_by_the_synthesis_and_its_pair_still_counts`); it fails on the code these runs used and passes with the fix.

Conditions 1–3 held in both runs: every one of the 400 workflows was scored, and all 795 scored answers agreed with the harness. Per the rule above, nothing else from these runs is read. Both runs are repeated with the fix.

### Repeated runs (2026-12-15): all four conditions met

Both runs were made on GitHub Actions from main at `40f4fce`, with the fix (runs 7 and 8 of **Replay a recording**, `sealed_answers` on).

| Run | 1. Ledger replays | 2. Every finished workflow scored | 3. No disagreement with the harness | 4. Records match | Answers scored | Agreeing | Not scored |
|---|---|---|---|---|---|---|---|
| 7, nocheck-confirm | met | met (200 of 200) | met | met | 398 | 398 | 1 with no answer (settled by the synthesis), 1 undecided |
| 8, nocheck-targeted | met | met (200 of 200) | met | met | 397 | 397 | 3 with no answer (settled by the synthesis) |

**§18 is ready for the owner to accept.** On both recordings, the sealed scores equal the evaluation harness's scores of the same signed answers, and the records hold exactly what the syntheses and the scores add.

#### Description (not a test)

Each task ran once, under one draw (configuration F), so these are small counts from one assignment. They are not a measure of the models.

Before the sealed scores, a task without a check calibrated no review: 1 in run 7 and 2 in run 8, all from missing answers. After them:

| Node | Model | Run 7, easy: right / wrong (sealed) | Run 7: reviews calibrated | Run 8, hard: right / wrong (sealed) | Run 8: reviews calibrated | Run 8: wrong hypotheses caught / missed |
|---|---|---|---|---|---|---|
| node-a | qwen2.5:7b | 71 / 0 | 29 | 31 / 41 | 31 | 10 / 9 |
| node-b | llama3.1:8b | 58 / 3 | 36 | 30 / 22 | 41 | 19 / 7 |
| node-c | gemma3:4b | 75 / 5 | 37 | 24 / 41 | 28 | 10 / 9 |
| node-d | phi4-mini | 44 / 5 | 37 | 24 / 48 | 28 | 5 / 16 |
| node-e | granite3.3:2b | 48 / 12 | 37 | 9 / 60 | 40 | 11 / 11 |
| node-f | olmo2:7b | 70 / 7 | 24 | 16 / 51 | 32 | 7 / 13 |

On the easy set almost every answer is right, so the records separate the nodes little. On the hard set they separate them as the evaluation reports did ([nocheck-targeted](nocheck-targeted.md)): qwen2.5:7b and llama3.1:8b strongest, granite3.3:2b weakest as a solver. That is what calibration on tasks without a check is for: eligibility on such a kind of task now has records to rest on.

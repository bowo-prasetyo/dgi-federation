# Sealed answers on real recordings

[ADR 0001 §18](../decisions/0001-task-scoped-role-assignment.md#18-amendment-5-sealed-answers-for-tasks-without-a-check) lets a hidden calibration set seal its reference answers. After the reveal, the nodes are scored on tasks without a check against those answers, and the result goes into their records. It is built and tested on the mock pool only. This page fixes, before the run, how it is tried on the real six-model recordings of the no-check tests, and what result lets §18 be accepted.

**Status: fixed, not run.** Written 2026-12-15, before either replay.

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
| 4. The records hold exactly what the scores add | per node: answers right and wrong, reviews calibrated and their outcomes, and pairs, recounted from the scores, equal what the ledger's records hold |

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

Not run yet.

# Acceptance policies on real recordings

[ADR 0003](../decisions/0003-status-and-acceptance.md) separates the status (the evidence) from acceptance (the requester's policy). It is built and tested on the mock pool. This page fixes, before the runs, how it is checked on real recordings. ADR 0003 is ready for the owner to accept if the checks hold.

**Status: fixed, not run.** Written 2026-12-15, before any of the runs.

## What runs

The replay workflow **Replay a recording**, on a CPU, with `acceptance_policy` set. Each run registers every workflow with that policy and writes the usual evaluation report, which has a new section, *Acceptance (ADR 0003)*. That section gives the candidates the policy did not accept, and what each named policy would have accepted from the same synthesis records.

| Run | Recording | Set | Pool | Policy | What it exercises |
|---|---|---|---|---|---|
| 1 | `pool-cache-nocheckconfirm-pool6`, notebook `notebook3d25191a82` | `nocheck-confirm` | 6 | strict | `agreed` on easy questions |
| 2 | `pool-cache-nochecktargeted-pool6`, notebook `notebook63f0a7c380` | `nocheck-targeted` | 6 | strict | `agreed` on hard questions |
| 3 | `pool-cache-partialeasierconfirm`, notebook `notebook502abb7864` | `partial-easier-confirm` | 5 | default | partial checks: the reference for run 4 |
| 4 | the same as run 3 | `partial-easier-confirm` | 5 | strict | partial checks, including refutations |

## The checks

ADR 0003 is a rule about what is done with the evidence, not a hypothesis about the models. These checks test the implementation on real records. Every run must meet all of them.

| Check | Expected |
|---|---|
| 1. The ledger replays | the report's ledger section says *Replay verified: True*. The registry rechecks every synthesis's acceptance against the registered policy, so a record that does not follow it stops the run |
| 2. The evidence does not change with the policy | the status counts equal those of the default run of the same recording: run 1 `agreed` 170, `disputed` 28, `inconclusive` 1, `refuted` 1; run 2 `agreed` 36, `disputed` 161, `inconclusive` 1, `refuted` 2 (both from runs 7 and 8, [sealed-answers](sealed-answers.md#repeated-runs-2026-12-15-all-four-conditions-met)); run 4 equal to run 3 |
| 3. The default row reproduces the default run | in the comparison table, the *default* row's accepted, right and wrong equal the federation's accepted answers in the default run: run 1 170, 169, 1; run 2 36, 29, 7; run 4 equal to run 3 |
| 4. The floor | *Accepted under the workflow's policy but not under the default*: 0 |
| 5. The ledger followed its policy | the answers the federation accepted, summed over statuses, equal the *strict* row's accepted (runs 1, 2, 4) or the *default* row's (run 3) |

**If every run meets all five:** ADR 0003 is ready for the owner to accept. **If any is missed:** the cause is found, fixed and recorded here before anything else is read, and the runs are repeated. A miss is a fault in the code, not a finding about the models.

## Description (not a test)

The trade-off each policy makes: in the comparison table, accepted, right, wrong, precision and coverage for `default` and `strict` on the same records. On the no-check sets, `strict` gives up the agreed answers whose reviewer verdict was not accept. On partial checks it gives up every answer that only a partial check supports. Neither is a recommendation: which policy a network recommends is open (ADR 0003 §6).

## How to run

Actions tab, workflow **Replay a recording**, **Run workflow**. Leave `configurations` empty and `sealed_answers` off:

| Input | Run 1 | Run 2 | Run 3 | Run 4 |
|---|---|---|---|---|
| `kaggle_notebook` | `bowoprasetyo/notebook3d25191a82` | `bowoprasetyo/notebook63f0a7c380` | `bowoprasetyo/notebook502abb7864` | `bowoprasetyo/notebook502abb7864` |
| `recording` | `pool-cache-nocheckconfirm-pool6` | `pool-cache-nochecktargeted-pool6` | `pool-cache-partialeasierconfirm` | `pool-cache-partialeasierconfirm` |
| `set` | `nocheck-confirm` | `nocheck-targeted` | `partial-easier-confirm` | `partial-easier-confirm` |
| `pool` | `6` | `6` | `5` | `5` |
| `acceptance_policy` | `strict` | `strict` | `default` | `strict` |

## Results

Not run yet.

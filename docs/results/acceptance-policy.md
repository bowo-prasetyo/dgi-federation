# Acceptance policies on real recordings

[ADR 0003](../decisions/0003-status-and-acceptance.md) separates the status (the evidence) from acceptance (the requester's policy). It is built and tested on the mock pool. This page fixes, before the runs, how it is checked on real recordings. ADR 0003 is ready for the owner to accept if the checks hold.

**Status: done. All four runs met all five checks, and the owner accepted ADR 0003 on this result (2026-12-15).** Written 2026-12-15, before any of the runs, and not changed since ([Results](#results)).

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

Runs 9 to 12 of **Replay a recording**, on GitHub Actions from main at `ac40587`, 2026-12-15.

| Check | Run 1: nocheck-confirm, strict | Run 2: nocheck-targeted, strict | Run 3: partial-easier-confirm, default | Run 4: partial-easier-confirm, strict |
|---|---|---|---|---|
| 1. Ledger replays | met | met | met | met |
| 2. Statuses unchanged | met: agreed 170, disputed 28, inconclusive 1, refuted 1 | met: agreed 36, disputed 161, inconclusive 1, refuted 2 | the reference: disputed 5, refuted 81, reproduced 26, supported 22 | met: equal to run 3 |
| 3. Default row reproduces the default run | met: 170 accepted, 169 right, 1 wrong | met: 36, 29, 7 | met: 67, 63, 4 (19 refuted, 26 reproduced, 22 supported) | met: 67, 63, 4, equal to run 3 |
| 4. Floor: accepted above the default | 0 | 0 | 0 | 0 |
| 5. Ledger accepted the policy's row | met: 170, strict row | met: 36, strict row | met: 67, default row | met: 0, strict row |

**ADR 0003 is ready for the owner to accept.** On real records, the policy changed what was accepted and nothing else: the draws, the statuses and the candidates were the same under both policies. No policy accepted anything the default did not.

### Description (not a test)

| Recording | Default: accepted (right / wrong), precision, coverage | Strict: accepted (right / wrong), precision, coverage |
|---|---|---|
| nocheck-confirm (200) | 170 (169 / 1), 99.4%, 85.0% | 170 (169 / 1), 99.4%, 85.0% |
| nocheck-targeted (200) | 36 (29 / 7), 80.6%, 18.0% | 36 (29 / 7), 80.6%, 18.0% |
| partial-easier-confirm (134) | 67 (63 / 4), 94.0%, 50.0% | 0 |

- **Without a check, strict changed nothing in these draws.** Every agreed answer had the reviewer's accept verdict. On nocheck-confirm the reviewer never said *unclear*. On nocheck-targeted it did 7 times, never on an agreed workflow. Over every possible triple the two rules differ only slightly (4,270 against 4,124 on the hard set, [nocheck-targeted](nocheck-targeted.md)). In one draw of 200 that difference was zero.
- **On partial checks, strict accepts nothing.** Every task of partial-easier-confirm has only a partial check, so every accepted answer came through the `partial_check` route. That covers `supported` and `reproduced`, and the derivation after a refutation. Strict turned down 67 candidates:
  - 19 derivations after a refutation, all right;
  - 26 `reproduced`: 25 right, 1 wrong;
  - 22 `supported`: 19 right, 3 wrong.

  It gave up 63 right answers to avoid 4 wrong ones.

This is the trade-off ADR 0003 makes explicit: a requester now chooses it, before the run and in the ledger, instead of it being built into what a status means. Which policy to recommend for which kind of task is open (ADR 0003 §6). These runs show that `strict` as defined is very cautious on partial checks. A requester who wants something between the two could use `partial_check: no_rejection`.

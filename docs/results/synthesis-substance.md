# The registry recomputes every synthesis: the check

[ADR 0006](../decisions/0006-synthesis-substance.md) makes the registry recompute every synthesis record from the contents its nodes signed, and refuse any record that does not follow from them. This page records the check ADR 0006 §6 fixed before it ran.

**Status: all three conditions met; ADR 0006 and its amendment accepted by the owner.** Run 2026-12-16.

## 1. The forgeries

`tests/test_synthesis_substance.py`, on `claude/synthesis-recompute`:

| Forgery | Result |
|---|---|
| A third solver signs a wrong answer; the record claims it agreed and accepts the answer (the case the owner found) | refused: `corroboration` does not follow from the signed contents |
| The record claims the nodes agreed on a different answer | refused |
| The record changes the review verdict | refused: `review` does not follow |
| The payload carries content the node did not sign | refused: the content is not the one its node signed |
| The payload omits the contents | refused: malformed |
| The honest record | accepted |
| A record built consistently on a forged check outcome | accepted by the registry (the remaining gap, ADR 0006 §3); running the checks again finds it |

**On the code before ADR 0006** (main at the time), the same forged third-solver record was accepted, and its answer (`1776`) recorded as accepted. The script is the first test above, run against main's code.

## 2. Real recordings give exactly the same results

Each recording replayed on main and on the branch, with the same inputs (GitHub Actions, *Replay a recording*):

| Recording | Inputs | main | branch |
|---|---|---|---|
| math-confirm3 (`notebook6c8599e024`) | A, F, H; 20 seeds; math-confirm warm-up; `default` | #29 | #31 |
| nocheck-targeted (`notebook63f0a7c380`) | F; 20 seeds; `high_stakes`; sealed answers | #30 | #32 |

Every table in the reports is identical between main and the branch: 157 rows for math-confirm3 (experiment, evaluation, reviews) and 153 for nocheck-targeted (experiment, evaluation, reviews, sealed answers, gating). The only differences in the logs are the new line on checks run again, temporary file names, process ids and artifact sizes (the payloads now carry the contents).

For example, the experiment's accuracy row reads the same in both: A 0.522, F 0.5428 (0.4465–0.5786), H 0.544 on math-confirm3; F 0.0873 (0.06–0.115) under `high_stakes` on nocheck-targeted, where `high_stakes` accepted 17 answers in the evaluation run, 16 right.

## 3. Every replay verifies, and the checks reproduce

| Where | Result |
|---|---|
| math-confirm3 evaluation (#31) | replay verified; checks run again on 159 workflows, 0 recorded outcomes differ |
| nocheck-targeted evaluation (#32) | replay verified; checks run again on 200 workflows, 0 differ |
| nocheck-targeted sealed-answer ledger, `dgi verify-ledger --tasks` (#32) | OK, 1,690 entries; checks run again on 200 workflows, 0 differ |

## What it means

- **The hole is closed.** A record has to follow from what the nodes signed, field by field. A third-solver agreement, an answer or a verdict can no longer be claimed; each is recomputed.
- **Nothing that was right before changed.** Every recorded result replays the same, because the registry runs the same synthesis code the workflow runs.
- **One gap remains, and it is visible.** Check outcomes are taken as recorded, because running a check needs the reference answer. Every evaluation now runs them again and reports any difference, and `verify-ledger --tasks` fails on one.

## Amendment 1

[ADR 0006 §7](../decisions/0006-synthesis-substance.md#7-amendment-1-a-third-solver-only-for-established-agreement): a third solver is drawn only when the registry itself establishes agreement, and for tasks without an objective check the registry works out the check outcomes. The check fixed in §7.4: **all three conditions met.** Run 2026-12-16.

### 1. The new rules

`tests/test_synthesis_substance.py`, on `claude/corroboration-prerequisite`:

| Attempt | Result |
|---|---|
| A forced draw on a workflow whose nodes all disagreed (the gap the owner found) | refused: the signed contents do not establish agreement; no node is charged |
| A draw with a derivation content the node did not sign | refused; the honest draw is then accepted |
| A draw missing the review content | refused; the honest draw is then accepted |
| A draw on a task with an objective check | refused: its answers cannot be `agreed` |
| A record built on a forged check outcome, for a task without a check | refused: `objective_checks` does not follow from the signed contents |

**On the code before the amendment** (main at the time), the forced draw was accepted. A missed deadline was then recorded against the node drawn (`node-c`), which was never asked to answer: its liveness record read `assigned 1, missed_deadline 1`.

### 2. Honest results are unchanged

| Recording | Inputs | main | branch |
|---|---|---|---|
| nocheck-targeted (`notebook63f0a7c380`) | F; 20 seeds; `high_stakes`; sealed answers | #33 | #35 |
| nocheck-confirm (`notebook3d25191a82`) | F; 20 seeds; `default` | #34 | #36 |

Every table is identical between main and the branch (153 rows for nocheck-targeted, 159 for nocheck-confirm) except the node table's runtime provenance id. That id covers the DGI source, so it changes with any code change. `high_stakes` still accepts 17 answers in the evaluation run, 16 right, and F's accuracy under it is 0.0873 (0.06–0.115).

### 3. Every replay verifies

| Where | Result |
|---|---|
| nocheck-targeted evaluation (#35) | replay verified; checks run again on 200 workflows, 0 differ |
| nocheck-targeted sealed-answer ledger, `dgi verify-ledger --tasks` (#35) | OK, 1,690 entries; checks run again on 200 workflows, 0 differ |
| nocheck-confirm evaluation (#36) | replay verified; checks run again on 200 workflows, 0 differ |


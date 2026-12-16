# Liveness: the check on a real recording

[ADR 0004](../decisions/0004-liveness.md) makes silence a liveness event: a withdrawal, a reply without an answer and a missed deadline each move the role on to the next node of the same draw, and none is checked, scored or counted as a wrong answer. This page records the check ADR 0004 §7 fixed before it ran.

**Status: all three conditions met; ADR 0004 accepted by the owner.** Run 2026-12-16.

## The check

A replay of math-confirm3 (Kaggle `notebook6c8599e024`, recorded at `3af47e7`), configurations A, F and H, 20 seeds, with the math-confirm records carried over (`notebookd3593730b2`): the same inputs as [rescue-pairs.md](rescue-pairs.md#stage-2-2026-12-15) stage 2, which ran on the code before ADR 0004. The recording holds real model failures: of all the reviews it recorded, 30 returned no verdict, and some answers are missing because a call failed.

| Condition, fixed before the run | Result | Met |
|---|---|---|
| 1. The replay completes and the ledger replay verifies | completed; replay verified | **yes** |
| 2. Every liveness event is `no_answer` | 26 events in the evaluation run, all `no_answer`. The experiment cannot produce the other two: the recording has no withdrawals, and replay serves every call | **yes** |
| 3. No configuration accepts more wrong answers than before ADR 0004 (0 each) | 0 for A, F and H | **yes** |

## Runs

| Run | Code | What it was |
|---|---|---|
| *Replay a recording* #16 | main `3af47e7` | stage 2 of configuration H: the code before ADR 0004 |
| #17 | `claude/liveness` | the first run of ADR 0004. It met all three conditions and showed a bug, fixed before #18 (below) |
| #18 | `claude/liveness` `554d6cf` | the run recorded here |
| #19 | `claude/liveness` | the evaluation alone, to see which constraints its weakened workflows broke |

## What changed (description, not a test)

| | A before | A after | F before | F after | H before | H after |
|---|---|---|---|---|---|---|
| Accuracy, mean (range) | 58.5% | 52.2% | 53.33% (45.9–59.7) | 54.28% (44.7–57.9) | 53.62% (46.5–59.7) | 54.40% (44.7–57.9) |
| Wrong but accepted | 0 | 0 | 0 | 0 | 0 | 0 |
| Workflows not run (insufficient participants) | 0 | 29 | 0 | 0 | 0 | 0 |
| Roles moved on without an answer, per seed | - | 29 | - | 13.5 (2–28) | - | 13.8 (2–28) |
| Workflows where the liveness gate left out a node, per seed | - | 0 | - | 23.85 (0–159) | - | 23.85 (0–159) |
| Too few eligible solvers, per seed | 0 | 0 | 0 | 0 | 0 | 0 |
| Reproduced, per seed | 41 | 41 | 38.8 | 43.85 | 39.15 | 44.15 |
| Seeds ahead / behind / tied against checked best-of-3 (56.6%) | - | - | 3 / 16 / 1 | 7 / 12 / 1 | 3 / 16 / 1 | 7 / 11 / 2 |

- **A model failure no longer counts as a wrong answer, and that is most of the change.** Before, a failed call was checked as a missing answer, failed, and counted against the node. Now the role moves on to the next node's recorded answer. F and H gain about one point, and reproduce about five more answers per seed.
- **Most failures were one node's.** node-c (gemma3:4b) lost most of its solving roles under F: 23.9 hypotheses and 15.9 derivations per seed, against 41.8 and 32.4 in stage 2. Many of its recorded calls stopped at about 44 seconds, which looks like the client's timeout rather than a wrong answer. Before ADR 0004 those timeouts made gemma3:4b look like a weaker solver. Now they count only in its liveness record, and in some seeds the gate leaves it out of the draw (up to all 159 workflows in one seed).
- **A loses 6 points, and that is by design.** A fixed assignment has no draw to move a role along, so the 29 workflows where one of its three nodes had no answer do not run. Before, A recorded a failed answer or an `unclear` review in those workflows and carried on.
- **The safety result holds.** No configuration accepted a wrong answer, before or after.
- **The federation is still behind checked best-of-3 on this set** in most seeds (12 of 20 for F), though less often than before (16 of 20).

## The bug run #17 found

In #17 the gate ran after F's eligibility. When it left out gemma3:4b, F still counted gemma3:4b towards its minimum of three operators, re-admitted no one, and the draw dropped the contributor threshold. That labelled up to 146 workflows per seed weaker, 16.85 on average. #18 applies the gate first, so F re-admits from the nodes the gate lets through: 0 such workflows. `tests/test_liveness.py` holds a test that fails on the old order.

## Weakened workflows in the evaluation run

The evaluation run (F, without records carried over) ran 12 of 159 workflows weaker, where the code before ADR 0004 ran none. Run #19 shows which constraints they broke: `contributor_eligible` in 11, `reviewer_eligible` in 1. When a role moves on, the silent node's operator is out of the workflow. In a pool of five, where F already keeps weaker solvers out, the next node in the draw is then sometimes one F keeps out. The workflow runs, says so, and its status is capped (ADR 0001 §4.5). The record shows this; it does not hide it.

## Not tested here

- **Missed deadlines and withdrawals in a live run.** Both are covered by tests (`tests/test_liveness.py`, `tests/test_role_assignment.py`). No recording can show them, since replay serves every call.
- **The deadline's default.** Workflows without `deadline` keep the grant's expiry (ADR 0004 §6).

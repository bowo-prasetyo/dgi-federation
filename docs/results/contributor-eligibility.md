# Contributor eligibility: configuration E

[ADR 0001 §14](../decisions/0001-task-scoped-role-assignment.md#14-amendment-1-contributor-eligibility) (Amendment 1, proposed) keeps weak solvers out of the hypothesis and derivation roles. The draw stays random, without fixed roles. This page records how configuration E, which implements it, is tested, and with what result. Results are added when they are in; earlier entries are not changed.

## What E does

E is configuration D plus one rule. A node may be drawn for hypothesis or derivation on a kind of task only if its contribution record for that kind meets a threshold. The record pools hypotheses and derivations, and counts only answers whose objective check was definitive: failed, or passed a complete check.

| Parameter | Value | Meaning |
|---|---|---|
| `contributor_min_contributions` | 20 | definitive answers needed before the threshold applies; until then a node is a newcomer, eligible for default workflows only |
| `contributor_min_right_permille` | 300 | at least 30% of them passed |
| `contributor_min_operators` | 3 | if fewer operators have an eligible node, the threshold is not applied (`contributor_pool`) and the workflow is labelled weaker |

These values were set in the amendment before any run of E, **knowing the models' accuracies on math-confirm**. Records build up during each run, as for D, so early workflows treat every node as a newcomer.

Implemented in `dgi.selection` (`contributor_eligible`, `contributor_pool_met`). The mode is `eligible_contributors`. `dgi experiment` runs E by default, next to A–D, and adds three things to its report:
- a seed-by-seed comparison of E with D;
- how many workflows had too few eligible solvers;
- how many solving roles each node held in each configuration.

## Stage 1: exploratory replay on math-confirm

The replay uses the reviews-only math-confirm recording (`dgi-mathconfirm-reviews.zip`, recorded from `61541fe`) with A–E and 20 seeds, run on a CPU (see [the Kaggle page](../kaggle/real-pool-experiment.md#replaying-a-recording-no-gpu)). The thresholds were chosen knowing these answers, so this stage can only show whether E is worth confirming. It cannot confirm it.

### Result

Recorded 2026-12-09 from `3e3938c` (the merge that added E), on a CPU, with no model calls. Exploratory: the thresholds were set knowing these answers.

**E was more accurate than D in all 20 seeds, but was still behind checked best-of-3 in 16 of them.** Applied to these answers, stage 2's rule would pass part (a) and fail part (b), which allows at most 10.

| | A (fixed) | D (eligible) | E (eligible_contributors) | Checked best-of-3 |
|---|---|---|---|---|
| Accuracy, mean (range over seeds) | 64.7% | 52.0% (49.3–54.7) | 55.7% (51.7–64.2) | 58.2% |
| Abstained | 71 | 96.5 | 89.2 | 84 |
| Wrong but accepted | 0 | 0 | 0 | 0 |
| Reproduced | 58 | 38.6 (31–48) | 21.9 (3–48) | - |
| Too few eligible solvers (threshold not applied) | - | - | 62.7 (0–152) | - |
| Seeds ahead / behind / tied against checked best-of-3 | ahead (p = 0.0023) | 0 / 20 / 0 | 4 / 16 / 0 | - |

E against D, seed by seed: accuracy better in **20**, worse in 0. Reproduced better in 3, worse in 17.

Solving roles, as hypotheses / derivations (mean over seeds):

| Node | Model | D | E |
|---|---|---|---|
| node-a | qwen2.5:7b | 49.3 / 46.6 | 64.3 / 61.8 |
| node-b | llama3.1:8b | 54.5 / 56.5 | 47.8 / 51.3 |
| node-c | gemma3:4b | 42.6 / 38.4 | 43.1 / 37.5 |
| node-d | phi4-mini | 0.5 / 1.0 | 18.3 / 21.0 |
| node-e | granite3.3:2b | 54.2 / 58.6 | 27.6 / 29.6 |

What the numbers show:
- **The threshold moved solving roles from granite to qwen and phi.** Granite still solved about half as often as under D, because the threshold only applies after 20 checked answers and stops applying whenever the pool is short.
- **The minimum pool was short often**, in 63 of 201 workflows on average and up to 152 in one seed. Those workflows ran without the threshold and labelled weaker, so they could not be `reproduced`. This is the main reason `reproduced` fell from 38.6 to 21.9. phi4-mini solved only when the preference for an independent derivation could not be met, and its lineage keeps a pair with it below `reproduced` as well.
- **The spread across seeds is wide** (accuracy 51.7–64.2%; short pool 0–152), so the outcome depends heavily on the order in which records build up.

Likely causes. These are not checked: the report does not give per-node records over time.
- **Thresholds sit close to the models' accuracy.** llama3.1:8b (32%) and gemma3:4b (37%) are near 30%. Over 20–40 answers, chance alone can put them below 30%. Two of them below the line, with granite, leaves only two eligible operators, which is short of 3.
- **math-confirm is ordered by category,** in blocks of antiderivative, roots, derivative, definite integral, limit and expansion. Roots and definite integrals are the hardest. Records built during those blocks understate every model, so nodes fall below the threshold together.
- **A node below the threshold stops building a record,** so it stays out until a short pool brings it back.

Not tested here, and per §14.4 not to be tuned on these answers: other values, a record per category, or a threshold relative to the pool. Any of them would be a new configuration with its own confirmation on new tasks.

## Stage 2: confirmation on new tasks

Fixed now, before stage 1's result is known, and not changed afterwards.

- **Tasks:** a new task set from the same generator as math-confirm with a new seed, sharing no prompt with math-60, math-60b or math-confirm. It is recorded once on Kaggle with the current prompts.
- **Analysis:** `dgi experiment` with configurations A–E, 20 seeds, on that recording, with the values above.
- **E is kept** if both hold:
  - (a) E's accuracy is above D's, seed by seed on the same beacon values, in at least 15 of the 20 seeds (*E vs D, seed by seed*, Accuracy, Better ≥ 15);
  - (b) E is behind checked best-of-3 in at most 10 of its 20 seeds (*Against checked best-of-3*, E's "Seeds ahead / behind / tied", behind ≤ 10).
- Otherwise E is **not kept**, and the reasons are recorded.
- **No retuning.** If stage 1 suggests other values, they become a new configuration with its own confirmation on new tasks.

### Result

*Not run yet.*

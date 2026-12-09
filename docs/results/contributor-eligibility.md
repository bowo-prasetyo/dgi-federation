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

*Not run yet.*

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

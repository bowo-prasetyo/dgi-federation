# F's own independence cost, with every lineage declared

With records carried over, configuration F established 112.1 of 201 hypothesis/derivation pairs as independent per seed, against D's 201. It reproduced 25.8 answers against D's 34.6 ([results](contributor-eligibility.md#result)). That run attributed part of the gap to phi4-mini: its lineage was declared *partial*, so it was never independent of anything, and F gave it many solving roles because it solved well. ADR 0001 §14.8.6 item 3 asked how much of the cost belongs to F itself.

Since 2026-12-14 every node in the pool configs declares its lineage from its model card, including phi4-mini ([ADR 0001 §14.8.6](../decisions/0001-task-scoped-role-assignment.md#1486-open-questions), item 3). This page fixes, before the run, what replaying the same recordings under the new declarations is expected to show and how it is read.

**Status: done.** Fixed before the run and not changed since. **The check held:** every configuration established all 201 pairs as independent in every seed, so F's own independence cost on this pool is zero, as derived ([Results](#results)).

## What follows from the declarations alone

The five nodes have five different operators, five different model families and five different base models, and every lineage is declared. No card names a synthetic-data teacher, so none is shared. By the independence gate (`dgi.diversity.independence`, spec §4.7), **every pair of different nodes is established as independent.**

Every draw gives the hypothesis and the derivation to two different nodes (a structural constraint, never weakened), and here each operator runs exactly one node. C, D, E and F also require different operators (ADR 0001 §4.4), and A's fixed pair is qwen2.5:7b and gemma3:4b. So in this pool **every workflow's pair is established as independent, under every configuration, A to F.** F narrows the solving pool to the stronger solvers, but any two of them are still independent. F's own independence cost on this pool is **zero by construction**, and the gap measured before came entirely from phi4-mini's label.

This needs no run. The replay checks it, which tests the implementation, not the models.

## The check, fixed now

On the replay described below:

| Check | Expected |
|---|---|
| *Hypothesis/derivation pairs established independent* for B, C, D, E and F | 201 in every seed: mean 201, range 201–201 |
| *Hypothesis/derivation pairs established independent* for A (qwen2.5:7b and gemma3:4b, fixed) | 201 |
| *Hypothesis/derivation pairs under one operator*, every configuration | 0 |

If any of these is lower, it is a fault in the declarations or the gate. It is found and fixed before anything else on this page is read, and the fix and its cause are recorded here.

## Description (not a test)

Reported as they come out, compared with the run under the old declaration (`8801f57`):

- **Reproduced** per seed for A–F. With every pair independent, an answer that passes the check and is matched by the derivation is reproduced rather than supported. The count should rise for configurations that gave phi4-mini solving roles (E, F).
- **Accuracy** of each configuration, and F against D and against checked best-of-3, seed by seed. phi4-mini can now be drawn as an independent derivation, and the draw prefers one (ADR 0001 §13 item 2), so solving roles shift. Whether F's accuracy changes, and in which direction, is not predicted.
- **Solving roles per node**, to see where phi4-mini's roles moved.

F's adoption rule (ADR 0001 §14.7.5) is **not applied again**: these are the same tasks and answers it was confirmed on. Its two figures are reported for comparison only.

## How to run it

On GitHub Actions, with no GPU and no Kaggle notebook to set up: **Actions → Replay a recording → Run workflow**, with

| Input | Value |
|---|---|
| `kaggle_notebook` | `bowoprasetyo/notebook9f164174c8` (the math-confirm2 recording) |
| `recording` | `pool-cache-mathconfirm2` |
| `set` | `math-confirm2` |
| `pool` | `5` |
| `configurations` | `A,B,C,D,E,F` |
| `code_execution` | off |
| `warm_up_notebook` | `bowoprasetyo/notebookd3593730b2` (the math-confirm reviews-only recording) |
| `warm_up` | `math-confirm:pool-cache-mathconfirm-reviews` |
| `ref` | `main` |

It needs the repository secrets `KAGGLE_USERNAME` and `KAGGLE_KEY`. The reports are in the run's summary and in its artifact `replay-pool-cache-mathconfirm2`.

## Results

**Run:** GitHub Actions, *Replay a recording* run #1, at commit `9d18431`, 1 h 27 min on a CPU, no model calls. Measured: the math-confirm2 recording (`notebook9f164174c8`); warm-up: the math-confirm reviews-only recording (`notebookd3593730b2`). Configurations A–F, 20 seeds.

### The check

| Check | Expected | Result |
|---|---|---|
| Pairs established independent, B–F | 201 in every seed | **201 in every seed**, for B, C, D, E and F |
| Pairs established independent, A | 201 | **201** |
| Pairs under one operator, every configuration | 0 | **0** |

**Held.** The independence cost F showed before (112.1 pairs against D's 201) came entirely from phi4-mini's *partial* label. On this pool F has none of its own.

### Description (not a test)

Measured tasks only (math-confirm2, 201 tasks), records carried over. "Before" is the run under the old declaration ([results](contributor-eligibility.md#result), `8801f57`).

| | A | D | E | F |
|---|---|---|---|---|
| Accuracy, mean (range), now | 59.2% | 46.1% (41.8–48.8) | 54.0% (46.8–59.7) | **54.6% (47.8–59.2)** |
| Accuracy, before | 59.2% | 45.5% | 55.0% | 56.5% |
| Reproduced per seed, now | 51 | 38.3 | 48.5 | **52.4** |
| Reproduced per seed, before | 51 | 34.6 | 28.5 | 25.8 |
| Excluded solvers re-admitted (F), now / before | - | - | - | 91.7 / 117.6 |
| Seeds ahead / behind / tied against checked best-of-3, now | ahead (10 to 1) | 0 / 20 / 0 | 9 / 11 / 0 | **11 / 8 / 1** |
| The same, before | ahead (10 to 1) | 0 / 20 / 0 | 14 / 6 / 0 | 15 / 4 / 1 |

- **Reproduced doubled under F**, from 25.8 to 52.4 per seed, now above D (38.3) and level with A (51). With every pair independent, an answer that passes the check and is matched by the derivation counts as reproduced. Before, phi4-mini's answers could not.
- **Solving roles moved to phi4-mini.** Under F it now takes 68.6 hypotheses and 76.0 derivations per seed, against 36.8 and 52.1 before. qwen2.5:7b takes fewer (60.7 / 57.9, against 79.7 / 70.2). The draw prefers an independent derivation, and phi4-mini now counts as one.
- **F's accuracy fell a little**, from 56.5% to 54.6% on average, and it is behind checked best-of-3 in 8 seeds instead of 4. F was still more accurate than D in all 20 seeds. The ranges overlap, so the fall is not shown to be real; it follows the shift of roles from qwen2.5:7b to phi4-mini, the weaker solver of the two.
- **F's adoption rule is not applied again** (as fixed above). For comparison only: its two figures here are 20 of 20 seeds ahead of D (needs 15) and 8 behind checked best-of-3 (allows 10).
- **B and C are now identical** in every seed: with every pair independent, C's independence constraints no longer exclude anything.
- **No configuration accepted a wrong answer**, in any seed.

### What it means

- **F does not cost independence on this pool.** Its default-workflow cost, accepted in ADR 0001 §14.8.2 item 3, was a property of the old declaration, not of F.
- **That is a property of this pool.** Five nodes from five families under five operators make every pair independent. In a pool with two nodes of one family or operator, F's narrowing could still pair them less often or more often than D; that is untested.
- **The declarations matter more than the rule.** Changing one lineage label doubled F's reproduced count and moved about 56 of its 402 solving roles per seed to phi4-mini. The declarations are taken from model cards and not verified (spec §4.4); a declaration that is wrong changes outcomes as much.

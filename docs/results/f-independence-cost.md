# F's own independence cost, with every lineage declared

With records carried over, configuration F established 112.1 of 201 hypothesis/derivation pairs as independent per seed, against D's 201. It reproduced 25.8 answers against D's 34.6 ([results](contributor-eligibility.md#result)). That run attributed part of the gap to phi4-mini: its lineage was declared *partial*, so it was never independent of anything, and F gave it many solving roles because it solved well. ADR 0001 §14.8.6 item 3 asked how much of the cost belongs to F itself.

Since 2026-12-14 every node in the pool configs declares its lineage from its model card, including phi4-mini ([ADR 0001 §14.8.6](../decisions/0001-task-scoped-role-assignment.md#1486-open-questions), item 3). This page fixes, before the run, what replaying the same recordings under the new declarations is expected to show and how it is read.

**Status: fixed, not run yet.** It is not changed once the replay exists.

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

Not run yet.

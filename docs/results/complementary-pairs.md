# Configuration G: avoiding pairs whose errors are correlated

[ADR 0001 §16](../decisions/0001-task-scoped-role-assignment.md#16-amendment-3-pairs-whose-errors-are-correlated-configuration-g) proposes configuration G: F, plus a preference in the draw against a hypothesis and derivation pair whose past answers failed together more often than chance (an exact one-sided test at 5%, after at least 20 shared workflows). This page fixes, before any run of G, how it is tested and what follows.

**Status: done. G is not pursued in Phase 1.** Fixed before any run and not changed since. Stage 1 did not meet its first condition: G's accuracy was above F's in 4 seeds and below in 7 ([Results](#results)). Stage 2 is not run.

## Stage 1: exploratory replay

- **Tasks and answers:** math-confirm2 (201 tasks, `pool-cache-mathconfirm2`), with records carried over from the math-confirm reviews-only recording, as in the [F independence-cost replay](f-independence-cost.md#how-to-run-it). Five-model pool, every lineage declared.
- **Configurations:** F and G, 20 seeds each, the same beacon values.
- **Why only exploratory:** these are the tasks F was confirmed on, and G's design was chosen knowing that A beat F on them. A result here can suggest G is worth a confirmation; it cannot confirm it.
- **G is worth confirming** if both hold:
  - G's accuracy is above F's, seed by seed, in more seeds than it is below (*F vs G, seed by seed*, Accuracy: Better > Worse), **and**
  - G's mean accuracy is above F's.
- Otherwise G is **not pursued** in Phase 1, and the reasons are recorded here. Other values would be another configuration, with its own test.

Reported as description: how often the drawn pair was one the test had set aside (*correlated pairs* in the role assignments), the rescue rate, the error correlation between hypothesis and derivation, reproduced, and G against checked best-of-3 and A.

## Stage 2: confirmation (only if stage 1 says so)

On a **new** set of maths tasks from the same generator with a new seed, recorded once on Kaggle (about 4.5 hours on a T4), with the math-confirm records carried over as in stage 1. Written into this page, with the set's name and seed, before it is recorded. Fixed now:

- **G is kept** if (a) G's accuracy is above F's, seed by seed, in at least 15 of 20 seeds, **and** (b) G is behind checked best-of-3 in at most 10 of its 20 seeds. These are the criteria F met against D (ADR 0001 §14.7.5), with G in F's place and F in D's.
- Otherwise G is **not kept.** No retuning between the stages.
- If kept, adopting G as the default is a separate decision for the owner, like F's (ADR 0001 §14.8).

## How to run stage 1

On GitHub Actions: **Actions → Replay a recording → Run workflow**, with

| Input | Value |
|---|---|
| `kaggle_notebook` | `bowoprasetyo/notebook9f164174c8` |
| `recording` | `pool-cache-mathconfirm2` |
| `set` | `math-confirm2` |
| `pool` | `5` |
| `configurations` | `F,G` |
| `code_execution` | off |
| `warm_up_notebook` | `bowoprasetyo/notebookd3593730b2` |
| `warm_up` | `math-confirm:pool-cache-mathconfirm-reviews` |
| `ref` | `main` |

## Results

**Run:** GitHub Actions, *Replay a recording* run #2, at commit `4b59521`, 23 minutes on a CPU, no model calls. Measured: math-confirm2 (`notebook9f164174c8`); warm-up: math-confirm reviews-only (`notebookd3593730b2`). Configurations F and G, 20 seeds, the same beacon values.

### The decision

| Condition, fixed before the run | Result | Met |
|---|---|---|
| G's accuracy above F's in more seeds than below | above in 4, below in 7, equal in 9 | **no** |
| G's mean accuracy above F's | 54.65% against 54.63% | yes, by 0.02 points |

**G is not pursued in Phase 1.** The first condition fails, so stage 2 is not recorded. Other values for the test would be another configuration with its own test.

### Description (not a test)

| | F | G |
|---|---|---|
| Accuracy, mean (range) | 54.63% (47.8–59.2) | 54.65% (47.8–58.7) |
| Wrong but accepted | 0 | 0 |
| Reproduced per seed | 52.4 | 52.0 |
| Rescue rate (derivation right when hypothesis wrong) | 0.237 | 0.238 |
| Error correlation, hypothesis vs derivation (phi) | 0.406 | 0.400 |
| Excluded solvers re-admitted | 91.7 | 117.3 |
| Seeds ahead / behind / tied against checked best-of-3 | 11 / 8 / 1 | 10 / 8 / 2 |

- **G changed almost nothing.** Accuracy, rescue rate and error correlation are the same to within noise, and the solving roles per node moved by at most a few per seed. The preference either rarely found a pair to set aside or set aside pairs that made no difference. The experiment report does not count how often the test fired (each role assignment records `correlated_pairs`, but the report does not total them), so which of the two it was is not shown.
- **F's figures are identical to the previous run** ([F independence cost](f-independence-cost.md#results)), as they should be: the same code path, recordings and seeds.
- **G re-admitted more excluded solvers** (117.3 against 91.7 per seed). Drawing different pairs changes which nodes win and lose against each other, so F's exclusions fall differently.
- **No configuration accepted a wrong answer.**

### What it means

- **Avoiding correlated pairs does not recover A's gain on this pool.** A's advantage comes from one particular pair that rescues often, not from avoiding pairs that fail together. G was built to keep the draw unpredictable, and it cannot seek out a pair without ranking pairs, which ADR 0001 rules out.
- **The question stays open in a narrower form.** Whether the draw can prefer rescuing pairs without a ranking, or whether a fixed pair's gain is simply the price of unpredictability, is left for a later phase.

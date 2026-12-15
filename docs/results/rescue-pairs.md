# Configuration H: derivation partners that rescue

[ADR 0001 §19](../decisions/0001-task-scoped-role-assignment.md#19-amendment-6-derivation-partners-that-rescue-configuration-h) proposes configuration H. H is F plus a preference in the draw against a derivation partner whose records show it rescues the drawn hypothesis node worse than that node's other partners do: a one-sided exact test at 5%, after at least 5 of the hypothesis node's failures alongside it. This page fixes, before any run of H, how it is tested and how the result is read.

**Status: not kept.** Stage 1 met both its conditions; stage 2, the confirmation, met neither. Written 2026-12-15, after the ceiling analysis (ADR 0001 §19.3) and before any run of H, and not changed since except to name stage 2's set before it is recorded, as stage 2 requires ([Results](#results)).

## What the ceiling analysis expects

On math-confirm2, with the partner chosen by H's rule learned on math-confirm, a pair drawn with a uniform hypothesis node is right on 53.1% of tasks. The uniform choice gives 48.1%, and the best possible choice of partner 58.2%. H's rule mostly sets aside the weakest partners, which F's eligibility rule already sets aside. **The expected result is that H changes little against F (54.6%).** The test checks that expectation; it was not designed to confirm a gain.

## Stage 1: exploratory replay

- **Tasks and answers:** math-confirm2 (201 tasks, `pool-cache-mathconfirm2`), with records carried over from the math-confirm reviews-only recording, as for F's independence-cost replay and G's stage 1. Five-model pool, every lineage declared.
- **Configurations:** A, F and H, 20 seeds each, the same beacon values. A is included so the gap H is meant to close is measured in the same run.
- **Why only exploratory:** these are the tasks F was confirmed on. H's design, and the ceiling analysis behind it, were made knowing how A and F did on them. A result here can suggest H is worth a confirmation; it cannot confirm it.
- **H is worth confirming** if both hold:
  - H's accuracy is above F's, seed by seed, in more seeds than it is below (*F vs H, seed by seed*, Accuracy: Better > Worse), **and**
  - H's mean accuracy is above F's.

  These are the conditions G had to meet (complementary-pairs.md, stage 1).
- Otherwise H is **not pursued** in Phase 1, and the reasons are recorded here. Other values would be another configuration, with its own test.

Reported as description (not tested):
- how often H's preference applied (*Workflows where the pair test set aside a partner of the drawn hypothesis node*, a new measure in the experiment report);
- the rescue rate;
- the error correlation between hypothesis and derivation;
- reproduced;
- H against checked best-of-3 and against A.

## Stage 2: confirmation (only if stage 1 says so)

On a **new** set of maths tasks from the same generator with a new seed, recorded once on Kaggle, with the math-confirm records carried over as in stage 1. The set's name and seed are written into this page before it is recorded. Fixed now:

- **The set: `benchmarks/math-confirm3.jsonl`**, 159 tasks (53 easy, 53 medium, 53 hard), seed **20261215**: `python benchmarks/generate_math.py --seed 20261215 --scale 4/3 --exclude` each of math-120, math-60, math-60b, hard-60, math-confirm, math-confirm2 and phase1-smoke, `--id-prefix h --wider --extra`. It shares no prompt and no task id with any other set, and `tests/test_math_benchmark.py` checks that the generator reproduces it. It is smaller than math-confirm2 (201) because, with math-confirm2 excluded, the generator runs out of medium *limit* tasks at a larger scale. 159 is the largest it can make.
- **The run:** A, F and H, 20 seeds, warm-up math-confirm reviews-only, as in stage 1.

- **H is kept** if both hold:
  - (a) H's accuracy is above F's, seed by seed, in at least 15 of 20 seeds, **and**
  - (b) H is behind checked best-of-3 in at most 10 of its 20 seeds.

  These are the criteria F met against D (ADR 0001 §14.7.5), with H in F's place and F in D's.
- Otherwise H is **not kept.** No retuning between the stages.
- If kept, adopting H as the default is a separate decision for the owner, like F's (ADR 0001 §14.8).

## How to run stage 1

On GitHub Actions: **Actions → Replay a recording → Run workflow**, with

| Input | Value |
|---|---|
| `kaggle_notebook` | `bowoprasetyo/notebook9f164174c8` |
| `recording` | `pool-cache-mathconfirm2` |
| `set` | `math-confirm2` |
| `pool` | `5` |
| `configurations` | `A,F,H` |
| `warm_up_notebook` | `bowoprasetyo/notebookd3593730b2` |
| `warm_up` | `math-confirm:pool-cache-mathconfirm-reviews` |
| `ref` | `main` |

Leave the other inputs at their defaults. It takes about an hour and a half on a CPU: run 1, with six configurations, took 87 minutes.

## How to run stage 2

1. **Record on Kaggle**, with the [recording cell](../kaggle/real-pool-experiment.md#the-cell) in a new notebook. Set `SET = "math-confirm3"` and `POOL = 5`, and keep the other settings as for math-confirm2, with the weights checked. About 4,300 calls, roughly 3.5 hours on a T4. The output is `pool-cache-mathconfirm3`.
2. **Replay on GitHub Actions** (**Replay a recording**) with `kaggle_notebook` set to that notebook, `recording` `pool-cache-mathconfirm3`, `set` `math-confirm3`, `pool` `5`, `configurations` `A,F,H`, and the same warm-up inputs as stage 1.

## Results

### Stage 1 (2026-12-15)

**Run:** GitHub Actions, *Replay a recording* run #15, from main at `9341e4a`, 27 minutes on a CPU, no model calls. Measured: math-confirm2 (`notebook9f164174c8`). Warm-up: math-confirm reviews-only (`notebookd3593730b2`). Configurations A, F and H, 20 seeds, the same beacon values.

| Condition, fixed before the run | Result | Met |
|---|---|---|
| H's accuracy above F's in more seeds than below | above in 7, below in 1, equal in 12 | **yes** |
| H's mean accuracy above F's | 55.02% against 54.63% | **yes** |

**H is worth confirming.** Stage 2 runs on math-confirm3, as fixed above.

#### Description (not a test)

| | A | F | H |
|---|---|---|---|
| Accuracy, mean (range) | 59.2% | 54.63% (47.8–59.2) | 55.02% (48.3–59.2) |
| Wrong but accepted | 0 | 0 | 0 |
| Workflows where the pair test set aside a partner of the hypothesis node, per seed | - | 0 | 41.2 (0–123) |
| Rescue rate | 0.109 | 0.237 | 0.243 |
| Error correlation (phi) | 0.389 | 0.406 | 0.402 |
| Reproduced per seed | 51 | 52.4 | 52.65 |
| Excluded solvers re-admitted, per seed | 0 | 91.65 | 98.65 |
| Seeds ahead / behind / tied against checked best-of-3 | one run: ahead (10 against 1) | 11 / 8 / 1 | 13 / 7 / 0 |
| qwen2.5:7b as hypothesis / derivation, per seed | 201 / 0 | 60.65 / 57.85 | 61.75 / 61.45 |

- **The gain is small, as the ceiling analysis expected, and in the expected direction.** +0.39 points is less than one task per seed. H and F tied in 12 of 20 seeds. A two-sided sign test on 7 against 1 gives p = 0.07. Stage 1 only screens: it ran on the tasks H was designed knowing.
- **Unlike G, the preference acted.** It set aside a partner of the drawn hypothesis node in 41 workflows per seed on average. That moved a few derivation roles toward qwen2.5:7b, the strongest rescuer (61.5 against 57.9 per seed), and raised the rescue rate slightly.
- **A's gap stays.** A is at 59.2%, still above every seed's mean. Its advantage is mostly its fixed hypothesis node (§19.3).
- **A risk for stage 2, stated before it runs.** Stage 2 keeps H only if it beats F in at least 15 of 20 seeds, the criterion F met against D. Here H tied F in 12. If ties are as common on math-confirm3, H cannot reach 15 even without losing a seed. The criterion is not changed: there is no retuning between stages.

### Stage 2 (2026-12-15)

**Run:** GitHub Actions, *Replay a recording* run #16, from main at `3af47e7`, 28 minutes on a CPU, no model calls. Measured: math-confirm3 (`notebook6c8599e024`, recorded at `3af47e7`, 4,293 calls, complete). Warm-up: math-confirm reviews-only (`notebookd3593730b2`). Configurations A, F and H, 20 seeds, the same beacon values.

| Condition, fixed before the run | Result | Met |
|---|---|---|
| (a) H's accuracy above F's in at least 15 of 20 seeds | above in 4, below in 0, equal in 16 | **no** |
| (b) H behind checked best-of-3 in at most 10 of 20 seeds | behind in 16, ahead in 3, tied in 1 | **no** |

**H is not kept.** As fixed above, there is no retuning, and F stays the default. The `rescue_pairs` mode stays in the code as an option that is not recommended.

#### Description (not a test)

| | A | F | H |
|---|---|---|---|
| Accuracy, mean (range) | 58.5% | 53.33% (45.9–59.7) | 53.62% (46.5–59.7) |
| Wrong but accepted | 0 | 0 | 0 |
| Workflows where the pair test set aside a partner of the hypothesis node, per seed | - | 0 | 24.45 (0–91) |
| Rescue rate | 0.070 | 0.228 | 0.230 |
| Error correlation (phi) | 0.434 | 0.391 | 0.391 |
| Reproduced per seed | 41 | 38.8 | 39.15 |
| Excluded solvers re-admitted, per seed | 0 | 71.15 | 73.05 |
| Seeds ahead / behind / tied against checked best-of-3 (56.6%) | one run: ahead (5 against 2) | 3 / 16 / 1 | 3 / 16 / 1 |
| qwen2.5:7b as hypothesis / derivation, per seed | 159 / 0 | 49.2 / 43.45 | 49.5 / 45.6 |

- **Stage 1's direction held, its size did not matter.** H was never less accurate than F, but it was more accurate in only 4 seeds, and +0.29 points is less than half a task per seed. The tie risk stated after stage 1 is what happened: with 16 ties, (a) could not be met.
- **The preference acted less than in stage 1.** It set aside a partner of the drawn hypothesis node in 24 workflows per seed (41 in stage 1), and moved about two derivation roles per seed toward qwen2.5:7b. The rescue rate barely moved.
- **This is what the ceiling analysis expected.** On this pool rescue mostly tracks a partner's strength, which F already uses (§19.3). A preference for rescuers has little left to add.
- **Condition (b) fails for F too.** F is behind checked best-of-3 in 16 of 20 seeds here, against 8 of 20 on math-confirm2. On math-confirm3 the federation as a whole is behind the single-model baseline with a check; H does not change that.
- **The warm-up matters.** The Kaggle notebook's own experiment, without records carried over, gave F 48.7% on the same recording; with the math-confirm records it is 53.3%. Both stages used the warm-up, as fixed.

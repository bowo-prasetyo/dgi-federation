# Configuration H: derivation partners that rescue

[ADR 0001 §19](../decisions/0001-task-scoped-role-assignment.md#19-amendment-6-derivation-partners-that-rescue-configuration-h) proposes configuration H. H is F plus a preference in the draw against a derivation partner whose records show it rescues the drawn hypothesis node worse than that node's other partners do: a one-sided exact test at 5%, after at least 5 of the hypothesis node's failures alongside it. This page fixes, before any run of H, how it is tested and how the result is read.

**Status: fixed, not run.** Written 2026-12-15, after the ceiling analysis (ADR 0001 §19.3) and before any run of H.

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

## Results

Not run yet.

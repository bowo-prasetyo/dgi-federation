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

*Not run as planned.* E's stage 1 did not meet the bar for its stage 2. The cold run on math-confirm2 (see [F with records carried over](#f-with-records-carried-over-warm-start)) includes E, and E's rule above is applied to it there, as a description only.

## Configuration F: paired records (revision 1)

[ADR 0001 §14.7](../decisions/0001-task-scoped-role-assignment.md#147-revision-1-paired-records-configuration-f) revises the rule after stage 1. E above is not changed or retuned; F is a new configuration, tested in the same two stages, and the entries above stand as written.

### What F does

F is D plus this rule for hypothesis and derivation:

- **Paired record:** per node and kind of task, the workflows where both answers got a definitive check, and among them the ones the node *won* (right while its co-solver was wrong) and *lost* (the reverse). The comparison is on the same task, so a block of hard tasks does not count against anyone.
- **Exclusion on evidence:** with at least 10 won-or-lost pairs, a node is excluded when an exact one-sided sign test gives p ≤ 5%. There is no fixed share to cross by chance. Below 10 it is a newcomer.
- **Minimum pool by re-admission:** if fewer than 3 operators are left, the excluded nodes with the weakest evidence against them come back first, until there are 3. Such a workflow is not labelled weaker, and the report counts it under *Excluded solvers re-admitted*. Only if that cannot reach 3 (or in a `strict` workflow) does the workflow fall back to `contributor_pool`, as in E.

| Parameter | Value |
|---|---|
| `contributor_paired_min_discordant` | 10 |
| `contributor_paired_max_p_permille` | 50 |
| `contributor_min_operators` | 3 (shared with E) |

These values were set before any run of F, **knowing the models' accuracies on math-confirm and E's stage-1 result**. Implemented in `dgi.selection` (`paired_record`, `sign_test_p`, `paired_excluded`, `paired_eligible`) and `dgi.records` (`pairing`). The mode is `paired_contributors`. `dgi experiment` runs F by default, next to A–E, and compares it with D and with E seed by seed.

### F stage 1: exploratory replay on math-confirm

The same recording and cell as E's stage 1, with `CONFIGURATIONS = "A,B,C,D,E,F"` ([Kaggle page](../kaggle/real-pool-experiment.md#replaying-a-recording-no-gpu)). D and E are run again with the current code. Since [the self-contradiction rule](reviewer-prompt.md#follow-up-the-self-contradiction-rule) the recorded review verdicts differ, so reviewer eligibility, and with it D's and E's numbers, may differ from the table above. F is compared with the D and E of the same run.

What would make F worth confirming, fixed now, before the replay: F's accuracy above D's in at least 15 of 20 seeds **and** behind checked best-of-3 in at most 10 of 20, the stage-2 rule applied to these answers. That is a reason to spend GPU time on stage 2, not a result.

#### Result

Recorded 2026-12-09 from `288956c` (the merge that added F), on a CPU, with no model calls (Kaggle notebook `notebookb22267f70b`). Exploratory: the values were set knowing these answers.

**F was more accurate than D in 19 of 20 seeds, but was behind checked best-of-3 in 13 of them.** Part (a) of the rule above is met and part (b), which allows at most 10, is not. By the rule fixed before the replay, this is **no reason to spend GPU time on stage 2 for F as configured**.

| | A (fixed) | D (eligible) | E (eligible_contributors) | F (paired_contributors) | Checked best-of-3 |
|---|---|---|---|---|---|
| Accuracy, mean (range over seeds) | 64.7% | 51.9% (45.3–55.2) | 55.7% (49.3–63.2) | 56.4% (49.3–63.2) | 58.2% |
| Abstained | 71 | 96.6 | 89.1 | 87.6 | 84 |
| Wrong but accepted | 0 | 0 | 0 | 0 | 0 |
| Reproduced | 58 | 39.6 (34–48) | 24.7 (2–51) | 34.2 (11–51) | - |
| Run without the contributor rule (`contributor_pool`) | - | - | 54.7 (3–107) | 0 | - |
| Excluded solvers re-admitted | - | - | - | 8.1 (0–64) | - |
| Seeds ahead / behind / tied against checked best-of-3 | ahead (p = 0.0023) | 0 / 20 / 0 | 5 / 14 / 1 | 7 / 13 / 0 | - |
| Seeds ahead / behind / tied against single answer | ahead (p < 0.001) | 0 / 20 / 0 | 6 / 13 / 1 | 10 / 9 / 1 | - |

Seed by seed:
- **F vs D:** accuracy better in **19**, worse in 1. Reproduced better in 9, worse in 11.
- **F vs E:** accuracy better in 9, worse in 8, equal in 3. Reproduced better in **16**, worse in 3.

Solving roles, as hypotheses / derivations (mean over seeds):

| Node | Model | D | E | F |
|---|---|---|---|---|
| node-a | qwen2.5:7b | 46.7 / 43.3 | 62.2 / 60.1 | 64.8 / 58.5 |
| node-b | llama3.1:8b | 52.5 / 57.6 | 45.3 / 47.9 | 41.0 / 50.7 |
| node-c | gemma3:4b | 49.5 / 41.8 | 52.2 / 44.2 | 64.0 / 54.0 |
| node-d | phi4-mini | 0 / 0 | 17.0 / 22.2 | 16.3 / 23.2 |
| node-e | granite3.3:2b | 52.3 / 58.5 | 24.4 / 26.7 | 14.9 / 14.8 |

D and E were run again in this replay. They differ slightly from E's stage 1 above (D 52.0% then, 51.9% now), because the [self-contradiction rule](reviewer-prompt.md#follow-up-the-self-contradiction-rule) changed the recorded review verdicts, and with them reviewer eligibility. F is compared with the D and E of this run, as fixed above.

What the numbers show:
- **The short-pool fallback is gone.** No F workflow ran without the rule, against 54.7 per seed for E. Re-admission was needed in 8.1 workflows on average.
- **`reproduced` mostly recovered.** F reached 34.2 per seed against E's 24.7, close to D's 39.6, and was ahead of E in 16 of 20 seeds.
- **granite3.3:2b solved least under F:** about 15 hypotheses and 15 derivations per seed, against 24 / 27 under E and 52 / 58 under D. qwen2.5:7b and gemma3:4b took most of the solving roles.
- **Accuracy barely moved from E.** F was ahead of E in 9 seeds and behind in 8, so the two are not distinguished on accuracy. Against qwen2.5:7b's single answer F was ahead in 10 seeds and behind in 9, the first configuration that was not mostly behind. Against checked best-of-3 it was still mostly behind.

Likely causes. These are not checked: the report does not give per-node records over time.
- **Learning takes a large share of the run.** A node is judged only after 10 tasks where exactly one of the two answers was right, which takes roughly 25 of its own answers. With five nodes, that is about the first third of a 201-task run, during which every node solves as freely as under D. Each seed starts with empty records.
- **A draw does not always give qwen2.5:7b the hypothesis.** Even with granite3.3:2b mostly out, the draw spreads the solving roles over four models. Checked best-of-3 always uses the strongest model, three times.

Not tested here, and not to be tuned on these answers: other values, or starting the run with records carried over from an earlier one. Either would be a new test, fixed before it runs.

### F stage 2: confirmation on new tasks

Fixed now, before F's stage 1 is known, and not changed afterwards. The rule is E's, applied to F:

- **Tasks:** a new task set as described for E's stage 2, recorded once on Kaggle with the current prompts. If E is also tested on it, both results are reported, each against its own rule, and the report says that two configurations were tested on the same tasks.
- **Analysis:** `dgi experiment` with configurations A–F, 20 seeds, on that recording, with the values above.
- **F is kept** if both hold:
  - (a) F's accuracy is above D's, seed by seed, in at least 15 of the 20 seeds (*F vs D, seed by seed*, Accuracy, Better ≥ 15);
  - (b) F is behind checked best-of-3 in at most 10 of its 20 seeds (*Against checked best-of-3*, F's "Seeds ahead / behind / tied", behind ≤ 10).
- Otherwise F is **not kept**, and the reasons are recorded.
- **No retuning.**

#### Result

*Not run.* F's stage 1 did not meet the bar for spending GPU time on it (see above).

## F with records carried over (warm start)

F's stage 1 suggested that learning from empty records takes about a third of the run. A running federation does not start empty. This test lets the records start from earlier work ([ADR 0001 §14.7.6](../decisions/0001-task-scoped-role-assignment.md#1476-records-carried-over)). F's rule and values are unchanged.

Fixed 2026-12-09, before the new tasks are recorded, and not changed afterwards.

- **Measured tasks:** `benchmarks/math-confirm2.jsonl`, 201 new tasks (67 per level, the same categories and counts as math-confirm). Same generator, new seed 20261209, sharing no prompt with any other set in `benchmarks/`. The pools were too small for a fresh set of this size, so 29 new templates were added (`--extra`) for the medium antiderivative, hard derivative, medium and hard definite integral, and hard limit tasks. Recorded once on Kaggle with the current prompts (`dgi-mathconfirm2.zip`).
- **Warm-up tasks:** math-confirm, served from the reviews-only recording (`pool-cache-mathconfirm-reviews`, notebook `notebookd3593730b2`). Every run first works through all 201 under the same configuration and seed, unmeasured.
- **Analysis:** `dgi experiment --tasks benchmarks/math-confirm2.jsonl --warm-up-tasks benchmarks/math-confirm.jsonl`, configurations A–F, 20 seeds, replayed from the two recordings ([Kaggle page](../kaggle/real-pool-experiment.md#replaying-a-recording-no-gpu)). The baselines use the measured tasks only.
- **F is kept with records carried over** if both hold, the criteria of §14.7.5:
  - (a) F's accuracy is above D's, seed by seed, in at least 15 of the 20 seeds (*F vs D, seed by seed*, Accuracy, Better ≥ 15);
  - (b) F is behind checked best-of-3 in at most 10 of its 20 seeds (*Against checked best-of-3*, F's "Seeds ahead / behind / tied", behind ≤ 10).
- Otherwise F is **not kept**, and the reasons are recorded.
- **This is the only confirmation.** E with warm-up, A–D, and the cold run that the recording cell makes on math-confirm2 anyway are reported as description. E's and F's stage-2 rules are applied to the cold run and their outcomes listed, but neither is read as a confirmation: several tests on the same tasks would need a stricter bar.
- **No retuning.** Other values, another warm-up or a record per category would each be a new test on new tasks.

What a pass would and would not show:
- It would show that F, given the records a working federation has, beats D and is not mostly behind checked best-of-3 on tasks it was not designed on.
- It would not show how long a new federation takes to get there. The cold run describes that.
- The warm-up records come from math-confirm, the tasks F's values were chosen knowing. That is allowed: those tasks only build records, and nothing is measured on them.

### Result

Recorded 2026-12-09. **F is kept with records carried over: both parts of the rule are met.**

- **Recording:** math-confirm2, recorded once on Kaggle (notebook `notebook9f164174c8`, output `dgi-mathconfirm2.zip`). That run also made the cold experiment below. Its prompts and settings match the warm-up recording: the replay checks this and would have stopped otherwise.
- **Warm replay:** from `8801f57`, on a CPU with no model calls (notebook `notebookf11a266207`). The math-confirm reviews-only recording was the warm-up.

| Rule (fixed before the run) | Needed | F, records carried over |
|---|---|---|
| (a) F more accurate than D, seed by seed | at least 15 of 20 | **20 of 20** |
| (b) F behind checked best-of-3 | at most 10 of 20 | **4 of 20** (ahead in 15, tied in 1) |

Measured tasks only (math-confirm2, 201 tasks). Checked best-of-3 of qwen2.5:7b: 54.7%; its single answer: 54.2%.

| | A (fixed) | D (eligible) | E, warm | F, warm | F, cold |
|---|---|---|---|---|---|
| Accuracy, mean (range over seeds) | 59.2% | 45.5% (35.8–51.2) | 55.0% (45.3–59.7) | **56.5% (49.3–59.7)** | 50.2% (41.3–58.7) |
| Abstained | 82 | 109.5 | 90.4 | 87.4 | 100.2 |
| Wrong but accepted | 0 | 0 | 0 | 0 | 0 |
| Reproduced | 51 | 34.6 | 28.5 (0–51) | 25.8 (0–53) | 24.6 (8–44) |
| Hypothesis/derivation pairs established independent | 201 | 201 | 141.4 (0–201) | 112.1 (0–201) | 143.6 (84–201) |
| Run without the contributor rule (`contributor_pool`) | - | - | 21.9 (0–122) | 0 | 0 |
| Excluded solvers re-admitted | - | - | - | 117.6 (0–201) | 32.0 (0–100) |
| Seeds ahead / behind / tied against checked best-of-3 | ahead (10 to 1, p = 0.012) | 0 / 20 / 0 | 14 / 6 / 0 | **15 / 4 / 1** | 3 / 17 / 0 |
| Seeds ahead / behind / tied against single answer | ahead (10 to 0, p = 0.002) | 0 / 20 / 0 | 14 / 6 / 0 | 16 / 4 / 0 | 3 / 17 / 0 |

"D", "A" and the warm columns come from the warm replay; A runs the same with or without the warm-up, since the fixed roles use no records. F vs E with records carried over: accuracy better in 11 seeds, worse in 4, equal in 5.

Solving roles with records carried over, as hypotheses / derivations (mean over seeds):

| Node | Model | D | E, warm | F, warm |
|---|---|---|---|---|
| node-a | qwen2.5:7b | 45.3 / 41.8 | 72.6 / 70.4 | 79.7 / 70.2 |
| node-b | llama3.1:8b | 54.5 / 59.7 | 35.0 / 37.6 | 20.3 / 22.8 |
| node-c | gemma3:4b | 47.4 / 44.7 | 57.9 / 57.5 | 59.4 / 51.8 |
| node-d | phi4-mini | 0 / 0 | 29.8 / 29.8 | 36.8 / 52.1 |
| node-e | granite3.3:2b | 53.9 / 55.0 | 5.7 / 5.8 | 4.9 / 4.2 |

**The cold run** (no warm-up, made by the recording cell) is description only, as fixed above. The stage-2 rules applied to it:
- E: more accurate than D in 14 of 20 seeds (needs 15), behind checked best-of-3 in 19 (allows 10). Neither part is met.
- F: more accurate than D in 20 of 20 seeds, but behind checked best-of-3 in 17. Part (b) is not met.

So F with empty records fails on new tasks just as in its exploratory replay, and passes with records carried over. The difference between the two runs is the warm-up.

What it shows, and what it does not:
- **Warm records are what made the difference.** The rule and values are the same in both runs. F's accuracy rose from 50.2% to 56.5% on average, and seeds behind checked best-of-3 fell from 17 to 4.
- **F is still below A.** The fixed assignment (59.2%) is above F's mean and level with F's best seed. F matches or beats checked best-of-3 in most seeds, but it does not reach what fixed roles chosen by hand reach on this pool.
- **E with records carried over would also have met the rule** (20 of 20 against D, behind in 6). Only F was set as the confirmation, so E's result is description only, and F and E are not clearly distinguished (F ahead in 11 seeds, behind in 4).
- **The minimum pool held only by re-admission.** After the warm-up, F excluded nodes so often that 117.6 of 201 workflows per seed, and in some seeds all of them, needed an excluded node back to keep three operators. granite3.3:2b solved almost nothing (about 5 hypotheses and 4 derivations per seed), and llama3.1:8b much less than under D.
- **Fewer answers were reproduced.** Reproduced fell to 25.8 per seed, against 34.6 for D. phi4-mini's lineage is declared only `partial` in the pool config, so it is never established as independent of another node (C gives it no solving roles for that reason). F gives phi4-mini more solving roles because it solves well, so its answers count as `supported`, not `reproduced`. In the seeds with 0 independent pairs, every workflow had phi4-mini as one of the two solvers.
- **No answer was accepted wrongly,** in any configuration or seed.
- **One pool, one benchmark.** Five small models on generated maths tasks, with operator independence declared only. Whether the same holds for other pools or kinds of task is not tested.

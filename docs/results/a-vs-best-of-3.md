# Fixed roles (A) against one model's checked best-of-3

Does a second model, from another family, add correct answers that the same model's extra tries do not? This page records the question, each run that tested it, and the confirmation run that has been fixed in advance. Each run's result is added here when it is in, and earlier entries are not changed.

## The comparison

- **Configuration A** (ADR 0001 §9.1, fixed roles): `node-a` (qwen2.5:7b) proposes the hypothesis, `node-c` (gemma3:4b) derives an answer independently, and `node-b` (llama3.1:8b) reviews. The objective check decides; in Phase 1 the review never changes the status.
- **Checked best-of-3**: `node-a` alone. It takes the first of up to three answers that passes the same objective check, and abstains otherwise.
- **Test:** task by task, on the same recorded answers. Only tasks where exactly one side is right count; abstaining counts as not right. p is the exact two-sided sign test on those tasks. In the report it is the A row of *Against checked best-of-3* in `experiment.md` (`dgi experiment`, from #15).

Both sides start from the same first qwen answer, so they can differ only on tasks where that answer is wrong.

## Runs so far

All runs used the five-model pool of `configs/colab-pool.example.toml` on a Kaggle T4, recorded once with `dgi record` and replayed. Nothing was changed between the runs: not the prompts, the inference settings or the models.

| Run | Tasks | Status | A accuracy | Best-of-3 accuracy | Only A right | Only best-of-3 right | p | Verdict |
|---|---|---|---|---|---|---|---|---|
| 1 | math-60 | exploratory | 66.7% | 58.3% | 5 | 0 | 0.0625 | suggested the comparison |
| 2 | math-60b | confirmation, fixed in advance | 71.7% | 63.3% | 5 | 0 | 0.0625 | **not confirmed** |

- **Run 1 (math-60).** The comparison was chosen after seeing these results, so this run can only suggest it. Only A was right on `antiderivative-011`, `roots-009`, `roots-011`, `derivative-013` and `expansion-006`.
- **Run 2 (math-60b, the 60 math-120 tasks that math-60 left out).** The rule, fixed before the run, was: confirmed if A is ahead with p < 0.05. A was ahead by 5 to 0, so p = 0.0625 and the result is **not confirmed**. Only A was right on `roots-002`, `roots-006`, `roots-018`, `derivative-018` and `expansion-005`.
- **Why run 2 could not succeed.** With 5 differing tasks, even 5 to 0 gives p = 0.0625; at least 6 are needed. Run 1 had shown about 5 differing tasks per 60, so run 2 had almost no chance of confirming, whatever the truth. This should have been worked out before the run; run 3 is sized for it.

**What the two runs suggest, without settling it.** The direction repeated: over 120 tasks A was right on 10 that best-of-3 missed, and never the reverse. Pooled, that would be p ≈ 0.002, but pooling was not fixed in advance and half of it is the data that chose the comparison, so it is not evidence of the confirmatory kind. In both runs qwen's extra samples added almost nothing: they rescued 1 of 26 and 0 of 22 wrong first answers. In A, gemma's derivation was right on 23.1% and 22.7% of the tasks where qwen's hypothesis was wrong.

## Run 3: the confirmation, fixed before the run

Written and merged before the run starts. The result is added below once it is in, and the rule is not changed afterwards.

- **Tasks:** `benchmarks/math-confirm.jsonl`, 201 new tasks (67 easy, 67 medium, 67 hard). It was generated with another seed (`benchmarks/generate_math.py --seed 20261208 --scale 5/3 --id-prefix c --wider --exclude benchmarks/math-120.jsonl --exclude benchmarks/hard-60.jsonl`) and shares no prompt or task id with math-120 or hard-60. A test checks this.
- **Pool and settings:** unchanged from runs 1 and 2. Same config, prompts, inference settings and models, recorded with `dgi record` on Kaggle and replayed.
- **The one test:** configuration A against `node-a`'s checked best-of-3, as above: the exact two-sided sign test on the tasks where exactly one side is right.
- **Decision:** **confirmed** if A is right on more of those tasks than best-of-3, with p < 0.05. Anything else is **not confirmed**: A behind, a tie, p ≥ 0.05, or a recording that is not complete.
- **Power.** Runs 1 and 2 had about 5 differing tasks per 60, so about 17 are expected here. With 17, A needs at least 13. If A really wins 90% of differing tasks, the test confirms with about 98% probability; at 80%, about 76%; at 70%, about 39%.
- **Not part of the test:** everything else in the reports, including A against the single answer, configurations B–D, accuracy by difficulty, reviewer behaviour, and any pooling with runs 1 and 2. Those stay exploratory.

### Result

*To be added after the run.*

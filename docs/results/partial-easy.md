# Partial checks the pool can reach

On hard-60's partial-check track the pool was right on none of 20 tasks, so it could show nothing about checks that let a wrong answer through ([partial-checks.md](partial-checks.md#results)). That run also showed where the federation's wrong answers came from: every one came through `refuted`. In that case the hypothesis fails the check, and the derivation's answer is accepted because it passes. On a partial check, passing is not proof either.

This page fixes, before any recording, a test on easier tasks with the same two partial checks, in two runs: an exploratory one, and a confirmation whose size the exploratory run sets by a rule fixed here. It asks two questions:

1. **Does the federation let fewer wrong answers through a partial check than a single model's checked best-of-3?**
2. **Should `refuted` stop accepting the derivation's answer when the check is partial?**

**Status: proposed.** It is fixed when this page is merged, before any recording, with the owner's approval. It is not changed once a recording exists.

## The tasks and the pool

- **Tasks:** made by `benchmarks/generate_partial.py`, half of each kind:

  | Kind | Check | What passes but is wrong | Builders |
  |---|---|---|---|
  | "the smallest positive integer n such that …" | `integer_condition`: the condition, not that n is the smallest | a larger n that also satisfies the condition | common multiple of two numbers, two remainders, triangular number divisible by m, square root modulo a prime |
  | "all real roots of …" | `sympy_roots` with `complete = false`: each listed value is a root, not that none is missing | a list with a root left out | three integer roots, biquadratic (±p, ±q), two roots and a complex pair, a double root |

  The numbers and polynomials are aimed at the level of math-confirm, where these models were right about half the time. Every task is validated when it is generated: the reference passes the check and the scoring, every distractor is wrong, and at least one distractor passes the check. No prompt repeats within a set, between the two sets, or from hard-60.
  - **Exploratory set:** `benchmarks/partial-explore.jsonl`, 100 tasks, seed 20261213.
  - **Confirmation set:** `benchmarks/partial-confirm.jsonl`, seed 20261214, generated only after the exploratory run, with the size fixed below (`--set confirm --tasks N`).
- **Pool:** `configs/colab-pool.example.toml`, the five models of the maths runs, unchanged, with the weights checked at recording time.
- **Where it runs:** entirely on Kaggle. There is no code to run, so no sandbox is needed.

## What is measured

From the evaluation of each run (`eval/report.md`). "The federation" is the evaluation's federation arm: the pool as configured, with configuration F in one draw of roles, as in every earlier evaluation.

1. **Difficulty:** how many of node-a's first answers are right (the *single* arm).
2. **Wrong answers accepted** by checked best-of-3 and by the federation.
3. **Wrong answers accepted, task by task:** the tasks where only the federation accepted a wrong answer, and those where only checked best-of-3 did (*Wrong answers accepted, task by task*, new in this change), with the exact two-sided sign test.
4. **The `refuted` path:** answers accepted with status `refuted`, and how many were right (*Accepted answers by status*). Every task here has a partial check, so this is exactly the path question 2 is about.
5. **Accuracy** of single, checked best-of-3 and the federation.

## What follows from the exploratory run

Read in this order. *d* is the share of tasks on which exactly one of the federation and checked best-of-3 accepted a wrong answer. *r* is the number of `refuted` acceptances per task.

| The exploratory run shows | What follows |
|---|---|
| Fewer than 25 of node-a's 100 first answers right | The set is beyond the pool. **One** easier set may be written and fixed on a new page. If that is also beyond the pool, this question is left open in Phase 1. |
| Otherwise | The confirmation is sized by the rule below and run. |

**The size of the confirmation set**, fixed now:

- **For question 1:** if checked best-of-3 accepted at least 3 wrong answers and *d* > 0, the set needs ⌈12 / *d*⌉ tasks, aiming at about 12 discordant tasks. Otherwise question 1 is not asked in the confirmation, because the check was not fooled often enough to matter.
- **For question 2:** if *r* > 0, the set needs ⌈10 / *r*⌉ tasks, aiming at about 10 `refuted` acceptances. Otherwise question 2 is not asked.
- **The set** has the larger of the two sizes, rounded up to an even number, with at least 100 and at most 400 tasks. A question whose own size would exceed 400 is not asked. If neither question is asked, there is no confirmation.

## The confirmation, fixed now

On `partial-confirm`, recorded and evaluated as the exploratory set was:

- **Question 1 is confirmed** if the federation accepted a wrong answer on fewer tasks than checked best-of-3, the exact two-sided sign test on the discordant tasks gives p < 0.05, **and** the federation was right on at least 80% as many tasks as checked best-of-3. The last condition prevents a confirmation won by abstaining.
- **Question 2:** the precision of the answers accepted through `refuted`, if there are at least 10:

  | Precision of `refuted` acceptances | What follows |
  |---|---|
  | below 80% (the floor fixed for `agreed`, [nocheck-agreement.md](nocheck-agreement.md)) | **Reopened:** a new decision proposes that, when the check is partial, `refuted` accepts nothing. It is written and tested on its own; this page does not change synthesis. |
  | 80% or more | The rule stays. |
  | fewer than 10 acceptances | Inconclusive. The rule stays and the count is reported. |

- **One run** of each set. No task is replaced and nothing is run again on a subset. Everything else in the reports is description.

## Why these choices

- **The same partial checks as hard-60, easier numbers.** The checks are what is being tested, so they are not changed; only the difficulty is.
- **The federation as the evaluation runs it.** That is the pool as configured. Configuration A's figures are not broken down per task in the reports, so A is not used here.
- **A floor on right answers for question 1,** because a federation that abstains on everything accepts no wrong answers.
- **80% for question 2,** the floor already fixed for `agreed`: an answer accepted without a complete check should be right at least that often.
- **The sizing rule in advance,** so that the exploratory run sets the size and nothing else.

## How to run it

1. **Explore**, on a Kaggle GPU: the [recording cell](../kaggle/real-pool-experiment.md#the-cell) with `SET = "partial-explore"`, `POOL = 5` and `CHECK_WEIGHTS = True`. It has 100 tasks, about 2,700 calls. The output is `dgi-partialexplore.zip`, and the evaluation report is printed at the end of the log.
2. **Size the confirmation** by the rule above from the exploratory report, and generate it: `python benchmarks/generate_partial.py --set confirm --tasks N > benchmarks/partial-confirm.jsonl`. Commit that file before the recording.
3. **Confirm**, on a Kaggle GPU, with `SET = "partial-confirm"`. The output is `dgi-partialconfirm.zip`.

## Results

Not recorded yet.

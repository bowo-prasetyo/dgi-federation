# Partial checks the pool can reach: the easier set

[partial-easy.md](partial-easy.md) fixed a test of partial checks on tasks meant to be within the pool's reach. Its exploratory set was not: node-a's first answers were right on 24 of 100, one short of the 25 it required ([results](partial-easy.md#results)). Its rule allows **one** easier set, fixed on a new page. This is that page, and that set is the last attempt: if it is also beyond the pool, both questions stay open in Phase 1.

The questions are unchanged:

1. **Does the federation let fewer wrong answers through a partial check than a single model's checked best-of-3?**
2. **Should `refuted` stop accepting the derivation's answer when the check is partial?**

**Status: done.** Fixed before any recording, with the owner's approval, and not changed since. The exploratory set was within the pool (51 of 100), and the 134-task confirmation answered both questions ([Results](#confirmation-partial-easier-confirm)): **question 1 is not confirmed** (the federation let fewer wrong answers through, 1 task against 6, but p = 0.125), and **`refuted` stays as it is** (19 of 20 right, 95%).

## What changes, and what does not

Only the tasks, and the largest confirmation set (below). The checks, the validation, the pool, what is measured, the decision rules and the confirmation are those of [partial-easy.md](partial-easy.md), and are not repeated here except where they differ.

## The tasks

Made by `benchmarks/generate_partial.py --set easier`, half of each kind, with the same two partial checks:

| Kind | Builder | On the first set | Here | The trap: passes the check but is wrong |
|---|---|---|---|---|
| smallest n | common multiple | 10 of 13 right | kept, numbers 4–24 (were 4–30) | the product of the two numbers |
| smallest n | two remainders | 0 of 13 | moduli 2, 3, 4, 5, 7 (were up to 9) | the answer plus the product of the moduli |
| smallest n | n² divisible by m | new, replaces triangular numbers (0 of 12) | m from 8 to 150, not square-free | m itself |
| smallest n | k·n divisible by m | new, replaces square roots modulo a prime (0 of 12) | k 2–20, m 6–60 | m itself |
| real roots | three integer roots | 6 of 13 | kept, roots −5 to 5 (were −6 to 6) | one root left out |
| real roots | a double root | 7 of 12 | kept, roots −5 to 5 | one root left out |
| real roots | (x² − p²)(x − c) | new, replaces biquadratics (1 of 13) | p 1–7, c −7 to 7 | −p left out |
| real roots | (x² − p²)(x² + c) | new, replaces two roots and a complex pair (0 of 12) | p, c 1–9 | −p left out |

- The three kinds the pool solved most often are kept, with smaller numbers. The other five are replaced by easier forms that keep the trap the test is about: a larger n that also satisfies the condition, or a root left out, often the negative one.
- Every task is validated as before: the reference passes the check and the scoring, every distractor is wrong, and at least one distractor passes the check.
- No prompt repeats within a set, from hard-60, or from partial-explore. The confirmation set also shares no prompt with this set.
- **Exploratory set:** `benchmarks/partial-easier.jsonl`, 100 tasks, seed 20261215: 12 or 13 of each builder.
- **Confirmation set:** `benchmarks/partial-easier-confirm.jsonl`, seed 20261216, generated only after the exploratory run, with the size fixed below (`--set easier-confirm --tasks N`).

## What follows from the exploratory run

The same table and sizing rule as [partial-easy.md](partial-easy.md#what-follows-from-the-exploratory-run), with two differences:

| The exploratory run shows | What follows |
|---|---|
| Fewer than 25 of node-a's 100 first answers right | The set is beyond the pool. **No further set is written.** Both questions stay open in Phase 1, and the results page says so. |
| Otherwise | The confirmation is sized by the rule of partial-easy.md and run. |

- **At most 200 tasks** in the confirmation, not 400. The easier builders have fewer distinct tasks: 200 is what they can make without repeating a prompt. A question whose own size would exceed 200 is not asked. On the first set the rule gave 64 and 77 tasks, both rounded up to the minimum of 100, so this limit is not expected to bind.

## The confirmation

Exactly as in [partial-easy.md](partial-easy.md#the-confirmation-fixed-now): question 1 is confirmed if the federation accepted a wrong answer on fewer tasks than checked best-of-3, p < 0.05 on the discordant tasks, and the federation was right on at least 80% as many tasks. Question 2 reopens `refuted` if fewer than 80% of at least 10 `refuted` acceptances are right. One run of each set; nothing is replaced or run again on a subset.

## Why these choices

- **Keep what the pool solved, replace what it did not.** The first set showed which kinds were within reach. Making all eight kinds easier, rather than dropping five, keeps both kinds of trap in every set.
- **The same trap in each new builder.** The test is about checks that let a wrong answer through, so each builder has a plausible wrong answer that passes: m itself for the divisibility questions, the positive root alone for the polynomials. On the first set, checked best-of-3 was fooled most by exactly that: 12 of 13 biquadratics, by giving only the positive roots.
- **One more set, then stop.** Chosen before the first set was recorded, so that difficulty cannot be tuned until a result appears.

## How to run it

1. **Explore**, on a Kaggle GPU: the [recording cell](../kaggle/real-pool-experiment.md#the-cell) with `SET = "partial-easier"`, `POOL = 5` and `CHECK_WEIGHTS = True`. It has 100 tasks, about 2,700 calls, and took about 2 hours 50 minutes on partial-explore. The output is `dgi-partialeasier.zip`, and the evaluation report is printed at the end of the log.
2. **Size the confirmation** by the rule, and generate it: `python benchmarks/generate_partial.py --set easier-confirm --tasks N > benchmarks/partial-easier-confirm.jsonl`. Commit that file before the recording.
3. **Confirm**, on a Kaggle GPU, with `SET = "partial-easier-confirm"`. The output is `dgi-partialeasierconfirm.zip`.

## Results

### Exploratory run (`partial-easier`)

**Recording:** Kaggle notebook `notebookecc6dadf6e`, T4, at commit `c030f91`, 2,700 of 2,700 calls, with the weights checked. The evaluation and the reviews were run in the same notebook.

**The decision.** node-a's first answers were right on **51 of 100**, at least 25, so the set is within the pool and the confirmation is sized by the rule of [partial-easy.md](partial-easy.md#what-follows-from-the-exploratory-run):

| | From the run | Size |
|---|---|---|
| Question 1 | checked best-of-3 accepted 10 wrong answers (at least 3), and on 9 tasks exactly one of it and the federation accepted a wrong answer: *d* = 0.09 | ⌈12 / 0.09⌉ = 134 |
| Question 2 | 21 answers accepted through `refuted`: *r* = 0.21 | ⌈10 / 0.21⌉ = 48 |
| The set | the larger, even, between 100 and 200 | **134** |

Both questions are asked. The confirmation set is `benchmarks/partial-easier-confirm.jsonl`, 134 tasks (`--set easier-confirm --tasks 134`, seed 20261216), committed before its recording. It shares no prompt with this set, partial-explore or hard-60.

### Description (not part of the test)

| Arm | Right | Wrong but accepted | Abstained |
|---|---|---|---|
| single (node-a's first answer) | 51 | 49 | 0 |
| checked best-of-3 | 55 | 10 | 35 |
| federation | 47 | 11 | 42 |

- **Wrong answers accepted, task by task:** only the federation on 5 tasks, only checked best-of-3 on 4 (p = 1.0). With so few discordant tasks the exploratory run says nothing either way; that is what the confirmation's size is for.
- **Right answers:** checked best-of-3 55, the federation 47: the federation was right on 85% as many tasks, above the 80% floor question 1 requires. Only the federation right on 8 tasks, only checked best-of-3 on 16 (p = 0.15).
- **Accepted by status:** `refuted` 21, of which 15 right (71%); `supported` 23, 19 right (83%); `reproduced` 14, 13 right (93%). The `refuted` figure is below the 80% floor of question 2, on fewer acceptances than the confirmation aims at; it is description here, not the answer.
- **By kind,** node-a's first answer right: common multiple 12 of 13, k·n divisible by m 10 of 12, three integer roots 7 of 13, double root 6 of 13, (x² − p²)(x − c) 6 of 12, two remainders 4 of 13, (x² − p²)(x² + c) 3 of 12, n² divisible by m 3 of 12. Every kind was solved at least sometimes.
- **A second model rescued more than a second sample:** on the tasks the hypothesis node got wrong, the derivation node was right on 16 of 66 (24.2%), node-a's second sample on 3 of 49 (6.1%).
- **Reviewers:** discrimination +38.2 points over all reviews, +33.1 with the self-contradiction rule.

### Confirmation (`partial-easier-confirm`)

**Recording:** Kaggle notebook `notebook502abb7864`, T4, at commit `d7c1d7e`, 3,618 of 3,618 calls, with the weights checked. One run; no task replaced.

**Question 1: not confirmed.**

| Condition, fixed in advance | Result | Met |
|---|---|---|
| The federation accepted a wrong answer on fewer tasks than checked best-of-3 | only the federation on 1 task, only checked best-of-3 on 6 | yes |
| Exact two-sided sign test on those tasks, p < 0.05 | p = 0.125 | **no** |
| The federation right on at least 80% as many tasks as checked best-of-3 | 60 against 73: 82% | yes |

The direction is the one the question asks about, but 7 discordant tasks are too few for the test: even 6 to 1 is not below 0.05. The sizing rule aimed at about 12 and got 7, because the checks were fooled less often here than on the exploratory set (checked best-of-3 accepted 10 wrong answers on 134 tasks, against 10 on 100). By the rule there is one run and no further set, so the question stays open in Phase 1.

**Question 2: the rule stays.** 20 answers were accepted through `refuted`, at least the 10 required, and 19 of them were right: **95%**, above the 80% floor. When the hypothesis fails a partial check and the derivation's answer passes, accepting the derivation's answer is not where wrong answers came from on these tasks. The 71% on the exploratory set (15 of 21) did not hold up.

### Description of the confirmation (not part of the test)

| Arm | Right | Wrong but accepted | Abstained |
|---|---|---|---|
| single (node-a's first answer) | 66 | 68 | 0 |
| checked best-of-3 | 73 | 10 | 51 |
| federation | 60 | 5 | 69 |

- **The federation is the more cautious of the two:** it accepted half as many wrong answers (precision 92.3% against 87.9%) and abstained on 18 more tasks. It was right on fewer tasks: only the federation right on 12, only checked best-of-3 on 25 (p = 0.047). That comparison was not fixed as a question here, so it is description, not a finding.
- **Accepted by status:** `refuted` 20, 19 right; `supported` 24, 22 right; `reproduced` 21, 19 right. Of the federation's 5 wrong acceptances, 3 were "n² divisible by m", where m itself passes the check.
- **Where checked best-of-3 was fooled:** "n² divisible by m" 7 of its 10 wrong acceptances, k·n divisible by m 2, two remainders 1. On the four root-finding kinds it accepted no wrong answer.
- **A second model rescued more than a second sample:** on the tasks the hypothesis node got wrong, the derivation node was right on 21 of 92 (22.8%), node-a's second sample on 4 of 68 (5.9%).
- **Reviewers:** discrimination +40.9 points over all reviews, +37.8 with the self-contradiction rule.

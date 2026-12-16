# Acceptance profiles and a third independent solver

[ADR 0003 §7](../decisions/0003-status-and-acceptance.md#7-amendment-1-risk-based-acceptance-profiles) adds risk-based acceptance profiles (`default`, `reviewed`, `strict`, `high_stakes`) and fixes, before it ran, a test of whether a third independent solver would make agreement safer. This page records both, from three replays of existing recordings.

**Status: the third-solver test met both conditions, narrowly.** A rule for a third independent solver is worth building; it gets its own ADR. Run 2026-12-16. Since then [ADR 0005](../decisions/0005-third-independent-solver.md) built it, and `high_stakes` became `agreed: third_agrees` after its own test ([third-solver.md](../results/third-solver.md)); the `high_stakes` rows below are from before that.

## Runs

GitHub Actions, *Replay a recording*, on `claude/acceptance-profiles` with the third-solver analysis on (`dgi third-solver`). No model calls.

| Run | Recording | Set | Pool |
|---|---|---|---|
| #20 | `pool-cache-nochecktargeted-pool6` (`notebook63f0a7c380`) | nocheck-targeted: hard factual questions, no check | 6 |
| #21 | `pool-cache-nocheckconfirm-pool6` (`notebook3d25191a82`) | nocheck-confirm: easy factual questions, no check | 6 |
| #22 | `pool-cache-partialeasierconfirm` (`notebook502abb7864`) | partial-easier-confirm: partial checks | 5 |

## The third-solver test

Fixed in ADR 0003 §7.4 before it ran, on the hard factual set:

| Condition | Result | Met |
|---|---|---|
| 1. Among three-way agreements, the share of wrong answers is at most half that among two-way agreements | 9.5% against 20.2%: 0.47 of it | **yes** |
| 2. Three-way agreement keeps at least half of the right two-way agreements | 53.3% | **yes** |

Both hold, with little margin: condition 1 by 3 points of the ratio, condition 2 by 3.3 points.

### All three recordings (description)

*Two-way*: a pair of nodes established as independent agree. *Three-way*: a third node, drawn uniformly from those independent of both, agrees too. Counts are over every pair and third node; a node whose call failed is left out (ADR 0004).

| Set | Two-way agreements: right / wrong | Two-way wrong | Three-way: right / wrong | Three-way wrong | Right kept | Wrong caught |
|---|---|---|---|---|---|---|
| nocheck-targeted (hard) | 474 / 120 | 20.2% | 252.5 / 26.5 | 9.5% | 53.3% | 77.9% |
| nocheck-confirm (easy) | 2,617 / 23 | 0.9% | 2,489.8 / 4.5 | 0.2% | 95.1% | 80.4% |
| partial-easier-confirm | 237 / 54 | 18.6% | 156.0 / 11.5 | 6.9% | 65.8% | 78.7% |

- **A third solver catches about four in five shared errors on every set.** That is more than the shared-misconception risk suggested. When two small models agree on a wrong answer, a third one usually does not give the same one.
- **Its cost depends on how hard the questions are.** On easy questions it keeps 95% of the right agreements. On hard ones it keeps barely half, because a third small model often fails to reach the right answer the other two found.
- **The pair counts are not the workflow's.** Every pair is weighed the same here, weak nodes included. In a workflow the draw and F's eligibility pick the pair, so the two-way wrong share differs: on the hard set the federation's `agreed` answers were 80.6% right in the evaluation run below, against 79.8% for all pairs here.

## The profiles on the same recordings

From each run's evaluation (configuration F, default policy registered). Every named policy is applied to the same synthesis records. Precision is right among accepted; coverage is accepted among all tasks.

| Set | Profile | Accepted | Right | Wrong | Precision | Coverage |
|---|---|---|---|---|---|---|
| nocheck-targeted | `default` | 36 | 29 | 7 | 80.6% | 18.0% |
| | `reviewed` | 36 | 29 | 7 | 80.6% | 18.0% |
| | `strict` | 36 | 29 | 7 | 80.6% | 18.0% |
| | `high_stakes` | 0 | 0 | 0 | n/a | 0.0% |
| nocheck-confirm | `default`, `reviewed`, `strict` | 170 | 169 | 1 | 99.4% | 85.0% |
| | `high_stakes` | 0 | 0 | 0 | n/a | 0.0% |
| partial-easier-confirm | `default` | 71 | 64 | 7 | 90.1% | 53.4% |
| | `reviewed` | 44 | 41 | 3 | 93.2% | 33.1% |
| | `strict` | 0 | 0 | 0 | n/a | 0.0% |
| | `high_stakes` | 0 | 0 | 0 | n/a | 0.0% |

- **Without a check, the reviewer adds nothing on these recordings.** `reviewed` and `strict` accept exactly what `default` does on both no-check sets: whenever two nodes agreed, the reviewer accepted. On the hard set that includes all 7 wrong agreed answers.
- **On partial checks, `reviewed` is a real middle ground.** It gives up 27 answers to avoid 4 wrong ones: precision rises from 90.1% to 93.2%, coverage falls from 53.4% to 33.1%. `strict` and `high_stakes` give up all 71, 7 of them wrong.
- **`high_stakes` accepts nothing here**, as intended: none of these tasks has a complete check. A third-solver rule is what would let it accept agreed answers. On the hard set, three-way agreement was 90.5% right, against 79.8% for two-way.
- These numbers differ slightly from [acceptance-policy.md](acceptance-policy.md) (for example `strict` on partial checks gave up 67 answers there, 71 here): this code includes ADR 0004, under which a failed call moves the role on instead of counting as a wrong answer.

## What it means

- **The third independent solver is worth building**, as ADR 0003 §7.4 set out. It roughly halves the wrong answers among agreements on hard questions, and on easy ones it costs almost nothing.
- **It is not a guarantee.** On the hard set about one three-way agreement in ten was still wrong, and it gave up nearly half the right ones. For `high_stakes`, that trade is the point: fewer answers, more of them right.
- **The margin is small, and the analysis weighs every pair the same.** The ADR for the rule should test it on a workflow replay, with the draw and F choosing the nodes, before `high_stakes` relies on it.

# Reviewers reject right answers: the review prompt

In every real-pool run so far, the reviewers rejected most of the hypotheses that were right. This page records the problem, the change made to the review prompt (`dgi-prompts/2`), and how that change is measured. Results are added when they are in; earlier entries are not changed.

## The problem

Reviews the evaluations drew, right hypotheses only (from the evaluation reports):

| Run | Tasks | Right hypotheses rejected |
|---|---|---|
| 1 | math-60 | 13 of 17 |
| 2 | math-60b | 18 of 24 |
| 3 | math-confirm | 61 of 72 |

A recording holds more than those draws: each node's review of every other node's first answer, to every task. `dgi reviews` scores all of them against the objective check. For the math-60 recording (review prompt `dgi-prompts/1`):

| Reviewer | Model | Right answers rejected | Wrong answers caught | Discrimination |
|---|---|---|---|---|
| node-a | qwen2.5:7b | 35 of 77 (45.5%) | 134 of 147 (91.2%) | +45.7 |
| node-b | llama3.1:8b | 72 of 94 (76.6%) | 124 of 134 (92.5%) | +15.9 |
| node-c | gemma3:4b | 88 of 90 (97.8%) | 140 of 142 (98.6%) | +0.8 |
| node-d | phi4-mini | 85 of 85 (100.0%) | 138 of 139 (99.3%) | −0.7 |
| node-e | granite3.3:2b | 39 of 98 (39.8%) | 65 of 130 (50.0%) | +10.2 |
| all | | 319 of 444 (71.9%) | 601 of 692 (86.9%) | +15.0 |

*Discrimination* is wrong caught minus right rejected, in points: 0 when the verdict does not depend on whether the answer is right, 100 for a perfect reviewer. Failed reviews count in the totals but in neither share's numerator. node-c and node-d reject almost everything, so their high catch rate says nothing: their verdicts carry no information about the answer.

**Why it matters, although no status changed.** In Phase 1 the review is recorded as dissent and never changes a workflow's status, so accuracy and the confirmed result of [A against best-of-3](a-vs-best-of-3.md) are unaffected. But the reviewer records (ADR 0001) and configuration D's eligibility are built from these verdicts, and a record of a reviewer that rejects everything measures nothing.

## What the rejections say

A sample of 25 rejected right answers from the math-60 recording showed four kinds of reason:

- **The rationale, not the answer.** "The rationale provides a correct calculation but lacks justification. While the answer 1/3 is correct, …" (gemma3:4b on `definite_integral-004`).
- **The form of the answer.** The roots `["5", "-1"]` of x² − 4x − 5 rejected because "the answer provides numerical values instead of complex roots" (gemma3:4b on `roots-003`).
- **Errors that are not there.** "The antiderivative of exp(3*x) … should include an additional factor of x" (phi4-mini); "the limit of sin(7*x)/x … The factor of 7 does not multiply the limit" (phi4-mini).
- **Contradicting itself.** The right result restated as the correction: "The correct derivative should be 4*exp(5*x)*5, but the proposer incorrectly included the constant 4", rejecting the answer `4*exp(5*x)*5` (qwen2.5:7b on `derivative-005`); "The correct application of the chain rule should yield 2*cos(2*x)*2", rejecting the answer `2*cos(2*x)*2` (granite3.3:2b on `derivative-001`).

The prompt invited this: "Try to break it … Accept only if you could not find a problem." A small model asked to find a problem finds one, and nothing asked it to show the problem was real.

## The change: review prompt `dgi-prompts/2`

The reviewer:

1. works the task out itself first, without trusting the proposed answer or its rationale;
2. compares its result with the proposed answer, where answers that mean the same thing are the same answer, whatever their form;
3. looks hard for a real error in the answer (a wrong value, sign, term, factor, root or case);
4. judges the answer, not the explanation.

It rejects only when it found a specific error and names it; it accepts when its result agrees and it found none; otherwise it says `unclear`. Its own result is returned first (`own_answer`, before the verdict, so a model writing left to right works the task before judging) and is stored in the review artifact, so a rejection can be checked against what the reviewer itself got. Replies in the old format still parse (`own_answer` is then empty).

Nothing else changed: not the solve prompt, the inference settings, the models, the workflow or the synthesis.

## How it is measured

The prompt was written after reading math-60 reviews, so it is measured on other answers: those of run 3 (math-confirm, 201 tasks, 4,020 reviews). `dgi record --answers-from` re-records only the reviews of exactly those answers ([the Kaggle cell's `REVIEWS_ONLY`](../kaggle/real-pool-experiment.md#re-recording-only-the-reviews)), and `dgi reviews` scores the earlier and the new reviews on the same hypotheses.

Fixed before the run: `dgi-prompts/2` is **kept** if, over all reviewers together, on the same math-confirm answers,

- the share of right answers rejected is at most half of what `dgi-prompts/1` rejected, and
- discrimination is higher than with `dgi-prompts/1`.

Otherwise it is **not kept**, and the reasons go here. The per-reviewer table, the own-answer counts and the replayed experiment are reported but are not part of the decision.

### Result

*To be added after the run.*

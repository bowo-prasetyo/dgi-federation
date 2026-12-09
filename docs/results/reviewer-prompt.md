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

**Kept.** Recorded 2026-12-09 from `61541fe` (Kaggle, `REVIEWS_ONLY`): the 1,407 answers of run 3 carried over unchanged, all 4,020 reviews asked again with `dgi-prompts/2`, recording complete (5,427 of 5,427 calls; ledger replay verified, 201 of 201 workflows). Both reviews were scored with `dgi reviews` on the same answers, over all reviewers together:

| | `dgi-prompts/1` (run 3) | `dgi-prompts/2` | Rule |
|---|---|---|---|
| Right answers rejected | 1073 of 1544 (69.5%) | 338 of 1544 (21.9%) | at most 34.75%: **met** |
| Wrong answers caught | 1970 of 2280 (86.4%) | 1360 of 2280 (59.7%) | not part of the rule |
| Discrimination | +16.9 | +37.8 | higher: **met** |

Per reviewer (exploratory, not part of the decision):

| Reviewer | Model | Right rejected, 1 → 2 | Wrong caught, 1 → 2 | Discrimination, 1 → 2 |
|---|---|---|---|---|
| node-a | qwen2.5:7b | 42.1% → 19.8% | 88.8% → 75.9% | +46.7 → +56.1 |
| node-b | llama3.1:8b | 77.0% → 32.7% | 93.2% → 60.8% | +16.3 → +28.1 |
| node-c | gemma3:4b | 96.8% → 19.3% | 97.9% → 64.1% | +1.1 → +44.8 |
| node-d | phi4-mini | 95.2% → 18.4% | 99.6% → 59.0% | +4.3 → +40.5 |
| node-e | granite3.3:2b | 37.9% → 18.8% | 48.4% → 35.2% | +10.6 → +16.4 |

**What it shows.** Every reviewer's verdict now depends more on whether the answer is right. The largest change is in gemma3:4b and phi4-mini, whose verdicts under `dgi-prompts/1` carried almost no information (they rejected nearly everything) and now discriminate at +45 and +41.

**What it does not fix.** The price is a much lower catch rate: the reviewers now let 896 of 2,280 wrong answers through (40%), against 301 before. Much of the old catch rate came from rejecting everything, so the lost catches were mostly not informative, but the reviewers are still weak checkers: the objective check, not the review, is what keeps wrong answers out. Other observations:

- **Reviewers' own answers** were right in 1,720 of 3,784 reviews where they gave one (45%), about as often as the models solve the tasks themselves.
- **164 of the 338 remaining rejections of a right answer** came from a reviewer whose own answer was also right: the reviewer got the answer and still rejected it. That self-contradiction is the largest remaining kind of wrong rejection.
- **Failed reviews** (no usable verdict) rose from 11 to 40, 24 of them from granite3.3:2b.
- **Replayed experiment.** Accuracy, abstentions and the A-vs-best-of-3 result are unchanged, as they must be: in Phase 1 the verdict never changes the status. In A, the reviewer rejected 41 right hypotheses instead of 91 and caught 53% of wrong ones instead of 95%. D's eligibility follows the new records, so its draws changed (accuracy 52.0% against 53.3%, behind C in 11 of 20 seeds, ahead in 1); that difference is within D's range across seeds.

The prompt was written on math-60 reviews and measured here on math-confirm answers it was not written on, so this is a test of the change, not of a prompt tuned to these answers. It is one pool of five small models on math tasks with an objective check.

## Follow-up: the self-contradiction rule

The largest remaining kind of wrong rejection above is a reviewer rejecting an answer it got itself: in 164 of the 338 rejections of a right answer, the reviewer's own answer was also right.

**The rule.** If a reviewer rejects an answer that is equivalent to its own answer, the protocol records the verdict as `unclear`, never as `accept`. Such a rejection contradicts itself: whatever its concerns are about, they are not the result. Implemented in `dgi.workflow.effective_review` and applied in synthesis, so the reviewer records (and configuration D's eligibility) count the recorded verdict. The synthesis record keeps the model's own verdict (`review.model_verdict`) and names the rule (`review.rule = "self_contradiction"`), and the rejection's concerns stay in the record's dissent. The rule never looks at the reference answer. It uses the same equivalence check as agreement between hypothesis and derivation: antiderivatives up to a constant, roots as a set. Where equivalence cannot be decided (code, or an answer that does not parse), the verdict stands. It also applies to wrong answers: rejecting a wrong answer that matches the reviewer's own wrong answer is just as self-contradicting.

**How it is measured.** `dgi reviews` now scores every recorded review twice, as the model gave it and as the protocol records it. It also counts how many rejections of right and of wrong answers the rule changed. No model is asked again: the measurement is a CPU replay of the math-confirm reviews-only recording ([the Kaggle replay cell](../kaggle/real-pool-experiment.md#replaying-a-recording-no-gpu)).

The rule was suggested by this recording (the 164 above), so measuring it on the same reviews is **exploratory**. How many right answers it gives back is close to known in advance. What is not known is how many rejections of *wrong* answers it also turns into `unclear`. Fixed before the measurement: the rule is **kept** if, over all reviewers together, on the math-confirm reviews-only recording, discrimination with the rule is higher than without it (+37.8). Otherwise it is **not kept**, and the reasons go here. A confirmation comes from the next recording made with `dgi-prompts/2` on new tasks.

### Result

**Kept** (exploratory). Recorded 2026-12-09 from `be7c45d` with `dgi reviews` (Kaggle, CPU, no model calls), on the math-confirm reviews-only recording: the same 3,824 scored reviews, as the models gave them and as the protocol now records them. Over all reviewers together:

| | As given | With the rule | Rule |
|---|---|---|---|
| Right answers rejected | 338 of 1544 (21.9%) | 174 of 1544 (11.3%) | not part of the rule |
| Wrong answers caught | 1360 of 2280 (59.7%) | 1243 of 2280 (54.5%) | not part of the rule |
| Discrimination | +37.8 | +43.2 | higher: **met** |

The rule changed 164 rejections of right answers and 117 of wrong ones to `unclear`. The 164 are exactly the rejections of a right answer whose reviewer's own answer was also right; none remain.

Per reviewer (not part of the decision):

| Reviewer | Model | Right rejected | Wrong caught | Discrimination | Changed: right / wrong |
|---|---|---|---|---|---|
| node-a | qwen2.5:7b | 19.8% → 6.6% | 75.9% → 71.0% | +56.1 → +64.4 | 36 / 24 |
| node-b | llama3.1:8b | 32.7% → 21.5% | 60.8% → 57.2% | +28.1 → +35.7 | 36 / 16 |
| node-c | gemma3:4b | 19.3% → 7.4% | 64.1% → 60.5% | +44.8 → +53.1 | 37 / 17 |
| node-d | phi4-mini | 18.4% → 11.3% | 59.0% → 55.7% | +40.5 → +44.5 | 21 / 15 |
| node-e | granite3.3:2b | 18.8% → 9.0% | 35.2% → 24.3% | +16.4 → +15.4 | 34 / 45 |

**What it shows.** Four of the five reviewers discriminate better with the rule. granite3.3:2b is slightly worse: more of its rejections of wrong answers came with its own answer equal to that wrong answer (45) than its rejections of right answers did (34).

**What the 117 are.** The reviewer reached the same wrong result as the answer it reviewed, then rejected it for some other reason. Its rejection was not about the result, so it was right only by accident. Recording it as `unclear` loses these catches. Under the reviewer records, an `unclear` on a wrong answer counts as a missed error, as before.

Exploratory, because this recording suggested the rule. One pool of five small models on maths tasks.

# ADR 0003: Status is evidence, acceptance is policy

- **Status:** **Accepted** (2026-12-15), by the owner, after its test on real recordings. Built. On four replays of real recordings (both no-check sets under `strict`; partial-easier-confirm under `default` and `strict`), the policy changed what was accepted and nothing else, and nothing was accepted above the default ([results](../results/acceptance-policy.md#results)).
- **Date:** 2026-12-15
- **Spec sections:** §4.5 (verification), §4.7 (statuses)
- **Amended by:** [ADR 0004](0004-liveness.md) §3 item 6: a review with no verdict is no review, so an `agreed` answer without one is never accepted, under any policy.
- **Related:** [ADR 0002](0002-what-the-review-is-for.md) Part B (the *agreed* status), [ADR 0001](0001-task-scoped-role-assignment.md) §6 (records), [Phase 1 design §4](../phase1/PHASE1_DESIGN.md#4-status-rules-spec-47)

## 1. Context

A synthesis record gives a status (spec §4.7) and an accepted answer. Until now one followed from the other: every status that named an answer accepted it.

| Status | Accepted before this ADR |
|---|---|
| `supported`, `reproduced`, complete check | the hypothesis |
| `supported`, `reproduced`, **partial** check | the hypothesis |
| `agreed` (no check) | the hypothesis |
| `refuted`, the derivation passed | the derivation, which was not reviewed |
| `disputed`, `inconclusive` | nothing |

So a status was two things at once: a description of what happened, and permission to use the answer. That made "how strict should *agreed* be" a question about what *agreed* means. On the hard factual questions, about one agreed answer in seven was wrong ([nocheck-targeted](../results/nocheck-targeted.md)). Raising the bar would have meant redefining the status. The same holds for an answer that passed only a partial check, and for an unreviewed derivation accepted after a refutation. Each is evidence that some requesters would act on and others would not.

## 2. Decision

1. **The status is evidence only.** The six statuses keep their meanings and their rules (design §4). A status names a *candidate* answer where the evidence allows one.
2. **Acceptance is a policy.** Whether the candidate is *accepted* is decided by the workflow's acceptance policy. An answer can be `agreed` without being accepted.
3. **Three routes, two rules.** A candidate reaches acceptance by one of three routes:
   - **`complete_check`**: it passed a complete objective check (the hypothesis, or the derivation after the hypothesis failed). A complete check settles correctness, so every policy accepts it.
   - **`partial_check`**: it passed only a partial check, as `supported`, `reproduced`, or the derivation after a refutation.
   - **`agreed`**: there is no check, and an independent derivation reproduced it (ADR 0002 Part B).

   A policy names one rule for `partial_check` and one for `agreed`:
   - `always`: accept;
   - `no_rejection`: accept unless the reviewer's verdict on the hypothesis is reject;
   - `reviewer_accepts`: accept only if the reviewer's verdict is accept;
   - `never`: do not accept.

   The review is of the hypothesis. A derivation accepted after a refutation was not reviewed, so on a partial check only `always` accepts it.
4. **The default is the Phase 1 behaviour:** `partial_check: always`, `agreed: no_rejection`. Every result recorded before this ADR reads the same.
5. **The floor.** No policy accepts what the default does not. Nothing `refuted` (as the hypothesis), `disputed` or `inconclusive` is ever a candidate, and the default accepts every candidate the evidence names. A policy can only be stricter. Without a floor, "accepted" would stop meaning anything across requesters.
6. **Fixed before the run, in the ledger.** The requester's policy is part of the workflow's registered requirements (`requirements.acceptance`, the rules themselves, not a name), so it cannot be chosen after seeing the answers. It is left out when it is the default, so registrations written before this ADR are unchanged.
7. **Recorded and rechecked.** Every synthesis record carries an `acceptance` entry:
   - the policy;
   - the candidate answer and where it came from;
   - the route;
   - whether it was accepted, and why.

   `accepted_answer` is the candidate when it is accepted, and empty otherwise. The registry recomputes the decision from the record's status, checks and review verdict, and refuses a synthesis that does not follow the registered policy. Records written before this ADR have no entry and are read under the default.
8. **Records do not change.** Performance records, eligibility and calibration (ADR 0001 §6, §14, §17, §18) read the checks and the sealed answers, never acceptance. A stricter policy changes what a requester uses, not what a node's record says.

Phase 1 has two named policies (`dgi.acceptance.POLICIES`): `default`, and **`strict`** (`partial_check: never`, `agreed: reviewer_accepts`). `strict` is an example of a cautious requester. Requiring the reviewer's accept verdict for agreement was the most precise rule measured on the hard factual questions, though only just: 85.1%, against 84.7% for agreement without a rejection (the default) and 79.8% for agreement alone, over every independent triple ([nocheck-targeted](../results/nocheck-targeted.md)). It accepted 4,124 of those triples against the default's 4,270. A run picks a policy with `[selection] acceptance` in the config, or `--acceptance` on `dgi run` and `dgi eval`. Every evaluation report shows what each named policy would have accepted from the same records.

## 3. Words

- **Accepted** is the federation's outcome: the candidate meets the workflow's acceptance policy.
- **The reviewer's verdict** (accept, reject, unclear) is what a reviewer said about the hypothesis. It is not acceptance. Existing report labels such as "Reviewer accepts" in the gating comparison name verdicts. They are kept as they are, so that reports stay comparable with the results already recorded.

## 4. Alternatives considered

- **Make *agreed* stricter.** For example, require the reviewer's accept verdict before a status is *agreed*. This changes what the status means, for everyone, and loses the description of what happened: an independent agreement the reviewer did not accept would no longer be visible as such.
- **A network-wide threshold instead of a requester's policy.** One threshold cannot fit every use: a low-stakes requester and a cautious one want different trade-offs between coverage and precision, and the recordings show the cost of each. A network can still set its own minimum by refusing some policies.
- **Leave acceptance to the requester, off the ledger.** Then nothing shows that the policy was fixed before the answers were seen, and two readers of the same ledger could disagree on what was accepted.

## 5. Consequences

- **Spec.** §4.7 should describe statuses as evidence and add acceptance as a separate field. Spec v0.4 is approved and is not edited here. The change belongs in the next version.
- **ADR 0002 Part B** says the *agreed* status lets agreement accept answers. Under this ADR that holds under the default policy, which keeps Part B's behaviour. Part B's decision on what *agreed* means is unchanged.
- **Synthesis records** are larger by one entry. New records' hashes differ from records of the same evidence written before. Old ledgers verify unchanged.
- **Reports** show the policy, the candidates it did not accept by status, and what each named policy would have accepted from the same records.

## 6. Open

- ~~**Which policy a network recommends** for each kind of task.~~ Answered by §7: risk-based profiles.
- **A third independent solver** as a route to acceptance, for requesters who want more than two models agreeing. That would change the workflow, not only the policy. §7.4 tests whether it would help before anything is built.
- **Policies per kind of task** in one workflow registration. Today a workflow is one task, so its policy is already per task.

## 7. Amendment 1: risk-based acceptance profiles

- **Status:** **Accepted** (2026-12-16), by the owner, after the third-solver test below. From the owner's proposal. The two new policies are built. The third-solver test in §7.4 **met both conditions, narrowly**: on the hard factual set, three-way agreement was wrong 9.5% of the time against 20.2% for two-way, and kept 53.3% of the right agreements ([acceptance-profiles.md](../results/acceptance-profiles.md)). The rule is [ADR 0005](0005-third-independent-solver.md), which changes `high_stakes` to `agreed: third_agrees` if its own test passes.

### 7.1 Principle

**The more consequential the result, and the easier it is for multiple nodes to share the same error, the stronger the evidence required for acceptance.** A complete check stays accepted under every policy (§2). What changes with the risk is how `partial_check` and `agreed` are treated.

### 7.2 Profiles

Four named policies. `default` and `strict` are unchanged; `reviewed` and `high_stakes` are new.

| Profile | `partial_check` | `agreed` | Recommended for |
|---|---|---|---|
| `default` | `always` | `no_rejection` | low stakes: creative writing, brainstorming. It is also the floor: no policy accepts more |
| `reviewed` | `reviewer_accepts` | `reviewer_accepts` | most work: mathematics and formal logic, programming, factual research, data analysis, summarisation, classification and extraction |
| `strict` | `never` | `reviewer_accepts` | kept from §2, for requesters that want nothing on a partial check but accept a reviewed agreement |
| `high_stakes` | `never` | `never` | legal, medical, financial and safety-related tasks, and scientific conclusions |

- **These are recommendations to requesters, not rules the protocol enforces.** The protocol knows three kinds of task (`math`, `code`, `general`). Categories such as "legal" or "scientific reasoning" are the requester's to judge, and the requester registers the policy with the workflow, before any answer is seen (§2).
- **They are starting profiles.** A programming task with comprehensive hidden tests may have a complete check and need none of this; a formatting task does not need the scrutiny of security-critical code.
- **The protocol's default stays `default`.** It is the Phase 1 behaviour and the floor (§2), so changing it would change what old ledgers mean.

### 7.3 What the recordings say about these profiles

- **`reviewer_accepts` is a filter, not critical review.** The reviewer is another small model. On the no-check recordings, requiring its accept verdict changed nothing ([acceptance-policy.md](../results/acceptance-policy.md)): on the hard factual questions about one agreed answer in seven was wrong, and the reviewer accepted those too. It shares the errors of the nodes that agreed. On math-confirm3 the reviewers caught 30–66% of wrong answers.
- **So `high_stakes` does not accept `agreed` at all.** Agreement plus one more small model's opinion is still federation agreement alone. The federation still reports `agreed` as evidence; it does not accept the answer.
- **A strict rule on partial checks is costly.** On the partial-check recording, `never` gives up all 71 answers to avoid 7 wrong ones. `reviewed` asks for the reviewer's accept instead: it gives up 27 answers to avoid 4 wrong ones ([acceptance-profiles.md](../results/acceptance-profiles.md); with ADR 0004, so the numbers differ slightly from [acceptance-policy.md](../results/acceptance-policy.md)).
- **Human review is not part of the protocol.** It cannot be checked against the ledger, and it brings back the trusted authority the federation exists to avoid. A requester may add one outside the protocol; the protocol never counts it.

### 7.4 The intended stronger rule: a third independent solver, tested first

The route meant to let `high_stakes` accept an answer without a check is a **third independent solver**: a node independent of both, blind to their answers, that must agree too. It is drawn by the same protocol (ADR 0001) and checked by the ledger like any contribution. It helps only as far as its errors are independent of the other two: on the hard factual questions, two nodes often agree on the same wrong popular answer, and a third small model may share it.

Before anything is built, the existing recordings answer how much it would help: every node answered every task, so every agreeing pair and every third node can be scored (`dgi third-solver`). **Fixed before the analysis runs**, on the hard factual set (`nocheck-targeted`), the rule is worth building if both hold:

1. among three-way agreements, the share of wrong answers is **at most half** of that among two-way agreements; **and**
2. three-way agreement keeps **at least half** of the right two-way agreements.

The easy factual set (`nocheck-confirm`) is described, not tested. If the rule is worth building, it gets its own ADR: the third solver is drawn only when the workflow's policy needs it, so other workflows keep three model calls. Until then `high_stakes` accepts no `agreed` answer.

**Result:** both conditions met, narrowly (0.47 of the two-way wrong share; 53.3% of right agreements kept). A third solver caught about four in five shared errors on all three recordings. The margin is small and the analysis weighs every pair the same, so the rule's own ADR should test it on a workflow replay before `high_stakes` relies on it ([acceptance-profiles.md](../results/acceptance-profiles.md)).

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

- **Which policy a network recommends** for each kind of task. The recordings give the trade-off, not the choice.
- **A third independent solver** as a route to acceptance, for requesters who want more than two models agreeing. That would change the workflow, not only the policy.
- **Policies per kind of task** in one workflow registration. Today a workflow is one task, so its policy is already per task.

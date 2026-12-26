# ADR 0004: Silence is a liveness event, not an epistemic result

- **Status:** **Accepted** (2026-12-16), by the owner, after its check on a real recording. Built. Its check on a real recording (§7) **met all three conditions**: on math-confirm3 the replay verified, every liveness event was `no_answer`, and no configuration accepted a wrong answer. F's accuracy went from 53.33% to 54.28%, mostly because model timeouts no longer count as wrong answers; A's fell from 58.5% to 52.2%, because a fixed assignment cannot move a role on ([liveness.md](../results/liveness.md)).
- **Date:** 2026-12-16
- **Spec sections:** §4.3 (roles and replacement), §4.5 (verification), §4.6 (records)
- **Related:** [ADR 0001](0001-task-scoped-role-assignment.md) §4.3 (replacement), §10 item 4, §15 (withdrawals, **replaced** by this ADR); [ADR 0003](0003-status-and-acceptance.md) (acceptance, amended by §3 item 6)

## 1. Context

A node that gives an answer, even a wrong one, has produced evidence: the answer can be checked and the node's record can count it. A node that gives no answer has produced nothing to evaluate. Its silence can still affect the workflow: it holds a role, uses up time and can keep a task from finishing.

Before this ADR the protocol did not keep the two apart. A role could go unanswered in three ways, and each was handled differently:

| How a role went unanswered | What happened before this ADR |
|---|---|
| The node's model failed (a provider error) | The node signed an artifact with no answer. The check failed it, so it counted as a **wrong answer** in the contribution and paired records. A review with no verdict was recorded as `unclear`. |
| The node did not reply at all | The **requester** signed a claim that it was unavailable, and the role moved on. Nothing checked the claim, and the claim let a requester move a role it did not like to the next node. |
| The node's operator withdrew it | The role moved on, and under ADR 0001 §15 a withdrawal from a solving role counted as a **lost pair**. |

Two consequences were real gaps, not just untidy:

- **A silent reviewer counted as not rejecting.** Under the default acceptance policy (ADR 0003) an `agreed` answer is accepted unless the reviewer rejects it. A review with no verdict did not reject, so the answer was accepted on the strength of a review that never happened.
- **A model failure counted as being wrong.** A node whose model timed out was recorded as having answered wrongly, and could be judged the weaker solver for it.

## 2. Principle

**A node's silence must not be interpreted as agreement, disagreement, failure of intelligence, or proof of malicious behaviour. It is a liveness event, not an epistemic result.**

## 3. Decision

1. **Three liveness events.** A role moves on without the holder's contribution in one of three ways, each recorded in the ledger by the only party that can vouch for it:

   | Event | Recorded by | Checked how |
   |---|---|---|
   | `withdrawn` | the node's operator | the operator's signature |
   | `no_answer` | the node itself | the node's signature: it replied, but with no answer or verdict (for example, its model failed) |
   | `missed_deadline` | anyone | the registry, against its own height: the role's deadline passed with nothing recorded |

   The requester's claim that a node was unavailable is **no longer accepted**. A missed deadline replaces it, and needs no one's word.

2. **Silence produces no status.** No liveness event is checked, scored or counted as an answer. The status comes only from the answers that were recorded.

3. **The role moves on, deterministically.** After any of the three events, the next node in the same draw takes the role (ADR 0001 §4.3), and the silent node's operator is left out of the rest of the workflow. If no node can take the role, the workflow reports too few participants. A fixed assignment has no draw to fall back on, so a liveness event there stops the workflow.

4. **Deadlines, fixed before the run.** A workflow may set `deadline`: the ledger heights a role holder has to contribute. A role's turn starts when its grant is issued; the review's starts once both answers are recorded, since the review is asked for only then. Without `deadline` the grant's expiry is the deadline, as before. Phase 1 has no clock but the ledger height, so a runner waiting for a silent node lets the ledger pass with beacon rounds.

5. **Late answers are refused.** The registry does not record a contribution after its role's deadline. Otherwise a node could wait to see others' work before it answers.

6. **A review with no verdict is no review** (amends ADR 0003). An answer reached by the `agreed` route is never accepted without a review verdict, under any policy, and `no_rejection` is never met by silence. In the protocol itself a reviewer without a verdict signs `no_answer`, so the review moves on to another node; this rule is the safety net.

7. **Liveness never enters a quality record.** Liveness events do not count in the review, contribution or paired records. ADR 0001 §15's rule that an operator's withdrawal counts as a lost pair is **removed**.

8. **A separate liveness record.** Per node, over every kind of task and every role: role grants issued (`assigned`) and each kind of event. It is content-blind on purpose: it does not ask which tasks a node went quiet on.

9. **The liveness gate.** A node whose roles moved on without its answer in more than 25% of its grants, once it has at least 20 grants, is not drawn (a published threshold, like the others in ADR 0001, and not a ranking). If fewer than three operators would be left, left-out nodes are re-admitted, the least silent first. The thresholds go in the workflow's requirements (`liveness`) when they differ from these defaults. A fixed assignment is never gated. *(Amended by ADR 0012 §3.1 item 4 and §10: a node over the gate is tried again, one role at a time, 1,000 heights after its last event.)*

## 4. Why §15's lost pair goes

§15 counted a withdrawal as a lost pair so that ducking a hard task would never beat answering it. With silence treated as a liveness event, keeping that rule would not have worked. A node that wanted a clean record would stop withdrawing and go quiet instead, and §15 would no longer do anything. Treating both the same way is the consistent choice:

- **The gate takes over §15's job.** A node that skips hard tasks pays in availability: it stops being drawn. Its quality record does not claim it was wrong.
- **The cost is that a strategic node is only limited, not marked as a weak solver.** A node can still skip up to a quarter of its roles without being gated. That is a deliberate trade: below the threshold, its skips cannot be told apart from honest outages.

**Considered and not chosen:** keeping §15 for declared withdrawals and treating only silence as a liveness event. It changes less, but it leaves the route around §15 open, so it treats the two differently for no gain.

## 5. Consequences

- **Replays of recordings with model failures change.** A recorded failure is now a liveness event: the role moves on to another node's recorded answer, instead of a failed answer being checked. Recordings without failures replay exactly as before: pools, registrations and draws are unchanged where no liveness event occurs (the new fields are added only when they are set or used).
- **Configuration A (fixed) does not run a workflow in which a holder has no answer**, where before it recorded a failed answer or an `unclear` review.
- **Ledgers that contain a requester's unavailability claim, or withdrawals under §15, no longer replay.** No ledger behind a recorded result contains one: every run recorded 0 withdrawals.
- **The requester can no longer swap a role holder.** Before, its claim of unavailability did exactly that.
- **Phase 2.** In a BFT ledger, validators agree on heights and so on missed deadlines; nothing in this ADR depends on Phase 1's single registry.

## 6. Not decided here

- **The deadline's default.** Workflows without `deadline` keep the grant's expiry, which is long (10,000 heights). A shorter default should wait for a run with real latency.
- **Whether to tell honest outages from strategic silence.** This ADR does not try. Any rule that judges *which* tasks a node went quiet on reads silence as evidence about the tasks, which §2 rules out.

## 7. Check, fixed before it ran

A replay of the math-confirm3 recording (configurations A, F and H, 20 seeds, the math-confirm warm-up: the same inputs as [rescue-pairs.md](../results/rescue-pairs.md) stage 2) on this ADR's code. The recording holds real model failures: of all the reviews it recorded, 30 returned no verdict. ADR 0004 holds if:

1. the replay completes and the ledger replay verifies;
2. every liveness event is `no_answer`: the recording has no withdrawals, and replay serves every call, so nothing can miss a deadline;
3. no configuration accepts more wrong answers than it did on the code before this ADR (stage 2: 0 for each).

Accuracy against stage 2 is described, not tested: the change is about what silence means, not about accuracy.

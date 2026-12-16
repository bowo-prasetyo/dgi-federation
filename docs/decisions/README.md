# Architecture decision records

Each record states one design decision: the context, the decision, the alternatives considered and the consequences. Proposed records are reviewed in a pull request before code depends on them.

| ADR | Title | Status |
|---|---|---|
| [0001](0001-task-scoped-role-assignment.md) | Task-scoped role assignment | Accepted; Phase 1 implemented. Amendment 1 (contributor eligibility) accepted in its revised form, configuration F (paired records), the default since §14.8; E not adopted; G not adopted; H (rescue pairs, §19) not adopted. §15 (withdrawals as lost pairs) replaced by ADR 0004 |
| [0002](0002-what-the-review-is-for.md) | What the adversarial review is for | Accepted. Part A: with a complete check, the review calibrates and never changes the status. Part B: without a check, agreement is the signal and the review can only lower ([test](../results/review-gating.md#results)); implemented as the *agreed* status |
| [0003](0003-status-and-acceptance.md) | Status is evidence, acceptance is policy | Accepted; built and tested. A status names a candidate answer; the workflow's acceptance policy, fixed in the ledger, decides whether it is accepted. The default is the Phase 1 behaviour, and no policy accepts more ([test](../results/acceptance-policy.md)). Amendment 1 (§7, accepted): risk-based profiles `reviewed` and `high_stakes`; a third independent solver passed its test ([results](../results/acceptance-profiles.md)) |
| [0004](0004-liveness.md) | Silence is a liveness event, not an epistemic result | Accepted; built and checked. A withdrawal, a reply without an answer and a missed deadline move the role on, are never scored, and count only in a liveness record; a liveness gate limits nodes that often go silent. Replaces ADR 0001 §15; amends ADR 0003 ([check](../results/liveness.md)) |
| [0005](0005-third-independent-solver.md) | A third independent solver for agreed answers | Proposed; built and tested. Under `high_stakes`, an agreed answer is accepted only if a third node, independent of both and blind to their answers, agrees; drawn only when needed ([test](../results/third-solver.md)) |

# ADR 0005: A third independent solver for agreed answers

- **Status:** **Accepted** (2026-12-16), by the owner, after its test and after ADR 0006 and its §7 closed the registry's trust in the third solver's recorded agreement. Built. Its test on workflow replays (§5) **met all three conditions**: on the hard factual set, `high_stakes` accepted answers that were wrong 6.9% of the time against 14.9% under the default, and kept 57.5% of the right ones ([third-solver.md](../results/third-solver.md)). `high_stakes` keeps `agreed: third_agrees`.
- **Depends on:** [ADR 0006](0006-synthesis-substance.md): before it, the registry took the third solver's recorded agreement on trust (found by the owner).
- **Date:** 2026-12-16
- **Spec sections:** §4.3 (roles and independence), §4.5 (verification), §4.7 (statuses)
- **Related:** [ADR 0003](0003-status-and-acceptance.md) §7 (risk-based profiles; this is step 3 of its §7.4), [ADR 0002](0002-what-the-review-is-for.md) Part B (*agreed*), [ADR 0001](0001-task-scoped-role-assignment.md) (the draw), [ADR 0004](0004-liveness.md) (liveness)

## 1. Context

Without an objective check, an answer is `agreed` when two independent nodes give equivalent answers. Two small models can share the same error: on hard factual questions about one agreed answer in five was wrong. ADR 0003 §7 gave high-stakes work the profile `high_stakes`, which accepted no agreed answer at all, and named a third independent solver as the route that could let it accept some. Human review was ruled out of the protocol.

An analysis of the existing recordings (ADR 0003 §7.4, [acceptance-profiles.md](../results/acceptance-profiles.md)) met its fixed conditions, narrowly: on the hard factual set, agreements a third independent node also confirmed were wrong 9.5% of the time against 20.2%, and kept 53.3% of the right ones. That analysis weighed every pair of nodes the same. This ADR builds the rule and tests it in workflows, where the draw and F choose the nodes.

## 2. Decision

1. **A new acceptance rule, `third_agrees`, for the `agreed` route only.** An agreed answer is accepted only if a third independent solver gave an equivalent answer. It does not apply to partial checks: there is no second agreement to corroborate.
2. **`high_stakes` uses it:** `partial_check: never`, `agreed: third_agrees`. If the test in §5 fails, `high_stakes` returns to accepting no agreed answer.
3. **The third solver is drawn only when needed.** Only when the workflow's policy has `third_agrees` and its synthesis is `agreed`, after the hypothesis, derivation and review are recorded. Other workflows keep three model calls; these take four.
4. **It is drawn by the ledger.** A new operation, `assignCorroboration`, is computed from the ledger alone (`selection.corroborator`) and recomputed by the registry before it is accepted. It takes the draw's own ranking for the role `corroboration`, over operators that hold no role in the workflow, and nodes that can solve the task and are established as independent of both the hypothesis and derivation contributors. The liveness gate applies, and under F a node F keeps out of solving is taken only if no other is left.
5. **It is blind.** The third solver gets the task, as the derivation does, and sees neither answer.
6. **It agrees** when its answer is equivalent to the candidate, by the same comparison synthesis uses between hypothesis and derivation. The synthesis record carries its answer and whether it agreed (`corroboration`); anyone reproducing the synthesis recomputes both.
7. **Silence still is not agreement** (ADR 0004). A third solver without an answer moves the role on to the next eligible node. If none is left, the agreed answer is not corroborated and is not accepted. The workflow still records its synthesis: this is not too few participants.
8. **The third solver enters no quality record.** On a task without a check its answer settles nothing about anyone's correctness. It counts in the liveness record like any role grant.
9. **The floor holds** (ADR 0003 §2). `third_agrees` accepts an agreed answer only where the default would, and only if the third solver agrees, so it never accepts more than the default.

## 3. Alternatives considered

- **A review by a human.** Ruled out by ADR 0003 §7: it cannot be checked against the ledger, and it brings back a trusted authority.
- **A second reviewer.** A reviewer sees the answer it judges and tends to accept it. On the no-check recordings, requiring the reviewer's accept verdict changed nothing.
- **Draw the third solver with the other three roles.** Every workflow would pay for a fourth answer it rarely needs, and every draw would change.

## 4. Consequences

- **Workflows under other policies are unchanged.** Records, draws and ledgers are the same.
- **`high_stakes` accepts some agreed answers**, at the cost of a fourth model call on each.
- **Spec.** The next spec version should list the conditional role and the new ledger operation.

## 5. Test, fixed before it runs

Replays of the hard factual recording (`nocheck-targeted`, pool 6, notebook `notebook63f0a7c380`): configuration F, 20 seeds, with `high_stakes` registered. In every workflow, the experiment also scores what the default policy would have accepted from the same record (the same draws and statuses). Pooled over the 20 seeds, the rule is kept if all three hold:

1. among the answers `high_stakes` accepts, the share of wrong ones is **at most half** of that among the answers the default would accept;
2. `high_stakes` keeps **at least half** of the right answers the default would accept;
3. **the floor holds**: in every seed, `high_stakes` accepts no more right and no more wrong answers than the default, and the evaluation run accepts nothing the default would not.

The easy factual recording (`nocheck-confirm`) is replayed the same way and described, not tested. If the rule fails, `high_stakes` goes back to `agreed: never`, and the code stays as an option.

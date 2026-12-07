# ADR 0001: Task-scoped role assignment

- **Status:** Accepted (2026-12-07). Phase 1 implemented; see [§13](#13-phase-1-implementation-notes) for where the implementation refines this text.
- **Date:** 2026-12-07
- **Spec sections:** §1.1, §1.3, §4.2–4.8, §5.7, §8.7–8.8, §9.5–9.8, §16, §21
- **Supersedes:** the fixed one-node-per-role setup of the Phase 1 prototype (`PHASE1_DESIGN.md` §3)

## Summary

Roles in a DGI workflow are **temporary, task-scoped responsibilities assigned by the protocol**. Operators do not assign them, and nodes do not choose them. They are not identities or positions of authority.

- **Hypothesis, independent derivation and adversarial review** are contributions. For each workflow they are assigned by a public, deterministic draw over eligible operators, seeded by randomness that did not exist when the workflow was registered.
- **Synthesis** is a deterministic computation over signed artifacts and recorded check results. It is not a role. Any member can perform it and reach the same result under the stated conditions.

> No node is necessary for the federation to reach a reproducible conclusion.

## 1. Context

### 1.1 What the prototype does today

- Each node's role is fixed by its operator in the config file (`role = "hypothesis" | "review" | "synthesis"`). `config.py` requires exactly one node per role, and every task uses the same three nodes.
- Node C has two jobs: it produces the independent derivation, and it coordinates the workflow and signs the final synthesis record (`cp4`).
- The status rules are already deterministic code (`workflow.synthesize`, a pure function). Node C runs them but cannot bend them: anyone holding the ledger can recompute the result.

### 1.2 Why that is a problem

In an open federation (spec §1.1 "no sovereign authority", §16.1 "malicious agents", "Sybil attacks"), fixed or self-chosen roles are an attack surface:

- **Self-selection breaks independence.** A participant who can choose to review their own hypothesis, or to supply the "independent" derivation for it, can fake both a review and a reproduction.
- **A permanent coordinator** becomes a bottleneck and a point of control.
- **Fixed roles waste diversity and lock in poor fits.** In the 120-task Kaggle run (math-120, Qwen3 8B / Gemma 3 4B / Phi-4-mini), the Gemma reviewer rejected 107 of 118 correct hypotheses. With fixed roles, it reviews every task regardless.

### 1.3 What the spec already provides

- **Capabilities (§8.7):** explicit, scoped, revocable and time-bounded. "No agent may grant itself additional authority."
- **Separate participation domains (§9.8):** being a research node confers no validator or governance authority.
- **Selection over operator domains, not node identities (§9.7):** "If one operator can create many apparently independent identities, random selection can make the problem worse."
- **No automatic reputation score (§4.6).**

The spec does not say who assigns workflow roles in an open network, or how. This ADR fills that gap.

## 2. Decision

Eight principles, proposed for spec v0.4:

1. **Members register nodes and declare capabilities and provenance.** They do not declare roles.
2. **The protocol determines eligibility** using public, deterministic rules.
3. **Randomness that no participant controls** selects operators for each workflow.
4. **Role assignments automatically issue task-scoped capabilities.** Nobody grants them by hand, and no committee is involved.
5. **Independence constraints are applied during selection,** never relaxed silently afterwards.
6. **Performance records are public, kept separately for each kind of task, and based on evidence.** They are never a universal reputation score.
7. **No member has permanent authority** over task assignment or synthesis.
8. **Every final outcome can be reproduced independently** from evidence recorded in the ledger and deterministic rules, under stated environment conditions.

## 3. Roles

| Today's role | New interpretation | Assigned by |
|---|---|---|
| Hypothesis | A contributor selected for this workflow | Draw |
| Independent derivation | A contributor selected for this workflow, independent of the hypothesis contributor | Draw, with constraints |
| Adversarial review | A reviewer selected for this workflow, independent of the hypothesis contributor | Draw, with constraints |
| Synthesis | A deterministic protocol operation that anyone can run | Nobody: it is a computation |

A node may hold the hypothesis role in one workflow, review in another, and not be selected in a third.

**Granularity: one draw per workflow, not per step.** A participant keeps its role for the whole workflow (which can be a multi-step investigation) and roles rotate between workflows. A fresh draw for every step would lose the context that long work depends on.

## 4. The selection protocol

### 4.1 Sequence

1. **Register the workflow.** A workflow record is written to the ledger at height *h*. It contains the workflow ID, the task, the kind of task, the role requirements (§4.4) and the requester's signature. Its ID is fixed at this point, before any randomness exists, so a requester cannot try different IDs until one gives a favourable draw.
2. **Freeze the eligible pool.** The candidates are the nodes that are registered, active and eligible (§6) *at height h*, with the provenance version current at *h*. A node registered or updated after *h* is not in this draw.
3. **Take the seed from later.** The seed is a randomness value finalised at a protocol-defined later point, *h + k* (k ≥ 1), that did not exist at *h*.
4. **Compute the draw.** It is deterministic (§4.2) and recorded in the ledger as a `roleAssignment` record. It references the workflow, *h*, the seed and the resulting assignments.
5. **Issue capabilities** (§5) to the selected nodes.
6. **Anyone can verify** the draw by recomputing it from the ledger.

### 4.2 The draw (deterministic, reproducible)

The draw uses rendezvous hashing over **operators**, not nodes:

```
for role in [hypothesis, derivation, review]:            # fixed order
    candidates = eligible operators that satisfy role's constraints given the roles already filled
    rank each operator o by  H(seed ‖ workflow_id ‖ role ‖ o.operator_id)
    pick the lowest-ranked operator; within it, rank its eligible nodes the same way and pick the lowest
```

Properties:

- **Operators are the unit of selection.** Fifty nodes under one operator give that operator one ticket, not fifty (§9.7). Fifty *operator identities* still give fifty tickets; see §7.
- **Anyone can recompute it,** given the frozen pool and the seed.
- **The ranking also defines the replacement order** (§4.3).

### 4.3 Replacement and withdrawal (the "decline to redraw" attack)

A selected node that dislikes its assignment could fail on purpose or withdraw, hoping to force a redraw that suits it better. This is manipulation of the draw by another route. To prevent it:

- Replacement is deterministic: the **next operator in the same ranking** that satisfies the constraints. There is no new draw and no new seed.
- Every withdrawal, timeout or failure is **recorded against the operator** in the ledger, with the workflow it affected.
- A withdrawn operator cannot be selected again in the same workflow.
- Repeated withdrawals appear in the operator's public record (§6). Whether they affect eligibility is a protocol rule, not a decision anyone makes case by case.

### 4.4 Role constraints

Each workflow states its requirements. Default constraints:

| Constraint | Default |
|---|---|
| Hypothesis and derivation contributors: different operators | required |
| Hypothesis and derivation contributors: different model families, no shared known ancestry | required for `reproduced`; otherwise the result can be at most `supported` |
| Reviewer: different operator from the hypothesis contributor | required |
| All three from distinct operators | per task (`independence = "strict"`) |
| Capability match (the node declares it can handle this kind of task) | required |

These match the existing independence check (`diversity.independence`), which stays the single definition of "established as independent".

### 4.5 Insufficient eligible participants

If the constraints cannot be met from the frozen pool, the protocol **must not weaken them silently**. It records an `insufficientParticipants` outcome, listing the unmet constraints, and the workflow then follows its stated policy:

- **`wait`:** the workflow stays pending, and a new pool and seed are used at a later protocol-defined height;
- **`run_weaker`:** the workflow runs under a configuration explicitly labelled as weaker. The weakening is recorded in the workflow's limitations and caps what status the outcome can reach (for example, never `reproduced`);
- **`cancel`.**

A result that appears independently verified when it isn't is worse than no result.

## 5. Capabilities issued by the protocol

A role assignment produces a capability grant (spec §8.8; `capability_grant.schema.json`) with:

| Field | Value |
|---|---|
| `subject` | the selected node |
| `capability.action` | `contribute:hypothesis`, `contribute:derivation` or `contribute:review` |
| `capability.scope` | this workflow only |
| validity | until the workflow completes or a protocol-defined expiry |
| `issuer` | `protocol:role-selection:v1` (the grant schema's identifiers allow no `/`): no human or node issues it |
| `authorization_proof` | the hash of the `roleAssignment` record that produced it |
| revocation | protocol-defined (withdrawal, superseded provenance, workflow cancelled) |

A checkpoint for a role is valid only if it references a matching grant. A node gains no general authority, and the grant cannot be transferred or delegated.

## 6. Eligibility and performance records

### 6.1 Records, not scores

For each operator and node, and **for each role and each kind of task**, the protocol keeps public counts from recorded workflows:

| Measurement | What it shows | Can be measured where |
|---|---|---|
| Correct rejection rate | how often a reviewer catches genuinely wrong work | tasks with an objective check |
| False rejection rate | how often a reviewer rejects correct work | tasks with an objective check |
| Missed error rate | how often a reviewer accepts wrong work | tasks with an objective check |
| Contribution correctness | how often a hypothesis or derivation passed a complete check | tasks with a complete check |
| Withdrawals and timeouts | reliability | everywhere |
| Sample size | how much these numbers can be trusted | everywhere |

These records are evidence, not authority (§4.6). They never become one universal number.

### 6.2 Measuring where the truth is known, without being gamed

A reviewer's accuracy can only be measured on tasks where the correct answer is known. That invites two problems: a reviewer can behave well on checkable tasks and badly elsewhere, and skill does not carry over between kinds of task. To counter both:

- **Hidden calibration tasks:** tasks whose answers are already known, mixed into ordinary work so that no participant can tell which is which. Who selects them, and how they are kept secret, is an open question (§10).
- Records are **kept per kind of task**. Being good at reviewing algebra says nothing about reviewing code.

### 6.3 Eligibility rules

Eligibility is a **published, deterministic threshold per kind of task and assurance level**, not a ranking. For example: "a reviewer for a `strict` code workflow needs at least N calibrated reviews of code tasks with a false rejection rate below X". Nodes without enough evidence remain eligible for low-assurance workflows, so that newcomers can build a record. The rules are changed through governance, never by a committee's discretion.

## 7. Operator independence (open: documented, not concealed)

The draw treats operators as independent units, but the ledger cannot know that two operator identities are not controlled by the same person. Four properties must be kept apart:

| Property | Meaning |
|---|---|
| Registered identity | a key the ledger recognises |
| Operator identity | the party responsible for running one or more nodes |
| Independence evidence | evidence that two operators are not under common control |
| Model independence | evidence that two nodes share no model family or known ancestry |

Independence evidence has three levels:

- **declared:** the operators say so. This is all Phase 1 has.
- **attested:** backed by evidence a third party can check.
- **challenged:** another member has disputed it with evidence, and the dispute is unresolved.

Every draw and every `reproduced` status records which level it relied on. **Phase 1 relies only on declared independence, and says so.** How to reach "attested" without a central identity authority is left open (§10).

A related problem the draw does not solve: **genuinely independent operators can collude**, for example by being paid to agree. Unpredictable pairing makes collusion harder to arrange but does not prevent it.

## 8. Synthesis without a coordinator

- Synthesis is `synthesize()`: a pure function of the signed hypothesis, derivation and review artifacts and the recorded objective-check results.
- **Any member** may compute it and submit the synthesis record. Ledger operations are identified by a hash of their content (`op_id = hash(operation, payload)`), so identical submissions from several members are recorded once.
- **Reproducible "under specified conditions" (spec §4.8).** Objective checks depend on their environment: SymPy and Python versions, and code tests that involve timeouts, randomness or the clock. The synthesis record therefore names the checker environment it assumes (the runtime `software_hash` and dependency versions already in provenance). Two members who reach different statuses from the same inputs:
  - under the **same environment**: an implementation or verification fault, to be investigated, not a disagreement to be settled by a vote or a coordinator;
  - under **different environments**: an environment difference, recorded as such.
- The derivation contributor is an ordinary contributor with no special role in synthesis.

## 9. Phase 1 implementation plan

Phase 1 has a single-writer local registry (`LocalRegistry`), not a chain. The plan builds the full protocol shape now, with stand-ins clearly labelled:

| Component | Phase 1 | Later |
|---|---|---|
| Workflow registration and frozen pool | `registerWorkflow` ledger operation; pool = eligible nodes at height *h* | the same, on-chain |
| Seed | first stand-in beacon round at height ≥ *h + k*; round *r* is `H(beacon_seed ‖ r)` (see §13). **Stand-in: anyone who knows the beacon seed can compute future rounds, so it is not manipulation-resistant.** Recorded as `randomness_source = "local-standin-beacon"` | consensus-provided randomness or a threshold beacon (for example drand, an external dependency to disclose under §16.2) |
| Draw | rendezvous hashing as in §4.2, recorded as `roleAssignment` | the same |
| Capabilities | issued per §5 and checked on checkpoints | enforced by gateways (Phase 3) |
| Independence | the existing check, plus the evidence level (declared only) | attested, challengeable |
| Synthesis | separated from derivation; anyone can submit; duplicate submissions recorded once | the same |
| Pool | more than three nodes, from config, as separate *declared* operators. **All are really run by one person; reports say so.** | open registration |

Compatibility: today's three-node configs keep working as a pool of three with `independence = "declared"`. Old ledgers replay unchanged, and new operations are additions.

### 9.1 The experiment

| Configuration | Purpose |
|---|---|
| A. Fixed three nodes | baseline (today's setup) |
| B. Random role assignment, no constraints | the effect of rotation alone |
| C. Random assignment with independence constraints | the effect of declared diversity |
| D. C plus reviewer eligibility from calibration records | the effect of reviewer calibration |

**Measures:** accuracy; wrong answers accepted and correct answers rejected; coverage and abstention; errors caught; reviewer precision and recall; error correlation and rescue rate between participants; model calls and cost; and **variation across draws**. Each configuration is run with many seeds over the same tasks; one favourable draw is not evidence.

**Order of work:**

1. Mock models first, to check that the metrics can tell the configurations apart without spending any GPU time.
2. Then a small real pool of 4–5 open models of at most 8B parameters, loaded one after another by Ollama on one T4 (slower, but within a free GPU).
3. Configuration C's independence is **simulated**, because one person runs every "operator"; reports must say so.

## 10. Open questions

1. **Operator independence without a central identity authority** (§7): what evidence moves a pair from "declared" to "attested"? This is the hardest question here, and the spec already lists it as unresolved (§21: Sybil resistance, independence).
2. **Calibration tasks:** who supplies them, how they stay indistinguishable from ordinary tasks, and how their answers stay secret in an open federation.
3. **Choosing k and the randomness source** for Phase 2, and their liveness trade-offs.
4. **Withdrawal policy:** when repeated withdrawals should affect eligibility, under a rule set in advance.
5. **Cost:** assembling participants for every workflow adds coordination, latency and variation between runs. The experiment should measure these rather than assume them away.

## 11. Alternatives considered

| Alternative | Why rejected |
|---|---|
| Keep fixed roles set by operators | Self-selection breaks independence; a permanent coordinator; locks in poor fits |
| Nodes volunteer for roles | Self-selection is precisely the attack |
| Pick the best-scoring node for each role | Creates a privileged reviewer class and a universal score (§4.6); concentrates authority |
| A committee assigns roles | A sovereign authority (§1.1) and a single point of capture |
| Seed = ledger head hash + task ID, both known in advance | Can be predicted, and requester or block producer can grind for a favourable result (§4.1 fixes the ID before the seed exists) |
| Draw over nodes, not operators | 50 nodes would give 50 tickets (§9.7) |
| A fresh draw for every workflow step | Loses continuity in long work; rotation per workflow keeps the benefits |

## 12. Consequences

**Positive**
- No participant can choose its role, and no node is necessary for a reproducible conclusion.
- Independence becomes a property of how participants are *selected*, not only a label checked after the fact.
- Reviewer quality can be measured and used without creating a privileged class.

**Negative or costly**
- More ledger operations and coordination per workflow, and more variation between runs.
- In Phase 1 the randomness is a stand-in and independence is declared only. Both limits are stated in every record that depends on them.

**Proposed spec v0.4 wording** (new §6.5, "Task-scoped role assignment"):

> Workflow roles (hypothesis, independent derivation, adversarial review) are task-scoped responsibilities, not identities. For each workflow the protocol selects eligible operators by a deterministic draw from randomness unavailable when the workflow was registered, applying published independence and eligibility constraints, and issues task-scoped capabilities to the selected nodes. No participant may choose or decline its way into a role. Synthesis is a deterministic, reproducible computation that any member may perform. When constraints cannot be met, the protocol records that fact and never silently weakens them.

## 13. Phase 1 implementation notes

Where the implementation refines the text above, and why. The design document ([`PHASE1_DESIGN.md` §3.1](../phase1/PHASE1_DESIGN.md#31-role-assignment-adr-0001)) describes the result.

1. **Seed stand-in.** The plan in §9 took the ledger head hash at *h + k*. The implementation uses a stand-in beacon whose round *r* is `H(beacon_seed ‖ r)`, recorded as `beaconRound` operations; the first round fixes the beacon seed for the ledger. Both stand-ins are equally weak against a local writer. The beacon form was chosen because, like the real beacon that will replace it, its values do not depend on the ledger's contents: a requester cannot steer the seed by choosing what it registers, and two runs that differ only in their constraints see the same randomness, which makes the §9.1 comparisons paired rather than confounded by different draws. Its weakness: anyone who knows the beacon seed can compute every future round.
2. **Independent derivation, preferred under default independence.** §4.4 makes model-family independence of the derivation contributor required only for `reproduced`. The draw now *tries* for an independent contributor first and falls back only if the pool has none, recording that the outcome can be at most `supported`. This is not a weakening, because the default rules never required it, but without it a constrained draw paired same-family models about one time in seven in the mock pool.
3. **Reviewer eligibility uses two rates.** §6.3 gave the rule as a threshold; the first implementation used one error rate over all calibrated reviews and the mock experiment showed why that fails: a reviewer that accepts everything looks good whenever most hypotheses are right. Eligibility now judges the missed-error rate (over wrong hypotheses) and the false-rejection rate (over right ones) separately, as §6.1 lists them, each only once it rests on `min_reviews` cases.
4. **Calibration tasks.** Every task whose hypothesis gets a definitive objective result counts as calibration. Reviewers are not told which tasks those are, but no separately managed hidden set exists yet (§6.2, §10).
5. **Unavailability claims.** The requester may record an assigned node as unavailable; Phase 1 cannot verify that claim, so a dishonest requester could use it to push the draw down the ranking. It cannot choose the replacement, which is the next operator in the ranking, and every such claim is in the ledger with the requester's signature.
6. **`wait` does not retry.** A workflow under the `wait` policy is reported as `pending`; drawing again from a later pool is left to the requester registering a new workflow.
7. **The review verdict changes no status.** Synthesis records it as dissent only, as before this ADR. Reviewer eligibility therefore changes who reviews, and the reviewer measures, but not accuracy. Whether the verdict should carry weight is a question for the real-model experiment.

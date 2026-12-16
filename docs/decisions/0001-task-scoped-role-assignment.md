# ADR 0001: Task-scoped role assignment

- **Status:** Accepted (2026-12-07). Phase 1 implemented; see [§13](#13-phase-1-implementation-notes) for where the implementation refines this text. [Amendment 1](#14-amendment-1-contributor-eligibility) (contributor eligibility) is **accepted** in its revised form, mode `paired_contributors` (configuration F), which is now the default ([§14.8](#148-adoption)).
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
2. **Calibration tasks:** who supplies them, how they stay indistinguishable from ordinary tasks, and how their answers stay secret in an open federation. **Supply and proof: §17;** scoring tasks without a check against sealed answers is still open.
3. **Choosing k and the randomness source** for Phase 2, and their liveness trade-offs.
4. **Withdrawal policy:** when repeated withdrawals should affect eligibility, under a rule set in advance. **Decided for solving roles in §15;** unavailability claims and review withdrawals stay open.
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

**Proposed spec v0.4 wording** (new §6.5, "Task-scoped role assignment"). Written into [spec v0.4](../architecture/DGI_Architecture_System_Design_Specification_v0.4.md#65-task-scoped-role-assignment), approved 2026-12-14, together with §14.8:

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

## 14. Amendment 1: contributor eligibility

- **Status:** **Accepted** (2026-12-09) in the revised form of §14.7, configuration F (mode `paired_contributors`), with the scope and conditions of §14.8. The first form, configuration E (mode `eligible_contributors`, §14.2–§14.4), is **not adopted** and stays an experiment configuration. §14.1–§14.6 record E's design and reasoning, which F revises. Results: [contributor eligibility](../results/contributor-eligibility.md).

### 14.1 Context

The real-pool runs measured all four configurations of §9.1 on the same recorded answers. On math-confirm (201 tasks, the confirmation run), the fixed configuration A beat checked best-of-3 with p = 0.0023 ([result](../results/a-vs-best-of-3.md)), while B, C and D trailed best-of-3 in every one of their 20 seeds. A gives the hypothesis to the strongest solver in the pool and the derivation to a model that often gets right what that solver gets wrong. The draw does neither: it hands the solving roles to any node that meets the independence constraints, whatever its record.

The pool's models differ a lot as solvers. Their share of right first answers on math-confirm:

| Model | Right first answers |
|---|---|
| qwen2.5:7b | 113 of 201 (56%) |
| phi4-mini | 93 (46%) |
| gemma3:4b | 75 (37%) |
| llama3.1:8b | 65 (32%) |
| granite3.3:2b | 40 (20%) |

In run 3's constrained draw, granite3.3:2b proposed more hypotheses than any other node (59 of 201). phi4-mini proposed none and derived none: its lineage is declared `partial`, so it is never independent of anything, and the draw's preference for an independent derivation (§13 note 2) passes over it for both solving roles.

§6.1 already keeps contribution records per node, role and kind of task, and §6.3 already makes eligibility a published threshold. Phase 1 applies thresholds only to reviewers (§13 note 3). The solving roles have records but no rule.

### 14.2 Decision

**Fixed roles are not adopted**, although configuration A did best. They let anyone predict who checks whom, which is what the draw exists to prevent (§11, first three rows), and A was chosen after its results were seen. Instead:

1. **Contributor eligibility.** A node may be drawn for hypothesis or derivation on a kind of task only if its contribution record for that kind meets a published threshold: at least `min_contributions` contributions with a definitive objective result, of which at least `min_right_permille` passed. Hypothesis and derivation records are pooled, because both roles are an independent solution of the same task. It is a threshold, never a ranking: every node that meets it is in the draw with the same chance as before, and no "best" node is picked.
2. **Newcomers**, as for reviewers (§6.3): a node with fewer than `min_contributions` such contributions is eligible for default workflows, so it can build a record, and not for `strict` ones.
3. **Minimum pool.** If fewer than `min_contributor_operators` distinct operators are eligible for the solving roles of a workflow, the draw does not run over the few that are left: a draw over two nodes is a fixed assignment that anyone can predict. The protocol records `insufficientParticipants` with the unmet constraint `contributor_pool`, and the workflow follows its policy (§4.5). Under `run_weaker` it runs without the contributor threshold and is labelled weaker.
4. **The draw is otherwise unchanged:** the same seed, ranking, independence constraints, preference for an independent derivation, reviewer eligibility and replacement rules.

The rule's parameters are part of a workflow's requirements and recorded with every assignment, like the reviewer thresholds. They are changed through governance, never case by case.

### 14.3 What it does not do

- **It does not choose pairs for complementarity.** Some of A's gain comes from gemma3:4b being right on 19% of the tasks qwen2.5:7b got wrong, not from either model's own accuracy. Scoring pairs needs records per pair, which grow slowly and are easier to game than one node's record. It is an open question (§14.6), to be taken up only once this amendment has been measured.
- **It does not give the review verdict weight.** That stays as in §13 note 7.
- **It does not settle gaming.** A node can do well on tasks with an objective check and badly elsewhere. That is §6.2's problem for reviewers too, and the same answer applies: records per kind of task, and hidden calibration tasks (§10).

### 14.4 The experiment

A fifth configuration joins §9.1:

| Configuration | Purpose |
|---|---|
| E. D plus contributor eligibility | the effect of excluding weak solvers from the solving roles |

Phase 1 values, set before any run of E: `min_contributions = 20`, `min_right_permille = 300`, `min_contributor_operators = 3`. **These were chosen knowing the accuracies in §14.1**; on math-confirm they would exclude granite3.3:2b alone, once its record is long enough. Records build up during the run, as for D: each workflow's draw sees the records of the workflows before it, and early workflows treat every node as a newcomer.

Two stages:

1. **Exploratory: replay on recorded answers.** Run E on the math-confirm reviews-only recording (no GPU needed). Because the thresholds were set knowing these answers, this stage can only show whether E is worth confirming. It cannot confirm it.
2. **Confirmation: new tasks.** A new task set from the same generator with a new seed, recorded once on Kaggle. Fixed before that run, and written into `docs/results/` before it starts: E is **kept** if, on the new tasks, (a) E's accuracy is above D's, seed by seed on the same beacon values, in at least 15 of 20 seeds, **and** (b) E is behind checked best-of-3 in at most 10 of its 20 seeds (B, C and D were behind in all 20 on math-confirm). Otherwise it is **not kept**, and the reasons are recorded.

The thresholds are not retuned between the stages. If stage 1 suggests other values, they get a new configuration and a new confirmation on new tasks.

### 14.5 Consequences

**Positive**
- The solving roles go to nodes with evidence that they can solve this kind of task, without a fixed assignment, a ranking or a privileged class.
- It uses records the protocol already keeps (§6.1) and the threshold form already used for reviewers (§6.3).

**Negative or costly**
- Fewer eligible nodes make the draw more predictable. The minimum pool limits this, but in a small pool it can turn many workflows into `insufficientParticipants`.
- A new node needs `min_contributions` default workflows before it can take part in strict ones.
- A strong model that also runs as several operators gains more draws. That is §7's open problem, and the threshold does not make it worse or better.

### 14.6 Open questions

1. **Pair complementarity** (§14.3): whether and how the draw should prefer pairs that rescue each other's errors, without per-pair rankings.
2. **Threshold values beyond Phase 1:** a fixed share suits one pool and one kind of task. Whether the threshold should be relative to a published baseline for the kind of task is left to the first multi-operator pool.

### 14.7 Revision 1: paired records (configuration F)

- **Status:** Accepted (2026-12-09), see §14.8. Proposed after E's exploratory replay. E is not changed or retuned (§14.4): F is a new configuration with its own confirmation. Its own exploratory replay met part (a) of §14.7.5 and not part (b), so stage 2 has not been run as planned ([result](../results/contributor-eligibility.md#f-stage-1-exploratory-replay-on-math-confirm)). It is to be confirmed instead with records carried over (§14.7.6).

#### 14.7.1 Why

On the math-confirm replay ([result](../results/contributor-eligibility.md#stage-1-exploratory-replay-on-math-confirm)), E beat D in all 20 seeds but stayed behind checked best-of-3 in 16. Three likely causes were recorded there, and a fourth follows from the rule itself:

1. **A fixed share sits too close to the models.** 30% lies between llama3.1:8b (32%) and granite3.3:2b (20%), so over 20–40 answers chance alone moves nodes across it.
2. **The record follows the tasks, not the node.** math-confirm comes in category blocks, and a block of hard tasks lowers every node's share at once.
3. **An excluded node stops building a record**, so whether it comes back depends on the others falling, not on its own work.
4. **A short pool drops the rule entirely.** When fewer than three operators were eligible, E ran the workflow without any threshold (63 of 201 workflows on average), so for those workflows the rule kept no one out.

#### 14.7.2 Decision

F is D plus this rule for the hypothesis and derivation roles:

1. **Paired record.** For each node and kind of task, the registry counts the workflows where both answers got a definitive objective result, and of those, the ones the node **won** (it was right, its co-solver wrong) and **lost** (the reverse). Both answers are to the same task, so a hard task counts against both or neither, and the order of tasks no longer matters (cause 2). The counts come from the synthesis records, like every other record (§6.1).
2. **Excluded only on evidence.** With at least `min_discordant` won-or-lost pairs, a node is excluded when the one-sided exact sign test on them gives p ≤ `max_p_permille`/1000: it loses to its co-solvers more often than chance allows. There is no share to cross by luck (cause 1). Winning is never held against a node. The test is computed as an exact fraction, so every member gets the same result.
3. **Newcomers**, as before: below `min_discordant` such pairs a node is eligible for default workflows, not for strict ones.
4. **Minimum pool by re-admission.** If fewer than `min_operators` operators have an eligible node, excluded nodes are re-admitted in order of the weakest evidence against them (the highest p first, then node id), skipping nodes whose operator already counts, until the minimum is met. The draw then runs over that set and is **not** labelled weaker: every node in it is either eligible or the least clearly weak, and the draw still spans `min_operators` operators, which is what the minimum exists for (§14.2, item 3). Re-admitted nodes are listed in the role assignment (`readmitted`). Only when even re-admission cannot reach the minimum, or in a `strict` workflow, where re-admission is not used, does the workflow fall back to `contributor_pool` as in §14.2 (cause 4). A re-admitted node also builds its record again, which partly answers cause 3.
5. **Otherwise as D**: the same seed, ranking, independence constraints, preference for an independent derivation, reviewer eligibility and replacement rules. It is still a threshold, not a ranking: every eligible node has the same chance in the draw, and no best node is picked.

The paired records travel in the frozen pool only for workflows in this mode, so the pools of ledgers written before F, and their hashes, are unchanged.

#### 14.7.3 What it does not do

- **It does not judge pairs.** A node is compared with whichever co-solvers it drew, pooled. A node that happens to draw strong partners loses more often; the test only excludes it when the losses are clearly beyond chance. Choosing pairs for complementarity stays open (§14.6, item 1).
- **It does not fix cause 3 fully.** A node excluded with strong evidence does not solve again unless the minimum pool needs it.
- **It can exclude a node that is only somewhat weaker,** once its record is long enough. A long losing record means the node loses to its co-solvers in general, not just in a short streak.

#### 14.7.4 Values

Phase 1 values, set before any run of F: `min_discordant = 10`, `max_p_permille = 50` (a one-sided 5% test), and `min_operators = 3` as in E. **They were chosen knowing the math-confirm accuracies in §14.1 and E's replay.** They are conventional choices, not tuned to these answers. 5% is the usual one-sided level. With 10 decided pairs, a node that wins one of them is excluded (p = 1.1%) and a node that wins two is not yet (p = 5.5%). The minimum of 10 keeps a short losing streak, such as 0 wins in 5 (p = 3.1%), from excluding anyone.

#### 14.7.5 The experiment

Configuration F joins the experiment next to A–E, in the same two stages as §14.4:

1. **Exploratory: replay** on the math-confirm reviews-only recording. Because the values were set knowing these answers, this stage can only show whether F is worth confirming.
2. **Confirmation: new tasks.** F is **kept** if, on a new task set recorded once on Kaggle, (a) F's accuracy is above D's, seed by seed on the same beacon values, in at least 15 of 20 seeds, **and** (b) F is behind checked best-of-3 in at most 10 of its 20 seeds. Otherwise it is **not kept**. These are E's criteria, unchanged. If both E and F are tested on the same new tasks, each is judged on its own criteria, and the report says that two configurations were tested.

No retuning between the stages. Other values would be yet another configuration.

#### 14.7.6 Records carried over

- **Status:** **Accepted** (2026-12-09), with F's adoption (§14.8). Proposed the same day, after F's exploratory replay. It changes how F is tested, not F's rule or values. Tested 2026-12-09 on math-confirm2: F **met** both parts of §14.7.5 with records carried over (more accurate than D in 20 of 20 seeds, behind checked best-of-3 in 4), and failed part (b) without them (behind in 17). It stayed below the fixed assignment A ([result](../results/contributor-eligibility.md#f-with-records-carried-over-warm-start)). F was adopted on this result (§14.8).

In F's exploratory replay every seed started with empty records. A node is judged only after 10 decided pairs, so for roughly the first third of the 201 tasks every node solved as freely as under D ([result](../results/contributor-eligibility.md#f-stage-1-exploratory-replay-on-math-confirm)). A running federation does not start empty: its records come from the work it has already done (§6.1). Measuring F from empty records measures mostly its learning phase.

The test therefore lets the records start from earlier work. Every run first works through a set of **warm-up tasks** under the same configuration and seed, unmeasured, then the measured tasks. The warm-up builds the performance and pairing records exactly as live work would: the same rules, the same ledger, nothing copied in by hand. Only the measured tasks count, and the baselines use only them. Every configuration gets the same warm-up, so D's reviewer eligibility starts warm too.

The warm-up tasks must not be the measured ones. Their answers may be ones the rule was designed on, since they only build records. Both sets must have been recorded with the same prompts and settings (`dgi experiment --warm-up-tasks … --warm-up-replay …` refuses otherwise).

The test and its criteria are fixed in the [results](../results/contributor-eligibility.md#f-with-records-carried-over-warm-start) before any run. They are the criteria of §14.7.5, on new tasks.

### 14.8 Adoption

- **Status:** Accepted (2026-12-09).

#### 14.8.1 Decision

**Mode `paired_contributors` (configuration F, §14.7) is the default role assignment.** It is used for every workflow, unless a config sets another mode or is a three-node config with fixed roles (§13, `PHASE1_DESIGN.md` §3.1), which stays fixed as before.

Why F, and why over the alternatives:
- **Against D,** the ADR's design up to now (§6.3), **and C,** the former code default: F was more accurate than D in 19 of 20 seeds on math-confirm, and in 20 of 20 on math-confirm2 both with records carried over and without them. It was also more accurate than C on average in each of these runs. It never accepted a wrong answer, in any run or seed. A new federation with empty records is therefore no worse off under F than under D.
- **With records carried over,** F also kept up with checked best-of-3 of the strongest model: ahead in 15 of 20 seeds, behind in 4. That met the rule fixed before the run (§14.7.6).
- **E** is not adopted. F did at least as well. E dropped its threshold altogether whenever the pool ran short, in 131 of 201 workflows on math-confirm2 without records carried over.
- **A** (fixed roles) did better than F on both new task sets, but it is not a candidate. Fixed roles are what this ADR replaced, because anyone can predict who will hold which role (§1, §3). A stays the reference for what a hand-picked assignment reaches on a pool.

#### 14.8.2 Scope and conditions

1. **Kinds of task with an objective check.** Pairing records count only workflows where both answers got a definitive objective result (§14.7.2). For other kinds of task no node is ever judged, every node stays a newcomer, and F works exactly as D. That is harmless, but it means F adds nothing there.
2. **Strict workflows.** Under `independence = "strict"` F applies as §14.7.2 defines it: newcomers are not eligible, nothing is re-admitted, and a short pool falls back to `contributor_pool` (a weaker label, or `insufficientParticipants` under the wait or cancel policies). F never relaxes an independence constraint.
3. **Independence cost in default workflows.** F narrows the solving pool to the stronger solvers. The draw's preference for an independent derivation contributor (§13, item 2) then finds none more often and falls back, so fewer outcomes can be `reproduced`. On math-confirm2 with records carried over, F reached `reproduced` 25.8 times per seed against D's 34.6, and established 112 of 201 pairs as independent against D's 201. Part of this comes from that pool: phi4-mini's lineage is declared only as partial, so it is never independent of anything (§4.4), and F gave it more solving roles because it solved well. The cost is accepted for default workflows. A requester who needs independence uses strict workflows.
4. **Values as tested.** `contributor_paired_min_discordant = 10`, `contributor_paired_max_p_permille = 50` and `contributor_min_operators = 3` (§14.7.4). They change only after a new test on fresh tasks, fixed before it runs, like the one in §14.7.6. The reviewer-eligibility values (§6.3) are not part of this decision. The real-pool runs used `reviewer_min_reviews = 3` (the pool config), against a code default of 10.
5. **Records come only from the federation's own ledger** (§14.8.3). They are never imported from another federation, a file or a replay.

#### 14.8.3 Starting with records: calibration tasks

A new federation, or a new kind of task, starts with empty records. F then works as it did in the runs without records carried over: better than D, but mostly behind checked best-of-3. To start warm, the federation works through **calibration tasks** before it takes live work:

1. **Through the normal protocol.** Calibration tasks are registered, drawn, granted, answered, checked and synthesised like any other workflow, under the same configuration. The performance and pairing records they build are counted by the registry from the synthesis records (§6.1). They are in the ledger and replay like everything else. Nothing is copied in, and no record is marked as special. In Phase 1 this is `dgi run --state-dir DIR --tasks CALIBRATION` followed by live work on the same `DIR`. In replay, `dgi experiment --warm-up-tasks` does the same.
2. **Objective checks.** Only tasks with a definitive objective check build pairing records, so a calibration set is made of such tasks, of the kinds the federation will take.
3. **Unseen until run.** A published set could be memorised or looked up, and an operator who knew it could build a record its model has not earned. Calibration tasks are generated fresh, from a seed that is not announced, and published only after they have been run. Phase 1 has no hidden or separately managed task set (§6.2, §13 item 4), so this is not yet enforced, only stated. **Now verifiable in the ledger (§17).**
4. **Size.** The tested warm-up was 201 tasks for a pool of five nodes. A node is judged only after 10 decided pairs, which took roughly 25 of its own answers on math-confirm. A smaller set, or a larger pool per set, is untested.
5. **Labelled.** The ledger shows calibration workflows as ordinary workflows. Reports and the network's own record name the calibration set used, so a reader can tell which records it built.

#### 14.8.4 What this does not claim

- **That F matches roles chosen by hand.** A was ahead of F's mean on both new task sets (59.2% against 56.5% on math-confirm2 with records carried over).
- **That it holds beyond the setting tested:** five small models from five declared operators, one person running all of them, generated maths tasks. A larger pool, other kinds of task, and operators who are really independent are untested.
- **That it is hard to game.** Pairing records compare answers checked objectively, so no node can make another node's answer wrong. But three routes are not examined: operators who run several nodes (§7), withdrawing from tasks a node expects to lose (withdrawals are counted in the public record, §5, but are not counted against the pairing record), and knowing calibration tasks in advance (§14.8.3, item 3).

#### 14.8.5 Consequences

- `SelectionConfig` and configs without a mode now use `paired_contributors`, and so do the example pool configs. Three-node configs with fixed roles are unchanged.
- Ledgers written before this change replay unchanged. Pairing records travel in the frozen pool only for workflows in this mode (§14.7.2), and older workflows keep the requirements they were registered with.
- `dgi eval` and `dgi run` on a pool config now run F. `dgi experiment` still sets each configuration's mode itself, so its results are unaffected.

#### 14.8.6 Open questions

1. **Pair complementarity** (§14.6, item 1). A is still ahead, and it pairs a strong solver with a model that often rescues it. Whether the draw can prefer such pairs without a fixed assignment or a ranking is the next question. **Tried in §16** as configuration G, which avoids pairs whose errors coincide; it made no difference on the replay and is not adopted. Preferring pairs that rescue each other without a ranking was **tried in §19** as configuration H, after a ceiling analysis that expected little gain on this pool. It passed its exploratory stage with a small gain, failed its confirmation, and is not adopted.
2. **A hidden calibration set** (§14.8.3, item 3), and how a federation proves that its calibration tasks were unseen. **Proposed in §17:** commit before running, reveal after.
3. **Lineage and reproduction.** A pool whose nodes all declare their lineage fully would show how much of the independence cost (§14.8.2, item 3) belongs to F itself. **Declarations done (2026-12-14):** every node of the pool configs now declares its lineage from its model card (`lineage_source`), so all 10 pairs of the five-model pool can be established as independent. The rule: *declared* means the card names the base model and its maker. Training on other models' outputs is recorded in `synthetic_data`; a named teacher (`synthetic_teachers`) counts as ancestry, and an unnamed one is a diversity warning only. Phi-4-mini had been *partial* because its card mentions synthetic data without naming its source, but the Llama 3.1, Granite 3.3 and OLMo 2 cards say the same, and only the Qwen2.5 and Gemma 3 cards do not mention it, so the old line was not applied consistently. With every pair of the pool independent, F's own independence cost on it is zero by construction. A replay of math-confirm2 with records carried over confirmed it: 201 of 201 pairs independent in every seed of every configuration, and F's reproduced count rose from 25.8 to 52.4 per seed ([results](../results/f-independence-cost.md#results)). The independence cost accepted in §14.8.2 item 3 came from phi4-mini's old label, not from F.
4. **Withdrawals and pairing records:** whether a withdrawal from a workflow should count as a loss for the purposes of §14.7.2. **Decided in §15:** an operator's own withdrawal from a solving role does.

## 15. Amendment 2: withdrawals in the paired record

- **Status:** **Replaced** by [ADR 0004](0004-liveness.md) (2026-12-16, proposed): a withdrawal is a liveness event and no longer counts as a lost pair; the liveness gate takes over this rule's job. Before that: accepted (2026-12-15), merged by the owner; it answered §10 item 4 for the solving roles, and §14.8.6 item 4.

### 15.1 Context

A selected node can leave a workflow in two ways, both recorded in the ledger (§4.3): its operator signs a **withdrawal**, or the requester records it as **unavailable**. Until now neither affected anything but the public count per operator. That left a route open under F (§14.8.4): a node that expects to lose a task to its co-solver could withdraw from it, keep its paired record clean, and stay eligible. Replacement is already deterministic, so withdrawing does not buy a better draw (§4.3); it only protects the record.

### 15.2 Decision

1. **An operator's own withdrawal from a solving role counts as a lost pair.** In F's paired record (§14.7.2), each withdrawal its operator signed from the hypothesis or derivation role, on a kind of task, counts as one pair the node lost on that kind. The same sign test then applies: repeated withdrawals exclude a node exactly as repeated losses do, and no separate threshold or second rule is needed.
2. **A requester's claim of unavailability does not count.** Phase 1 cannot verify it, and counting it would let a dishonest requester push a node out of the draw. It stays in the operator's public record.
3. **Withdrawals from the review role do not count.** They do not belong to a solving contest, and a reviewer that withdraws only delays the calibrated reviews its eligibility needs (§6.3).
4. **Counted from the ledger.** The registry counts withdrawals when it records them, per node and kind of task (`records["withdrawal"]`), like every other record, and adds them to the paired record in the frozen pool of F's workflows. A pool with no such withdrawal is unchanged, so ledgers written before this amendment replay unchanged.

### 15.3 Why a loss, and not something softer

- **Withdrawing must not be better than answering.** A node that answers and loses gets a lost pair. If a withdrawal counted for less, withdrawing from the tasks it expects to lose would be the better strategy.
- **It can be worse than answering.** If both answers would have been wrong, answering adds no pair, while withdrawing adds a lost one. That errs against the withdrawing node, which chose to leave.
- **One rule.** The sign test, its values and the re-admission order stay as adopted (§14.8.2 item 4). Nothing is retuned.

### 15.4 What it does not do

- **It does not catch silence.** A node that simply does not answer is recorded as unavailable by the requester (§13 item 5), which does not count (item 2). So a node can still avoid a task by going silent instead of withdrawing. Closing that needs evidence of liveness that both sides sign, which Phase 1 does not have. The public count per operator shows it, but no rule acts on it.
- **It does not affect modes other than F.** E's shares and D's reviewer rule are unchanged.
- **It is not measured.** No Phase 1 run has a withdrawal by an operator: the real-pool runs are replays, where every recorded answer is served. The rule is tested on the protocol, not on behaviour.

## 16. Amendment 3: pairs whose errors are correlated (configuration G)

- **Status:** **Not adopted** (2026-12-15). Its exploratory replay did not meet the first condition fixed for it: G was more accurate than F in 4 seeds and less in 7 ([results](../results/complementary-pairs.md#results)), so no confirmation was recorded. G stays an experiment configuration. §16.1–§16.4 record its design.

### 16.1 Context

The fixed assignment A stays ahead of F (59.2% against 54.6% on math-confirm2 with records carried over, [results](../results/f-independence-cost.md#results)). A's gain is not only a strong hypothesis node: gemma3:4b is right on a share of the tasks qwen2.5:7b gets wrong, so a wrong hypothesis is often met by a right derivation. A fixed assignment is not a candidate (§1, §3), and a ranking of pairs would create a privileged pair (§11). §14.3 left open whether the draw can prefer such pairs without either.

### 16.2 Decision

Configuration G (mode `complementary_pairs`) is F plus one **preference** for the derivation role:

1. **Co-failure record.** For each ordered pair of nodes and kind of task, the registry counts, from the synthesis records, the workflows where the two were the hypothesis and derivation contributors and both answers got a definitive objective result: how many, how often each was wrong, and how often both were (`records["co_failure"]`).
2. **Correlated only on evidence.** A pair is *correlated* when, with at least `min_pairs` such workflows, the one-sided exact test of the 2×2 table of right and wrong answers (Fisher's) gives p ≤ `max_p_permille`/1000: the two failed together more often than their own error counts make chance. A weak node is not penalised for being weak (F already handles that); only errors that coincide count.
3. **A preference, never a requirement.** The draw first looks for a derivation contributor that is both independent of the hypothesis contributor and not correlated with it. If the pool has none, it drops the correlation preference first, then independence as before (§13 item 2). Dropping a preference is not a weakening: nothing is required, so no workflow is labelled weaker or held up.
4. **Not a ranking.** Every uncorrelated pair has the same chance in the draw; no pair is chosen for being best. A pair is only ever set aside, on evidence, as one whose errors coincide.
5. **Recorded.** G's role assignments list the pairs the test showed to be correlated at that point (`correlated_pairs`), so anyone can recompute the draw. Pools of other modes do not carry the co-failure records, so their ledgers are unchanged.

**Values,** set before any run of G and not tuned to any result: `min_pairs = 20`, `max_p_permille = 50` (a one-sided 5% test), the same level as F's (§14.7.4).

### 16.3 What it does not do

- **It does not pick A's pair.** It sets aside pairs whose errors coincide; it does not seek pairs that rescue each other. Whether that recovers part of A's gain is what the test is for.
- **It learns slowly.** A pair needs 20 shared workflows before it is judged, and a pool of five nodes has 10 pairs. Records carried over (§14.7.6) help; a new federation starts with none.
- **It does not change F's eligibility rule,** its values, or the review.

### 16.4 The test

Fixed before any run, in [complementary-pairs.md](../results/complementary-pairs.md): an exploratory replay on recorded answers, then, only if it suggests G is worth it, a confirmation on new tasks under the criteria F met (§14.7.5), with G in place of F and F in place of D.

## 17. Amendment 4: hidden calibration sets, committed before they run

- **Status:** Accepted (2026-12-15), merged by the owner. Answers §10 item 2 and §14.8.6 item 2 for who supplies calibration tasks and how a federation shows they were unseen. Scoring tasks that have no check (§17.4) is proposed in §18.

### 17.1 Context

Calibration tasks build the records that eligibility rests on (§6.2, §14.8.3). They are only worth something if no node knew them before it answered: a node that knew a task's answer could build a record its model has not earned. §14.8.3 item 3 stated the condition (generated from a seed that is not announced, published only after they have run) but nothing enforced it, and no one could check it afterwards.

### 17.2 Decision: commit, run, reveal

1. **Any party can supply a set.** A *supplier* prepares tasks in private, for example from a benchmark generator with a seed it keeps to itself, and signs with its own key. It needs no role, and there can be many suppliers.
2. **Commit first.** Before any of them runs, the supplier records a `commitCalibration` operation: a hash of the set's task hashes and a secret salt, the number of tasks, and its public key. The tasks themselves are not in it.
3. **Run as ordinary work.** The tasks are registered as ordinary workflows, by any requester, mixed with live work. Nothing in the ledger marks them; a node sees an ordinary task.
4. **Reveal after.** Once every task of the set has run, the supplier records `revealCalibration` with the salt and the task hashes, signed with the same key. The registry accepts it only if
   - it matches the commitment;
   - every task has at least one workflow, and every such workflow was **registered after the commitment**: no workflow on any of these tasks existed before it;
   - every such workflow has **finished** (synthesised, or ended without enough participants), so the reveal cannot leak a task that is still to run.
5. **Labelled.** The registry then labels those workflows with the set (`calibration_set`), so reports and `dgi verify-ledger` name the calibration set that built a node's records (§14.8.3 item 5).

Phase 1 commands: `dgi calibration commit` (writes the salt and the supplier's key to a private file), `dgi run`, then `dgi calibration reveal`.

### 17.3 What it shows, and what it does not

- **Shown by the ledger alone, to anyone who replays it:** the set was fixed before any of its tasks ran, no task of it had run in this ledger before, and it was not revealed until all of it had run.
- **Not shown:** that the supplier did not leak the tasks outside the ledger, or that the tasks were not public elsewhere (a generator with a secret seed makes that unlikely, not impossible). Several independent suppliers limit what one leak can do, since a node does not know which tasks are whose.
- **It does not change how records are counted.** On kinds of task with an objective check, every workflow already counts (§13 item 4); the set adds the proof that calibration ones were unseen, and the label.

### 17.4 Tasks without a check (now §18)

The main use of a hidden set, in §6.2, is to calibrate where there is no objective check: tasks whose answers only the supplier knows, sealed until the reveal. The commitment can already cover sealed answers (they would go into the hashed content). Scoring nodes against them needs each node's answer in the ledger; synthesis records keep only the accepted answer and whether the derivation agreed. That is the next step: §18.

## 18. Amendment 5: sealed answers, for tasks without a check

- **Status:** Accepted (2026-12-15), by the owner, after its test on the real recordings. Answers §17.4. On the real six-model recordings of both no-check sets, every finished workflow was scored, every scored answer agreed with the evaluation harness, and the records held exactly what the syntheses and the scores add ([results](../results/sealed-answers.md#repeated-runs-2026-12-15-all-four-conditions-met)). The first runs found a missing answer counted twice; §18.2 item 4 was corrected before the repeat.

### 18.1 Context

Where a task has no objective check, nothing in Phase 1 settles whether an answer was right, so the records that eligibility rests on (reviews calibrated, answers right or wrong, pairs won or lost) do not grow at all on those kinds of task. The factual tasks of the no-check tests were scored only by the evaluation harness, against reference answers the ledger never saw. §6.2 named the answer: hidden calibration tasks whose answers only their supplier knows. §17 made the hiding verifiable; this amendment adds the answers.

### 18.2 Decision

1. **Seal the answers with the set.** A supplier can commit to the full tasks, reference answers included, not only to their hashes. The commitment then covers each task's checks and accepted answers. The commit operation is unchanged; only what is hashed into it grows. Sets without sealed answers keep the §17 commitment exactly.
2. **Unseal at the reveal.** The reveal then carries every task in full (`sealed_tasks`). The registry accepts it only if each task is the one with that task hash (what nodes saw) and the whole matches the commitment, so a supplier cannot change an answer after seeing how nodes answered.
3. **Score after the reveal, from the nodes' own answers.** Anyone holding the nodes' answers records `scoreCalibration` for a workflow of the set whose task has no check. It carries the hypothesis and the derivation answers exactly as stored. The registry checks each against the content hash its node signed in the workflow's checkpoint, so the submitter cannot change what is scored, then scores it against the sealed reference with the same typed comparison the evaluation uses (`answer_type`, [PHASE1_DESIGN §5](../phase1/PHASE1_DESIGN.md#5-objective-verification-adapters)). An answer is right if it matches an accepted answer, wrong if it is told apart from all of them, and not scored otherwise. A missing answer (the provider failed) is not scored against the sealed answer: the synthesis has already settled it, because a missing answer fails even where there is no check (the Phase 1 rule).
4. **Count it as a complete check would have.** The synthesis already counted the review and both contributions, and settled whatever its checks settled: on a task without a check, only a missing answer, which fails. The score settles only the rest. The review becomes calibrated (a correct or false rejection, a missed error, a correct acceptance, or unclear) if the synthesis left the hypothesis unsettled. Each answer it left unsettled counts as right or wrong (`sealed_right`, `sealed_wrong` in the contribution record, which contributor eligibility counts with complete checks). The pair and co-failure records grow from both answers together, settled by either, unless the synthesis settled both and so counted the pair already. Each workflow is scored once. The synthesis record and its status are unchanged: the status was decided when the workflow ran. (Corrected 2026-12-15 after the first real runs, which found a missing answer counted by both: [sealed-answers.md](../results/sealed-answers.md#results).)
5. **Only tasks without a check.** A task with a check was scored by its synthesis; scoring it again is refused.

Phase 1 commands: `dgi calibration commit --sealed`, `dgi run`, `dgi calibration reveal`, then `dgi calibration score` (reads the artifact store in the state directory; needs no secret). `dgi verify-ledger` reports how many workflows were scored.

### 18.3 What it shows, and what it does not

- **Shown by the ledger alone:** the answers were fixed before any task ran, the nodes' answers scored are the ones they signed, and every count follows from the ledger.
- **Not shown:** that the reference answers are right. A supplier who seals a wrong answer harms every node that answered rightly. Several suppliers, and records kept per kind of task, limit what one can do, but a supplier's answers are trusted, not checked. The same holds for leaks outside the ledger (§17.3).
- **Answers held off the ledger.** Scoring needs the answers themselves, which live in the artifact store; the ledger holds only their hashes. If no one keeps them, a workflow cannot be scored. The score itself puts them in the ledger.
- **Timing.** The records grow at the score, after the reveal, not when the tasks ran, so a set calibrates the workflows registered after it.

## 19. Amendment 6: derivation partners that rescue (configuration H)

- **Status:** **Not adopted** (2026-12-15). Built, and kept as an option (`rescue_pairs`); F stays the default. Stage 1 of its test (exploratory, math-confirm2) met both conditions: H above F in 7 seeds, below in 1, equal in 12, mean 55.02% against 54.63%. Stage 2, the confirmation on the new set math-confirm3, met neither: H above F in 4 seeds, below in 0, equal in 16 (at least 15 needed), and behind checked best-of-3 in 16 seeds (at most 10 allowed); mean 53.62% against 53.33% ([rescue-pairs.md](../results/rescue-pairs.md#results)). The ceiling analysis below was run first, and the small gain is what it led us to expect.

### 19.1 Context

§16 tried to approach A's advantage by avoiding pairs whose errors coincide (G), and G matched F. Avoiding correlated errors is not the same as seeking rescue. A pair can have uncorrelated errors and still rarely produce a right answer, because a weak partner is wrong most of the time anyway. Two nodes can also share most of their mistakes and still rescue each other where it matters. What the final answer depends on, on a task with a complete check, is **rescue**: when the hypothesis node is wrong, the derivation node is right, the workflow is refuted, and the derivation's answer, which passed the check, is accepted. G's test corrected for each node's own error rate, so it could not see this. It was also symmetric, while rescue is not: d can rescue h without h rescuing d.

### 19.2 Decision

Configuration H (mode `rescue_pairs`) is F plus one **preference** for the derivation role:

1. **No new records.** G's co-failure records (§16.2 item 1) already hold, for each ordered pair (h, d) and kind of task, how often h was wrong (`self_wrong`) and how often both were (`both_wrong`). d rescued h in `self_wrong − both_wrong` of h's failures.
2. **A poor rescuer only on evidence.** Partner d is a *poor rescuer* of h when, with at least `min_failures` of h's failures alongside d, the one-sided exact test (Fisher's) shows d rescued h less often than h's other partners did together: p ≤ `max_p_permille`/1000 (`dgi.selection.rescue_p`, `poor_rescuer`). Rescue is read in h's direction only.
3. **A preference, never a requirement, and not a ranking.** The hypothesis node is drawn as in F. The draw then looks for a derivation node that is independent of it and not a poor rescuer of it, and among those every partner has the same chance. No partner is chosen for being the best rescuer. If the pool has none, the rescue preference is dropped first, then independence, as in G. Dropping it is not a weakening.
4. **Recorded.** H's role assignments list the ordered pairs the test showed to be poor rescuers at that point (`poor_rescuers`, as `h>d`), so anyone can recompute the draw. Pools of other modes do not carry the co-failure records, so their ledgers are unchanged.
5. **Only where rescue means something.** On a task without a check, two answers that disagree are `disputed` and nothing is accepted, so rescue gives no answer there. H is for kinds of task with a complete check, and for no-check tasks calibrated with sealed answers (§18), whose scores feed the same records.

**Values,** set before any run of H and not tuned to any result: `min_failures = 5`, `max_p_permille = 50` (a one-sided 5% test). The floor is lower than G's 20 shared workflows on purpose. Each ordered pair gains a record only when the two are drawn together and h is wrong, so 5 failures are about what a 201-task warm-up gives a pair. The exact test already accounts for the small numbers.

### 19.3 The ceiling, measured first

Before H was run, `dgi pair-ceiling` scored every ordered pair of the five-model pool on every task of math-confirm2 (201 tasks). It learned rescue from the math-confirm recording, as records carried over would (GitHub Actions *Replay a recording* runs 13 and 14, on the branch, CPU only). A pair is right on a task when its hypothesis or its derivation is right. Except for the fixed and best pairs, the hypothesis node is uniform, so the rows differ only in how the derivation partner is chosen:

| Choice | Accuracy |
|---|---|
| Derivation uniform among the other nodes | 48.1% |
| H's rule (learned on math-confirm) | 53.1% |
| The hypothesis node's best rescuer (learned on math-confirm; ranks partners) | 58.2% |
| The hypothesis node's best rescuer on these tasks (hindsight) | 58.2% |
| The hypothesis node's best rescuer per category of task (learned on math-confirm) | 56.0% |
| The hypothesis node's best rescuer per category of task, on these tasks (hindsight) | 59.5% |
| The fixed pair, A (qwen2.5:7b → gemma3:4b) | 59.2% |
| The best single pair in hindsight (phi4-mini → qwen2.5:7b) | 59.7% |
| Any node right (no choice of pair does better) | 63.7% |

For comparison, F's measured accuracy on the same tasks with records carried over is 54.6% ([results](../results/f-independence-cost.md#results)). F draws both solving roles from the stronger nodes, which these rows do not.

What it shows:

- **On this pool, rescue is mostly strength.** For every hypothesis node, the best rescuer is the strongest node, qwen2.5:7b (it rescued 33% to 46% of the other nodes' failures). The weakest, granite3.3:2b, is the worst (3% to 9%). Only qwen2.5:7b's own failures go to another partner (phi4-mini, 12%). Choosing the best rescuer is almost the same as choosing the strongest partner, and F already prefers the stronger solvers.
- **A's advantage is mostly its hypothesis node.** A fixes the strongest node, qwen2.5:7b (54.2% alone), as the hypothesis, and its partner rescued only 10 of qwen2.5:7b's 92 failures. The best a choice of partner can do with a random hypothesis node is 58.2%, below A.
- **No complementarity by category of task shows up.** Choosing each hypothesis node's partner separately for each of the eight categories of maths task, learned on math-confirm, gives 56.0% on math-confirm2: *less* than choosing it once (58.2%). In hindsight it gives 59.5%, a small in-sample gain that does not carry over to new tasks. On this pool, pairs that are complementary only on certain kinds of task, if they exist, are not visible in 200-task recordings.
- **H's rule recovers half the gap from uniform to the ceiling** (48.1% → 53.1%, ceiling 58.2%), mostly by setting aside the weakest partners, which F's eligibility also sets aside. So **H is expected to change little against F on this pool.** It is tested because the test costs only a CPU replay, because the expectation itself is worth checking, and because a pool whose nodes differ in kind rather than only in strength could behave differently.

### 19.4 What it does not do

- **It does not rank pairs or pick A's pair.** It only sets aside, on evidence, a partner that rescues a given hypothesis node worse than its other partners do.
- **It does not change F's eligibility rule,** its values, or the review.
- **It does not look within a kind of task.** Records are per kind of task (maths, code, general). Finer categories are not part of what the protocol sees, and adding them would split sparse records and let a node aim at a category.

### 19.5 The test

Fixed before any run, in [rescue-pairs.md](../results/rescue-pairs.md): an exploratory CPU replay on math-confirm2 with records carried over, F against H, as G's stage 1. Only if it suggests H is worth it, a confirmation on new tasks under the criteria F met (§14.7.5), with H in F's place and F in D's.

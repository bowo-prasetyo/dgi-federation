# ADR 0005: A third independent solver for agreed answers

- **Status:** **Accepted** (2026-12-16), by the owner, after its test and after ADR 0006 and its §7 closed the registry's trust in the third solver's recorded agreement. Built. Its test on workflow replays (§5) **met all three conditions**: on the hard factual set, `high_stakes` accepted answers that were wrong 6.9% of the time against 14.9% under the default, and kept 57.5% of the right ones ([third-solver.md](../results/third-solver.md)). `high_stakes` keeps `agreed: third_agrees`. Amendment 1 (§6), blindness on the ledger, is accepted as a design (2026-12-26). Its build (§7) is accepted (2026-12-26).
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

## 6. Amendment 1: the third solver is blind on the ledger too

- **Status:** **Accepted** (2026-12-26), by the owner, as a design, with the three recommendations of §6.7. Proposed 2026-12-26. Nothing is built. Its checks (§6.6) are fixed here, before any code.
- **Changes:** §2 items 3 to 5, [ADR 0006](0006-synthesis-substance.md) §7.2 items 1 and 2, and [ADR 0007](0007-consensus-boundary.md) §15.2 item 3 (a synthesis no longer cuts off an open third solver). Answers [ADR 0011](0011-gateways-on-the-ledger-and-the-network.md) §7 item 1.

### 6.1 What was found

§2 item 5 says the third solver sees neither answer. Its prompt does not hold them, so no recorded result is affected. But the ledger shows them to any node that looks, in two ways.

1. **The draw publishes both answers.** `assignCorroboration` carries the signed contents of the hypothesis, derivation and review, so that the registry can establish agreement (ADR 0006 §7.2). In a mock `high_stakes` run of 30 tasks, a third solver was drawn 10 times, and all 10 times both answers were in the ledger before it answered.
2. **A content hash gives the content away when the content can be guessed.** Each checkpoint publishes the plain SHA-256 of what its node signed. A review that accepts, as our prompt asks for it, holds a verdict, no concerns, the reviewer's own answer, and fields anyone knows. So guessing the answer and hashing is enough.
   - Tried on the mock with the reviewer's own answer filled in, as the real prompt asks, on questions whose answer is a year: 3 verdicts, 1,101 years and every model of the pool, under 2 seconds in all. **10 of 12 reviews were recovered from their hashes alone**, before any draw; 5 of those own answers were the agreed answer.
   - A hypothesis is harder to guess because of its free-text rationale. But a rationale may be empty, and a node running the same model with the same settings may produce the same text. The hypothesis's hash is public before the derivation answers, so the derivation's blindness (ADR 0001) has the same weakness.

Closing only the first would leave the answers one guess away. This amendment closes both.

### 6.2 Decision

**The contents are hidden until the third solver has answered.**

1. **Every signed content is blinded.** A node adds a field `blind` to each content it signs, in every role: 256 bits, as 64 hexadecimal digits, that only it can compute. It derives them from a signature it never publishes, over the workflow, the role and the grant, so a run stays reproducible. The checkpoint's hash then says nothing about the answer until the content is published. The field is never put in a prompt.
2. **`assignCorroboration` carries no content.** It is the requester's signed claim that the answers agree: `network_id`, `workflow_id` and the signature of the key that registered the workflow. Nobody else can ask for the draw. The registry still checks everything it can see: the policy asks for a third solver, the task has no objective check, the three roles have contributed, there is no synthesis, and none was drawn before.
3. **No synthesis while the third solver's role is open.** The registry refuses one until the third solver has contributed, or its role has moved on with no node left. So no one can publish the contents early, and a requester cannot cut a third solver off. A requester sends the synthesis only once the block with the third solver's checkpoint is final.

**The claim is proved afterwards.**

4. **The first synthesis is the proof.** It already carries every content, each checked against its checkpoint's hash, and the registry already recomputes it. From the same contents the registry now also works out the status without the third solver. If it is `agreed`, the claim was true. If not, it was false; the synthesis is still recorded, with the status its contents give, and accepts nothing, as today.
5. **The proof has a deadline.** It is the workflow's `synthesis_deadline`, counted from the height at which the third solver's role ends, or from the draw if it found no node. With no synthesis by then, the state machine itself ends the workflow with no status and records the claim as unproved. A later synthesis is refused. A requester that does not like the third answer can still withhold the synthesis, as today, but no longer for free.

**A false or unproved claim costs the requester, and never a node.**

6. **The third solver's silence is charged only when the claim is proved.** This keeps what ADR 0006 §7 fixed: a forced draw must not put a missed deadline on a node that was never asked. A `missed_deadline` or `no_answer` in this role still moves the role on at once, but its liveness event is held with the workflow. It is counted when the claim is proved, and dropped if the claim is false or unproved.
7. **The requester's operator is counted.** The ledger keeps, per operator, the claims made and those false or unproved. With at least 20 made and more than 10% of them bad, its requesters may not register new workflows whose policy has `third_agrees`, until the share falls. These are the numbers of the missed-reveal gate (ADR 0007 §11.4 item 3). *Corrected by ADR 0007 §44 (accepted 2026-12-26): over the gate they may register one such workflow at a time, since otherwise the share could never fall.*
8. **Such a policy needs a requester registered by an operator**, as a task with a real check already does (ADR 0007 §11.4 item 2). Otherwise nobody would answer for a false claim.

**Unchanged:** which node is drawn, the comparison, the synthesis record, the acceptance rule and the floor (§2 items 4 and 6 to 9). A workflow under another policy changes only in the `blind` field of its contents.

### 6.3 Alternatives considered

| | Hides the answers | Trust | Cost |
|---|---|---|---|
| **A. The requester claims, and proves later** (chosen) | yes | the requester's word for a while, then proved or charged | none in model calls |
| **B. Always draw the third solver**, with no claim | yes | none | a fourth call on every such workflow: 800 calls per seed against 635.65 on the hard set of §5 (+26%), and against 773.95 on the easy one (+3%) |
| **C. Checkers read the contents and attest that they agree** | from the ledger, not from the checkers | the checkers | more parties who know the answers, and a second round of messages before each draw |
| **D. A zero-knowledge proof of agreement** | yes | none | a proof system for our comparison code, which nothing here has; far more code than it protects |
| **E. Encrypt the contents in the draw, publish the key later** | yes | as A | as A, and larger blocks. The hashes already bind the contents, so it proves no more than A |

**B is the serious alternative.** It is simpler: items 2 and 4 to 8 fall away. It costs most where the third solver is needed least often, when few answers agree. A false claim under A cannot make an answer accepted; the most it does is waste one node's call, and it is counted. That is not worth a quarter more model calls.

### 6.4 What it does not close

1. **Someone who knows the answers can tell the third solver.** The requester and the reviewer know at least one answer, and each solver knows its own. No ledger rule stops them talking. What changes is that a node can no longer find the answers *alone*. Their operators hold no other role in the workflow (§2 item 4).
2. **Who the third solver will be can be worked out early**, from the draw's seed, by anyone. It makes item 1 easier to arrange. Naming a later beacon round for this draw would fix it, at the cost of waiting for that round. Not proposed here.
3. **The draw says that the two answers agree** and that the reviewer did not reject. It says nothing about what they are.
4. **The same task in two workflows.** When the first ends, its answers are public, and the second's solvers can read them. This holds for every role today. A requester that needs blind solvers registers a task once.
5. **A node that leaves out `blind`, or uses a guessable one,** exposes its own answer. The registry cannot tell before the contents are published. A synthesis whose contents lack a well-formed `blind` is still accepted: refusing it would punish the requester for a node's fault.
6. **A new operator can waste up to 20 draws** before the gate can close.

### 6.5 Consequences

- **Validators must upgrade together**, and ledgers written before it do not replay: `assignCorroboration` has another form, and the state holds more. Recorded results come from recordings, not ledgers, so they are unaffected.
- `assignCorroboration` shrinks by three contents. Each signed content grows by about 75 bytes.
- `high_stakes` needs a requester registered by an operator. The evaluation's requester is one.
- ADR 0006 §7.2 and ADR 0011 §2 item 6 get a note pointing here once this is built.

### 6.6 Checks, fixed before it is built

1. **The answers are not on the ledger before the third solver has answered.** In a mock `high_stakes` run, at the block before each third solver's checkpoint, no operation in the ledger holds the text of a content or an answer field. The same test fails on the code before this amendment (10 of 10 draws).
2. **Guessing fails.** The attack of §6.1 item 2, given every field but `blind`, recovers no review, hypothesis or derivation. It recovers most of the reviews on the code before.
3. **Only the requester can ask.** A draw with no signature, another key's, or another workflow's is refused, and so is a second draw.
4. **A forced draw charges no node.** With answers that disagree, the requester claims agreement, the third solver is never asked, and its deadline passes. Its liveness record is unchanged after the synthesis; the requester's operator has one bad claim. The same with no synthesis, at the deadline. With a true claim, the silent node is charged once.
5. **No synthesis while the role is open**, in the same block too. One in the block of the third solver's checkpoint, after it, is accepted.
6. **The deadline ends the workflow** on every validator, with no operation. A synthesis after it is refused, and the workflow retires.
7. **The gate** closes above 10% of at least 20, for `third_agrees` policies only, and opens again. A requester with no operator is refused such a policy.
8. **Acceptance cannot be gained.** No false claim, whatever the third solver answers, makes an answer accepted.
9. **Honest results are unchanged.** The mock experiments under `default` and `high_stakes` give tables identical to `main`'s, and the replay of `nocheck-targeted` (configuration F, 20 seeds, `high_stakes`) gives the numbers of [third-solver.md](../results/third-solver.md).
10. **On four CometBFT validators,** a workflow draws a third solver, which answers, and all four agree on the app hash. The malformed copies of the new operation (ADR 0007 §37, §41) are refused.

### 6.7 Decisions for the owner

Decided 2026-12-26: all three as recommended.

1. **A or B?** Recommended: **A**, the requester claims and proves later. B, always draw, is simpler and trusts nobody, for a quarter more model calls on hard questions.
2. **Blind every signed content, or only under `third_agrees`?** Recommended: **every one**. It costs about 75 bytes, and it closes the same weakness for the derivation.
3. **The gate's numbers.** Recommended: **those of the missed-reveal gate**, 10% of at least 20.

## 7. The build of Amendment 1

- **Status:** **Accepted** (2026-12-26), by the owner, as written. Proposed 2026-12-26. It builds §6.2 as accepted, with the two refinements of §7.2, and fixes one older fault (§7.3).

### 7.1 What was built

| §6.2 item | Where |
|---|---|
| 1. `blind` | `FederationNode.produce`, for every role. The reviewer's prompt gets the hypothesis without it |
| 2. The signed claim | `build_agreement_claim`; `RoleRules._validate_corroboration` |
| 3. No synthesis while the role is open | `RoleRules._validate_synthesis` |
| 4 to 6. Proof, deadline, held liveness events | `WorkflowState.claim`; `SettlementRules._claim_due`, `_settle_claim`, and the schedule entry `claim` |
| 7, 8. The operator's count and gate | `RegistryState.claim_records`; `CommitRevealRules._check_claims` |

The deadline is set when the third solver is drawn, from the last height at which it may answer, and again each time the role moves on or ends. So a role that nobody closes does not leave the claim open for ever.

### 7.2 Two refinements

1. **The draw is refused when the registry can already see that the answers cannot be `agreed`:** the two solvers are not established as independent, or the assignment was weakened. The claim is then only about what is hidden.
2. **The claim is true when the contents make it true:** the two answers are equivalent and the effective verdict is not `reject`. §6.2 item 4 says the status without the third solver is `agreed`. The two differ in one case. The status reads the nodes' current records, so a solver's operator could update its node's lineage after the draw and make an honest requester's claim false. The answer is still not accepted in that case; the requester is just not charged. *(Since [ADR 0014](0014-operator-dependencies.md) §3.1 item 4, the status reads them as they were when the last role closed, so only an update before the third solver answers can do this.)*

### 7.3 An older fault: kept validations

`CheckTx` keeps a validation so that the block can reuse it. What is scheduled for a height is applied at the start of its block, after that validation. So a validator that had kept a validation could apply an operation that another validator refused, and their states would differ. **This was already on `main`:** the missed-reveal gate (ADR 0007 §11.4 item 3) can close at the start of a block that holds a registration, and the state machine then applied the registration if it had checked it before, and refused it if it had not. This build adds a second gate of the same kind.

A block with anything scheduled now drops the kept validations. All validators must run the fix.

### 7.4 The checks of §6.6

Tests are in `tests/test_third_solver_blind.py` unless another file is named.

| Check | Test | Result |
|---|---|---|
| 1. Nothing on the ledger before the third answer | `::test_no_content_is_on_the_ledger_before_the_third_solver_answers` | pass. Before: 10 of 10 draws published both answers |
| 2. Guessing fails | `::test_guessing_recovers_nothing_without_the_blind` | pass: none recovered; all recovered when the attacker is given the blind. Before: 10 of 12 reviews |
| 3. Only the requester | `::test_only_the_requester_can_ask_and_once` | pass |
| 4. No node is charged | `::test_a_false_claim_charges_the_requester_and_no_node`, `::test_a_claim_never_proved_charges_the_requester_and_no_node`, `::test_a_proved_claim_charges_each_silent_node_once` | pass |
| 5. No early synthesis | `::test_a_synthesis_waits_for_the_third_solver_in_the_same_block_too` | pass |
| 6. The deadline | `::test_the_deadline_ends_the_workflow_with_no_operation` | pass |
| 7. The gate | `::test_the_gate_closes_above_a_tenth_and_opens_again` (it set the counts by hand; replaced with ADR 0007 §44), `::test_such_a_policy_needs_a_requester_an_operator_registered` | pass |
| 8. Nothing gained | `::test_no_false_claim_makes_an_answer_accepted` | pass |
| 9. Honest results, mock | two experiments: `high_stakes` on `nocheck-confirm`, `default` on `math-120`, two seeds each | reports identical to `main`'s |
| 9. Honest results, recorded | *Replay a recording* #64 (this build) and #65 (`main`), nocheck-targeted, F, 20 seeds, `high_stakes` | identical to `main`'s; **not the numbers of third-solver.md**, see below |
| 10. Four validators | `tests/test_cometbft_workflow.py::test_a_third_solver_is_drawn_and_answers_on_four_validators`; the malformed pass (ADR 0007 §37) | pass |
| §7.2 | `::test_a_draw_where_the_solvers_are_not_independent_is_refused`, `::test_a_true_claim_stays_true_when_a_solver_changes_its_lineage` | pass |
| §7.3 | `::test_a_validation_kept_before_a_scheduled_change_is_not_used_after_it`, `tests/test_commit_reveal.py::test_the_gate_reads_what_the_block_counted_first` | pass; each fails without the fix |

Fifteen single changes to the new code, each undoing one rule, each made a test fail.

**Check 9 is not met as it was written.** It asked for the numbers of [third-solver.md](../results/third-solver.md), and the replay gives others. `main` gives exactly the same others, so this build did not move them: code merged between 2026-12-16 and this build did. The likely cause is the workflow ids, which are an input to every draw and have carried their expiry since ADR 0007 Amendment 14; this was not tested. The three conditions of §5 still hold on the new draws:

| Per seed | third-solver.md (2026-12-16) | `main` and this build |
|---|---|---|
| Agreed answers sent to a third solver | 35.65 | 36.15 |
| Default, same records: right / wrong | 30.35 / 5.3 (14.9% wrong) | 31 / 5.15 (14.2% wrong) |
| `high_stakes`: right / wrong | 17.46 / 1.3 (6.9% wrong) | 16.15 / 1.2 (6.9% wrong) |
| Right answers kept | 57.5% | 52.1% |
| Model calls | 635.65 | 636.15 |

Both conditions with a threshold are now met narrowly: 6.9% against at most 7.1%, and 52.1% against at least 50%.

### 7.5 What it does not close

Besides §6.4:

1. **A third solver can sign an answer and never hand it over.** The requester can still prove its claim: a synthesis may leave out the third solver's content, and the answer is then not accepted. The reference workflow does not do this by itself; it stops with an error, as it does when any role's content is missing.
2. **For the same reason a requester can leave out a third answer it does not like.** The answer is not accepted either way, but the record then shows no third answer. The checkpoint on the ledger shows that one was given.

### 7.6 The suite

1563 tests passed and 1 was skipped without a CometBFT binary; one more compared an exact content, was corrected for `blind`, and passes. 105 passed, none skipped, in the CometBFT test files. The round attack's own test needs a patched binary and runs in CI. `ruff` finds nothing new.

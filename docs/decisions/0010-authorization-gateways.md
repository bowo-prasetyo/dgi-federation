# ADR 0010: Authorization gateways, and what continues when the chain does not

- **Status:** **Accepted** (2026-12-26), by the owner, as a design, with the recommended answers to the four decisions of §8. Proposed 2026-12-25, with the build of its part 1. Its **build record** (§9) was accepted on 2026-12-26.
- **Depends on:** [ADR 0007](0007-consensus-boundary.md): the state machine, its committed heights (§6), the block interval in the genesis (Amendment 6, §18), and the node lifecycle (Amendment 19, §36), which left enforcement and revocation at gateways to Phase 3 (§36.4, §36.7 item 3).
- **Date:** 2026-12-25
- **Spec sections:** §3.2 (the authorization and reconciliation boundary), §8.9 (revocation), §8.11 (usage limits), §8.12 (consistency classes), §10 (gateways), §11.1 (safety does not wait for finality), and Phase 3 of the roadmap
- **Related:** [ADR 0001](0001-task-scoped-role-assignment.md) §5 (role grants), [ADR 0004](0004-liveness.md) (silence), [ADR 0005](0005-third-independent-solver.md) (blind solvers)

## 1. Context

Phase 2 put authorization on a ledger: who is a node, which key it holds, which role it was granted, and until when. The state machine enforces all of it on what reaches the ledger. **Nothing enforces it on what does not**, and that is most of the work: calls to a model, reads and writes of artifacts, messages between nodes. Phase 3's success criterion is that this operational plane keeps working through a chain delay or outage "while respecting constitutional authorization".

## 2. What was found

1. **A grant is checked off the ledger only by the node that holds it.** `FederationNode.check_grant` asks the node to refuse its own work. A node that skips the check is stopped only when it submits a checkpoint.
2. **Blindness is a convention.** ADR 0001 has the derivation solve without seeing the hypothesis, and ADR 0005 has the third solver blind to both answers. Every node holds the same `ArtifactStore`, and any of them can read any artifact in it by its hash.
3. **A suspension reaches a peer only with its block** (ADR 0007 §36.4). If the chain has stopped, it never does. The specification asks for the opposite (§8.9, §11.1).
4. **The signed operations that restrict a node already carry what §8.9 asks of a revocation instruction**: an authorized issuer, a unique id (the operation id), a monotonic sequence (`operator_version` or `validators_version`), a signature, what they affect, and, for the validators', an expiry. A second format would repeat them, and would need rules for when the two disagree.
5. **During an outage, a height says nothing about time.** Grants expire at heights. A gateway cut off from a chain that is still running sees no heights pass while its grants expire. The genesis bounds how fast heights can pass: with less than a third of the power faulty, blocks are at least `block_interval_ms` apart (ADR 0007 §18.2 item 4).

## 3. Decision

1. **A gateway stands in front of a resource and decides each use of it.** It follows the chain with a replica of the state machine, so it trusts no other party's word for the ledger. It holds a key and a log of its own. It is not a validator, holds no vote, and can grant nothing.

2. **Three resources, one action each, and messages.** Each action has one consistency class (spec §8.12), fixed in the protocol and not chosen by a gateway or a caller:

   | Action | Class | Needs | Why this class |
   |---|---|---|---|
   | `read_artifact` | strict | an active `review` grant, and the artifact must be the hypothesis recorded for that workflow | a disclosure can't be undone, and what may be read depends on what the ledger recorded last |
   | `call_model` | bounded | an active role grant for that task | compute, within a limit per grant |
   | `write_artifact` | bounded | an active role grant | storage, within a limit per grant |
   | messages | best effort | an Active node, or a known requester | drafts and requests: they create no authority |

   So a hypothesis and a derivation can be worked on through an outage, and the review waits. A derivation or third-solver grant reads nothing, which makes §2 item 2 a rule instead of a convention.

3. **A request is signed by the node** and names the gateway, action, workflow, grant, resource, the node's next sequence at that gateway, the authorization epoch the node has seen, and a height after which it is void. The resource is a content hash: the task's for `call_model`, the bytes' for the other two. The gateway checks what it hands over or stores against it.

4. **The gateway reads time against itself.** It keeps two heights: the **committed** height H of its replica, and an **upper** height U, the highest the chain can have reached. With `age` the time since H was observed (or since H's block time, where blocks carry one and that is longer), `U = H + 1 + floor(age / block_interval_ms)`. On the in-process single-validator orderer, where every height is made in the same process, U = H.
   - **Authority ends at U**: a grant is usable only if a checkpoint under it could still be recorded in block U + 1. An outage therefore never extends a grant.
   - **Restrictions end at H**: a suspension until a height holds until that height is committed.

5. **What each class does when the view is old.**
   - **Strict:** if `age` is above `strict_max_age_ms`, or the node has seen a later epoch than the gateway, the answer is `pending`: not refused, not done. The node asks again.
   - **Bounded:** continues, within the gateway's share of the limit (item 6), until the grant ends at U.
   - **Best effort:** continues.
   - **All of them** stop if the replica is behind the last height the gateway acted on, or shows a different chain at that height.

6. **Limits hold across gateways without coordination.** A policy lists the gateways in order and each action's limit per grant. Gateway i of n may allow `floor(limit / n)` uses, plus one if `i < limit mod n`. The shares add up to the limit exactly, so no partition can exceed it (spec §8.11, §10.4). A gateway that has used its share refuses, even if another has not. Every decision names the policy's hash.

7. **Revocation before finality is the ledger's own operation, enforced early.** Anyone may hand a gateway a **notice**: a signed `suspendNode`, `exitNode`, `rotateKey` or `revokeCapability`.
   - One signed by the node's operator is accepted if the gateway's replica would apply it in the next block, by the state machine's own check.
   - One proposed by the validators needs, besides, approvals from more than two thirds of the active power, the rule the ledger applies (ADR 0007 §34.3 item 4). Approvals the ledger already holds count.
   - **A notice only restricts.** `reinstateNode` is not a notice. A rotation stops the old key and does not admit the new one until its block.
   - **It ends by itself.** Once the ledger has moved past the version or height the notice names, the ledger answers and the notice is settled. If the ledger never records it, it lapses at the proposal's `valid_until`, or, for an operator's, `notice_ttl` heights after it was accepted.
   - The gateway keeps the notice and submits it to the chain until it settles.

   *(Added by ADR 0012 §3.2: the validators' `containNodes`, where it stops open work, and `stopWorkflow` are notices too. A notice then names several nodes and the barred roles, or one workflow. `releaseNodes` is not a notice, since it loosens.)*

8. **The log.** Each authenticated request, each notice and each settlement is an event: signed by the gateway, numbered, and chained to the one before by hash. The event is on disk before the gateway answers, so a crash can lose a use that was counted but never one that was made. The signed event is the caller's receipt. On start the gateway checks the whole log and rebuilds its counters from it. A last line without its newline was never acknowledged and is dropped; any other defect stops the gateway. With a **witness**, a second file for the log's head, best kept on another medium, a log restored from an old copy is refused.

9. **Reconciliation is a computation.** Given the genesis, the blocks, the policy and the gateways' logs, anyone can compute the same report. It replays the chain and judges each allowed use at the height it was decided on, and over the heights up to U that the gateway could not see:

   | Outcome | Meaning |
   |---|---|
   | `reaffirmed` | authorized at H, and not restricted by U |
   | `overtaken` | authorized at H, but restricted at a height in (H, U]: the gateway acted in good faith on what it had |
   | `violation` | not authorized at H, or against the policy: the gateway is faulty |
   | `disputed` | the gateway's chain is not this one at H |
   | `unsettled` | the blocks given do not reach U yet |

   It also reports any limit exceeded, any gateway of the policy without a log, any receipt that is in no log, and whether each notice was recorded. An outcome is a finding, not a penalty, and no artifact is removed (spec §8.15).

10. **Nothing changes in consensus.** Part 1 adds no operation, no state and no parameter. The gateway is off by default, and with it off every run is as before.

## 4. What it proves, and what it does not

- **Proved, for a resource only the gateway can reach:** no use without a grant the ledger issued; none after a restriction the gateway had seen or been given; none under a grant that can have expired; and no more uses across all gateways than the limit.
- **Proved afterwards:** every use a gateway logged is judged against the ledger by anyone, and a receipt exposes a log that has lost an event.
- **Not proved: that a gateway logs everything.** A dishonest gateway holds the resource and can hand it over without logging. Only a caller's receipt, or its absence, shows that.
- **Not covered: a way around the gateway.** In this repository the nodes and the store share one process, so the gateway shows the rule and does not confine a hostile node. That needs the resource on another host (part 2).
- **Assumed: the follower gets the latest blocks.** On a network whose blocks carry no time (the stand-in beacon), a source that feeds old blocks slowly looks current. Where blocks carry a time (drand networks), the age is measured from it.
- **Assumed: a clock that runs at the right rate.** One that jumps back is noticed against the log; one that runs slow makes U too low.
- **Not covered: a restriction the gateway was not given.** During an outage, only notices reach it. `overtaken` reports what that let through.

## 5. Checks, fixed before the build

1. **Grants:** a use is allowed under an active grant, to its subject, for its task. It is refused with an unknown, used, closed, revoked or another node's grant, another task, or a malformed, unsigned, replayed, expired or misaddressed request.
2. **Blindness:** a derivation or third-solver grant reads nothing; a review grant reads its own workflow's hypothesis, and nothing else.
3. **Outage:** with the source gone, bounded uses continue, strict ones are `pending`, and a grant ends once U reaches its last height, though H has not moved. A later epoch in the request makes a strict use `pending`.
4. **Limits:** for several numbers of gateways and limits, the shares add up to the limit; gateways cut off from each other, under concurrent requests, never allow more in total.
5. **Notices:** an operator's suspension, exit or rotation stops the node at once, and a validators' suspension or revocation does with more than two thirds of the power and not with less. A reinstatement, a stale version, a bad signature, a duplicate and a notice for another network are refused. Each notice settles when the ledger records it, or something else at its version, and lapses if it never does.
6. **The log:** counters, sequences, notices and the last height survive a restart. A torn last line is dropped. An edited, reordered or missing line, another policy, a log older than its witness, and a second process on one log are refused. A failed write stops the gateway.
7. **Rollback of the view:** a replica behind the last height acted on, or on another chain at that height, allows nothing.
8. **Reconciliation:** each outcome of §3 item 9 is produced by a case made for it, and two computations give the same report, whatever the order of the logs.
9. **The workflow:** the mock evaluation gives the same results with the gateway on as with it off, and its log reconciles as all `reaffirmed`.
10. **On CometBFT:** with four validators stopped while a workflow runs, the solvers go on, the review waits, and an operator's suspension takes effect at the gateway. When they are back the ledger records the suspension, the notice settles, and the log reconciles.

## 6. Considered and not chosen

- **A new, signed revocation message.** It would need its own issuers, sequences and expiry, and a rule for when it disagrees with the ledger. The ledger's operations have all of that (§2 item 4).
- **A security authority named in the genesis**, able to stop a node at a gateway alone. It is faster than two thirds of the validators, but it is a new root of trust (ADR 0007 §36.6 declined it for the ledger). The operator's own suspension covers the urgent case.
- **Asking a validator instead of following the chain.** It is simpler, but the gateway would then trust that validator's answer. The state tree has no membership proofs yet that would let it check one.
- **Counting wall-clock seconds in grants.** ADR 0007 §4 keeps time out of the state machine. The bound of §3 item 4 needs no change there.
- **A shared counter among gateways.** It allows the full limit to be used anywhere, and stops when the gateways can't reach each other, which is the case that matters here. Reallocating unused shares is Phase 4's.
- **Making `call_model` strict or `read_artifact` bounded.** The first stops all work in an outage. The second lets a reviewer read under a grant that may have moved on.

## 7. What it does not settle

1. **Part 2: gateways on the ledger, and on the network.** The policy is now a document its users must agree on off the ledger. Part 2 would register gateways, their keys and the policy in the state, with changes approved as validators' are, and put the gateway behind a network interface. Until then a changed policy needs a new log, and grants issued before the change must have ended.
2. **Part 2: anchoring the log.** Recording each log's head on the ledger at intervals would make a rollback provable without a receipt or witness.
3. **Part 2: passing notices between gateways.** Whoever sends a notice now sends it to each one.
4. **Part 3: incident containment** (spec §11.4): instructions narrower than a whole node or grant, with evidence references, and node discovery. *(Built under [ADR 0012](0012-incident-containment-and-discovery.md).)*
5. **The requester's own access.** The requester relays artifacts and computes the synthesis from the store directly.
6. **General capabilities** (spec §8.7: subject, resource, action, scope, delegation). A role grant is still the only capability. The actions above are derived from it.
7. **Size.** A log grows with use, is read whole on start, and is never rotated.

## 8. The owner's decisions

All four were decided as recommended (2026-12-26).

1. **What may restrict a node before finality.** Recommended: **only the ledger's own signed operations, under the ledger's own approval rule** (§3 item 7). The alternative is a named security authority (§6).
2. **The classes.** Recommended: **as in §3 item 2**: reading another node's work is strict, compute and storage are bounded, messages are best effort.
3. **Limits across gateways.** Recommended: **fixed equal shares**, which hold under any partition. The alternative is a shared counter (§6).
4. **Where the policy lives in part 1.** Recommended: **a document named by its hash in every decision**, moved to the ledger in part 2. The alternative is to put it in the genesis now, which changes the genesis before the design has been used.

## 9. Build record (part 1)

Built on 2026-12-25 in `src/dgi/gateway/`: `policy` (actions, classes, limits, shares), `authority` (requests, and what the ledger allows), `source` (the chain, through a replica), `log`, `core` (decisions, notices, resources) and `reconcile`. A request's form is `src/dgi/schemas/gateway_request.schema.json`.

- `[gateway] enabled = true` in a configuration puts one gateway between the nodes, their models, the artifact store and the message bus. It is off by default.
- With a state directory, the log is kept in `gateway/gateway-1.jsonl` in it, and `dgi gateway-reconcile --state-dir DIR --network-id ID` prints the report of §3 item 9. It exits with 1 if there is a violation, a dispute or an exceeded limit.
- A use the gateway refuses becomes the node's `no_answer`, so the role moves on under ADR 0004.

### 9.1 Choices made in the build

1. **A height's age is unknown until it changes.** A gateway that starts can't tell how old the first height it sees is. Until the next height it answers `pending` to every use. It is spared this if its log says when that height was first seen.
   A node asks again while the answer is `pending`, with growing pauses, for 30 seconds, and only then gives the role up. The first version of the build gave up at once: on CometBFT the gateway's first look at the chain is a node's first request, so that node lost its role. The evaluation's report was the same with the fault, so a test now looks at the withdrawals.
2. **The contribution itself stays strict.** A role grant says `consistency_class: strict`, for recording its contribution on the ledger, and only the ledger decides that. The bounded actions are the work before it, so no strict operation is downgraded (spec §8.12).
3. **A gateway on CometBFT needs a follower of its own.** A client that waits for its operation holds its orderer's lock until a block has it. A gateway sharing that orderer would wait through an outage as well.
4. **Time never runs back.** The gateway acts on the latest time it has seen, and allows nothing while its clock is more than a second behind it. A clock that jumps ahead and is then corrected therefore stops the gateway until the correct time catches up.
5. **A genesis with no pause between blocks is refused**, except on the in-process orderer: nothing would bound the heights the gateway can't see.
6. **What no node signed is not logged**, so that only a node's own signatures can grow the log. A malformed, misaddressed, unsigned or replayed request gets an answer and no receipt.
7. **Reconciliation starts at the genesis.** It needs every block, and can't yet start from a snapshot.

### 9.2 The checks

Checks 1 to 9 are in `tests/test_gateway.py` and check 10 is in `tests/test_cometbft_gateway.py`. All of them pass.

| Check (§5) | Tests | Result |
|---|---|---|
| 1. Grants | `test_a_use_is_allowed_only_under…`, `test_a_grant_ends_when_its_role_moves…`, `test_a_request_that_is_not_the_nodes…`, `test_the_receipt_is_the_signed_event…`, `test_what_is_stored_or_run…` | as fixed |
| 2. Blindness | `test_only_the_review_reads…` | as fixed. The third solver's case is checked on the table of actions, not by a run with one |
| 3. Outage | `test_in_an_outage_bounded_uses_continue…`, `test_the_upper_height_is_never_below…`, `test_a_node_that_has_seen_a_later_epoch…`, `test_a_view_of_unknown_age…` | as fixed. A grant ends at the exact height, one millisecond apart from its last use |
| 4. Limits | `test_the_shares_add_up…`, `test_gateways_cut_off_from_each_other…` | 1 to 7 gateways and limits of 1 to 19 add up. 1, 3 and 4 gateways cut off, two threads on each, allow exactly the limit |
| 5. Notices | `test_an_operators_restriction_holds…`, `test_a_suspension_by_the_validators…`, `test_approvals_the_ledger_holds_count…`, `test_what_the_ledger_would_not_apply…`, `test_a_notice_settles…`, `test_no_heights_no_end…` | as fixed |
| 6. The log | `test_a_restart_remembers…`, `test_a_torn_last_line…`, `test_a_log_has_one_process…`, `test_a_log_older_than_its_witness…`, `test_a_write_that_fails…` | as fixed |
| 7. Rollback | `test_a_replica_behind_the_log…`, `test_a_clock_set_back…` | as fixed |
| 8. Reconciliation | `test_an_honest_log_is_reaffirmed…`, `test_a_restriction_the_gateway_could_not_see…`, `test_what_a_faulty_gateway_allowed…`, `test_a_use_allowed_against…`, `test_the_report_shows_limits_exceeded…` | all five outcomes, each from a case made for it |
| 9. The workflow | `test_a_federation_gives_the_same_records…`, `test_a_node_the_gateway_refuses…`, `test_a_message_from_a_node…`, `test_a_node_asks_again…`, `test_the_command_reconciles…`, and a step in CI | the `math-120` mock evaluation on `pool-mock` is byte for byte the same with the gateway on. On six tasks, 42 uses of 42 are `reaffirmed` |
| 10. CometBFT | `test_a_gateway_works_through_an_outage…`, `test_a_federation_on_cometbft_works…` | as fixed, with requests made to the gateway directly and not through running nodes. Of four uses allowed, three are `reaffirmed` and one, made just before its node's suspension, is `overtaken` |

**Can the tests fail?** Fifteen faults were put into the gateway one at a time: an upper height one too low, a share one too large, a skipped check of a signature, sequence, notice, epoch, age or clock, and the like. Each one made a test fail.

### 9.3 Not checked

- A gateway on another host, or a node that tries to go around it (§4).
- An outage with nodes running their whole workflow through the gateway. A federation in one process has one orderer, and in an outage its own operations wait there.
- Real models. Every run here uses the mock pool.
- The cost of long logs and chains (§7 item 7).

## 10. Amendment 1: a notice's authority is asked again on every height

- **Status:** **Accepted** (2026-12-26), by the owner, as built, with its build record (§10.5). Proposed the same day. It amends §3 items 7 and 9.

### 10.1 What was found

The owner's review found that a gateway judges a notice on the last state it saw, though the chain may have moved on. Two cases were run:

1. **The validators' notice.** A gateway is cut off. A validator leaves the set. A suspension that this validator approved is then handed to the gateway, which takes it: on the set it knows, more than two thirds approve. **After the gateway caught up, it went on enforcing the notice** until the proposal's `valid_until`, up to `validator_proposal_window` (10,000) heights away, though the ledger had the node Active and a gateway started afresh refused the same notice. Approvals were counted once, when the notice was taken.
2. **The operator's notice.** A suspension the operator has lifted since is on the ledger, so anyone can replay it to a gateway that is cut off. It stopped the node until the gateway's first look at the chain, and then settled.

Two faults were in reconciliation. `recorded_at` gave the height of a validators' proposal, which read as if the suspension had taken effect. And nothing checked why a gateway dropped a notice, so one that dropped it early, and freed the node, was not found out.

A notice only restricts, so none of this let a node do what it should not, except the last.

### 10.2 The rule for a held notice

1. On every height it sees, the gateway counts the approvals of each validators' notice again: those it was given and those the ledger holds, by the power of the set at that height. If they are no longer more than two thirds, the notice ends as `unauthorized`.
2. It also ends so if the ledger does not hold the proposal and its proposer has no active validator left, since the ledger would then refuse it.
3. A refusal by the ledger that passes does not end a notice. While another proposal is open for the same node, the ledger refuses a second one. Ending the notice for that would free a node that the validators have stopped.
4. An operator's notice needs no new rule: the ledger's version answers for it.

**The upper height U does not help here.** It bounds how high the chain can be, and says nothing of who the validators are there. A restriction still ends at the committed height H (§3 item 4).

### 10.3 What reconciliation says of a notice

Each notice gets an outcome, in the words of §3 item 9:

| Outcome | Meaning |
|---|---|
| `reaffirmed` | the ledger would have applied it at H, and nothing ended it by U or by its settlement |
| `overtaken` | the same at H, but at a height the gateway could not see it was `unauthorized`, `lapsed`, `answered` by something else, or `lifted` |
| `violation` | the ledger would not have applied it at H; or its terms are not the ledger's; or it was settled for a reason that did not hold (`settled_wrongly`) |
| `disputed`, `unsettled` | as for a use |

`recorded_at` is when its operation was recorded, and `applied_at`, which is new, is when it took effect. `dgi gateway-reconcile` exits with 1 for a violation or a dispute here too.

### 10.4 What remains

**While it is cut off, a gateway may enforce a notice that was valid only under the last state it saw.** Validators who have left the set, or whoever holds their old keys, can stop a node or a grant there if they had more than two thirds of the power in that state, and anyone can replay an operator's old suspension. It ends when the gateway catches up, and `overtaken` reports it.

This is accepted because the alternative fails where it is needed. A gateway that refused notices on an old view could not stop a compromised node during an outage. A limit on the view's age for the validators' notices alone is possible. It is not proposed, for the same reason.

### 10.5 Build record

Built on 2026-12-26. The rules are in `src/dgi/gateway/notices.py`, which the gateway and reconciliation share. The log's format is unchanged but for the new settlement. In `tests/test_gateway.py`:

| Check | Test |
|---|---|
| A suspension and a revocation whose approver, or whose proposer, has left end at the first look at the chain | `test_a_notice_whose_validators_have_left…` |
| The proposer is needed only until the proposal is recorded | `test_a_notice_needs_its_proposer_only…` |
| Another open proposal does not end a notice | `test_another_open_proposal…` |
| A replayed suspension ends, and is `overtaken` | `test_an_old_suspension_replayed…` |
| A proposal that never passed is not reported as applied | `test_a_proposal_recorded_but_never_approved…` |
| A notice taken with too few approvals, with other terms, or dropped for a false reason is a `violation` | `test_a_notice_taken_or_dropped…` |

Eight faults were put in one at a time, the first being the one found. Seven made a test fail. The eighth, leaving out the proposer (§10.2 item 2), did not, because the count failed in that test anyway. The test was changed so that only the proposer is missing, and it now fails too.

### 10.6 Fixes to the build

Found by the owner's review on 2026-12-26 and in checking it. They correct the build and change no rule. **Accepted** (2026-12-26), by the owner, as built.

1. **A retired workflow stopped reconciliation.** To see whether a revocation had taken effect, reconciliation looked its workflow up in the state, and raised an error if the workflow had retired (ADR 0007 Amendment 14) with the proposal still open. There was then no report for any gateway. With the genesis defaults this could only happen if the workflow ended in the block that recorded the proposal, because `workflow_retention` and `validator_proposal_window` are both 10,000. A network with a shorter retention could meet it easily. The answer for a retired workflow is that the revocation did not take effect then: it can only do so on an active grant of a workflow still in the state, and reconciliation looks at every height.
2. **A gateway could stop the judgement of the others.** Fields of a log were read without checking their form. A signed event with a field missing raised an error, and again there was no report. Each event's form is now checked before anything of it is read. One that fails is listed in `malformed_events`, which is new, and the rest is judged. `dgi gateway-reconcile` exits with 1 if there is any. An allowed use with a malformed request, which used to end the computation, is listed there too.
3. **A notice was judged by what the log said of it.** Its id was not compared with its payload, so a notice under a false id was reported as `overtaken`. The id, target, authority, version and end are now worked out from the signed payload. A difference is a `violation` (`other_id`, `other_terms`).

A log that is damaged as a whole (its chain, its signatures or its policy) is still refused with an error that names it. Whoever runs the computation can leave it out, and the gateway is then listed in `missing_logs`.

| Check | Test in `tests/test_gateway.py` |
|---|---|
| The owner's case, with the proposal never approved, and approved too late | `test_a_revocation_whose_workflow_has_retired…` |
| Every field of a decision, a settlement, and an operator's and a validators' notice, removed or replaced by junk: a report each time, with the other gateway judged as before | `test_no_event_a_gateway_signs_stops…` |
| A false id, target, authority or version | `test_a_notice_that_is_not_its_payloads…` |
| A payload the ledger would not take, under its own id | `test_a_payload_the_ledger_would_not_take…` |
| What is listed as malformed | `test_a_malformed_event_is_reported` |

Seven faults were put in one at a time, the first being the owner's. Two were not caught at first: the second test used only an operator's notice, and no test forged a payload together with its id. Both were added, and all seven are caught.

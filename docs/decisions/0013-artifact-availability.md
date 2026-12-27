# ADR 0013: Keeping artifacts available, and not blaming those who did their part

- **Status:** **Accepted** (2026-12-27), by the owner, as a design, with the recommended answers to the five decisions of §8. Proposed on 2026-12-27. Step 1 (§3.1) is built, and its build record (§10) is accepted (2026-12-27). Step 2 (§3.2) is built, and its build record (§11) is accepted (2026-12-27).
- **Depends on:** [ADR 0011](0011-gateways-on-the-ledger-and-the-network.md) (gateways on the ledger and on the network), which left copies of artifacts to Phase 4 (its §3.2 item 13 and §7 item 4); [ADR 0012](0012-incident-containment-and-discovery.md) §3.3 (nodes as processes of their own)
- **Date:** 2026-12-27
- **Spec sections:** §12 (artifact availability), §8.11 (usage limits), and Phase 4 of the roadmap
- **Related:** [ADR 0004](0004-liveness.md) (liveness), [ADR 0005](0005-third-independent-solver.md) §6.2 (silence that counts only once a claim is proved), [ADR 0006](0006-synthesis-substance.md) (the synthesis carries what the nodes signed)

## 1. Context

Each artifact is held by one gateway, the one it was written to. ADR 0011 accepted that a lost gateway loses its artifacts, and said that "the role that needed it moves on by its deadline". Tried now, the cost is higher than that sentence suggests (§2).

This is the first part of Phase 4. It covers availability, copies, checking them and recovery. §7 says what happens to the phase's other deliverables.

## 2. What was found

Each case was run on the present code, with three gateways on the network and one workflow of the mock pool.

| What is lost, and when | Workflow | Who is blamed on the ledger |
|---|---|---|
| Nothing | completes | nobody |
| The gateway holding the hypothesis, before the review | fails: no reviewer is left | **three reviewers, with `no_answer`** |
| Only that gateway's disk | the same | **the same three** |
| Only that one artifact, damaged on the disk | the same | **the same three** |
| The gateway holding the hypothesis, once every role has contributed | the run stops with an error | **the author, with `withheld_answer`** |

1. **One lost gateway makes several honest nodes look silent.** Every reviewer drawn asks for the same artifact, can't get it, and gives the role up. Counts are never reset, and enough of them put a node over the liveness gate. The loss of one machine, or its operator's choice, can do this to any reviewer it likes.
2. **An author that delivered is recorded as withholding its answer.** The ledger blames the author whenever its answer isn't published in time, whoever failed to publish it. A requester can also do this on purpose. It simply doesn't publish the answer it dislikes. This is older than gateways.
3. **The requester's run stops at the first artifact it can't read.** It then reveals nothing, so a missed reveal can be recorded against its operator too.
4. **A gateway that accepts connections and then says nothing costs 46 seconds for each use** (three tries of 15 seconds, and pauses). With blocks of one second and a turn of 60, that is most of a node's turn.
5. **Two copies are enough for all the cases above.** In a trial, the author wrote to two gateways and nothing else was changed. All four losses then left the workflow complete and nobody blamed. Readers already go on to the next gateway.
6. **The limits already allow it.** A policy's limit for each action is at least the number of its gateways, so each gateway may take one write for each grant. A role in the trial used each action once.
7. **After a workflow ends with a synthesis, its contents are in the blocks** (ADR 0006), and every full node keeps those. So copies matter while a workflow is open. Gateways never delete anything today.

## 3. Decision

### 3.1 Step 1: on the ledger

1. **A policy says how many copies.** `proposeGatewayPolicy` gets an optional field, `copies`: from 1 to the number of different operators among its gateways. A policy without it works as today, and so does a network without one.

2. **A gateway signs for what it stores.** Its receipt names the network, itself, the workflow, the grant, the content's hash and its size. It signs it with its log key, once the content is safely on its disk. This is separate from the receipt of the decision, which carries the whole request.

3. **A contribution carries its receipts.** Under a policy with `copies`, a checkpoint is recorded only with receipts from that many gateways, each listed in the grant's policy, not stopped, and with different operators. If the policy's gateways that aren't stopped have fewer operators than `copies`, one from each of those operators is enough, but never fewer than one receipt. A receipt adds about 100 bytes to a checkpoint of about 1,300.

4. **An answer that was stored was not withheld.** If the checkpoint carried its receipts, the author isn't charged when its answer isn't published in time. The answer is still recorded as missed.

5. **A node may say that something was unavailable.** A new reason for giving a role up, `unavailable`, signed by the node: it could not read what the role needs, or could not store its own work. The role moves on as for `no_answer`. Whether it counts is decided later, by what others do:
   - if another node then contributes in that role of that workflow, it was possible, and each earlier `unavailable` counts as a `no_answer`;
   - if the workflow ends without that, none of them counts.

   So a lazy node gains nothing by it unless everybody after it fails too. ADR 0005 §6.2 already holds back a third solver's silence in the same way.

### 3.2 Step 2: at the gateways and their callers

6. **An author writes to several gateways at once** and records its work when it has enough receipts. It asks more gateways than it needs if some are silent.

7. **A silent gateway is passed over quickly.** A caller first asks for the gateway's standing, a small question that costs nothing, and waits 5 seconds at most. It tries each of the others before it asks a silent one again. A use, once sent, is still asked for again at the same gateway, so a lost answer costs no second use (ADR 0011 §3.2 item 11).

8. **A reader starts with the gateways that signed for the artifact.**

9. **Gateways check and repair their copies**, for workflows that are still open.
   - Each one reads its own copies again at intervals and compares them with their hashes.
   - It asks the others that signed for the same artifact to prove that they still hold it, by the hash of the content together with a random number it chose. Only someone who has the content can answer, and no content is sent.
   - A gateway whose copy is lost or damaged asks another holder for it, with a request signed by its log key. The holder gives it only to a gateway whose own receipt for that artifact is on the ledger. So nobody can read more through this than what it has already stored once.
   - What was checked, lost and repaired goes into the gateway's signed log.

10. **An author publishes its own answer** if nobody has by the middle of the window. Anyone who holds the text may already do so. A run no longer stops at an artifact it can't read: it publishes the answers it has and reveals the checks.

11. **Gateways delete.** An artifact goes `retention` heights after its workflow ended. The policy sets that number, and a policy without it keeps everything, as today. Until then it is there for whoever looks into an incident, by the gateway's operator, since a stopped workflow is closed to readers (ADR 0012 §3.2 item 8).

12. **`dgi availability`** reports, from the blocks and the gateways' logs, for each artifact of an open workflow:

    | State | Meaning |
    |---|---|
    | `available` | as many copies as the policy asks for were proved within the last interval |
    | `degraded` | at least one was, but not enough |
    | `unavailable` | none was |
    | `unverified` | nobody has checked yet: a hash or a receipt alone never counts as available (spec §12.1) |

    Reconciliation also lists each promise a gateway broke: its receipt on the ledger, and its own signed refusal saying that it doesn't hold the artifact.

## 4. Every limit, and its way out

`n` is the number of gateways with different operators, and `copies` is `c`.

| Limit | Way out | Depends on |
|---|---|---|
| Fewer than `c` gateways answer | nothing new is recorded; `unavailable` isn't counted if nobody can contribute | gateways coming back, or the validators stopping the dead ones: item 3 then asks for fewer |
| Every copy is lost | the workflow ends, and the task can be registered again | the requester |
| A gateway's log is lost | it can't start again under its id, because the ledger names a log it no longer has (ADR 0011) | the validators listing a new gateway |
| `unavailable` counted later against an honest node, whose connection failed while others' worked | one role at a time (ADR 0012 §3.1 item 4) | the node's own work |

| Gateways | Copies | New work goes on with | An artifact survives the loss of |
|---|---|---|---|
| 2 | 2 | no gateway down | 1 |
| 3 | 2 | 1 down | 1 |
| 4 | 2 | 2 down | 1 |
| 5 | 3 | 2 down | 2 |

## 5. What it proves, and what it does not

- **Proved by the ledger:** that so many gateways of different operators signed for each contribution before it was accepted.
- **Proved by a gateway's log:** that another gateway held a copy at a stated time.
- **Not proved: that a gateway will give a copy to who asks.** One that signs and then keeps silent leaves no evidence. That is why there is more than one.
- **Not proved: that operators are independent.** They are declared, as everywhere here.
- **Trusted: every holder with what it holds.** Two copies mean that two operators can read a hypothesis before the review, and could leak it to a solver. This is the price of the second copy. Encrypting artifacts for their reader is still the answer (ADR 0011 §6), and nothing here stands in its way.
- **Not covered: gateways that act together.** `c` of them can sign for something they threw away. The author is then not blamed, and the workflow fails.

## 6. Checks, fixed before the build

**Step 1**

1. A policy with `copies` of 0, above the number of its operators, or not a whole number is refused. One without it gives the same state and the same results as before.
2. A checkpoint is refused with too few receipts, two from one operator, one from a stopped or unlisted gateway, or one for another content, size, grant, workflow or network. When gateways are stopped, item 3's lower number applies.
3. An answer that was stored and not published charges nobody. One contributed without receipts still charges its author.
4. `unavailable`: counted as soon as someone contributes in the role, and never if the workflow ends without that, for each role, the third solver's too, with a claim that is proved, false and unproved. A stopped workflow counts none.
5. Suspensions, containments and revocations (ADR 0012 §3.1 item 3, §13) still excuse as they do now.
6. Replay, snapshots and state sync give the same root.

**Step 2**

7. Each case of §2 leaves the workflow complete and nobody blamed, with `c` = 2 and three gateways: gateway down, disk lost, artifact damaged, before the review and after the last role.
8. With every copy lost, nobody is blamed and the requester's run ends without an error.
9. A gateway that accepts connections and says nothing costs one use at most 6 seconds, and nothing is counted twice.
10. A lost copy is repaired from another holder. A gateway that didn't sign for it, a node and a stranger get nothing, and neither does anyone for a stopped workflow. A proof made without the content fails.
11. A gateway restarted with an empty store and its log gets its copies back.
12. Deletion: not before the workflow's end and the retention, and nothing of an open workflow.
13. The report agrees with what was done in a run with losses and repairs. An artifact that nobody checked is never shown as available.
14. A requester that doesn't publish an answer doesn't stop it: the author does.
15. The mock evaluation gives the same results as on the present code.
16. On CometBFT: four validators, three gateways, and nodes as processes. A gateway is killed before the review and another loses its disk later, and the workflows complete with nobody blamed.

**Both steps:** faults put into the new rules one at a time are each caught by a test.

## 7. What it does not settle

1. **Moving unused shares between gateways** (spec §8.11, "quota allocation"). Shares already keep every limit without coordination. A role used each action once, and each gateway may give at least one. So a gateway that is down takes nothing from anybody that matters today. Moving shares would add a protocol whose faults could break a limit, for no gain. To be looked at again when a role needs many uses.
2. **Forks and reorganisations.** A committed block is final here, so there are none to reconcile. A gateway already refuses to work from a replica on another chain. Forking the constitution belongs to Phase 5.
3. **A list of what operators depend on, and how diverse the validators are** (the phase's last two deliverables). They are a decision of their own: what is declared, who checks it, and what it changes. Proposed as part 2 of Phase 4, ADR 0014.
4. **Artifacts of a workflow that ended without a synthesis** stay only at the gateways, for the retention. Nothing accepted rests on them.
5. **Keeping the blocks.** The contents of finished work are as durable as the full nodes that keep all blocks. A node that joined by state sync doesn't have the old ones. A network needs someone who keeps them all.
6. **Penalties for gateways.** The report shows broken promises, and the validators can stop a gateway. No penalty follows.
7. **Penalties already counted** in the ways of §2 stay.

## 8. The owner's decisions

All five were decided as recommended (2026-12-27).

1. **Must the ledger require the copies?** Recommended: **yes** (§3.1 item 3). The alternative is that authors simply write to several gateways. That is much smaller and needs no change to consensus. But a lazy author could then write one copy, and it is the reviewers who would suffer.
2. **How many copies.** Recommended: **the policy says, and we advise 2 with at least three gateways**. The alternative is a copy at every gateway. That survives the most losses, but every operator can then read every hypothesis, and one gateway that is down stops all new work.
3. **When `unavailable` counts.** Recommended: **once another node has done the role** (§3.1 item 5). The alternatives are never, which any node could use to hide its silence, or always, which is today's fault.
4. **Is an author with receipts ever blamed for an unpublished answer?** Recommended: **no** (§3.1 item 4). The alternative is to keep blaming it, since it could have published the answer itself. But its answer would then depend on its being online until the end.
5. **May gateways delete?** Recommended: **yes, after a retention the validators set** (§3.2 item 11). The alternative is to keep everything. Disks then only grow, and so does what a stolen one gives away.

**Order of the build:** step 1, which changes consensus, then step 2, each with its own pull request and build record. Step 1 includes the part of item 6 without which no receipt would exist.

## 9. Considered and not chosen

- **Copies made by the gateways after the write.** The author would have less to do. But its gateway could die before the copy was made, which is the case that matters.
- **Splitting an artifact into coded pieces**, so that some of them suffice. It saves space for large files. Ours have a few hundred bytes, and at most a megabyte.
- **A public storage network.** Anyone could then read a hypothesis by its hash, unless it is encrypted.
- **Ending a workflow once two operators' nodes report `unavailable`.** It would spare the other reviewers. But two operators together could then end any workflow they were drawn for.
- **Recording each check of a copy on the ledger.** It would grow with time and not with work. The signed logs hold it, and their heads are on the ledger.

## 10. Build record (step 1: on the ledger)

- **Status:** **Accepted** (2026-12-27), by the owner. Proposed on 2026-12-27.

### 10.1 What was built

| §3.1 item | Where |
|---|---|
| 1. `copies` in a policy | `gateways.py`: the policy's form, and `copies_needed`, which says how many receipts a grant asks for now |
| 2. The gateway's receipt | `gateways.py` `storage_receipt`; signed in `gateway/core.py` `use`, once the content is stored |
| 3. A contribution carries receipts | `check_storage` in `gateways.py`. The checkpoint has a new optional field, `storage`: the size, and each gateway's signature |
| 4. An answer that was stored | `rules/settlement.py`: its author isn't charged when it is missed |
| 5. `unavailable` | `rules/roles.py`: held with the workflow, counted as `no_answer` when another node does the role |
| 6, in part | `gateway/client.py` `put` writes to as many gateways as the ledger asks for, one after the other. `node.py` signs `unavailable` when it was the gateways that failed |

**One fault was found in the store and fixed.** Storing an artifact again where a damaged copy lay left the damaged copy there, so a gateway would have signed for something it couldn't give back. It is now replaced. The names of a new file and its directories are also written through to the disk before the gateway signs.

### 10.2 Choices made while building

1. **`unavailable` is accepted only where the grant's policy asks for copies.** §3.1 item 1 says that everything else works as today. So a network that sets no `copies` still blames reviewers for a lost gateway, as in §2.
2. **A node says `unavailable` when no gateway answered, had the artifact undamaged, or knew the chain well enough to decide.** That includes the decision on its model call. When a gateway refuses the node itself, it says `no_answer`.
3. **Every receipt carried must be good**, also those beyond the number asked for.
4. **A checkpoint under a policy without `copies` carries no `storage`.** Otherwise anything could be put there unchecked.

### 10.3 The checks of §6

| Check | Tests (`tests/test_storage.py`) |
|---|---|
| 1. The policy | `test_copies_is_a_whole_number…`, `test_a_policy_keeps_its_copies…`, `test_without_copies_nothing_changes` |
| 2. The receipts | `test_a_contribution_without_enough_good_receipts…`, `test_a_gateway_the_policy_does_not_list…`, `test_two_gateways_of_one_operator…`, `test_stopped_gateways_lower…` |
| 3. An unpublished answer | `test_an_answer_nobody_published…`, with receipts and without |
| 4. `unavailable` | `test_unavailable_counts_once…` for each role, `test_unavailable_counts_for_nobody…`, `test_a_stopped_workflow…`, `test_a_third_solvers_unavailable…` with the claim proved, false, unproved, and nobody left |
| 5. Excuses | `test_unavailable_said_when_the_validators_had_stopped…`: suspended, contained, revoked |
| 6. The same state | `test_replay_and_a_snapshot…`, while it is held and once it is counted |

Beyond step 1's checks:
- Six runs that lose a copy (gateway down, disk lost, artifact damaged; before the review and after it) now complete with nobody blamed.
- With every copy lost, no reviewer is blamed.
- On CometBFT, a workflow runs through three gateway processes with two copies of each contribution.

**Results:**
- The full suite passes: 1,844 tests, 1 skipped. The first full run had two failures, both in `test_liveness.py`, where a refusal's text had changed. The operations were refused as before.
- On CometBFT, 107 tests pass.
- 44 faults were put into the new rules one at a time. 42 were caught at once, and the other two after their tests were made stricter.
- The two mock experiments give the same results as on the code before this step.

### 10.4 Limits that remain until step 2

Step 2 deals with all four (§11), and §11.4 says what is left of them.

- **An author writes to its gateways one after the other**, and a silent one still costs 46 seconds (§2 item 4).
- **A lost copy is not replaced.** After one loss, an artifact rests on what is left.
- **The requester's run still stops with an error if every copy is lost after the last role**, and then a missed reveal can be recorded against its operator.
- **A gateway stopped between its receipt and the block that records the contribution** makes that contribution refused. The node isn't asked again, so its role passes at its deadline, and that counts. Stopping a gateway is rare, and the moment is short. Step 2 lets the author write again.

## 11. Build record (step 2: at the gateways and their callers)

- **Status:** **Accepted** (2026-12-27), by the owner. Proposed on 2026-12-27.

### 11.1 What was built

| §3.2 item | Where |
|---|---|
| 6. Writing to several gateways at once | `gateway/client.py` `_put_copies`: as many as the ledger asks for, each of a different operator. One more is asked when one fails, or hasn't answered after 2 seconds |
| 7. Silent gateways | `gateway/client.py` `_over`: 5 seconds for the standing, then the others, and only then the silent one again |
| 8. Readers start with the signers | `gateway/client.py` `_held_by` |
| 9. Checks and repairs | new `gateway/copies.py`, and `/v1/copy` in `gateway/server.py`. Each copy is looked at every half anchor interval. After a failure it is looked at again after 2 blocks, then 4, 8 and so on, up to that |
| 10. An author publishes | `gateway/mail.py` `_publish`. `workflow.py`: a run whose artifacts can't be read ends as `unavailable` |
| 11. Deletion | `retention` in the policy (`gateways.py`), and `delete_ended` in `gateway/core.py`. Each deletion is logged |
| 12. The reports | new `gateway/availability.py` and `dgi availability`. `broken_promises` in reconciliation |
| §10.4, the last limit | `node.py` `store_again`: when a gateway that signed was stopped before the block, the author gets another's receipt and signs its contribution again. If it can't, it says `unavailable` |

**One fault was found by the test with real processes and fixed.** The thread that looks after the copies held the gateway's view of the ledger while it waited for the gateway's lock, and a request took the two in the other order. Both then waited for ever, and all three gateways stopped answering during the first workflow. No in-process test had shown it. There is now one that fails if the two are ever taken in that order.

### 11.2 Choices made while building

1. **A proof names the gateway that gives it.** Otherwise a gateway that lost its copy could ask a holder for a proof and pass it on as its own.
2. **What another gateway found counts for more than what a gateway says of itself.** Its own signed check counts while no other has looked, and what it admits to have lost always does. Only gateways that signed for the same artifact are heard. One that is stopped never counts as holding a copy.
3. **`retention` can't be longer than the ledger keeps an ended workflow** (`workflow_retention` in the genesis). So a workflow the ledger no longer has is always past its retention.
4. **The policy in force now decides about deletion**, also for older artifacts. So the validators can keep things longer while they look into an incident.
5. **A gateway deletes nothing, gives no copy and asks for none while it can't tell where the chain is.**
6. **Early deletion is a broken promise too**, by the gateway's own log.
7. **The author publishes from the middle of the window on**, as decided. Nodes that share the requester's process don't, since they stop when it does.

### 11.3 The checks of §6

The tests are in `tests/test_copies.py` unless another file is named.

| Check | Tests |
|---|---|
| 7. The cases of §2 | `test_a_loss_leaves_the_workflow_complete…`, all six, with nodes and requester that reach each other only through the gateways |
| 8. Every copy lost | `test_with_every_copy_lost_after_the_last_role…` for each role, `test_the_answers_that_can_be_read…`, `test_a_third_solvers_lost_answer…`, `test_an_author_that_is_still_there_saves…` |
| 9. A silent gateway | `test_a_gateway_that_says_nothing_costs…`, for a model call, a read and a write, with the silent one asked first |
| 10. Who gets a copy | `test_only_a_gateway_that_signed…`, `test_nobody_gets_a_copy…`, `test_a_stopped_gateway_gets_no_copy…`, `test_a_gateway_that_no_longer_has_the_content…`, `test_a_lost_or_damaged_copy…` |
| 11. An empty store | `test_a_gateway_restarted_with_an_empty_store…` |
| 12. Deletion | `test_an_artifact_goes_its_retention_after…`, `test_nothing_is_deleted_without_a_retention…`, `test_what_the_ledger_has_let_go_of…`, `test_an_artifact_two_workflows_share…` |
| 13. The report | `test_the_report_agrees_with…`, `test_what_another_found_comes_before…`, `test_a_promise_is_broken…` |
| 14. The author publishes | `test_an_answer_its_requester_does_not_publish…`, `test_an_author_publishes_nothing_that_is_there…` |
| 15. The mock evaluation | see the results |
| 16. CometBFT | `tests/test_cometbft_copies.py` |

**Results:**
- The full suite passes: 1,913 tests, 1 skipped.
- On CometBFT, 108 tests pass, the new one among them. In it, three gateways and all nodes are processes of their own. One gateway is killed before a review, and another loses its disk before the next. Both workflows complete with nobody blamed. A third workflow is then left open, and its lost copies come back from another gateway, while what the finished ones left is deleted.
- 98 faults were put into the new rules one at a time. 78 were caught at once, and the other 20 after tests were added or made stricter.
- The two mock experiments give the same results as on the code before this step.

### 11.4 Limits that remain

- **A gateway that gives its standing and then keeps silent on the use** still costs three tries of 15 seconds. Asking another instead could count the use twice.
- **A spare write can leave a copy at one more gateway**, whose operator can then read it, without its receipt on the ledger. No other gateway checks that copy. It is deleted like the rest.
- **A node that restarts no longer has the content it wrote.** It can't publish its answer or store it again. The copies at the gateways are then all there is.
- **An answer too large for the ledger's `publishAnswer`** can't be published by its author either.
- **A workflow whose every copy was lost doesn't end on the ledger by itself.** The validators can stop it. If someone records the missing synthesis, that counts in the requester's operator's `missed_syntheses`, which bars it from nothing. A third solver's unproved claim counts against its operator, as before.
- **Deleting removes the file, and doesn't overwrite the disk.**
- **When requester and nodes share one process**, a contribution isn't stored again after a gateway was stopped. That setup is for experiments.

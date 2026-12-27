# ADR 0012: Incident containment, and finding each other

- **Status:** **Accepted** (2026-12-26), by the owner, as a design, with the recommended answers to the five decisions of §8. Proposed the same day. Step 0 is built; its build record (§10) is accepted. Step 1 is built; its build record (§11) is accepted. Step 2 is built; its build record (§12) is accepted. A correction to steps 0 and 1 (§13) is built and accepted.
- **Depends on:** [ADR 0007](0007-consensus-boundary.md) Amendments 17 and 19 (the validators' approvals, suspension and revocation); [ADR 0010](0010-authorization-gateways.md) and [ADR 0011](0011-gateways-on-the-ledger-and-the-network.md) (gateways and notices), which left this part to a later decision
- **Date:** 2026-12-26
- **Spec sections:** §11 (incidents), §6.1 (node communication), and Phase 3 of the roadmap
- **Related:** [ADR 0001](0001-task-scoped-role-assignment.md) (the draw), [ADR 0004](0004-liveness.md) (liveness)

## 1. Context

Today the network can answer an incident in two ways: suspend a whole node, or revoke one open grant. Both can take effect at a gateway before the chain records them (ADR 0010 §3 item 7). The specification asks for instructions that are narrow, name their incident and evidence, and expire (§11.4).

It also asks for node discovery. Gateways run on their own hosts since ADR 0011, but nodes and requesters still exchange messages inside one process.

This is the third and last part of Phase 3.

## 2. What was found

Each item was measured on `main` after pull request 204, except where it says "read". **Items 1 to 4 are faults in what is already built.**

1. **One validator can shield a node, a grant or a validator.** Only one proposal may be open for each subject. A validator's operator proposed a useless two-block suspension of a node. The other three were then refused their real one, on the ledger and as a notice at a gateway, though they held 75% of the power. The place can be held for 10,000 heights and taken again when it is free. The same worked against the removal of a validator, by a proposal of that validator's own operator. The others can clear the place by approving the useless proposal, but then race for the next one. ADR 0011 §3.1 item 1 avoided this for gateway policies only.

2. **An operator can change a draw after its randomness is public, at no cost.** A draw skips nodes that are not Active when it is recorded. An operator with two nodes in the pool saw that the first would be drawn as hypothesis, suspended it, let the draw be recorded, and reinstated it in the next operation. Its second node got the role. Nothing was counted, and the operator was not excluded. This is the "decline to redraw" that ADR 0001 §4.3 forbids. Read: replacements and the third solver's draw use the same rule, and `exitNode` has the same effect once.

3. **A node can be charged for silence the validators imposed.** A node suspended by the validators can't work. If nobody records the `suspended` withdrawal, anyone may record a `missed_deadline` once the deadline has passed. In the test it was counted against the node while it was still suspended.

4. **The liveness gate has no way back.** A node over it (more than 25% missed, from 20 grants on) is not drawn. Its counts change only with new grants, so they never improve. It returns only when fewer than three operators are left. This is the fault that ADR 0007 §44 fixed in two other gates. An operator can register a new node instead, so the gate is hard on an honest node and easy to avoid for another.

5. **Nothing is narrower than a node, except one grant.** A node suspected of leaking what it reviews loses its solving roles too, in every workflow. In a mock pool of six nodes with three workflows open, one node held three roles.

6. **Work already recorded can't be stopped.** A hypothesis was recorded, and its author was then suspended for it. The reviewer was still allowed to read it, and the review was recorded. A used grant can't be revoked.

7. **Several nodes take several rounds.** A proposer has one proposal open at a time, and a proposal names one node.

8. **An operator can't take a node out of service gently.** It can suspend it, which drops the roles it holds, or leave it in the draw.

9. **An instruction doesn't name its incident.** It carries one hash, `reason_hash`, of a document whose form is not defined. Nothing ties two instructions about one incident together.

10. **Nodes can't be reached from another host.** Read: the ledger lists every node and key but no address, and a request names its task by an id that the node looks up in a local file.

## 3. Decision

### 3.1 Step 0: the four faults

1. **Any number of proposals may be open for one subject, one for each proposer.** What a proposal is based on (`version`, `last_change`, the grant's status) is already checked again when it passes. So the first to pass takes effect and the rest are dropped. A gateway takes a notice whatever other proposals are open for its subject.

2. **An operator's own act changes no draw of a pool already frozen.**
   - A draw reads an operator's suspension or exit as it was when the workflow was registered. A node suspended since then is still drawn.
   - Its role then moves on by the withdrawal that exists today, which excludes its operator from the rest of the workflow.
   - If the operator suspended the node, or took it out, after the pool was frozen, that withdrawal counts as `withdrawn` in the liveness record, as it does when an operator gives a role up openly.
   - A node suspended when the pool was frozen isn't in it, and reinstating it doesn't add it. That is so today.
   - A suspension by the validators still acts on every draw at once.

3. **No silence is counted against a node that the validators had stopped.** A `missed_deadline` still moves the role on. It is not counted if the validators' suspension, revocation or containment (§3.2) barred the node from the role at any height of its turn.

4. **A node over the liveness gate may hold one role at a time.** A draw takes it only if it has no other open grant. Counts are never reset. A node at 6 missed of 20 is back under the gate after 4 roles done. This is ADR 0007 §44's rule, for nodes.

These four change consensus. They are independent of the rest and useful without it.

### 3.2 Step 1: containment

5. **`containNodes` bars nodes from roles.** One operation names:
   - from 1 to 16 nodes;
   - one or more of the roles `hypothesis`, `derivation`, `review` and `corroboration`;
   - whether it also stops the **open work** in those roles, or only new roles;
   - the height at which it ends, at most `node_suspension_max` (100,000) ahead;
   - the incident (item 9).

   A role is what a gateway derives each action from (ADR 0010 §3 item 2), so barring the role bars its actions. Barring `review` alone stops a node reading other nodes' work, and leaves it solving.

6. **Who may use it.** The same two authorities as for a suspension:

   | | The validators, by more than two thirds of the power | The node's operator, for its own nodes |
   |---|---|---|
   | Acts on | every draw from then on, and open work if it says so | pools frozen after it, never open work |
   | Ends | by itself at its height, or sooner by `releaseNodes` | when the operator lifts it |
   | Before finality | as a notice at a gateway | not needed: it stops no open work |

   The operator's own form is a way to take a node out of service: it finishes what it holds and gets nothing new. For an emergency the operator has `suspendNode`.

7. **What it does to work in progress.** Under a containment that stops open work, a contribution in a barred role is refused on the ledger and at gateways, and the role moves on by a withdrawal with the new reason `contained`, signed by no one, as `suspended` is. It is not counted as silence. As for a suspension, the operator is excluded from the rest of that workflow.

8. **`stopWorkflow` ends one workflow whose recorded work can't be trusted.** By the validators only.
   - The workflow ends with no status. Its grants close, and its artifacts can no longer be read or collected through a gateway.
   - Nobody owes it anything more: no reveal, claim or synthesis is counted as missed, against a node or the requester. What was counted before stays.
   - It is final for that workflow. The requester may register the task again at once.
   - It can be a notice. In an outage, a reviewer then doesn't read the artifact.
   - A workflow that has already ended can't be stopped (§7 item 1).

9. **Every instruction names its incident.** The new operations carry `incident_id`, a `reason_code` from a fixed list, and `reason_hash`. The incident record behind the hash gets a defined form: identifier, reason code, what was seen and when, and the hashes of the evidence. `suspendNode` and `revokeCapability` keep their form, and refer to the same record by the same hash. `releaseNodes` carries a reason code too: `unfounded`, `resolved` or `superseded`.

10. **An incident report is a computation.** `dgi incidents` reads the blocks and the gateways' logs. For each incident it lists every instruction, who approved it, when it held at each gateway and on the ledger, how often it was renewed, and how it ended. A containment that ran out is shown as **ended without review**. Nothing new is kept in the state for this.

11. **Limits on the state.** A node has at most one containment from each authority; a newer one replaces it. Their operations use the node's two existing versions, so neither authority can block the other. In a containment of several nodes, one whose version has moved on is left out and the others are contained. No genesis changes, and a network that never contains anything keeps its state root.

### 3.3 Step 2: messages through the gateways

12. **A node needs no address.** A message is left at the gateways, and its recipient collects it from there. The ledger already names every gateway with its address and TLS key, and every node with its key. So whoever has the genesis and one full node can find everyone, and there is no directory that could lie. A node can run behind a home router, or in a hosted notebook as this project's experiments do.

13. **What may be left.** The envelope is today's, signed by its sender. A gateway takes two messages for each open grant: the requester's request to the node that holds it, and that node's reply. It checks both against its own replica. So a stranger can leave nothing, and a node can be asked for nothing the ledger did not assign to it. A stopped node can neither leave nor collect one.

14. **A sender leaves its message at every gateway of the grant's policy**, and a recipient asks each of them. One honest gateway that can be reached is enough. A repeated message is recognised by its id. Messages are best effort, as in ADR 0010: they are not logged, and they go when the role's turn ends.

15. **The request carries the task**, as the nodes see it, without its checks. The node compares it with the task hash on the ledger before it does anything.

16. **A node records its own work.** It submits its checkpoint, or its `no_answer`, to the ledger itself. Today the requester does this for it, so a requester that keeps an answer back makes its author look silent.

17. **`dgi node serve`** runs one node as a process: its key, its model, its own full node, and a loop that looks for grants, collects the request, works and records. The workflow code doesn't change, since the new bus has the same `request` as the present one.

## 4. Every limit, and its way out

| Limit | Way out | Depends on |
|---|---|---|
| Containment by the validators | ends at its height; `releaseNodes` sooner | nobody |
| Containment by the operator | the operator lifts it | the operator alone |
| Open work stopped | the node may be drawn in any workflow registered later, once the containment has ended | nobody |
| `stopWorkflow` | register the task again | the requester alone; it adds nothing to a gate |
| The liveness gate | one role at a time until the share is met | the node's own work, and being drawn |
| The place of an open proposal | another proposer needs no place | nobody |
| An enforced notice during an outage | see below | the chain coming back |

**During an outage a restriction does not end at its height**, because the height doesn't move (ADR 0010 §3 item 4). In a test, a suspension for 10 heights still held after 5,000 block intervals. This stays as it is. Ending it by a clock could end it too early. It also costs little: no new role is assigned in an outage, and the grants a node holds run out by the clock anyway.

## 5. What it proves, and what it does not

- **Proved by the ledger:** which nodes were barred from what, by whom, for which incident, from when and until when, and that no barred node was drawn or had work accepted in that time.
- **Not proved: that a containment was justified.** The ledger holds a hash of the record, not the evidence. More than two thirds of the power can contain an honest node again and again. The report shows it.
- **Not covered: what a node already knows.** Barring a reviewer doesn't make it forget.
- **Not covered: a way round a gateway,** where the node and the store share a process.
- **Trusted: a gateway's operator with the messages left there,** as with artifacts. A request holds the task, and a reply holds signatures and hashes but no answer.
- **Not proved: that a requester sent its request.** A node that gets none is recorded as silent (§7 item 2).

## 6. Checks, fixed before the build

**Step 0**
1. With a useless proposal open for a node, a grant and a validator, the others' proposal is taken and applied, on the ledger and as a notice. The loser is dropped. Every kind of proposal is tried in pairs, both orders, in one block and in two.
2. For each draw (assignment, replacement, third solver): an operator's suspension, reinstatement and exit after the pool is frozen change nothing in the result. The case of §2 item 2 gives the first node the role. A validators' suspension still changes it.
3. The case of §2 item 3 counts nothing. A deadline missed with no restriction in the node's turn counts as today.
4. A node over the gate gets one role, no second while it is open, and is back under the gate after the number of roles the arithmetic gives.

**Step 1**

5. Each role barred alone and together: draws, grants, contributions and gateway actions, with and without open work.
6. More than two thirds of the power is needed, on the ledger and as a notice. An operator contains only its own nodes, and can't stop open work or change a draw of a frozen pool.
7. **Each row of §4 is reached by operations alone.** No test edits the state to get there.
8. A stopped workflow: reads and collection refused, nothing counted as missed for anyone, in each stage a workflow can be in. The task registers again.
9. Sixteen nodes in one operation; one of them changed in between, and the rest are contained.
10. Notices of both new operations: taken, enforced, handed on, settled, lapsed and reconciled, in an outage too.
11. The report on a run with several incidents matches what was done, from the blocks and logs alone.
12. Replay, snapshots and state sync give the same root. A network that contains nothing keeps the root it has after step 0.

**Step 2**

13. A stranger, a node without the grant and a stopped node can leave and collect nothing. Too large, repeated and malformed messages stop nobody else.
14. With all gateways but one silent or hiding messages, the workflow completes.
15. A requester that never records a node's work doesn't stop it being recorded.
16. The mock evaluation gives the same results as on the present bus.
17. On CometBFT: four validators, two gateways, a requester, and each node as its own process with no port open. One node is barred from reviewing halfway, and one workflow is stopped.

**All steps:** faults put into the new rules one at a time are each caught by a test.

## 7. What it does not settle

1. **Answers already accepted.** When an incident shows that a finished workflow was contaminated, its result stays as recorded. Marking it is a matter for the knowledge layer.
2. **A requester that sends nothing.** Its node is recorded as silent. This is older than this ADR. It needs the task to be shown as available before a deadline counts.
3. **The accused operator's right to see the record.** The ledger gives it the incident's id and reason code, and a hash. Nothing makes the validators show it the rest. That belongs to the constitutional process of Phase 5.
4. **Containing a model, a provider or an operator as such.** Whoever proposes lists the nodes, at most 16 at a time. A node registered later isn't covered.
5. **Finding full nodes.** CometBFT's own peer exchange does that.

## 8. The owner's decisions

All five were decided as recommended (2026-12-26).

1. **Fix the four faults first (§3.1), in a pull request of their own?** Recommended: **yes**. They are in what already runs, and containment would rest on items 1 to 3. The alternative is to build them with step 1.
2. **Who may contain.** Recommended: **the operator for its own nodes, and more than two thirds of the power for any**, as for a suspension. The alternative is to let a smaller group act for a short time. It is faster, but it could keep chosen nodes out of chosen draws, and the draws are what the results rest on.
3. **How narrow.** Recommended: **by role**. The alternative is by single action or by kind of task. A node barred from one action of a role can't finish the role, so it would only fail more slowly. Barring by kind of task can be added later.
4. **Contaminated work.** Recommended: **stop the whole workflow and register the task again**. The alternative is to redraw only the role whose work is bad. It saves some calls, but whoever has read the bad work would carry it into the same workflow.
5. **How messages travel.** Recommended: **through the gateways** (§3.3). The alternative is that each node publishes an address and accepts connections. That needs no gateway, but every node then has a port open to the world, and nodes behind a router or in a notebook can't take part. This choice also means that a network without gateways keeps the in-process bus.

**Order of the build:** step 0, step 1, step 2, each with its own pull request and build record.

## 9. Considered and not chosen

- **A security authority named in the genesis.** ADR 0007 §36.6 and ADR 0010 §6 declined it, as a new root of trust. Nothing found here changes that.
- **Holding one artifact, without ending its workflow.** The reviewer would wait until its deadline passed, and lose its role through no fault of its own.
- **A list of incidents in the state.** No rule would read it, and it would grow. The blocks hold it already.
- **A limit on how often a containment is renewed.** The same power could open a new incident instead. The report shows renewals.
- **Signed address records kept at gateways.** They would work, and a false one would be found by its signature. They solve only half: the node must still accept connections.
- **Dropping messages, with nodes working from the ledger alone.** The task's text isn't on the ledger, and putting it there would publish every task for good.

## 10. Build record (step 0: the four faults)

- **Status:** **Accepted** (2026-12-26), by the owner, as built, with the addition of §10.1. Proposed the same day.

Built on 2026-12-26. There is no new operation. The rules change in `src/dgi/validators.py`, `nodes.py`, `selection.py` and `rules/roles.py`. The tests are in `tests/test_incident_faults.py`. Steps 1 and 2 are not built.

### 10.1 One addition to §3.1

**A node over the liveness gate rests before each try.** §3.1 item 4 says that such a node may hold one role at a time. On a network that runs one workflow after another, a dead node never holds a second role, so that rule alone puts it back in every draw. Each time, the workflow waits for its whole deadline. The build therefore also asks that 1,000 heights have passed since the node's last liveness event (`LIVENESS_REST`).

This was measured on 240 mock tasks, run one after another, with one node that never answers:

| Rule | Roles the dead node was given, of which after the gate first closed | Way back for a working node |
|---|---|---|
| Before this step | 20, 0 | none |
| §3.1 item 4 alone | 148, 128 | yes |
| With the rest, as built | 21, 1 | yes |

A node that works again waits once, at most 1,000 heights, and then takes one role after another. The rest starts again only if it falls silent again.

### 10.2 Choices made in the build

1. **Who may be tried is fixed when the pool is frozen.** A node over the gate is marked in the pool if it holds no open grant and has rested. The mark ends for good when any workflow gives the node a role. Otherwise its operator could finish or give up a role after the draw's randomness is public, and so put the node into that draw, which is what item 2 closes.
2. **Item 3 covers every kind of silence**, not only a missed deadline. A `no_answer` or `withdrawn` isn't counted either if the validators had stopped the node, or revoked its grant, at any height of its turn. A stopped node can sign nothing, so whatever it signs after that was cut short.
3. **The validators' last suspension stays in the node's record after it has ended**, whether it ran out or was lifted, and also after the node's exit. A suspension that renews one still in force keeps its beginning. Without this, a deadline missed under a suspension would be counted once the suspension was over.
4. **A run moves on at once from a drawn node that its operator stopped.** It records the withdrawal for `suspended`, `exited` or `revoked` itself, and doesn't wait for the deadline.
5. **Three result schemas list what the draws report.** The schemas for `roleAssignment`, `assignCorroboration` and `recordWithdrawal` lacked some of `inactive_nodes`, `liveness_excluded` and `liveness_readmitted`. The state machine doesn't apply these schemas, so nothing was refused, but the specification was incomplete.

### 10.3 Limits

- ~~**Only the validators' latest suspension is kept.** If two separate ones touch the same turn, only the later is considered.~~ *(This was a fault, not a limit. Corrected in §13.)*
- **All validators must upgrade together.** The draws and the state differ from the version before. A chain with an operator's suspension, or a node over the gate, may not replay on the new version.

### 10.4 Checks (§6, step 0)

| Check | Result |
|---|---|
| 1. The shield | Closed for a node, a grant and a validator, on the ledger; for a node also as a notice at a gateway. Every kind of proposal for an existing subject (suspend, lift, change power, remove, group) is tried in pairs, in both orders, in one block and in two. The first to pass applies as if it were alone; the other is dropped. An admission is not paired: it needs the new validator's own signature, so nobody else can hold its place |
| 2. The draw | The assignment, a replacement and the third solver's draw are the same after an operator's suspension or exit, and the assignment also after a reinstatement. The case of §2 item 2 gives the first node the role. The validators' suspension still changes the draw |
| 3. Silence | The case of §2 item 3 counts nothing. The same holds when the suspension ran out, was lifted or renewed, or when the node then exited. A deadline missed before a suspension, or in a turn after it ended, counts as before |
| 4. The liveness gate | A node over the gate gets one role, no second one while it is open, and is back under the gate after the arithmetic number of roles, by operations alone |
| Mutants | 20 single faults put into the new rules, one at a time, are each caught. Two were caught only after a case was added for them: a suspension lifted after the deadline, and one lifted before an exit |
| Full suite | 1,610 passed, 1 skipped, 1 failed: an older test that called a changed function without its new height argument. That test was corrected, two cases were added to the new tests, and both files then passed. The 105 tests on CometBFT all pass. The tests of attacks on its rounds need a special build and run only in CI |
| Two mock experiments, against the version before | The reports are identical |

## 11. Build record (step 1: containment)

- **Status:** **Accepted** (2026-12-27), by the owner, as built. Proposed on 2026-12-26.

Built on 2026-12-26, as §3.2 says. The ledger's rules are in `src/dgi/incidents.py`, the gateways' in `src/dgi/gateway/`, and the report in `src/dgi/incident_report.py`. There are three new operations, `containNodes`, `releaseNodes` and `stopWorkflow`, so the state machine now takes 40. Step 2 is not built.

### 11.1 Choices made in the build

1. **The reason codes** are `abuse`, `compromise`, `disclosure`, `false_claim`, `maintenance`, `malfunction`, `manipulation` and `other`. §3.2 item 9 asked for a fixed list without giving it. A code says what is suspected, not what was found.
2. **The incident record is a schema**, `incident_record.schema.json`: the network, the incident, the reason code, what was observed and when, and the hashes of the evidence. `record_hash` gives the hash that the operations carry.
3. **A release names the incident.** It lifts only the containment that was imposed for that incident, so it can't lift a newer one by mistake.
4. **A containment that stops no open work is not a notice.** It changes nothing at a gateway, since new roles are only given by the ledger.
5. **When open work was last stopped is kept, for each role, after the containment ends.** Otherwise a deadline missed under a containment would be counted once it was over. This is the rule of step 0 for suspensions (§10.2 item 3).
6. **A workflow that ends in the same block as an approved stop has ended.** The stop then does nothing.
7. **A stopped workflow keeps its place in the settlement queue until its turn.** Its turn does nothing, and it isn't retired before. So the queue stays in order and no other workflow waits longer.
8. **A stopped workflow in a calibration set isn't scored.** The set can still be revealed, and the others in it are scored.
9. **A run whose workflow is stopped returns the status `stopped`**, not an error. A run moves on at once from a holder whose open work is stopped.

### 11.2 Limits

- ~~**Only the latest stop of open work is kept, for each role.** If two separate ones touch the same turn, only the later is considered. The same holds for suspensions (§10.3).~~ *(This was a fault, not a limit. Corrected in §13.)*
- **A containment does not stop the requester from collecting what the node already wrote.** Only `stopWorkflow` does.
- **All validators must upgrade together.** An older version refuses the new operations.
- **A report over gateways' logs needs logs that hold.** A log that is broken is refused, as reconciliation refuses it.

### 11.3 Checks (§6, step 1)

| Check | Result |
|---|---|
| 5. Roles, alone and together | Each of the four roles is barred alone, and in three combinations, with and without open work: in the assignment, replacements, the third solver's draw, grants, contributions and gateway actions. A node gets no barred role and still gets the others |
| 6. Authority | The validators need more than two thirds of the power, on the ledger and at a gateway. An operator can't contain another's node, stop open work or change a draw of a frozen pool |
| 7. The rows of §4 | Each is reached by operations alone. The rows about the liveness gate and open proposals were tested in step 0 |
| 8. A stopped workflow | Stopped at 15 points of a run, with a check and without one. Reads and collection are refused, nothing is counted as missed for anyone, and the task runs again at once. Three cases need the public beacon or a sealed set. Their tests apply the stop directly, because those test ledgers list no validators who could approve one |
| 9. Sixteen nodes | One had changed in between. It was left out and the other 15 were contained |
| 10. Notices | Both are taken, enforced in an outage, handed on, kept over a restart, settled, lapsed and reconciled |
| 11. The report | It matches what was done in several incidents, from the blocks and the logs alone. It also reads the blocks a CometBFT validator stored |
| 12. The same root | After replay and from a snapshot. On CometBFT, four validators and a fifth node that joined by state sync agree after a containment and a stop. On two sets of 12 mock tasks that contain nothing, the state root is the one step 0 gives, with the hash of the source code, which each node registers, held fixed |
| Mutants | 64 single faults put into the new rules, one at a time, are each caught. Three were caught only after a test was added or tightened for them. A 65th changed nothing that can be seen, because the condition it removed was redundant; that condition was taken out |
| Full suite | 1,722 passed, 1 skipped. The 106 tests on CometBFT also pass. The tests of attacks on its rounds need a special build and run only in CI |
| Two mock experiments, against the version before | The reports are identical |

## 12. Build record (step 2: messages through the gateways)

- **Status:** **Accepted** (2026-12-27), by the owner, as built. Proposed on 2026-12-27.

Built on 2026-12-27, as §3.3 says but for the four points in §12.1. The rules for a message are in `src/dgi/gateway/messages.py`. The requester's bus and the node's loop are in `src/dgi/gateway/mail.py`. Nothing on the ledger changes: there is no new operation, and no state is added. A gateway answers two more paths, `/v1/leave` and `/v1/collect`.

### 12.1 Where the build differs from §3.3

1. **A reply stays until the workflow ends, not until the role's turn ends** (item 14). The node now records its work itself, and that ends its turn at once. A reply dropped then would often be gone before its requester asked for it. A request still goes when the turn ends.
2. **A small part of the workflow code changed** (item 17 said none would). A request now carries the task. A run records a contribution only if the ledger doesn't have it yet. And when a node gives no reply, the run first looks at the ledger, since the node may have recorded its work, or its role may have moved.
3. **A requester may still record a node's work.** If the node's signed reply has arrived and the ledger doesn't have the work after ten looks, the requester submits it. This helps a node whose own full node is cut off. It can't change what the node signed.
4. **A reviewer accepts the ledger's record of a hypothesis in place of the artifact's own signature.** The author has signed the checkpoint that names its content. Otherwise an author that records its work and withholds its reply, or sends one with a worthless signature, would make the reviewer look silent.

### 12.2 Choices made in the build

1. **To collect is a signed request**, with the gateway's name in it and a height after which it is void. So nobody else learns what was asked of a node, and one gateway can't use the request at another.
2. **The first message for a grant stays.** The same one again is acknowledged, and a different one is refused. So whoever has an older signed message can't put it in place of a newer one.
3. **A message is at most 256 KiB.** A gateway holds at most 8 MiB from one sender and 256 MiB in all, in memory.
4. **An old view is enough to pass a message**, as for a model call, so work goes on in an outage. A gateway that isn't caught up, or whose clock was set back, passes none.
5. **What a node left before it was stopped is still its requester's to collect**, unless the workflow was stopped (§11.2).
6. **A silent gateway holds nobody up.** All are asked at once, the first good answer is used, and one that still owes an answer isn't asked again. Every tenth look, the messages are left again, since a gateway that was restarted has lost them.
7. **The recipient checks every message on its own ledger**, by the same rules as the gateway. A gateway that gives out something else is passed over.
8. **A node that fails at a request gives its role up at once.** It records `no_answer` and goes on with its other work. It does not wait for its deadline.
9. **`dgi node serve` runs only a node the ledger has**, under the same key, model and runtime. It opens no port.

### 12.3 Limits

- **A node must be registered before it can be served.** `dgi node serve` doesn't register it.
- **A node does one piece of work at a time**, the one with the nearest deadline first. A slow model can still miss a later one.
- **A node that is restarted in the middle of its work does it again.** What it had not recorded is lost, and it calls its model a second time.
- **A requester waits about ten looks longer for a node that keeps its reply back.** The run then goes on from the ledger's record.
- **Networks without gateways keep the in-process bus.** So does any workflow assigned before the first gateway policy.
- **A gateway's operator can read the messages left there** (§5). It can also withhold them, which matters only if every gateway of the policy does.

### 12.4 Checks (§6, step 2)

| Check | Result |
|---|---|
| 13. Who may leave and collect | A stranger and a node without the grant are refused, for both messages. So is a message with any one field that disagrees with the ledger. A stopped node is refused for all four kinds of stop, on the ledger and as a notice. Malformed, too large and repeated messages are answered, and the next good one is taken |
| 14. One gateway is enough | With three gateways, one down and one giving everyone somebody else's message, a workflow completes with no role lost. Each of the three was the honest one in turn |
| 15. A requester that records nothing | The node's contribution, and its `no_answer`, are recorded all the same, also after validators that could not be reached at first |
| 16. The same results | Eight tasks of `math-120` and eight of `nocheck-explore` with a third solver give the same roles, records, answers and withdrawals as on the in-process bus. Only the heights at which checks are revealed and settled differ, since blocks pass while a requester waits |
| 17. CometBFT | Four validators, two gateways, a requester, and six nodes, each a process with no port open. One workflow completed. In the second, the validators barred the reviewer halfway, and another reviewed. The third was stopped while its review was awaited. The gateways' logs reconcile with the chain |
| Mutants | 72 single faults put into the new rules, one at a time, are each caught. Eight were caught only after a test was added or tightened for them. Two show as a run that never ends, which the time limit catches |
| Full suite | 1,767 passed, 1 skipped. The 107 tests on CometBFT also pass. The tests of attacks on its rounds need a special build and run only in CI |
| Two mock experiments, against the version before | The reports are identical |

## 13. Correction (steps 0 and 1: a later stop takes no excuse away)

- **Status:** **Accepted** (2026-12-27), by the owner, as built. Proposed on 2026-12-27.

### 13.1 What was wrong

§3.1 item 3 says that no silence is counted against a node that the validators had stopped. The ledger kept only their latest suspension of a node, and for each role only the latest time its open work was stopped. A new one that came after a gap replaced the one before. If the first had touched a role's turn and the second began after the turn's deadline, the ledger no longer saw the first, and the missed deadline was counted. The owner found this.

With a turn of 60 heights, counted from the grant, before the correction:

| First stop | Second stop | Recorded at | Counted | Right |
|---|---|---|---|---|
| 10 to 20 | none | 76 | no | yes |
| 10 to 20 | 40 to 90 | 66 | no | yes |
| 10 to 20 | 66 to 90 | 76 | **yes** | **no** |
| none | 66 to 90 | 76 | yes | yes |

A second stop that begins before the deadline touches the turn itself, so it did no harm. But a missed deadline may be recorded long after it passed, and whoever records it can wait for a second stop. Counts are never reset, so enough of them put a node over the liveness gate.

§10.3 and §11.2 listed this as a limit. That understated it: it broke the rule.

### 13.2 What is done

1. **Earlier times are kept.** When the validators stop a node again after a gap, the time before is kept with the new one, as `earlier`. This holds for suspensions, and for each role whose open work a containment stops. The check looks at all of them.
2. **The gap stays a gap.** The beginning isn't moved back over it, since the node was free to work then.
3. **What no open turn can need is dropped**, whenever the validators stop the node again: a time that was over when the oldest grant the node still holds was issued. No other can change a result, so nothing is lost. A grant past its expiry counts as held until its workflow ends, because its missed deadline can still be recorded.
4. **Nothing is written if there is nothing to keep.** A chain where no node was stopped twice in this way has the same state as before.

### 13.3 Limits

- **All validators must upgrade together.** A chain where a node was stopped twice with an open turn may not replay on the new version.
- **Penalties already counted stay.** Nothing corrects them after the fact.
- **The list has no fixed length.** It grows by one for each separate stop while the node holds an old grant. Each needs more than two thirds of the voting power.

### 13.4 Checks

| Check | Result |
|---|---|
| The cases of §13.1, and up to four stops in a row | As they should be, for suspensions and containments |
| Between two stops | Silence in the gap alone isn't excused |
| Lifted, renewed, the node's exit, a grant past its expiry | The earlier time is kept in each |
| Roles | Each has its own times. Another role's excuse nothing |
| What is dropped | A time from before the oldest open grant, and all of them when no grant is open |
| Replay and a snapshot | The same state |
| Mutants | 24 single faults are each caught, two only after a test was added |
| Full suite | 1,798 passed, 1 skipped. The 107 tests on CometBFT also pass. The tests of attacks on its rounds need a special build and run only in CI |
| Two mock experiments, against the version before | The reports are identical |

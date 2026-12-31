# ADR 0017: Leaving, and going on separately

- **Status:** **Accepted** (2026-12-29), by the owner, as a design, with the recommended answers to the six decisions of §8. Proposed on 2026-12-29. Step 1 is built, and its record accepted (2026-12-29, §10). Step 2 is built, and its record accepted (2026-12-30, §11).
- **Depends on:** [ADR 0007](0007-consensus-boundary.md) (§16 and §21 on restarts, §34 on validators, §35 on snapshots, §36 on nodes), [ADR 0012](0012-incident-containment-and-discovery.md) (what an operator's own suspension does to its work), [ADR 0016](0016-changing-the-rules.md), whose §7 item 1 left this open
- **Date:** 2026-12-29
- **Spec sections:** §13 (Constitutional Fork and Exit Protocol), §8.10, §18.2; the third part of Phase 5

## 1. Context

A vote binds those who lost it only as long as they stay. So they must be able to leave, and to go on by their own rules with others who agree. The spec calls both foundational. ADR 0016 relies on them: a third of either group can block every rule change, and a captured network can change anything. "A fork" is the way out that it names.

This ADR says how one leaves a network, how a group starts a **branch** of it, what the branch takes along, and how the two are kept apart. "Fork" here never means that the ledger splits by accident: a committed block is final.

## 2. What was found

The first three are shown by [`spikes/branch/copy_state.py`](../../spikes/branch/copy_state.py).

1. **Only a network's name keeps it apart from another.** Every signature covers the name, and nothing else of the network. Of 42 operations of a test network, another network takes none under another name, and all 42 count as its own under the same name. Two networks can have the same name today, by accident or on purpose.
2. **Copying the state takes people along who never agreed.** In a copy under a new name, all six nodes were active and would be drawn. One held a role in unfinished work. When its deadline passed, the copy recorded a missed deadline against a node that had never heard of it.
3. **What one network does later doesn't reach the other.** A node that left the first was still active in the copy. The same would hold for a new key after a leak.
4. **Work with hidden tests can't go on in two places.** Once one network reveals the tests or the answers, everybody in the other can read them.
5. **Not everybody can leave.** Nodes, validators, gateways and members can. There is no operation for a requester, a supplier, a checker, or an operator as a whole. An operator with ten nodes needs ten operations.
6. **What a branch needs is mostly there.** A restart (ADR 0007 §21) already starts a chain at a height above 1, on a given app hash. A snapshot already holds a whole state that can be checked against one hash. Hashing the state with 50,000 operators and a node each took 1.5 seconds.

## 3. Decision

### 3.1 Step 1: leaving, and coming back

1. **One operation, `leaveNetwork`, signed by the operator, ends everything it does.** Its nodes stop being drawn and their open roles move on, as if the operator had suspended them. Its validator's power goes to 0, its gateways stop, its membership ends, and its open applications and proposals are withdrawn. Its requesters, suppliers and checkers start nothing new.

2. **It needs nobody's agreement, and nothing refuses it**, except for the last validator, as today: the chain would stop. Whoever is suspended can leave too.

3. **Leaving doesn't end what was promised.** A requester can still reveal its tests, a node can still publish its answer, and a deadline that passes is recorded, as today. The record of what somebody did stays.

4. **It can come back** with `joinNetwork`, signed with the same key. Its nodes, requesters, suppliers and checkers are then as they were, with their records and with every suspension that is still in force. Validators, gateways and members start again by the usual ways. A single node that exits stays out for good, as today.

5. **The state keeps one mark for each operator that is away.** While it is there, every operation the operator starts is refused, but for `joinNetwork` and those that finish something.

**A validator that leaves should keep running until its power is gone**, which takes two blocks. If validators with a third of the power simply switch off, the network they leave stops for everybody.

### 3.2 Step 2: a branch

6. **Anyone can start a branch, and no operation or vote of the first network is needed.** A captured network could otherwise refuse it. What it needs is a copy of the ledger, which every node has, and people who take part.

7. **A branch starts from a committed block H of its ancestor and goes on at H + 1.** Heights go on too, so every "until" in the state keeps its meaning. H must be a block that the next one has confirmed, since the hash of the state after H is in the header of H + 1. The ancestor itself isn't touched, and goes on or not.

8. **Its genesis is its record.** Beside what every genesis has, it names:
   - the ancestor: its name, the hash of its genesis, H, and the hashes of block H and of the state after it;
   - the hash of a document that says who starts it, why, and what they disagree with;
   - its own constitution, criteria, rules, members and validators;
   - the release it starts with, by source hash and environment (ADR 0016 §3.3);
   - the suspensions of the ancestor that it lifts, one by one (item 12);
   - the hash of its own first state, after the conversion of item 10.

9. **Its name can't be anybody else's.** The name ends in the first 32 hex digits of the hash of that record (without the name itself and the signatures; so the first state must not contain the name). CometBFT allows 50 characters, so 17 are left to choose. A node refuses a genesis whose name doesn't match. A name of this form is checked in every network, also in one that isn't a branch, and is recommended for all of them. So no signature made for one branch counts in another, and nobody can start a second network under the same name.

10. **It takes the state of its ancestor through one fixed conversion**, which is part of the release. Each node computes it from a snapshot at H, checks the snapshot against the ancestor's hash, and refuses to start if the result isn't the one in the genesis.

    | Goes along | Doesn't |
    |---|---|
    | operators and their keys; nodes, requesters, suppliers and checkers, and every key a node has had | validators, their seats and their applications: the genesis names new ones |
    | records: work done, deadlines missed, reveals and claims, calibration already scored | members, votes and proposals |
    | which tasks have been seen before | workflows, grants, checkpoints, and calibration sets not yet revealed |
    | suspensions and containments still in force; declarations and findings on who belongs together | gateways and their policies; beacon rounds |
    | | the ancestor's rules and their history |

11. **Whoever goes along is away until it says otherwise.** All operators start with the mark of item 5. Each comes in with `joinNetwork`, signed for the branch, and only then are its nodes drawn. So the branch claims nobody, and each name is kept for the holder of its key: nobody else can register it. Validators and members named in the genesis have signed the record, and those signatures are in the genesis. Without all of them, no node starts.

12. **Unfinished work ends, and nobody is blamed for it.** It counts neither as done nor as missed. Its requester can register it again on the branch, with new tests where they were hidden (§2 item 4). Revocations and suspensions go along. The record can lift a suspension by the validators, openly and by name, if the group thinks it was unjust. The spec also asks about quotas and delegated keys (§13.5): there are neither here. Operations of the ancestor that no block held are lost to the branch, since they are signed for another name.

13. **A validator of the branch needs a new consensus key.** One that the ancestor has ever had as a validator's is refused. The two chains couldn't mistake each other's votes. But two nodes that share a key share one file that says what was signed last, and then one of them stands still.

14. **Taking part in both is allowed.** They are two networks. Whatever is said in one is not said in the other: a new key after a leak, a suspension or an exit has to be made in each.

15. **No branch is "the" federation.** Neither the older one, nor the one with more validators, nor the one that keeps the short name. Tools show the full name and the ancestor.

### 3.3 Commands

16. - `dgi branch plan`: from a node's own copy of the ledger, H and a file with the choices, it makes the record and the name, and says what goes along: how many operators, records, suspensions, and how much work ends.
    - `dgi branch sign`: a validator's or member's operator signs the record, after its own copy of the ledger gave the same first state.
    - `dgi branch check`: anybody checks a genesis against their own copy of the ancestor: the block, the state, the conversion, the name and the signatures. It also shows what the ancestor did after H, as far as the copy goes, such as suspensions or revocations that the branch doesn't have.

### 3.4 How a group would do it

A change that they can't accept passes. It waits 30 days (ADR 0016 §3.2 item 7). In that time they write down their reasons and rules, choose H, make the plan and sign it. They start the branch. Each of them leaves the old network when it wants to, or stays in both. Others join later, at any time, with one signature.

**A network that has stopped for good can be continued in the same way.** If a third of the power is gone and doesn't come back, nothing inside the protocol restarts it: a recovery needs more than two thirds (ADR 0007 §16). A branch from its last confirmed block does.

## 4. Every limit, and its way out

| Limit | Way out | Depends on |
|---|---|---|
| The last validator can't leave by an operation | switch it off | itself |
| The validators keep a `leaveNetwork` out of the blocks | stop taking part; start or join a branch from a block before | nobody |
| A branch has too few validators | it doesn't start below `min_validator_operators` | more people |
| Too few nodes have joined for a draw | the workflow is `insufficient`, as today; try again later | the operators |
| An operator lost its key | none for the old name, as today; a new operator | itself |
| A suspension that the branch should have lifted | it ends by itself, or the branch's validators lift it | the branch |
| Someone never joins | its name stays kept for it, and does nothing | itself |

## 5. What it proves, and what it does not

- **Proved, to whoever has the ancestor's ledger:** which block a branch starts from, that its first state is the ancestor's by the fixed conversion and nothing else, which suspensions it lifted, and who signed it.
- **Not proved: that a false ancestor is false.** Whoever holds the keys of more than two thirds of the ancestor's power can make another history. `dgi branch check` therefore compares with one's own copy. Those without one have to ask somebody they trust, or several.
- **A group can choose an early H**, for example before a finding about itself. No code can prevent it, since the software is free. The check shows what came after H.
- **Old blocks and documents can get lost.** The branch keeps the hashes. Somebody has to keep the content: gateways delete artifacts some time after the work ends (ADR 0013).
- **Nobody outside is bound.** Providers, customers and courts decide for themselves whom they deal with. Leaving or branching ends no duty to them.
- **There is no money in the network yet.** Before Phase 6 adds a coin, it has to say what happens to it in a branch. Until then, a genesis that names an ancestor with a coin must be refused.
- **Leaving can weaken the network that is left.** With fewer than `min_validator_operators`, it goes on and the report says so, as today.
- **A leaked operator key is leaked in every branch.**

## 6. Checks, fixed before the build

**Step 1**

1. After `leaveNetwork`, in the same block: no draw takes a node of it, its open roles move on and count as withdrawn, its validator, gateways and membership have ended, and its applications, proposals and votes count no more.
2. For every operation there is: whether an operator that is away may do it, by a table in the test. The ones that finish something work, and a deadline missed is still recorded.
3. Coming back restores exactly what item 4 says. Leaving and coming back many times gains nothing: no missed deadline, suspension, finding, probation or waiting time disappears or gets shorter.
4. Suspended, contained, on trial, in a seat, on probation, with a vote cast: it can leave in each case. The last validator can't.
5. On CometBFT: 3 of 7 validators leave in one block while a workflow runs, and the chain goes on.
6. The cost of leaving is bounded, however many nodes the operator has.

**Step 2**

7. Every collection and every single field of the state is in the conversion's table, and a test fails when a new one isn't.
8. Nothing that goes along points to something that doesn't. In particular, a probation that waits for a workflow that ended must not lock its operator out (ADR 0007 §44).
9. On CometBFT: a branch starts from a running network with a workflow under way. Both go on and finish work, and no record of a node that hasn't joined changes in the branch.
10. Each operation and each message of either network is refused in the other, for every kind there is.
11. Refused at the start: another snapshot, another conversion result, another name, a missing or wrong signature, a validator's old key, too few validators, an H that isn't confirmed.
12. A name that is at rest can't be taken by another key, and does nothing but join.
13. A branch of a branch.
14. A branch from a network that has stopped.
15. A new node of the branch by replay and by state sync, and a restart of each. A replay from the start needs the ancestor's snapshot. State sync doesn't.
16. Hundreds of blocks of random events, then a branch, then random events on both sides, with every index recounted.

**Both steps**

17. Every new operation has a schema, refuses malformed and repeated copies, and can't stop a validator.
18. A network that uses none of this has the same results and app hashes as before.
19. Each rule taken out alone makes a test fail.

## 7. What it does not settle

1. **The Presidium** (the rest of Phase 5). ([ADR 0018](0018-the-presidium.md), accepted as a design.)
2. **What a coin does in a branch.** Phase 6. (Since decided: [ADR 0019 §3.5](0019-the-economic-layer.md).)
3. **Merging two branches again.** Operators can join the other one. Records made on both sides aren't brought together.
4. **Recognising each other's results.** A branch can cite an artifact of another by its hash. No rule here gives it any weight.
5. **A new key for an operator.** There is none today, and a branch doesn't change that.
6. **Who may use the name "DGI Federation"** outside the ledger.

## 8. The owner's decisions

All six were decided as recommended (2026-12-29).

1. **What does a branch take along?** Recommended: **names, keys and records, with everybody away until they join** (§3.2 items 10 and 11). The alternatives are an empty start that only names its ancestor, which is simpler, but then anybody can take a name that somebody else had, and records and suspensions are lost; or a full copy, which claims people who never agreed (§2 item 2).
2. **What happens to unfinished work?** Recommended: **it ends in the branch without blame** (item 12). The alternative is to go on with it where all its participants join. But hidden tests are then known from the other side, and somebody has to wait for everyone.
3. **Do suspensions go along?** Recommended: **yes, and the record can lift single ones by name** (item 12). The alternatives are all of them without exception, which would let a captured network's last act follow those who flee from it; or none, which would make a branch a way to escape them.
4. **Does a branch need permission?** Recommended: **no** (item 6). The alternative is a vote or a notice on the old ledger. It would be good to have there, but the case that matters most is the one in which it is refused. Those who leave in the open do so with `leaveNetwork`, which is on the record.
5. **Is the name tied to the record?** Recommended: **yes, for branches, and offered to every network** (item 9). Names become long. The alternative is a free name, and then two networks with one name can use each other's signatures.
6. **Can somebody who left come back?** Recommended: **yes, with the old record and no waiting time** (§3.1 item 4). The alternative is that leaving is final. Then a protest has a high price, and people would switch off instead, which nobody can see on the ledger.

**Order of the build:** step 1, then step 2, each with its own pull request and build record.

## 9. Considered and not chosen

- **A threshold for a branch**, such as a tenth of the operators. Four people with a copy of the software could start one anyway, only without the checks here.
- **Bringing each record in by a proof against the ancestor's hash**, when its owner joins. The branch would start small. But names would be free to take until then, and an owner would leave out what speaks against it. A branch would have to keep a list of all names in any case.
- **A mark on the old ledger that names the branch as its successor.** No branch is the successor (§3.2 item 15).
- **Starting the branch at height 1.** Every height in the state would have to be moved, and one that is forgotten would end a suspension early or never.
- **Keeping the ancestor's validators until they are replaced.** The spec forbids it (§13.4), and those who didn't come would stop the branch at once.
- **Ending the old network when most have left.** Those who stay have the same right to go on.

## 10. Build record: step 1, leaving and coming back

- **Status:** **Accepted** (2026-12-29), by the owner. Proposed on 2026-12-29, with its build.

### 10.1 What was built

| §3.1 | Where |
|---|---|
| Items 1 to 5 | new `presence.py`, with the operations `leaveNetwork` and `joinNetwork` |
| The mark (item 5) | `operator_presence` in the state: for each operator that has ever left, how often it left or came back, and since when it is away |
| Its nodes | `nodes.py`: a node of an operator that is away counts as suspended |
| Its votes on changes of the rules | `rule_changes.py`: not counted, also in the two blocks in which its validator still has power |
| No gateway for an operator that is away | `gateways.py` |
| On CometBFT | the `/node` query gives `operator_away_since` |

### 10.2 Choices made while building

1. **An operation is refused unless it is on a short list.** Whatever comes from an operator that is away, or from something it runs, is refused after its own checks. Five operations are exempt: `joinNetwork`, `recordWithdrawal`, `revealCalibration`, `suspendNode` and `exitNode`. One added later is refused until somebody decides otherwise. Operations that anybody may send aren't affected, such as a reveal of the tests or an answer.
2. **It can still suspend or take out its own nodes**, though §3.1 item 5 names only what finishes something. Suppose a node's key leaks while its operator is away. The operator suspends the node, comes back, changes the key, and then lifts the suspension.
3. **Each leaving and each return has the next number**, so nobody can send an old one again.
4. **A change of the rules that is still open ends as `withdrawn` when its proposer leaves.** One that is accepted goes on: it is no longer its proposer's.
5. **An operator that is away can still sign for another one that joins its group** (ADR 0014 §3.1 item 2). It starts nothing with that.

### 10.3 Where the build differs from §6

- **Check 1 says that no draw takes a node of an operator that has left.** That holds for each workflow registered after it. In a workflow registered before, a draw can still name the node, and its role then moves on at once. This is the rule for an operator's own suspension (ADR 0012 §3.1 item 2): otherwise it could wait until the randomness is known, and leave to change the draw.

### 10.4 Found on the way

**A suspended validator that exited stopped the whole chain**, before this change and without it. Item 2 relies on that case, so it is fixed here: ADR 0007 §46.

### 10.5 The checks of §6

The tests are in `tests/test_leaving.py`, and one on real CometBFT nodes in `tests/test_cometbft_leaving.py`.

| Check | Tests |
|---|---|
| 1. All in one block | one test for each kind: a validator with nodes, a member, an applicant, a gateway; `test_its_roles_move_on_at_once…`, `test_what_it_said_about_a_change…` |
| 2. A table of every operation | `test_every_operation_is_in_the_table…` (all 55), `test_an_operator_that_is_away_starts_nothing…`, `test_a_deadline_that_passes_is_recorded…` |
| 3. Coming back | `test_leaving_and_coming_back_changes_nothing_but_the_mark`: after five rounds the whole state is the same, but for the mark. `test_terms_in_a_row…`, `test_a_validator_and_a_member_start_again…`, `test_the_validators_suspend_a_node…` |
| 4. Whoever it is | `test_a_suspended_validator_and_one_on_trial…`, `test_the_last_validator…` and the two after it. A seat, a gate and votes are in the tests above |
| 5. On CometBFT | 3 of 7 validators leave in one block, one of them with a key changed in that block; the four left go on, and the workflow's roles are done |
| 6. The cost | `test_leaving_touches_no_node…` |
| 17. Schemas, malformed and repeated copies | the standing checks of the suite, over both operations |
| 18. No difference where nobody leaves | the mock experiments give the same files as before, and the standing tests pass unchanged, but for three that had to learn of the new mark or of §46 |
| 19. Faults put in one at a time | 34, all caught |

`test_whoever_comes_and_goes…` runs 300 blocks of random events with each of three seeds, and a node restored in the middle goes on alike.

**The suite:** 2,396 passed and 1 skipped without a CometBFT binary, and 117 passed, none skipped, in the CometBFT test files. Two of the 2,396 failed in the full run, since they ask for an example of every kind of record in the state. They passed once they had one for the mark; only those two files were run again.

### 10.6 What to know before using it

- **A chain that runs already needs a new version for this** (ADR 0016 §3.3): nodes without it refuse the two operations. No network is running, so they are part of version 1.
- **There is no command that signs them.** As for the other operations of an operator, `presence.py` has a function for each.

## 11. Build record: step 2, a branch

- **Status:** **Accepted** (2026-12-30), by the owner. Proposed on 2026-12-29, with its build.

### 11.1 What was built

| §3.2 and §3.3 | Where |
|---|---|
| The record, the name and the signatures (items 8, 9 and 11) | `consensus.py`: `Branch`, `Ancestor`, `record_hash`, `own_name`, `check_identity` |
| The conversion (items 10 to 13) | new `branch.py`, with a table that says for every field of the state and of a node what becomes of it |
| Keys that a validator can't use again (item 13) | `ancestor_validator_keys` in the state |
| Starting at H + 1 (item 7) | `orderer.py`, `simnet.py`, `cometbft/app.py`, `cometbft/orderer.py`. Terms, seats and rules count from H |
| The ancestor's snapshot (item 10) | the file `ancestor.snapshot`, beside `genesis.json` |
| The commands (item 16) | new `branching.py`; `dgi branch plan`, `sign`, `collect` and `check` |
| The full name and the ancestor (item 15) | the queries `/state` and `/validators`, `dgi validators`, and the reports on a ledger |

A node of a branch needs `genesis.json` and `ancestor.snapshot`. It makes the conversion itself each time it starts, and stops if the result isn't the one in the genesis. A node that joins by state sync needs only `genesis.json`.

### 11.2 Choices made while building

1. **The conversion counts back what was counted too early.** A role is counted when it is given out, a claim when it is made, and a reveal when its deadline passes. For whoever still owed something in a workflow that ends with the branch, the count is taken back. A node that had done all of its part keeps it: its review is in, or its solution and its answer are. A reveal that was made before its deadline is counted at once, since that workflow has done its part.
2. **A probation ends with the workflow that it waits for** (ADR 0007 §44). Its operator is then judged by its record alone, as before that workflow.
3. **Refused as a validator's key is every key that was a validator's, or was asked for in an application, in any network before.** This also holds later in the branch: for applications and for key changes. Keys of all ancestors are kept, not only of the last.
4. **Only a suspension by the validators can be lifted in the record.** An operator lifts its own when it comes back. A containment has an end, and the branch's validators can release it earlier.
5. **A branch needs members, a constitution and at least `min_validator_operators` validators' operators.** Without members, its rules could never be changed.
6. **The signatures count for neither the name nor the hash of the genesis.** A signer can make a second valid one, and it stays the same network.
7. **`dgi branch collect` is new.** It puts signatures from several people's copies of the file together. Otherwise the file has to go from one signer to the next.
8. **Every network's name is checked at the start, not only a branch's** (item 9). A name that ends in 32 hex digits after a "-" is refused unless they are its own record's.

### 11.3 Where the build differs from the design

- **A starting node can't see whether H was confirmed** (check 11 lists it among what is refused at the start). The proof is block H + 1, and a node of the branch has only the snapshot. `plan`, `sign` and `check` refuse such an H, so no signer signs it. An unsigned branch starts nowhere.
- **`check` shows no revocations.** A revocation takes back one role in one workflow, and ends with that workflow. It does show suspensions, containments, new keys, exits, leavings, returns, and declarations or findings on who belongs together.

### 11.4 The checks of §6

The tests are in `tests/test_branch.py`, and those on real CometBFT nodes in `tests/test_cometbft_branch.py`.

| Check | Tests |
|---|---|
| 7. Every field | `test_every_field_of_the_state…`; `test_a_new_field_deeper_down…` for what lies inside one |
| 8. No loose ends, nobody blamed | `test_a_branch_at_each_height_of_a_workflow…`, two on probation, one on a calibration set. A search through the whole state for every name that only the ancestor has |
| 9. On CometBFT, from a running network | both networks finish a workflow; the records of the operator that stays away don't change |
| 10. Nothing counts in the other | for every operation, in every test of the suite: the same payload, in the same state, under another name is refused. `test_no_operation_of_either…`, and `test_whatever_is_signed_names_the_network_first` for messages, artifacts and logs |
| 11. What doesn't start | `test_what_a_node_does_not_start_with`, `test_what_cannot_be_planned_or_signed` |
| 12. A name at rest | `test_a_name_at_rest_is_kept…` |
| 13. A branch of a branch | `test_a_branch_of_a_branch` |
| 14. From a network that stopped | in the simulator and on CometBFT, with half of the power gone |
| 15. Replay, state sync and restart | in the simulator and on CometBFT: also a node that lost its ledger, and one without the snapshot, which is refused |
| 16. Random events | 150 blocks of members, validators and votes, then 150 on the branch and 50 on the ancestor; and workflows at every stage at once. Two seeds each |
| 17 and 18 | no new operation. The mock experiments give the same files as before, and the standing tests pass unchanged |
| 19. Faults put in one at a time | 76. The first run missed 19 of them. One showed a line that did nothing, which is gone; the others needed a test. All are caught now |

Beyond §6: terms, seats and rule changes run in a branch exactly as in a new network, only counted from H; and a branch that lost its last commit goes on by the usual recovery (ADR 0007 §16).

**The suite:** 2,434 passed and 1 skipped without a CometBFT binary, and 125 passed, none skipped, in the files that CI runs with one.

### 11.5 What to know before using it

- **The conversion must stay as it is.** A later release that changed it couldn't start a branch from its first block any more. It would need the old one too, as for every other rule.
- **A later release also has to name the source hash that the branch's record names**, in `KNOWN` (ADR 0016 §3.3). Otherwise it can't replay the branch.
- **Keep `ancestor.snapshot`.** Without it, a node can join only by state sync, as long as somebody offers a snapshot of the branch.
- **`genesis_time` isn't part of the record**, since it changes nothing in the state. With different ones, nodes can't agree on the first block, so the group uses one file.
- **A branch keeps the ancestor's drand beacon** unless the choices name another.
- **There is no coin yet, so nothing refuses an ancestor that has one** (§5). That comes with Phase 6. (Since built: all coins go along, or none, [ADR 0019 §11](0019-the-economic-layer.md).)

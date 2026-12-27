# ADR 0011: Gateways on the ledger, and on the network

- **Status:** **Accepted** (2026-12-26), by the owner, as a design, with the recommended answers to the four decisions of §8. Proposed 2026-12-26. Step 1 (§3.1) is built, and its build record (§9) is accepted (2026-12-26). Step 2 (§3.2) is built, and its build record (§10) is accepted (2026-12-26).
- **Depends on:** [ADR 0010](0010-authorization-gateways.md), which built gateways off the ledger and in one process, and left this part to a later decision (its §7 items 1 to 3 and 5); [ADR 0007](0007-consensus-boundary.md) Amendments 17 and 19 (the validators' approvals) and Amendment 10 (checker operators run no nodes)
- **Date:** 2026-12-26
- **Spec sections:** §8.2 (on-chain data), §8.11 (usage limits), §10 (gateways), and Phase 3 of the roadmap
- **Related:** [ADR 0001](0001-task-scoped-role-assignment.md) and [ADR 0005](0005-third-independent-solver.md) (blind solvers), [ADR 0006](0006-synthesis-substance.md) (the synthesis carries what the nodes signed)

## 1. Context

A gateway decides each use of a resource from its own replica of the ledger (ADR 0010). Three things are still taken on trust:
- which gateways exist and what they enforce is a document agreed off the ledger;
- a gateway's log is evidence only as long as nobody restores an old copy of it;
- the nodes and the store share one process, so a node can go around the gateway.

This part settles all three. The first two change consensus.

## 2. What was found

Items 1 to 5 were measured or read on the code at `main` after ADR 0010 §10.6. None is a fault in what ADR 0010 claims, except where item 6 says so.

1. **A gateway restored from an old log doubles its limit, and reconciliation reports nothing wrong.** With a limit of 4, a gateway allowed 4 uses, was restarted from a copy of its log made before them, and allowed 4 more. The report on its log: 4 `reaffirmed`, no limit exceeded. Only the callers' receipts, or a witness file that was not restored too, would show it.
2. **A policy changed while grants are open breaks the limit.** A gateway alone in a policy may allow 4 model calls per grant. If the policy then lists a new gateway before it, the new one may allow 2 more under the same grant: 6 under a limit of 4. ADR 0010 §7 item 1 avoids this by waiting for every older grant to end, up to 10,000 heights.
3. **Most reads do not pass the gateway.** In three mock workflows with the gateway on, 3 of 36 artifact reads went through it: the reviewers'. The other 33 are the requester's, which publishes the answers and computes the synthesis straight from the store. With the store on another host, no workflow could finish.
4. **With more gateways than uses, some gateways can do nothing.** Shares are `floor(limit / n)`, plus one for the first few. With the default limit of 4 writes and 5 gateways, the fifth may never store anything.
5. **The follower trusts the validator it asks.** `NetworkOrderer.follow` runs the blocks it is given and compares app hashes, but checks no validator's signature. That is sound when the validators are local processes. Over a network, whoever answers could feed a gateway a chain of its own, against ADR 0010 §3 item 1.
6. **The third solver's blindness does not hold on the ledger.** `assignCorroboration` carries the hypothesis's and derivation's signed contents (ADR 0006 §7.2), and is the operation that draws the third solver. In a mock `high_stakes` run of 30 tasks, a third solver was drawn 10 times, and all 10 times both answers were in the blocks when it was asked. Its prompt does not hold them, so recorded results are unaffected, but a hostile node could read them. ADR 0005 §2 item 5 and ADR 0010 §3 item 2 say more than this supports. **This ADR does not fix it** (§7 item 1): it needs a change to ADR 0005's draw, not to gateways. That change is ADR 0005 §6, built and accepted 2026-12-26 (§7 there).

## 3. Decision

### 3.1 On the ledger

1. **The policy is state, in numbered versions.** `proposeGatewayPolicy` carries a whole policy: its version, which must be the next; the gateways in order; the limits and windows of ADR 0010; an anchor interval; and a list of earlier gateways to stop at once.
   - An active validator's operator proposes it, and it applies with approvals from more than two thirds of the active power, through the existing `approveValidatorChange`.
   - Each gateway is listed with its id, its operator, its log key, its TLS key and its address. A gateway new to the ledger signs the proposal with both keys, and its operator signs it too. It keeps its id and keys from one policy to the next. No other gateway, node, operator or validator may ever use them, and a gateway that changes a key is a new gateway.
   - Several proposals for one version may be open, one per proposer. The first to pass takes the version and the others can no longer apply. If only one could be open, one hostile validator could block every change by holding the place.
   - A policy lists at most 16 gateways, and every limit is at least the number of gateways, so none has a share of zero (§2 item 4).

2. **A grant keeps the policy it was issued under.** A policy approved in block h governs grants valid from h + 1 on. Every model call and write under a grant is judged by the policy in force at its `valid_from`: its gateways, shares and limits. A gateway that knows a grant has the block that issued it, and so its policy too: no gateway can be wrong about its share, however old its view. A grant issued before the first policy can't be used at a gateway.
   - **A read is judged by the policy of the grant the artifact was written under**, because that policy's gateways hold it. The right to read still comes from the reader's own grant. Otherwise a reviewer drawn after a change could find the hypothesis on a gateway its own policy does not list. A workflow records one hypothesis, so one policy governs a reviewer's reads and the limit holds.
   - A gateway that a new policy leaves out serves what was issued and written under the earlier ones, then has nothing left to do.
   - A replaced policy leaves the state once no workflow in the state has a grant issued under it. Finished workflows already retire (ADR 0007 Amendment 14), so old policies do not pile up.

3. **A gateway can be stopped at once.** Its operator does it with `exitGateway`, and the validators with the policy's stop list. It is final. **Its share of open grants is lost, not passed on**: nobody can know what it used, so giving it away could break the limit. A change of policy and a stop both advance the authorization epoch.

4. **A gateway anchors its log.** `anchorGatewayLog` records the number and hash of its latest event, signed with its log key. It must be higher than the last one recorded, and at least the policy's anchor interval (100 heights by default) after it. The state keeps each gateway's latest anchor. A gateway with no new events sends none. One operation is about 320 bytes, so three busy gateways add about 10 bytes per block.

5. **A gateway checks its log against its anchor before it allows anything.**
   - If its log does not hold the anchored event, it stops.
   - After a start, it allows nothing until its replica has caught up with a recent block. Otherwise a machine restored whole, replica and log together, would not know of the anchor. **So a gateway restarted during an outage stays closed until the chain is back**, unless it has a witness file that matches its log. Gateways that did not restart go on.

6. **Reconciliation takes the policies and anchors from the blocks**, so it needs no policy document. It adds:
   - `anchor_mismatch`: an anchored event is missing from the log, or is another. The gateway is faulty.
   - `anchored_too_early`: an event is under an anchor recorded below the height the event says it was decided on. The gateway is faulty.
   - for each gateway, how many events no anchor covers yet. This is information, not a fault.

7. **A gateway's operator runs no nodes**, and an operator that runs nodes can't list a gateway. Whoever runs a gateway can read what is stored there. An operator with both could read the hypothesis from its own disk while its other node holds the derivation. Checker operators are already bound this way, and may run gateways.

8. **No genesis change.** A network starts with no policy, and its validators approve the first. While it has none, its state root is unchanged by this ADR. A network whose genesis names no validator operators has nobody to approve one, and keeps ADR 0010's local document: that covers development runs.

### 3.2 On the network

9. **A gateway is a process of its own**, `dgi gateway serve`, that alone holds the store, the log and its keys. Nodes and requesters reach it over HTTPS. A `NodeAccess` over the network has the same methods as today's, so `FederationNode` does not change.

10. **TLS 1.3, pinned to the key on the ledger.** The client accepts exactly the TLS key the policy lists, and no certificate authority is involved. What a reviewer reads must not be readable on the way, or the blind solvers are not blind. The caller is known by the signature on its request, as today. Tried with the libraries the project already has: a client given another key's server closed before it sent anything. The TLS key is not the log key, so nothing signed for a connection can be taken for a log event.

11. **A lost answer costs no second use.** If the connection breaks after the gateway counted a use, the caller sends the same signed request again. A gateway that finds the request to be the node's latest gives the same receipt, and the artifact again if it was a read, without counting. It first checks that the node and grant are still allowed. Only when a gateway stays silent does the caller go to the next one.

12. **The requester reads through the gateway too.** A new action, `collect_artifact`, strict, signed by the requester: for a workflow it registered, the contributions the ledger records, once no role drawn so far is open. The request names the grant the artifact was written under, and the limit is per such grant. Nobody else needs the store: a synthesis already carries the contents on the ledger, so calibration scores can be built from there.

13. **Each gateway has its own store.** A checkpoint's `content_location` names the gateway that holds the artifact, and a reader goes there. If that gateway is lost, so is the artifact, and the role that needed it moves on by its deadline. Copies on several gateways are Phase 4's (independent storage replication).

14. **Gateways pass notices on.** A gateway that accepts a notice sends it to the other gateways of the policies still in the state, until it settles. Each one checks it in full, so this adds no trust. A notice it already has is not passed on again.

15. **The gateway follows its own full node.** A CometBFT node that is not a validator runs beside it and checks the validators' signatures itself (§2 item 5). The test network can already run such a node.

16. **Limits on strangers.** Size and time limits apply before anything is parsed, and signatures are checked before anything is written to disk. Requests that fail authentication are not logged, as now.

17. **Model calls: decided and logged by the gateway, made by the node.** The gateway counts and signs the decision, then the node calls its own provider with its own key. This does not confine model calls (§8 decision 3).

## 4. What it proves, and what it does not

- **Proved, for artifacts on another host:** a node that never gets a gateway's keys or disk can read only what its grant allows.
- **Proved by anyone from the blocks:** which policy governed each use, and that a log was not rolled back past its last anchor.
- **Not proved: what happened after the last anchor.** A log rolled back by less than one interval loses events that only receipts can show. In an outage nothing is anchored, so this stretch is as long as the outage.
- **Not proved: that a gateway logs everything**, as in ADR 0010 §4.
- **Not covered: model calls.** An operator with its own provider account can call its model without asking.
- **Not covered: ties nobody declares.** Item 7 stops one operator from being both. It can't see two operators that work together.
- **Trusted: a gateway's operator with what is stored there.** It can read and leak it. Encrypting artifacts for their reader is discussed in §6.

## 5. Checks, fixed before the build

1. **Policy:** a policy applies with more than two thirds of the power and not with less. A wrong version, a missing or false signature, a reused id or key, a limit below the number of gateways and a seventeenth gateway are refused. Of two open proposals for a version, one applies. A proposal left open by one validator blocks nobody.
2. **Limits across changes:** over random sequences of policies, stops and uses, with gateways at different heights, no grant is used more than its policy's limit. The case of §2 item 2 is one of them. A reviewer drawn after a change reads a hypothesis written before it.
3. **Stops:** a stopped gateway allows nothing once it sees the stop. What it allowed before seeing it is `overtaken`. Its share is not usable elsewhere.
4. **Anchors:** a lower or equal number, one too soon, another key's and a stopped gateway's are refused.
5. **Rollback:** the case of §2 item 1, with an anchor in between, is refused at start; if the check is bypassed, reconciliation gives `anchor_mismatch`. A log and replica restored together allow nothing until the chain is seen. A rollback shorter than an interval is shown to pass, so the limit of the claim is on record.
6. **Separation:** an operator can't have both a node and a gateway, whichever comes first.
7. **State:** policies leave the state when due. Replay, snapshots and state sync give the same root. A network that never has a policy keeps the root it has today.
8. **Network:** a server with another key gets nothing. An answer cut off at each point, then asked for again, is counted once. A node suspended in between gets nothing. Oversized, slow and malformed requests stop nobody else.
9. **Confinement:** with gateway and nodes as separate processes and the store closed to the nodes' user, a derivation node that tries the disk, the gateway and another node's grant gets no hypothesis.
10. **Notices:** one given to one gateway is enforced by the others while the chain is stopped, and none goes round for ever.
11. **The workflow:** the mock evaluation gives the same results through a networked gateway as without one, and no artifact is read outside it.
12. **On CometBFT:** four validators and three gateways, each with its own full node. The validators approve a policy, a workflow runs, the validators stop and bounded work goes on, one gateway is stopped, and the policy is replaced when they return. All logs reconcile.
13. **Faults put in one at a time** into the new rules are each caught by a test.

**Order of the build.** Step 1 is §3.1, with checks 1 to 7: it changes consensus and can be reviewed alone. Step 2 is §3.2, with the rest. Each step gets its own pull request and build record.

## 6. Considered and not chosen

- **The policy in the genesis.** Simple, but a lost gateway key would need a new chain.
- **Judging a use by the newest policy.** It lets a new limit act at once, but two gateways at different heights would then compute different shares, and the limit could be exceeded (§2 item 2). A stop acts at once instead.
- **Passing a stopped gateway's share on.** It would need its final count, from the party that was stopped.
- **A separate operation for each gateway added or removed.** Shares depend on the whole list, so a partial change is a change for all. One operation states what the validators approve.
- **Anchoring every event.** It closes the last gap, but makes every use wait for a block, and an outage would stop all work.
- **Refusing uses when too many events have no anchor.** It would bound the gap in an outage, by ending the bounded work ADR 0010 exists to keep going.
- **Ordinary web certificates.** They add certificate authorities as parties to trust, for a key the ledger already names.
- **Encrypting each artifact for its reader.** The reviewer is known when the hypothesis is written, but a replacement or the requester is not, so keys would need handing on later. It is the real answer to a dishonest gateway, and can be added on top of this design.
- **Checking the validators' signatures in our own code**, instead of running a full node. That is a light client: more code of ours in the most sensitive place, for the price of one process.

## 7. What it does not settle

1. **The third solver's blindness (§2 item 6).** It needs an amendment to ADR 0005: the draw must show the registry that the answers agree without publishing them. Recommended next, before part 3, whatever is decided here.
2. **Part 3:** incident containment narrower than a whole node or grant, and node discovery.
3. **Messages between nodes** still use the in-process bus. Nodes on separate hosts need that, too. *(Built under [ADR 0012](0012-incident-containment-and-discovery.md) §3.3.)*
4. **Copies of artifacts, unused shares and lost gateways' artifacts:** Phase 4.
5. **What a faulty gateway costs its operator.** Reconciliation finds the fault; the validators can stop the gateway. No penalty follows.
6. **The size of a log**, still read whole on start (ADR 0010 §7 item 7). An anchor is a natural place to cut one later.

## 8. The owner's decisions

All four were decided as recommended (2026-12-26).

1. **Who changes the policy.** Recommended: **more than two thirds of the validators' power**, as for validators and nodes. The alternative is a gateway authority named in the genesis: faster, but a new root of trust.
2. **May a gateway's operator also run nodes?** Recommended: **no** (§3 item 7). The cost is that a network needs at least one more operator, or a checker's. The alternative is to forbid it per workflow, which needs the draw to know where artifacts are stored.
3. **Who makes the model call.** Recommended: **the node, after the gateway's decision** (§3 item 17). The alternative is that the gateway makes it. That would confine only models whose sole key the gateway holds, and would hand operators' provider keys and prompts to another operator.
4. **A gateway restarted during an outage.** Recommended: **closed until the chain is back, unless its witness matches** (§3 item 5). The alternative is to let it work from its log alone, which keeps it available and accepts the rollback of §2 item 1 in that case.

## 9. Build record (step 1: on the ledger)

- **Status:** **Accepted** (2026-12-26), by the owner, as built. Proposed the same day.

Built on 2026-12-26. The ledger's rules are in `src/dgi/gateways.py`, with three new operations: `proposeGatewayPolicy`, `exitGateway` and `anchorGatewayLog`. A gateway made without a policy document (`Gateway(None, …)`) takes its policies from the ledger, and `reconcile(…, None, …)` takes them from the blocks. Nothing changes for a network with no policy.

### 9.1 Choices made in the build

1. **"Caught up" means the end of the chain has moved since the start.** A gateway acts once it has run every block its node has, seen the node say it is not catching up itself, and then seen a newer block. Until then it answers `pending`, `not_caught_up`, takes no notice, and writes nothing to its log. The first version counted any newer height, so a connection that broke halfway through the old blocks was enough to open the gateway before it reached the anchor. That was found on review and fixed, with a test for each way it can happen.
2. **The first line of a log is written with its first event**, not when the gateway starts. A log that is missing may have been lost, and a new first line would hide that.
3. **A log that does not match its anchor stops the gateway for good**, as does another log key than the ledger's. An operator who has lost a log stops the gateway with `exitGateway` and lists a new one.
4. **An approved policy is checked again when it applies**, and dropped if it no longer meets the rules: for example, if a listed operator has registered a node since. This is what the validators' other proposals already do.
5. **An operator may list a gateway once all its nodes have exited.** An operator that has ever had a gateway registers no nodes, even after the gateway is stopped, because it may still hold what was stored there.
6. **A gateway in no policy that still governs a grant can't anchor.** It has nothing left to do, and this keeps old gateways from adding to the chain.
7. **A policy also sets a limit for `collect_artifact`**, which only step 2 uses. Including it now means that step 2 changes no rule of the ledger.
8. **A document and a ledger policy are never both in force.** A gateway run from a document refuses every use once the ledger has a policy, and reconciliation refuses the document.
9. **Two more findings** from reconciliation: `judged_by_another_policy`, when a gateway's log names a policy other than the one that governs the use, and `gateway_not_in_policy`. Both are violations.
10. **An anchor is 400 bytes as sent**, not about 320 as §3.1 item 4 estimated. Three busy gateways add about 12 bytes per block, not 10.

### 9.2 The checks

Tests are in `tests/test_ledger_gateways.py` unless another file is named. All pass.

| Check (§5) | Tests | Result |
|---|---|---|
| 1. Policy | `test_a_policy_applies…`, `test_a_policy_that_breaks_a_rule…`, `test_sixteen_gateways…`, `test_a_listed_gateway_keeps…`, `test_of_two_open_proposals…`, `test_a_policy_whose_rules_break…` | as fixed |
| 2. Limits across changes | `test_no_sequence_of_policies…`, `test_a_grant_keeps_its_policy…`, `test_a_reviewer_drawn_after_a_change…` | six random sequences of 120 steps over four gateways, some cut off: no grant passed its limit. The case of §2 item 2 allows 4 uses, not 6 |
| 3. Stops | `test_a_gateway_is_stopped_by…`, `test_a_stopped_gateway_allows_nothing…` | as fixed |
| 4. Anchors | `test_an_anchor_rises…`, `test_anchors_are_sent_when_due…` | as fixed |
| 5. Rollback | `test_a_log_rolled_back_past…`, `test_a_log_replaced_or_cut…`, `test_a_gateway_restarted_in_an_outage…`, `test_old_blocks_run_after_a_start…`, `test_a_witness_lets…`, `test_a_rollback_shorter…`, `test_an_event_dated…` | as fixed. A rollback after the last anchor allowed 7 uses under a limit of 4 with a clean report; only the callers' receipts showed it |
| 6. Separation | `test_an_operator_with_a_gateway…`, and the refusals of check 1 | both ways, and for every kind of key |
| 7. State | `test_a_replaced_policy_leaves…`, `test_a_network_without_a_policy…`, `tests/test_state_tree.py`, `tests/test_state_sync.py` | as fixed. The tests also replay every block and rebuild the root from nothing |
| 13. Faults | 38, put in one at a time | each now fails a test. Three did not at first: a replaced log longer than its anchor, a log cut below it, and an event dated at exactly the anchor's height. Tests were added for them |

**On CometBFT**, ahead of check 12: in `tests/test_cometbft_gateway.py`, four validators approve a policy with their consensus keys, a gateway uses up its limit and anchors its log in a block, the report is clean, and an older copy of the log is refused at start.

### 9.3 Not checked

- A new validator joining by state sync on CometBFT from a network that has a policy. The snapshot is checked in process.
- A gateway whose own full node was restored from an old copy, on CometBFT. The node's own word that it is catching up is asked for, but only in-process tests exercise the case. It belongs to step 2, where each gateway gets such a node.
- Running a whole federation through gateways on the ledger from a configuration: `[gateway] enabled` still uses a document, because a development network has no validators' operators to approve a policy (§3.1 item 8).

## 10. Build record (step 2: on the network)

- **Status:** **Accepted** (2026-12-26), by the owner, as built. Proposed the same day.

Built on 2026-12-26. `dgi gateway serve` runs one gateway as a process of its own. Its server is in `src/dgi/gateway/server.py`, its callers' side in `client.py` and the pinned TLS in `tls.py`. `connect(federation, GatewayNetwork(…))` makes a federation's nodes and requester reach their models and every artifact through the ledger's gateways; none of them holds a store after that. No rule of the ledger changes. A federation without a gateway works as before, and one with the local gateway of ADR 0010 now collects through it too.

### 10.1 Choices made in the build

1. **What a repeat is.** A gateway keeps each caller's last request with its receipt, and rebuilds this from its log at a start. The same signed request again gets the same receipt. Everything is checked again except the sequence number and the share, so a node stopped in between gets nothing. A repeated write stores the artifact again, in case the first try ended before it was stored. Two threads of a node that send the same request get one receipt between them, for one use.
2. **The requester has a name of its own at a gateway.** Its requests are counted as `requester/<id>`, which no node's id can be, so no node can use up its sequence numbers. No notice stops a requester, and a node stopped after its work was recorded does not take that work with it.
3. **An artifact the gateway doesn't have costs nothing.** The answer is `not_held`, after the authorization checks, and the use is not counted. The caller then tries the other gateways.
4. **When a caller goes to the next gateway:** when one is silent after three tries, has used its share, does not hold the artifact, or is stopped or not listed. Any other refusal would be the same everywhere. An artifact is asked for first where its checkpoint says it is. Other uses start at a gateway picked by the grant's id, so that they do not all start at the first.
5. **A caller waits for a gateway behind its own ledger**, for as long as it waits for `pending`. Such a gateway may not know the grant yet, and would refuse it. It also asks again if another request of its own took the sequence number first.
6. **The gateway asks its node in a separate thread.** A decision uses what the last look brought and never waits for the node. A view's age counts from when the look began, or from its last block's own time if that is earlier. So blocks a node fetches late do not make a view look new, and after a start the newest block must be at most 10 seconds old before the gateway acts.
7. **Limits on strangers:** 64 connections, 16 from one address, 15 seconds for a whole exchange, 16 KiB of headers, 1 MiB for an artifact, 256 KiB for anything else, and 1,024 objects and lists in a call. The last does not rely on Python's recursion limit, which a library can raise: without it, CI on Python 3.11 showed that deep JSON could then end the process. A call that fails for a reason nobody foresaw ends alone, and the gateway goes on. It stops for good if its log can't be written, its replica fails, or the ledger names other keys for it.
8. **Notices are handed on by every gateway that takes one**, the sender included, until each has answered that it holds it. So a notice crosses each pair of gateways at most once in each direction. A gateway that was silent is asked again.
9. **The store writes a file whole or not at all.** Before, a crash in the middle of a write left a part that blocked the same artifact for good.
10. **The state directory must be closed to other users**, or the gateway does not start.

### 10.2 The checks

Tests are in `tests/test_gateway_network.py`, and in `tests/test_cometbft_gateway_network.py` where CometBFT is named. All pass.

| Check (§5) | Tests | Result |
|---|---|---|
| 8. Network | `test_a_server_without_the_listed_key…`, `test_only_tls_1_3…`, `test_an_exchange_cut_anywhere…`, `test_a_repeat_gets_nothing…`, `test_the_last_use_of_a_share…`, `test_a_repeated_write…`, `test_oversized_malformed…`, `test_slow_and_idle_callers…`, `test_all_connections_together…`, `test_a_receipt_or_artifact…` | another server gets a handshake and no byte of a call. An exchange was cut at more than 30 points, both ways, and each use was counted once |
| 9. Confinement | `test_a_derivation_node_on_the_gateways_host…` (CometBFT) | the node runs as another user on the gateway's own host. It is refused the store, the log, both keys and the process's memory. The gateway refuses it under its own grant, under two others', and in the reviewer's and the requester's names. The reviewer gets the hypothesis |
| 10. Notices | `test_a_notice_given_to_one_gateway…`, `test_the_validators_notice…` | as fixed. Three gateways exchange seven messages, one of them to a gateway that was silent, and then none |
| 11. Workflow, and item 12 | `test_a_federation_gives_the_same_results…`, `test_the_requester_collects…`, `test_a_requester_of_another_workflow…`, `test_a_role_that_moved…`, `test_a_notice_against_a_grant…` | the same roles, records and answers through two networked gateways. Nothing reached the process's own store |
| 12. CometBFT | `test_a_workflow_an_outage…` | four validators, three gateways, each with its own full node: as fixed. All three logs reconcile |
| 13. Faults | 59, put in one at a time | 57 each fail a test, five of them only after tests were added. Two change nothing that can be seen: a revocation is settled at a gateway before its grant's work can be collected, and no requester shares a node's id on the ledger |

**A full node restored from an old copy**, which step 1 left open (§9.3): on CometBFT, `test_a_gateway_whose_full_node_is_restored…` puts a gateway's node back by 40 blocks or more, once under a running gateway and once with the gateway restarted. Each bound the gateway gave covered the chain's real height.

### 10.3 What it costs, and what is left

- **A gateway replays the chain from its genesis at each start**, and allows nothing until it is done. A start from a snapshot is not built.
- **A clock more than 10 seconds ahead of the validators' keeps a gateway from starting to act.** It then answers `not_caught_up`.
- **Whoever holds a caller's last signed request can send it again** and get the artifact it read, for as long as the grant is active. This follows from §3.2 item 11. TLS hides requests on the way, but a gateway's log and the caller's receipts hold them, so neither should be shown to others while a workflow runs.
- **No command proposes or approves a policy**, or makes a gateway's keys. The operations are there, and the tests build them.
- **`dgi gateway-reconcile` reads a local state directory only.** Logs of several gateways are reconciled from Python, as the tests do.
- **An author can record a checkpoint for an artifact it never stored.** The reviewer then finds it at no gateway and loses its role, though the fault is the author's. ADR 0010 left this open too.
- **If the gateway that holds an artifact is lost or stopped before the requester collects it**, the workflow can't be finished (§3.2 item 13).
- **Nodes and requester still exchange their messages in one process.** This step puts the gateways on the network, not the nodes' message bus. *(ADR 0012 §3.3 does.)*
- **Not measured:** many callers at once, and links slower than one machine's loopback.

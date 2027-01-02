# ADR 0007: The consensus boundary: what is replicated, and what stays local

- **Status:** **Accepted** (2026-12-17), by the owner, as a design, with Amendments 1 and 2 and every revision below. Proposed 2026-12-16. Nothing was built then. Its checks (§9, §10.8, §11.7) are fixed here, before any code is written, and run in the build. Build step 1, part 1, the single-validator orderer, is recorded in §13, and part 2, forced inclusion, in §14. Amendment 4 (§15), the end of a workflow and expired grants, was proposed with its build and is accepted. Amendment 5 (§16), recovery when no validator holds the last extended commit, was proposed with its build and is accepted; its Revision 1 (§16.7), no recovery while the extended commit can be produced, was proposed with its build and is accepted. Build step 2, part 1, the state machine behind four CometBFT validators, is recorded in §17 (accepted, built with it). Amendment 6 (§18), the block interval as a consensus parameter, was proposed with its build and is accepted. Build step 2, part 2, the workflows on four validators (§9 items 3 and 4), is recorded in §19 (accepted, built with it). The round attack with real votes is recorded in §20 (accepted, built with it). Amendment 7 (§21), the CometBFT side of recovery, was proposed with its build and is accepted. Build step 3, part 1, commit and reveal's requesters, answers and reveal, is recorded in §22 (accepted, built with it). Amendment 8 (§23), registering checkers, was proposed with build step 3, part 2, settlement, recorded in §24, and is accepted as written; so is §24. Part 3, §9 item 7, is recorded in §25 (accepted, built with it). Amendment 9 (§26), a settlement queue and a cap on comparisons per block, was proposed with its build and is accepted; its Revision 1 (§26.8), a workflow with no answer to compare counts as one comparison, was proposed with its build and is accepted. Amendment 10 (§27), checker operators named in the genesis, was proposed with its build and is accepted. Amendment 11 (§28), a state commitment whose cost per block is bounded, was proposed with its build and is accepted. Amendment 12 (§29), no scans of what grows with the ledger's history, was proposed with its build and is accepted. Amendment 13 (§30), replay protection by state and no set of used operation ids, was proposed as a design and is accepted; its build is recorded in §30.8 and is accepted. Amendment 14 (§31), finished workflows leave the state, was proposed as a design and is accepted; its build is recorded in §31.8 and is accepted. Amendment 15 (§32), beacon rounds, task hashes and checkpoints without a grant, was proposed as a design and is accepted; its build is recorded in §32.8 and is accepted. Amendment 16 (§33), what holds a finished workflow, was proposed as a design and is accepted; its build is recorded in §33.8 and is accepted. Amendment 17 (§34), the validator set, was proposed as a design and is accepted; nothing of it is built yet. A fix (§37), a malformed payload is refused and never stops a node, was proposed with its build and is accepted. A fix (§38), a payload compared with what the state machine computes is compared as encoded, was proposed with its build and is accepted. A fix (§39), a key or a signature has one text, was proposed with its build and is accepted. A fix (§40), the ABCI socket is the user's own and bounded, was proposed with its build and is accepted. A fix (§41), a malformed payload signed by the right key is refused, was proposed with its build and is accepted. A fix (§42), a pattern matches a whole text, was proposed with its build and is accepted. A fix (§43), JSON from others nests at most 32 levels, was proposed with its build and is accepted. What the CometBFT spike finds (§5.4) is recorded here, and a finding that changes a rule is proposed as an amendment, as every Phase 1 change was.
- **Date:** 2026-12-16
- **Amended by:**
  - §10, Amendment 1: application lifecycle and crash recovery (accepted 2026-12-17); its §10.6, deadlines and the proposer, revised five times (Revision 1: forced inclusion; Revision 2: verifying the reports, §10.6.6; Revision 3: capacity, §10.6.3 items 2, 6 and 11; Revision 4: one forced operation per role, §10.6.3 items 2 to 6; Revision 5: a forced operation is applied, not only included, and the last extended commit is recovered after a restart, §10.3, §10.4, §10.6.3, §10.6.4, §10.6.7 and §10.8);
  - §45, a fix: a recovery keeps a change of the validators made in the last block (accepted 2026-12-28, as a design; its build, §45.8, accepted 2026-12-28). It closes §34.9 item 22;
  - §36, Amendment 19: the node lifecycle, and finality on the record (accepted 2026-12-23, as a design; its build, §36.9, accepted). Key rotation signed by the operator; suspension by the operator, or by the validators with more than two thirds of the power and an expiry; revocation of one role grant; voluntary exit; draws skip nodes that are not Active; checkpoints state `finalized` and name only committed heights;
  - §35, Amendment 18: state sync (accepted 2026-12-22, as a design; its build, §35.9, accepted, with a hardening addendum accepted 2026-12-23). Snapshots cut by the state tree's level-one subtrees and checked against the app hash; the last block's hash sealed into the app hash; a restored node keeps its snapshot as its store's base, with the trusted app hash;
  - §34, Amendment 17: the validator set (accepted 2026-12-22, as a design; its build, §34.9, accepted). Validators in the state, tied to operators; admission, power changes and removal approved by more than two thirds of the power; a cap on any one operator's power; suspension on evidence; key rotation; a diversity report; forcing and recovery read the set that signed;
  - §33, Amendment 16: what holds a finished workflow (accepted 2026-12-22, as a design; its build, §33.8, accepted). It adds `registerSupplier`, limits a calibration set's tasks and hold to its own operator's requesters, caps open sets per operator, and lets no schedule entry hold a workflow; it changes §31.3 item 3 and §31.8 item 13;
  - §32, Amendment 15: beacon rounds, task hashes and checkpoints without a grant (accepted 2026-12-21, as a design; its build, §32.8, accepted 2026-12-22). It adds a role assignment deadline, prunes beacon rounds, keys first registrations by a prefix, and refuses checkpoints without a grant except when re-reading old ledgers; it changes §31.8 item 10;
  - §31, Amendment 14: finished workflows leave the state (accepted 2026-12-21, as a design; its build, §31.8, accepted 2026-12-21). It answers §28.5 item 1 for workflows, changes the workflow registration and `registerWorkflow`'s one-time key (§30.2), and adds a reveal deadline to calibration commitments;
  - §30, Amendment 13: replay protection by state, and no set of used operation ids (accepted 2026-12-21, as a design). It changes §3.4, §11.2 items 3 and 4 and §24.2 item 5;
  - §29, Amendment 12: no scans of what grows with the ledger's history (accepted 2026-12-21, built with it). It answers §28.5 item 3 and adds to §28.5 item 2;
  - §28, Amendment 11: a state commitment whose cost per block is bounded (accepted 2026-12-21, built with it). It changes §13.1 item 5 and §26.6 item 2;
  - §27, Amendment 10: checker operators named in the genesis (accepted 2026-12-20, built with it). It answers §23.4 and changes §7.4 item 1 and `registerChecker` (§23.2) and `registerNode`;
  - §26, Amendment 9: a settlement queue and a cap on comparisons per block (accepted 2026-12-20, built with it). It changes §11.5.2 item 2 and answers §24.3. Its Revision 1 (§26.8, accepted 2026-12-21, built with it): a workflow with no answer to compare counts as one comparison; it changes §26.2 items 3 and 5;
  - §23, Amendment 8: registering checkers (accepted 2026-12-20, built with it, §24). It adds `registerChecker`, which §7.4 item 1 assumes, and names a checker's environment at registration;
  - §21, Amendment 7: the CometBFT side of recovery (accepted 2026-12-19, built with it). It answers §16.4 and adds §21.2 items 3 and 5 to the procedure of §16.2;
  - §18, Amendment 6: the block interval is a consensus parameter (accepted 2026-12-18, built with it). It adds `block_interval_ms` to §10.6.3 and changes §17.1 item 7;
  - §16, Amendment 5: recovery when no validator holds the last extended commit (accepted 2026-12-18, built with it). It changes §10.6.6 (Details) and §10.6.7 item 4. Its Revision 1 (§16.7, accepted 2026-12-18, built with it): no recovery while the extended commit can be produced; it changes §16.2 items 3 and 7 and adds to §10.6.7 item 3;
  - §15, Amendment 4: the end of a workflow and expired grants (accepted 2026-12-18, built with it). It changes §7.1 item 2 and §10.6.3 items 11 and 14;
  - §12, Amendment 3: what the CometBFT spike found (accepted 2026-12-17). It changes §10.3 item 4, §10.6.3 item 6, §10.6.6 item 4 and §10.6.7 item 2, and pins the version and the Python side of ABCI (§5.4);
  - §11, Amendment 2: blocks with several operations, the reveal, and determinism (accepted 2026-12-17). It changes §3.1, §4, §6.2, §7.1, §7.3, §7.4, §7.5, §8, §9, §10.4, §10.6.6 and §10.8, each marked where it does. Its §11.5 is revised eight times (Revision 1: the comparison is a probabilistic identity test, specified in §11.5.1; it changes §6.3. Revision 2: the points come from a beacon round fixed after the answers, not from the requester's salt, and there is no identity test under the stand-in beacon; it changes §6.3, §8 and §11.5.1 items 3, 6 and 9. Revision 3: r\* is named from the height of the reveal, not from the close of the last solving role, so the requester decides whether to reveal before the points exist; it changes §8 and §11.5.1 items 3, 6 and 8. Revision 4: a workflow's reveal, settlement and synthesis are separate events, outcomes settle without a synthesis and records update from them, the reveal carries the answers and waits for the review too, and the error bound is stated per workflow and across the federation; it adds §11.5.2 and changes §7.1, §11.3 and §11.5.1 items 3 and 8. A later wording correction brought the operative rule of §11.3, §11.4 item 4 and the tests of §9 item 5 and §11.7 item 5 into line with it; no rule changed. Revision 5: publishing a contributed answer is its node's duty, a withheld answer is the node's liveness event and not the requester's missed reveal, and `publishAnswer` is forced like a checkpoint; it changes §10.6.3 items 1 and 11, §11.4 item 1 and §11.5.2 item 1. Revision 6: forced inclusion covers every **role with a deadline**, open or answer-pending, in every rule that forces and in the guarantee; `publishAnswer` carries no new signature, anyone may submit it, and there is one valid `publishAnswer` per role; an answer is missed only if it is not on the ledger by its deadline, however it would have got there; it changes §7.1, §10.6.3 items 1 to 6 and 11, §10.6.4, §10.8 item 6 and §11.5.2 item 1. Revision 7: the answer deadline is a validity rule, so an answer published or carried at or after it is refused; the state machine records a missed answer itself at the deadline, and `missedAnswer` is no longer an operation; the reveal deadline counts from a height fixed in advance; it changes §7.1, §10.6.3 item 11, §10.8 item 6, §11.4 item 1 and §11.5.2 item 1. Revision 8: a round that is not yet recorded may already be published, so a round named from what is recorded is not unpredictable; the beacon must meet a stated property, which two designs meet and recording-based naming does not; it changes §8, §11.5.1 items 3 and 6 and §11.6 item 1). Its §11.6 item 1 and §8 are clarified with §11.5 Revision 5: one rule for every use of beacon randomness, applied to role draws at registration and to identity tests at the reveal.
- **Spec sections:** §8.4–§8.6 (the state machine and its operations), §8.10 (replay protection), §8.12 (consistency classes), §8.14 (checkpoint payload), §9.1–§9.4 (consensus), §10 (gateways)
- **Related:**
  - [START_HERE §3, §4](../phase2/START_HERE.md#3-what-phase-1-hands-on-to-phase-2): what Phase 1 hands on, and this task;
  - [ADR 0004](0004-liveness.md): deadlines are ledger heights;
  - [ADR 0006](0006-synthesis-substance.md) §3: the remaining gap, recorded check outcomes;
  - [ADR 0001](0001-task-scoped-role-assignment.md) §9 and §13 (the stand-in beacon), §17 and §18 (commit, run, reveal).

## 1. Context

Phase 1 runs every workflow on `LocalRegistry` (`src/dgi/registry.py`): one process, one writer, an append-only log with a hash chain. Phase 2 has to replace it with a ledger that several validators keep together under BFT consensus. The specification asks for "reliable shared authorization and tamper-evident records without putting routine AI communication on-chain".

Phase 1 already did most of the work that this needs:

- **Validation is already a deterministic state machine.** `_apply_entry` checks an entry's place in the log, then hands the payload to a handler that validates it against ledger state alone and returns a commit. The handlers read no clock, no randomness and no files. Draws, replacements, grants, third-solver draws and syntheses are recomputed, not trusted (ADR 0001, ADR 0006).
- **Unsigned, recomputed operations are already idempotent.** Identical content has the same operation id, so a second copy is refused.
- **Time is already ledger height.** Grant expiry, `seed_delay`, the ADR 0004 deadlines and "the first beacon at or after h + k" all count heights.

Four things are still open, and this ADR decides them:

1. where the state machine ends and the ordering begins;
2. which consensus protocol the prototype uses;
3. what finality means, operation by operation;
4. who holds the reference answers and hidden tests of real checks. ADR 0006 §3 left this open: the registry recomputes everything except check outcomes, which it takes as recorded.

Two facts about the current code shape the answer.

- **One entry is one height.** A runner waiting for a silent node submits stand-in beacon rounds just to make heights pass (ADR 0004 §3 item 4). Under consensus, blocks hold many operations and heights pass with the blocks.
- **An invalid operation is never written down.** `_append` validates first and appends only what passes. Under BFT, a proposer can put an operation in a block that turns out invalid when the block is executed, so the chain has to say what happened to it.

## 2. Decision in short

1. **Split `LocalRegistry`** into a pure state machine and an ordering layer (§3).
2. **Time is block height.** Operations in one block share its height. Empty blocks move time forward (§4).
3. **Consensus:** CometBFT behind ABCI, after a single-validator step that must reproduce Phase 1 exactly (§5).
4. **Finality:** a committed block is final. Epistemic records also say whether their check outcomes were recomputed or attested (§6).
5. **Reference answers:** commit before the run, reveal after the answers are in. The state machine recomputes comparison checks itself. Checkers attest executed checks (§7).

## 3. The split

### 3.1 The state machine

The state machine applies one ordered operation to the state:

```
apply(state, operation, context) -> result
```

- **`context`** is what ordering supplies: the block height, the operation's position in the block, and the network id; and, once per block, the block's hash and the round of its last commit, which §10.6.6 needs. Nothing else from outside reaches the state machine, and no time. (Amendment 2, §11.6 item 6.)
- **`result`** is either *applied*, with the state changed, or *rejected*, with a fixed error code and the state unchanged.
- **It is deterministic.** Two validators with the same state, operation and context get the same result and the same state. It does no I/O and reads no clock, environment or randomness.
- **It keeps everything the handlers keep today:** nodes, workflows, grants, checkpoints, records, signer sequences, operation ids, beacon rounds and calibration sets.
- **It produces a state hash at the end of each block** (the "app hash" in ABCI terms). It commits to two things: the hash chain of the operations applied so far, as `head_hash` is today, and a canonical hash of the whole committed state at the end of the block. (Amendment 2, §11.6 item 5. The first version used the hash chain alone, which misses a difference in state that no applied operation shows.)

All of the following moves into the state machine unchanged: the handler table, the op_id duplicate check, signer sequences, every `_validate_*` and its commit. One exception: deadline-sensitive operations carry no signer sequence (§10.6.3 item 13, §10.6 Revision 5).

### 3.2 The ordering layer

The ordering layer decides the order and makes it final:

- it accepts operations from clients (the mempool);
- it groups them into blocks, keeps the block hash chain and network identity, and runs consensus;
- it calls the state machine once per operation, in block order;
- it reports finality (§6).

The entry hash, `prev_hash` and height checks of today's `_apply_entry` move here: they are properties of the order, not of the state.

### 3.3 What clients see

Workflows, nodes, the harness and the CLI talk to a small interface:

- `submit(operation)`;
- queries on the state, such as a workflow, a grant, a node, records or the height;
- a way to wait until an operation is final, and to learn whether it was applied or rejected.

Code that today reads `registry.state` or calls `append_beacon` directly goes through this interface instead. Any code that needs a height to pass waits for blocks, not beacon rounds.

### 3.4 Rejected operations stay in the chain

An operation that a block includes but the state machine rejects is kept in the block with its error code, and has no effect. This is how ABCI works, and it keeps the chain honest about what was proposed. In particular:

- **A duplicate is rejected, not an error.** Unsigned operations may be sent by any validator or client (START_HERE §3 item 5). Two copies can reach the same block; the first is applied and the second is rejected as a duplicate. (Amendment 13, §30, accepted: within one block, still; a copy in a later block is refused by state, with code 1 and the state's reason.)
- **The first synthesis still counts.** Block order, and the order within a block, decide which synthesis is first. Every validator sees the same order, so every validator counts the same one.

### 3.5 The Phase 1 log stays, as a view

The applied operations, in order, written in the Phase 1 entry format, make a log that `dgi verify-ledger` and the replays read as today. The log is derived from the blocks. It is not a second source of truth.

## 4. Time

1. **The clock is block height.** Every rule that counts ledger heights counts blocks: grant `valid_from` and `expires_at`, `seed_delay`, the ADR 0004 deadlines, and the height at which a contribution was recorded.
2. **Operations in the same block share its height.** Where a rule says "the next height" (`height + 1` in today's code), it means the height of the block being executed.
3. **Empty blocks move time forward.** The engine makes blocks at a set interval even when no operation is waiting. A deadline then passes without anyone submitting anything, and a missed deadline is recorded against a height every validator agrees on (ADR 0004 §5). The first build step also keeps a replay mode without empty blocks (Amendment 2, §11.6 item 2).
4. **One operation per block reproduces Phase 1.** With one operation in each block, block height equals entry count, so every Phase 1 ledger gives the same draws, deadlines and records. This is the first test condition (§9).
5. **Deadlines will mean something different once blocks hold several operations.** Counted in blocks, they are closer to wall time than counted in entries. Every recorded result was replayed with one operation per entry and is unaffected. Values for real latency are still open (ADR 0004 §6).

The beacon is **not** decided here (§8). The stand-in beacon stays behind an interface. It no longer serves as a clock, so it is submitted only when a draw needs a round.

## 5. Consensus

### 5.1 Decision

The prototype uses **CometBFT** as its consensus engine, with the state machine as an ABCI application written in Python. It is built in two steps.

1. **A single-validator orderer, in process.** One operation per block; each block is final as soon as it is made. It exercises the split (§3) and the new clock (§4) with nothing else changed. The whole test suite and the real replays must come out exactly as on `main`.
2. **CometBFT with four validators** (n = 4, f = 1), each running the same state machine, run as local processes in CI.

### 5.2 Why CometBFT

- **Its assumptions are published.** Spec §9.2 asks DGI to document its exact safety and liveness assumptions. CometBFT's are:
  - partial synchrony;
  - n ≥ 3f + 1 validators, with fewer than a third of the voting power faulty;
  - safety under any network delay; liveness once the network is synchronous long enough.
- **Finality is immediate.** A block committed by more than two thirds of the voting power is final. There are no reorganisations to model.
- **The application sets the validator set and its voting power.** Equal voting power for every validator meets spec §9.1: holding coins gives no extra consensus power. The genesis validator set (§9.3) is the genesis file, and admission, removal and rotation (§9.4) are validator updates the state machine returns at the end of a block.
- **The boundary is the one Phase 1 already has.** ABCI asks the application to check an operation (advisory, for the mempool), execute a block in order, and return a state hash. That is §3.

### 5.3 Considered and not chosen

- **A BFT protocol written for DGI.** It is where safety bugs hide, and building one answers no question Phase 2 is asking.
- **A simulated multi-validator network as the engine.** Cheap and fully in our control, but it is not a selected BFT protocol, which is a Phase 2 deliverable. A simulation is kept as a **test** instead: N copies of the state machine fed the same order must reach the same state hash (§9 item 2).
- **Larger frameworks** (Cosmos SDK, Substrate, permissioned EVM chains with QBFT). Each brings an account model, a token or a virtual machine that DGI would have to work around, and moves the state machine out of Python, away from the code Phase 1 tested.

### 5.4 Risks, to settle in the build

**Settled by the spike** (2026-12-17; [results](../results/cometbft-spike.md), [code](../../spikes/cometbft/README.md)). The first three items below are answered there, and the rule changes they need are made by Amendment 3 (§12, accepted 2026-12-17). The text of each item is kept as written before the spike.

- **The Python side of ABCI.** The published Python ABCI libraries look thinly maintained. The fallback is to speak ABCI's socket protocol directly from CometBFT's protobuf definitions, which is a small amount of code. The build decides which, after a short spike, and records it here.
  *Spike:* the application speaks the socket protocol directly, from protobuf classes generated from CometBFT's own definitions; no library (§12 item 5).
- **The CometBFT version** is pinned in the build, after the spike, and recorded here.
  *Spike:* **CometBFT v0.40.1**, built with Go 1.25 (§12 item 5).
- **The last extended commit** (§10.6 Revision 5). As we understand CometBFT 0.38 and later, with vote extensions on, each validator stores the extended commit with each block and loads the latest one on restart; block sync carries extended commits, state sync does not; and a validator without the extended commit of the last height can vote but cannot propose. The spike confirms each point against the pinned version, and §10.6.7 is adjusted to what it finds.
  *Spike:* a full restart keeps the extended commit, and a wiped validator gets it back through consensus gossip; but a validator whose store lacks it does not start at all, rather than voting without proposing (§12 item 3).
- **Determinism across validators.** Validators must run the same code and the same library versions, sympy included (§7.3). The application's version goes in the genesis file, and a validator with a different version must not take part.

## 6. Finality

### 6.1 What final means

**An operation is final when the block that holds it is committed.** Under CometBFT's assumptions (§5.2), a committed block is never reverted. Until then, an operation is only *submitted*, and nothing may be done on the strength of it.

Final says that every validator recorded the operation in the same place, with the same result. It does not say that what the operation claims is true. For most operations, the state machine has checked everything the operation claims, so the two coincide. For epistemic records they need not, and the record says so (§6.3).

### 6.2 By operation class

| Class | Operations | Final when | Rule before it is final |
|---|---|---|---|
| **Authorization and lifecycle** | `registerNode`, `activateNode`, `updateProvenance`; later `rotateKey`, `grantCapability`, `revokeCapability`, `suspendNode`, `reinstateNode`, `exitNode` | its block commits. A revocation or suspension takes effect at its position in the block: a later operation in the same block that depends on the revoked capability is rejected. | Nothing may be acted on. These are *strict* in spec §8.12, and a gateway must not downgrade them (§10). |
| **Coordination** | `registerWorkflow`, `roleAssignment`, `recordCheckpoint`, `recordWithdrawal` (all three liveness events), `assignCorroboration` | its block commits | A node works on a grant only once the grant is final. A checkpoint may refer only to final heights and epochs: its `ledger_height` must be at most the last committed height, and its `finality_status` is `finalized` (today `local_mock`). |
| **Time and randomness** | blocks; `beaconRound` | its block commits | A draw uses only a final beacon round. The rule "the first round at or after h + k" already ensures that. It does not stop a proposer choosing when a round is included, and so which round a workflow gets; the beacon ADR must fix that (Amendment 2, §11.6 item 1). |
| **Epistemic records** | `recordSynthesis`, `revealChecks` (§7), `attestChecks` (§7), `commitCalibration`, `revealCalibration`, `scoreCalibration` | its block commits | As for coordination. In addition, a synthesis record states how its check outcomes were reached (§6.3). |

### 6.3 Settled outcomes

A synthesis record carries one new field, `outcomes`:

- `derived`: the task has no objective check, and the state machine worked the outcomes out from the answers alone (ADR 0006 §7.2 item 3). Nothing is taken on trust.
- `recomputed`: the state machine ran a comparison check itself against the revealed reference (§7.3). Nothing is taken on trust except the supplier's reference. Each recomputed outcome also names its method (§11.5.1, Revision 1 of §11.5):
  - `exact`: exact rational arithmetic decided it. No error is possible.
  - `identity_test`: a probabilistic identity test, using exact arithmetic, found two expressions equal. The record carries the test's error bound and the beacon round its points came from (§11.5.1, Revision 2 of §11.5). A finding that they differ is a proof, and is recorded as `exact`.
- `attested`: an executed check whose outcomes were signed by checkers (§7.4). Final in the ledger, and open to reproduction by anyone, since the tests are public after the reveal.

Acceptance policies (ADR 0003) may require a particular kind. Nothing changes for the default policy in this ADR.

## 7. Where the reference answers live

### 7.1 Decision

**Commit before the run, reveal after the answers.** This extends ADR 0001 §17 and §18, which already do this for calibration sets, to every task with a real check. Validators never hold a reference answer or hidden tests before the answers are fixed.

1. **Commit.** When a workflow is registered for a task with a real check, the registration carries a salted hash of the task's checks: the reference answers, or the hidden tests. The requester, or the supplier of the task, keeps the checks and the salt.
2. **Reveal.** `revealChecks` carries the checks and the salt. The state machine accepts it only if:
   - it matches the commitment;
   - **no role of the workflow is open** (§10.6.3 item 11): every grant issued for the hypothesis, the derivation or the review has led to a contribution or a liveness event. (Amendment 2, §11.3. The first version said "every solving role has recorded its contribution or reached a liveness event", which a role whose replacement is still answering meets. §11.5 Revision 4 adds the review.)
   - **the workflow did not end `insufficient`** (Amendment 4, §15.2 item 6). Its roles are closed when it ends, so the item above holds, but it has no synthesis and nothing to settle.
   - every solving role that contributed has its answer **carried** in the reveal, **published** with `publishAnswer`, or **recorded as missed** at its answer deadline (§11.5.2 item 1; Revisions 4 to 7 of §11.5. Revision 5 allowed a missed answer in §11.5.2 but left this item requiring the answer itself);
   - a carried answer counts only if the reveal is committed at a height **below that role's answer deadline**. A reveal at or after it that carries the text of a role not already published is refused (Revision 7 of §11.5; before it, a late reveal could carry an answer past its deadline).

   Nothing can then leak to a node that is still answering. The ledger enforces this, as it does for calibration reveals (§17.2 item 4).
3. **Check.** How the outcomes are reached depends on the kind of check (§7.3, §7.4). The state machine settles them without any further operation, and records update from them (§11.5.2).
4. **Synthesize.** A synthesis is accepted only after its outcomes are settled, and must use them as settled. The record is recomputed exactly as today (ADR 0006 §2).

A requester who never reveals leaves the workflow without a synthesis. That is a liveness event for the requester, not an outcome. The reveal gets a deadline, in blocks, set in the workflow's requirements, and a workflow past it ends with no status. The default value is left to the build. A requester can use this selectively; §11.4 records it and limits it.

### 7.2 Why not the alternatives

- **Validators hold the checks.** The checks would sit wherever a validator and a solver share an operator. Every validator would need the checker environment, and a checker crash or timeout would split the validators and stop the chain.
- **Checkers hold the checks.** It adds a trusted party for comparison checks, which commit and reveal handle with none. Checkers keep a role, but only for executed checks, and only after the reveal (§7.4).
- **Keep the outcomes recorded, as in Phase 1.** It leaves ADR 0006 §3's last row open: a forged outcome with a consistent record is accepted.

### 7.3 Comparison checks: recomputed in the state machine

Comparison checks compare a typed answer with a reference answer: a number, a choice, an expression compared by sympy. After the reveal, the state machine runs the same comparison the workflow runs today (`check`, with code execution off), and records the outcomes as `recomputed`.

This closes ADR 0006 §3's remaining gap for these tasks: a record built on a forged outcome is refused. What remains trusted is the supplier's reference, as in ADR 0001 §18.3: a supplier who seals a wrong answer harms every node that answered rightly.

Two conditions, because the comparison now runs inside consensus:

- **The libraries are pinned.** sympy is part of the application's version (§5.4).
- **The work is bounded, deterministically.** A comparison has a limit counted in work done, not time taken, and gives the same result on every validator when it reaches the limit. A wall-clock timeout is not allowed in the state machine: validators on machines of different speeds would disagree. The comparison the state machine runs is a bounded one, not today's `check`, and a check it cannot settle within its limit is attested as an executed check is (Amendment 2, §11.5). The first version made it `inconclusive`.

### 7.4 Executed checks: attested by checkers

Executed checks run code: hidden tests in a sandbox. They do not run in the state machine: their results depend on the environment and on timeouts, so validators could disagree.

1. After the reveal the hidden tests are public. Any registered **checker** may run them and sign `attestChecks`: the outcomes and the named checker environment. (Amendment 8, §23, accepted: a checker is registered with `registerChecker`, which names its environment once, and `attestChecks` names the checker.) (Amendment 10, §27, accepted: when the genesis lists checker operators, only their checkers may register.) ([ADR 0016](0016-changing-the-rules.md) §15, accepted: a checker signs only with the exact pytest and libraries of its release, and no pytest plugin is loaded.)
2. A synthesis on an executed check needs attestations from at least two checkers, from different operators, that agree, and that outnumber the attestations of any other outcome; a differing attestation is kept in the record. Otherwise the check is not settled. The numbers go in the workflow's requirements; these are the defaults. (Revised by Amendment 2, §11.6 item 8. The first version made any differing attestation leave the check `inconclusive`, which one checker could cause.)
3. A checker's operator may not hold a solving role in the same workflow.
4. The record's outcomes are `attested`. Anyone can reproduce them (ADR 0006 §2 item 5), now from the ledger alone, since the tests are in it.

### 7.5 What it does not do

- It does not show that a reference answer is right (§7.3).
- It does not stop a supplier leaking checks outside the ledger before the reveal (ADR 0001 §17.3).
- Revealed checks are public, so a task cannot be used as a hidden task twice. Calibration sets already work this way. The replays of §9 run the same tasks under 20 seeds; that is sound only because their answers are recorded before any reveal (Amendment 2, §11.6 item 9).

## 8. Not decided here

- **The real beacon** (START_HERE §3 item 4). It needs its own ADR: a threshold beacon run by validators, or an external one such as drand, to disclose under spec §16.2. Until then the stand-in stays, behind an interface, and is known to be predictable by anyone with its seed. That ADR must also meet §11.6 item 1, one rule for every use of beacon randomness: a round is named by number, from committed state, at a height its use fixes, and is published only after that height is committed. It names the two uses so far: **role draws**, whose round is fixed at the workflow's registration; and **identity tests**, whose round r* is fixed at the height of the reveal (§11.5.1 item 3; Revision 3 of §11.5, where Revision 2 had named it from the close of the last solving role). For each it fixes how the round is named, so that its value is unknown anywhere, not only unrecorded, when that height is committed: §11.6 item 1 states the requirement and the two designs that meet it (§11.5 Revision 8).
- **Attested operator independence** (START_HERE §3 item 8; ADR 0001 §7, §10).
- **Key rotation, suspension, reinstatement and exit.** They are state-machine operations under §3, and come after this ADR.
- **Validator admission criteria** (spec §9.3, §9.4). The prototype uses a genesis file. The criteria are governance, not mechanism.
- **Shares of the open-role cap** (§10.6.3 item 11). Whoever can register workflows can fill the cap and delay others' new work. That is a denial of service on new work only: it cannot make a node miss a deadline. Shares per requester, or a price for opening roles, are left open.
- **Gateways during an outage** (spec §10). §6.2 states only that strict operations wait for finality.
- **The ledger format.** It changes again here: blocks, rejected operations, `outcomes`, the commitment in registrations. As with ADR 0004 and ADR 0006, older ledgers do not replay. No recorded result depends on one: every result is replayed from recordings.

## 9. Check, fixed before the build

Each step's conditions are fixed here, before any code is written. A step that does not meet its conditions is reported as such, and the decision is revisited before the next step.

1. **The split changes nothing** (step 1 of §5.1). On the single-validator orderer, with one operation per block:
   - `python -m pytest -q` passes, and `ruff check src` findings do not grow;
   - math-confirm3 (configurations A, F and H, 20 seeds, the math-confirm warm-up, `default`) and nocheck-targeted (configuration F, 20 seeds, `high_stakes`, sealed answers) are replayed on the branch and on `main` with the same inputs. Every experiment table and evaluation result must be identical, and so must the applied-operations log of §3.5.
2. **Validators agree.** In a test, four copies of the state machine fed the same blocks reach the same state hash after every block. (Amendment 2, §11.7 item 1, replaces a second test that was here: "two copies fed the same operations in different blocks give the same applied-operations order". Operations whose effects depend on height cannot meet it.)
3. **Four CometBFT validators** (step 2 of §5.1). The two replays of item 1, run through four validators:
   - give the same tables as item 1, with one operation per block;
   - every validator reaches the same state hash at every height.
4. **One faulty validator of four.**
   - With one validator stopped, the chain keeps making blocks, and a workflow finishes.
   - With one validator proposing a block that holds a forged synthesis (ADR 0006's forged third-solver agreement), the forgery is rejected in the block and the three honest validators agree on the state hash.
5. **Commit and reveal** (§7). In tests:
   - a reveal before every role of the workflow, the review included, has contributed or reached a liveness event is refused (wording corrected with §11.5 Revision 4; it said "every solving role");
   - a reveal that does not match the commitment is refused;
   - a synthesis on a comparison check built on a forged check outcome is refused. This test fails on the code before this ADR, where ADR 0006 §3 accepts it;
   - a synthesis on an executed check with one attestation, or with two from the same operator, is refused.
6. **Deadlines are kept by blocks alone.** In a test on the single-validator orderer, a role whose holder never answers reaches its deadline through empty blocks alone, with no beacon round submitted, and a missed deadline is then recorded.

7. **Commit and reveal keeps honest results.** Commit and reveal changes registrations and adds operations, so the ledger cannot stay identical. The two replays of item 1, run once commit and reveal is built, must give identical experiment tables and evaluation results to item 1, and checks run again must differ in 0 recorded outcomes.

The build comes in this order, each step in its own pull request:
1. the split and the new clock: items 1, 2 and 6, §10.8 items 1 to 6, and §11.7 items 1 to 4;
2. commit and reveal: items 5 and 7, and §11.7 items 5 to 9;
3. CometBFT: items 3 and 4, §10.8's repeats with real processes (items 3, 6.1 and 6.8) and item 6.9, and §11.7 item 10.

(Amended by §17.6, the owner's decision of 2026-12-18: CometBFT is built before commit and reveal.)

## 10. Amendment 1: application lifecycle and crash recovery

- **Status:** **Accepted** (2026-12-17), by the owner, together with this ADR. Proposed 2026-12-16, from the owner's review of §3 and §5. Nothing was built then. Its check (§10.8) is fixed here, before any code is written.

### 10.1 Context

§3 defines `apply(state, operation, context)` and an ordering layer, but not the full life of the application under CometBFT. ABCI++ (ABCI 2.0) calls a consensus application in distinct stages:

- `PrepareProposal`: the proposer builds a block from its mempool;
- `ProcessProposal`: every validator decides whether to vote for a proposed block;
- `FinalizeBlock`: the decided block is executed;
- `Commit`: the application makes the result durable.

Proposals can be prepared and processed several times, over several rounds, before one block is decided, and some are never decided. So three risks need rules:
- state built for a proposal must never replace committed state;
- finalized state must be written to disk consistently;
- a crash must not leave the application and CometBFT at heights that cannot be reconciled.

Today's `LocalRegistry` also changes state and writes to disk one entry at a time. Under blocks, the unit of commitment is the block.

### 10.2 Three kinds of state, kept apart

| State | Built by | Read by | Lifetime |
|---|---|---|---|
| **Committed** | `Commit` | `Info`, `Query`, `CheckTx`, clients (§3.3) | Written to disk; the only state that survives a restart |
| **Block draft** | `FinalizeBlock`, on a copy of committed state | nothing outside the block being executed | Becomes committed at `Commit`; thrown away if the process stops first |
| **Proposal scratch** | `PrepareProposal` or `ProcessProposal`, only if they execute anything | nothing | Thrown away when the call returns |

Nothing from a block reaches disk until its `Commit`, and nothing from a block is visible to queries until then.

### 10.3 The stages

1. **`InitChain`.** Loads the genesis validator set and the initial state from the genesis file. It checks the application version in the genesis file (§5.4): a node whose version differs refuses to start.
2. **`PrepareProposal`** (the proposer only). Builds the block in this order, within its size limit:
   1. the inclusion reports from the last commit, as one operation (§10.6);
   2. every operation those reports force (§10.6), in the order §10.6.3 item 12 fixes;
   3. other deadline-sensitive operations (§10.6), in the order they arrived;
   4. the rest of the mempool, in the order it arrived.

   It may leave out an operation that would be rejected, except a forced one; this saves space and is never needed for safety. It changes no state. (Revised with §10.6 Revision 1.)
3. **`ProcessProposal`** (every validator). Checks the proposal's **structure**:
   - every operation decodes and is in canonical encoding;
   - its `op_id` matches its operation and payload;
   - it names this network;
   - the operations and the block are within the size limits.

   It also checks **forced inclusion** (§10.6): the inclusion reports are valid, and every operation they force is in the block or already committed, at the position and in the order of §10.6.3 item 12 (§10.6 Revision 5). That check follows §10.6.6. It reads only the proposal, what committed state records (the operation ids, the block hash for h, the validator set at each height) and the commit round for h, which CometBFT has already checked. (Revised with §10.6 Revision 2.)

   It does **not** check whether operations are valid against state. An operation valid when it reached the mempool can be invalid by its turn in the block, after the operations before it are applied; §3.4 keeps it, marked rejected. Validators must also accept and reject a proposal identically, or the chain can stall. Checks that depend only on the proposal and on committed state guarantee that. It changes no state, and may be called several times for blocks that are never decided.
4. **Vote extensions carry inclusion reports, and nothing else** (§10.6). `ExtendVote` returns the validator's report; `VerifyVoteExtension` checks only its form (a list of operation ids within the size limit). (Revised with §10.6 Revision 1; the first version turned vote extensions off.) The beacon ADR (§8) may add validators' shares of a threshold beacon to them.
5. **`FinalizeBlock`.** Applies each operation of the decided block, in order, to the block draft, and returns a result for each, the validator updates and the app hash (§3.1). The block's time is **not** given to the state machine: its context stays height, position and network id. CometBFT puts the app hash in the next block's header, so a validator whose state differs is found one height later.
6. **`Commit`.** Writes the block draft to disk in one atomic step (§10.4), then makes it the committed state. The mempool is then rechecked (`CheckTx`) against the new committed state.

### 10.4 Persistence and crash recovery

1. **What `Commit` writes.** For each block, in one atomic append: its height, its operations with their results (applied, or rejected with a code), and the app hash. Atomic means a temporary file that is flushed to disk and then renamed into place, or one database transaction. Heights on disk have no gaps and no partial blocks.
2. **The applied operations are the Phase 1 log** (§3.5), so the same file serves `dgi verify-ledger`.
3. **Starting up.** CometBFT calls `Info`, and the application answers with its last committed height and app hash. CometBFT then replays from its own block store any block the application lacks, through `FinalizeBlock` and `Commit`.
4. **Two cases are allowed.** At start, the application is at CometBFT's height, or one block behind it (it stopped between `FinalizeBlock` and `Commit`, or while writing). In any other case, ahead of CometBFT or behind it by more than one block, the node refuses to start. It never guesses. (Amendment 2, §11.6 item 7: the first version also said "behind by more than CometBFT can replay", which contradicted the one-block rule.)
5. **Replaying a block gives the same result.** Applying block H to committed state H − 1 a second time gives the same results and the same app hash. This follows from determinism; §10.8 tests it directly.
6. **State on restart** is rebuilt by applying the written operations from genesis, as `verify_log` does today. Snapshots and state sync are left for later: a new validator replays from genesis.
7. **The last extended commit** is recovered by the rule of §10.6.7 (§10.6 Revision 5). Items 1 to 6 cover the application's state; the vote extensions of the latest height are not in it until the next block records them.

### 10.5 A rejection is not a crash

Inside `FinalizeBlock` there are two kinds of failure, and they are handled differently.

- **A `RegistryError`** is a rejection by a protocol rule. It is deterministic, so the operation is recorded as rejected with its code and has no effect (§3.4).
- **Any other exception stops the node.** (§47.2 item 5 changes this for errors that a payload alone causes while it is validated.) It is never recorded as a rejection, and nothing from the block is written. An unexpected error (a bug, memory running out, a library difference) need not happen on every validator. Recording it as a rejection would make validators disagree without anyone noticing. Stopping is visible, and the app-hash check (§10.3 item 5) catches anything else.

### 10.6 Deadlines and the proposer (amends ADR 0004 §6)

- **Revision 1** (2026-12-16), after the owner's review. It replaces the first version of this section, which is kept in §10.6.5.
- **Revision 2** (2026-12-16), after the owner's review. It adds §10.6.6: how `ProcessProposal` establishes that the reports belong to the commit for h. Revision 1 checked the extensions' signatures against the validator set at h, which a proposer can satisfy with extensions from a round that did not commit. Items 3 and 4 of §10.6.3 and the guarantee of §10.6.4 now point to §10.6.6.
- **Revision 3** (2026-12-16), after the owner's review: capacity. Revisions 1 and 2 let a validator report "oldest first, up to a size limit", and capped forced operations per block with a quota. So an operation held by every honest validator could still go unreported, and the guarantee was conditional on the quota. Worse, a grant holder could exploit it: checkpoints with different contents have different operation ids, and all pass `CheckTx` until one is committed, so one Byzantine role holder could fill every honest extension with its own operations and crowd out an honest checkpoint. Different arrival orders could also split honest reports below the threshold. Revision 3 makes capacity a protocol rule: at most one reported operation per open role (item 2), a cap on open roles (item 11), every reportable operation reported in one order (item 2), and every forced operation included (item 6). The guarantee of §10.6.4 now requires the operation to be the only one its role's holder submitted, not merely held.
- **Revision 4** (2026-12-17), after the owner's review: global capacity. Revision 3 limited each validator to one report per open role, and concluded that at most `G_max` operations could be forced. That does not follow. The limit holds per validator, while forcing counts across validators: with four validators of equal power, a Byzantine validator and one honest validator reporting A, and two honest validators reporting B, both A and B have half the power and both are forced. Three operations cannot each have more than a third, so at most two per role, and up to 2 × `G_max` in all. That is more than the invariant of item 6 makes room for. A Byzantine role holder that sends different operations for its role to different validators, together with a Byzantine validator, could then make every proposal fail `ProcessProposal` and halt the chain. Revision 4 forces **at most one operation per role**: reports name the role (item 2), and among a role's operations with more than a third of the power, only the lowest operation id is forced (item 3). The guarantee of §10.6.4 is unchanged.
- **Revision 5** (2026-12-17), after the owner's review: two things the guarantee needs, and did not state.
  - **Included is not applied.** The guarantee ended at inclusion, but an included operation can still be rejected when it is applied (§3.4). Signer sequences show it: a checkpoint is valid only if each signer's sequence is higher than the last one applied (`registry.py`, `_validate_checkpoint`). A node holding two open roles submits checkpoints with sequences 5 and 6. A proposer forcing both puts 6 first, and 5 is rejected as stale. Or 6 is not forced, and a proposer includes it at h while leaving out 5; at h + 1, 5 is forced and included, and rejected as stale. Either way the proposer satisfied the rules and the node missed its deadline. Revision 5 fixes the position and order of forced operations (item 12), removes signer sequences from deadline-sensitive operations (item 13), shows that nothing earlier can invalidate a forced operation (item 14), and states the guarantee as **applied** before the deadline (§10.6.4).
  - **The last extended commit after a restart.** Forcing at h + 1 rests on the extended commit for h, which exists only in CometBFT's store until block h + 1 records it. §10.4 covered the application's state and not this. §10.6.7 adds the recovery rule.
  - **A wording correction** (2026-12-17), after the owner's review. §3.1 and §11.2 still described signer sequences as unchanged for every operation, and checkpoints' validity as depending on them. Both now point to item 13. No rule changed.

#### 10.6.1 The problem

The proposer decides which operations enter its block. A Byzantine proposer can leave a node's checkpoint out until the role's deadline has passed, and so make an honest node miss a deadline. Anyone could then record the missed deadline against it.

This is more than a liveness problem. A proposer who can delay chosen checkpoints past their deadlines **chooses which nodes keep their roles**: the role moves on to the next node in the draw (ADR 0004 §3 item 3). That is the "decline to redraw" attack of ADR 0001 §4.3, carried out through block contents. ADR 0004's liveness gate limits what it does to the victim's record, but not the steering of the draw.

#### 10.6.2 What was wrong with the first version

The first version required a deadline to span at least n blocks, on the ground that every validator then proposes at least once. That does not hold, for two reasons.

1. **Proposer turns are counted in rounds, not committed heights.** Proposer priority moves on at every round. A proposer that fails to produce a usable block hands the height to the next round's proposer, and timeout settings can let one validator produce several committed blocks in a row, even against validators of equal voting power. CometBFT gives no bound on which proposers' blocks are committed.
2. **An honest proposer's turn does not include a given operation.** It proposes what reached its mempool, gossip is best effort, blocks have size limits, and the proposer controls the contents of its proposal.

No rule counted in blocks alone can force an operation in.

#### 10.6.3 Decision: forced inclusion through vote extensions

What can force an operation in is that **honest validators refuse a block that leaves out an operation they all hold.**

1. **Deadline-sensitive operations.** Only these can be forced, and each is for one **role with a deadline** (item 11):
   - a checkpoint for an **open role**, under its grant;
   - a `no_answer` or `withdrawn` event (ADR 0004 §3 item 1) for an open role;
   - a `publishAnswer` for an **answer-pending role**, before its answer deadline (§11.5.2 item 1; added with §11.5 Revision 5). Otherwise a Byzantine proposer could delay an answer past its deadline and charge its node with a missed answer.

   A role's **deadline**, wherever this section uses it, is the role deadline of an open role (ADR 0004) or the answer deadline of an answer-pending role (§11.5.2 item 1). (§11.5 Revision 6: Revision 5 added `publishAnswer` here and in item 11, but items 2 to 6 and §10.6.4 still spoke only of open roles, so nothing forced it.)

   A deadline-sensitive operation has a maximum size, a consensus parameter. `CheckTx` refuses a larger one, and `ProcessProposal` rejects a proposal holding one. (Revised with Revision 3.)

   Every other operation is ordered as before.
2. **Validators report what they hold, all of it, one per role with a deadline.** Each time a validator precommits for a block at height h, in any round, its vote extension (§10.3 item 4) lists its **reportable** operations:
   - a reportable operation is a deadline-sensitive operation it holds in its mempool that passes `CheckTx` against its committed state;
   - **each entry names its role:** it is a pair, the **role key** and the operation id. The role key is the hash of the grant id of the role the operation is for, as committed state records it: the open role's grant, or, for an answer-pending role, the grant under which its node contributed (Revision 4; §11.5 Revision 6 adds answer-pending roles);
   - **at most one per role with a deadline.** If it holds more than one for the same role, it reports the one with the lowest operation id. Only an open role's holder or the holder's operator can sign for it, so extra operations for an open role can crowd out only that role's own report. An answer-pending role has exactly one valid operation, its `publishAnswer` (§11.5.2 item 1), so it has no extras: any other payload fails `CheckTx` and is never reportable;
   - **all of them**, never a selection. The extension's size limit is at least `G_max` entries (item 11), so they always fit;
   - **in one order:** by the role's deadline (item 1), then by role key. Honest validators holding the same operations produce the same list, whatever order the operations arrived in.

   (Revised with Revision 3. Revisions 1 and 2 reported "oldest first, up to a size limit". Revision 4 adds the role key. §11.5 Revision 6 extends the item from open roles to every role with a deadline.)
3. **The next proposer must include them.** The proposer at h + 1 receives the extended votes of the commit for h. Its block must start with an `inclusionReports` operation that carries them as **full extended votes** (§10.6.6 item 3). The votes that pass §10.6.6 must come from validators holding **more than two thirds** of the voting power at h. After it comes every operation **forced** by them:
   - a **candidate** for a role is an operation that extensions signed by **more than a third** of the voting power report under that role's key;
   - for each role with at least one candidate, **only the candidate with the lowest operation id is forced**, unless an operation for that role is already committed (Revision 4).

   So at most one operation per role is forced, whatever the reports say. This holds for open and answer-pending roles alike (§11.5 Revision 6). With an honest holder, honest validators report only its one operation, and any other operation for that role is reported by Byzantine validators alone, with less than a third of the power, so it is no candidate. A holder that submitted several operations for its role only decides which of its own is forced. An answer-pending role has one valid operation, so its candidate, if any, is that operation. (Revision 4. Revision 3 forced every operation reported by more than a third, which allows two per role.)
4. **`ProcessProposal` enforces it.**
   - It verifies every vote by §10.6.6, which binds each one to the commit for h.
   - It checks that the votes that pass carry more than two thirds of the voting power at h.
   - It checks that every forced operation is in the block, and that each is for the role it was forced under: the role key of the grant that the operation itself names (a checkpoint's grant; the active grant for a withdrawal's workflow, role and node in committed state; or, for a `publishAnswer`, the grant under which the role's contributing checkpoint was recorded) must match (§11.5 Revision 6 adds `publishAnswer`). A forced pair has more than a third of the power behind it, so at least one honest validator reported it, and honest validators name roles correctly; a mismatch cannot happen under the assumptions of §5.2, and a proposal with one is rejected (Revision 4).

   A block that fails any of these is rejected, and the height goes to another round and another proposer. Each round's proposal is checked the same way.
5. **Why the thresholds hold.** Honest validators hold more than two thirds of the voting power, and the extensions in a block carry more than two thirds. So the honest validators among them carry more than a third, whichever extensions the proposer chose to leave out. An operation reported by **every** honest validator is therefore always forced. Validators below a third of the power, all Byzantine, cannot force anything by themselves, nor make a second operation a candidate for a role whose holder submitted only one, nor for an answer-pending role, which has one valid operation.
6. **Every forced operation is included.** There is no per-block quota. At most one operation per role can be forced (item 3), and only for roles with a deadline at h, open or answer-pending, whose number item 11 caps at `G_max`; so at most `G_max` per block. (§11.5 Revision 6: this said "roles open at h".) (Revision 4: Revision 3 claimed this bound from the per-validator limit alone, which does not give it.) Room for them is guaranteed by an invariant on the consensus parameters:

   > `G_max` × the maximum size of a deadline-sensitive operation + the full extended votes of §10.6.6 + the inclusion reports ≤ the block size limit.

   The state machine refuses a genesis file, or a later change of consensus parameters, that breaks it. (Revision 3. Revisions 1 and 2 had a quota on forced operations per block, and the guarantee held only while it was not exceeded.)
7. **The reports are recorded.** `inclusionReports` is an operation in the block. The state machine checks it as `ProcessProposal` did and changes no other state, so the chain keeps a tamper-evident record of which validators held which operations, and when. It is not part of the applied-operations log of §3.5, which keeps the Phase 1 entry format.
8. **Clients send deadline-sensitive operations to every validator directly**, not to one validator to gossip.
9. **The minimum deadline is 3 blocks.** A workflow's `deadline` below it is refused at registration. Three blocks cover: the grant becomes final; the operation reaches the validators before their next precommit; it is forced into the following block.
10. **One validator** (step 1 of §5.1). A proposer cannot censor itself, so the single-validator orderer runs with vote extensions off and puts no `inclusionReports` in its blocks. Phase 1 replays are unchanged.
11. **The open-role cap** (Revision 3).
    - An **open role** is a role whose grant has been issued and has not expired or been revoked, and for which neither a contribution nor a liveness event is recorded, and whose workflow has not ended (Amendment 4, §15.2 items 1 and 2: its grant is then closed).
    - `G_max`, a consensus parameter in the genesis file, caps the number of open roles.
    - An **answer-pending role** (§11.5 Revision 5) is a solving role of a workflow with a real check whose node contributed, once no role of the workflow is open (and the workflow did not end `insufficient`, Amendment 4, §15.2 item 6), until its answer is published or, at its answer deadline, recorded as missed (§11.5.2 item 1; Revision 7 makes the second automatic). It can have a forced operation, so it counts toward `G_max` as an open role does: the cap, the reports of item 2 and the bound of item 6 count open and answer-pending roles together. Together they are the **roles with a deadline**, the term items 1 to 6 and §10.6.4 use (§11.5 Revision 6). A role turns from open to answer-pending without a draw, so the number counted never rises by it.
    - The state machine **refuses a draw that would raise the number of roles with a deadline above `G_max`**: a new workflow's `roleAssignment`, or an `assignCorroboration` (third solver). It is rejected with its own error code; the workflow is unchanged and its draw can be submitted again later.
    - A **replacement** after a liveness event (ADR 0004 §3 item 3) closes one role as it opens another, so it is never refused. A role moves on even at the cap.
    - The build sets `G_max` after measuring operation sizes. The cap must not bind in the Phase 1 replays, which §9 item 1 checks.
12. **Forced operations come first, in a fixed order** (Revision 5). They come immediately after `inclusionReports`, before any other operation of the block, ordered by their role's deadline (item 1), then by role key. `ProcessProposal` rejects a proposal that places them otherwise, and `FinalizeBlock` checks it again as in §10.6.6 item 7. So no operation the proposer chooses is applied before them, and the proposer has no choice of their order.
13. **Deadline-sensitive operations carry no signer sequence** (Revision 5). A checkpoint for a role, a `no_answer` or `withdrawn` event and a `publishAnswer` are not checked against, and do not advance, a signer's sequence. Their replay protection comes from elsewhere, and is complete without it:
    - a checkpoint uses its grant, which can be used once (`grant_status` becomes `used`);
    - a withdrawal ends its role, and a second one for the same role is refused (`_validate_withdrawal`);
    - a role has one valid `publishAnswer` (§11.5.2 item 1);
    - and every operation id is used once (§3.4, §11.2 item 3).

    Other signed operations keep their sequences. (A sequence orders a signer's operations, which is what lets a proposer turn one operation against another; these operations need no order between them, since each is for a different role.)
14. **Nothing applied before a forced operation can invalidate it** (Revision 5). This is what makes §10.6.4 a guarantee of application, not only of inclusion. A forced operation for a role with a deadline is valid against committed state when it is reported, by `CheckTx`. What could change before it is applied:
    - **its role's state:** only the role's own deadline-sensitive operations can close or settle a role before its deadline. At most one is forced per role (item 3), and §10.6.4's condition excludes a holder that submitted another; for an answer-pending role there is no other (§11.5.2 item 1);
    - **the cap:** forced operations never raise the count of roles with a deadline, and a replacement is never refused (item 11);
    - **the issuer sequence and the head hash:** the state machine counts them at each position (§11.2 item 2); no submitted operation states them, so no position makes one wrong;
    - **signer sequences:** not used by these operations (item 13);
    - **the deadline:** a forced operation is forced only for a role whose deadline is above the block's height (item 1), so it is still on time at its position.
    - **its workflow's state:** a workflow ends only at the end of a block, so no operation in the block, a forced one included, ends the workflow under a later forced operation (Amendment 4, §15.2 item 4). Before it, a forced withdrawal that left its workflow `insufficient` made a later forced withdrawal of the same workflow invalid, against the next paragraph.

    Two forced operations are for different roles, so neither touches the state the other's validity reads. The build keeps this true: a new rule that makes a deadline-sensitive operation's validity depend on another operation's effects must be checked against this item, and §10.8 item 6.13 tests it.

15. **The block interval** (Amendment 6, §18). A consensus parameter, `block_interval_ms`, fixes how long a deadline of N blocks lasts at least: every validator's `timeout_commit` must equal it.

#### 10.6.4 What it guarantees, and what it does not

> **Guarantee.** Byzantine validators holding less than a third of the voting power cannot keep the deadline-sensitive operation of a **role with a deadline**, open or answer-pending (item 11), from being **applied** before its deadline, if every honest validator held it in its mempool before its **first** precommit at height *deadline − 1*, where *deadline* is the role's deadline (item 1), and, for an open role, the role's holder and its operator submitted no other deadline-sensitive operation for that role.

Every honest validator then reports it (item 2: one per role with a deadline, all of them, room guaranteed by item 11), so it is a candidate (item 5), the only one for its role (item 3), and so forced and included (item 6), first and in a fixed order (item 12). It is applied, since nothing before it in its block or in earlier blocks can invalidate it (items 13 and 14). The reports that count are bound to the commit for that height by §10.6.6. An honest node submits exactly one deadline-sensitive operation per open role, so the last condition holds for it by construction. An answer-pending role needs no such condition: its `publishAnswer` is the only valid operation for it, whoever submits it (§11.5.2 item 1).

(§11.5 Revision 6: the guarantee spoke only of open roles, so it did not cover a `publishAnswer`.)

(§10.6 Revision 5: the guarantee said "cannot cause a missed deadline", and its argument ended at inclusion, though an included operation can still be rejected when applied. It now says *applied*, and items 12 to 14 carry the argument there.)

(Revision 2: "before precommitting" became "before its first precommit": a validator can precommit in several rounds of one height, and only the commit round's extension counts. Revision 3: "held" now comes with "the only operation for its role", and the condition "while forced operations stay within the quota" is gone, since there is no quota. Revision 4 leaves the guarantee as it is, and makes item 6's bound, which it rests on, hold.)

The guarantee does not cover:

- **An operation that does not reach the honest validators.** The node's own network failed, or a partition cut it off. Its deadline can still be missed. That cannot be told apart from a node outage, so it is a liveness event under ADR 0004, and the gate's tolerance (25% of grants) is there for it.
- **An operation that only some honest validators hold.** It may be forced, depending on which extensions the proposer includes, but nothing guarantees it. Sending to every validator (item 8) is how a client avoids this.
- **Delay below the deadline.** A Byzantine proposer can still order operations within its block and delay unforced ones by a block. ADR 0004 already counts only whether a deadline was met.
- **A role whose holder submitted more than one operation for it.** Different validators may then hold different ones, and their reports may split below the threshold. This affects only that role: a holder that floods its own role gives up the guarantee for itself, and for no one else. At most one of its operations is forced (Revision 4), so it cannot use the flood to push forced operations past the room item 6 reserves.
- **New work at the cap.** While `G_max` roles are open, new workflows wait (item 11). Running workflows, and roles moving on, are not affected. Who may use the cap is left open (§8).

This sets a floor (3 blocks) for ADR 0004 §6's open default. It does not choose the default.

ABCI++ gives the proposer the vote extensions of the last commit in `PrepareProposal`. The exact field names, the consensus parameter that turns vote extensions on, and their size limits are confirmed in the build spike (§5.4) and recorded here. *Spike:* the parameter is `consensus_params.abci.vote_extensions_enable_height`; `PrepareProposal` gives each vote's `validator` (address and power), `vote_extension`, `extension_signature` and `block_id_flag`; the size limit is in §12 item 2.

#### 10.6.5 The first version, replaced

> CometBFT rotates the proposer among validators. So:
>
> 1. **A deadline spans at least n blocks**, where n is the number of validators. With equal voting power, every validator then proposes at least once within it. Since at most f of them are Byzantine, an honest proposer gets at least one turn.
> 2. **A workflow's `deadline` below that minimum is refused at registration.** The minimum is computed from the validator set at the workflow's height.
> 3. With one validator (step 1 of §5.1), the minimum is one block, and Phase 1 replays are unchanged.


#### 10.6.6 Verifying the reports (Revision 2)

##### What Revision 1 left open

A CometBFT vote extension is signed separately from the precommit it rides on. As we understand ABCI++, the extension's signature covers the extension, the height, the round and the chain id, but **not the block id**; only the precommit's signature covers the block id. The build spike confirms this (§5.4). A validator can precommit in several rounds of one height, with a new extension each time. So signatures checked against the validator set at h, as Revision 1 said, do not show that an extension belongs to the commit for h.

**The round attack.** At height h, round 0 fails. An honest validator receives an operation, then precommits in round 1, which commits. A Byzantine proposer at h + 1 presents each honest validator's **round 0** extension, which does not list the operation. Every signature verifies, the two-thirds threshold is met, and the operation is not forced. Nothing is forged, and the guarantee of §10.6.4 fails.

##### The procedure

`ProcessProposal` at h + 1 runs these steps on the `inclusionReports` operation, and `FinalizeBlock` runs the same steps again (item 7).

1. **Committed state records what was committed.**
   - At `FinalizeBlock` for each height, the state machine records the block hash for that height.
   - It keeps the validator set for each height, with public keys and voting power. A validator update returned at `FinalizeBlock` for height H applies from height H + 2, as CometBFT applies it; the state machine keeps the same lag, so that it checks against the set that actually voted.
2. **The commit round comes from CometBFT, not from the proposer.** It is the round of the block's last commit, as CometBFT gives it in the `ProcessProposal` and `FinalizeBlock` requests. CometBFT checks that commit's signatures against the validator set before the application sees the block. The spike confirms that ordering (§5.4). Item 4 checks the precommit signatures again, so the binding to the committed block does not rest on it.
3. **The proposer includes full extended votes**, not bare extensions. Each carries:
   - the vote type, height, round, block id and timestamp;
   - the validator address;
   - the precommit signature;
   - the extension and its signature.
4. **Each vote must pass every check, or the proposal is rejected:**
   1. its type is precommit, its height is h, and its round is the commit round of item 2;
   2. its block id names the block hash recorded for h;
   3. its validator is in the set at h, and no validator appears twice;
   4. its **precommit signature** verifies, with that validator's key, over CometBFT's canonical precommit sign bytes for these fields and this chain id. This binds the vote to the committed block;
   5. its **extension signature** verifies, with the same key, over CometBFT's canonical vote-extension sign bytes for this extension, height h, the commit round and this chain id;
   6. its extension is well formed: a list of operation ids within the size limit (§10.3 item 4).

   Items 4.2 and 4.4 need the precommit's signature, timestamp and block id. ABCI may not pass them to the application. If the spike finds that it does not, items 4.2 and 4.4 are dropped, and the binding rests on items 4.1 and 4.5 (Amendment 2, §11.6 item 4). *Spike:* ABCI does not pass them, so items 4.2 and 4.4 are dropped. Amendment 3 adds a new item 4.2 in their place, which binds each vote to the committed block through its extension (§12 item 1).
5. **Count the power.** The voting power of the votes that pass, taken from the set at h, must be more than two thirds of that set's total. Only then are reports counted against the more-than-a-third threshold of §10.6.3 item 3.
6. **The rest of §10.6.3 applies to these votes only.** Forced operations are those that votes carrying more than a third of the voting power at h report.
7. **`FinalizeBlock` checks again.** It repeats items 4 to 6 on the decided block's `inclusionReports`. Under the assumptions of §5.2 this cannot fail, since validators with more than two thirds of the power accepted the block. If it does fail, the operation is marked rejected (§3.4) and nothing is forced, deterministically on every validator.

##### Why it is enough

In the commit round, every honest validator's non-nil precommit is for the committed block: two blocks cannot both gather prevotes from more than two thirds of the voting power while Byzantine validators hold less than a third. Each honest validator precommits at most once per round, so its extension in the commit round is unique, and it was made at or after its first precommit at h. Item 4.2 also turns away a Byzantine validator's vote for any other block. So the honest votes that pass carry more than a third of the power, and each lists every operation its validator held before its first precommit at h. §10.6.3 item 5's argument then holds as written.

##### Details

- **Sign bytes.** The canonical precommit and vote-extension sign bytes must match CometBFT's encoding byte for byte. The build tests them against votes and extensions produced by a real CometBFT node of the pinned version, not against our own reading of the format.
- **Signature rules.** Ed25519 libraries differ on some edge-case signatures. Every validator runs the same pinned library (§5.4), so validators agree with each other. A difference from CometBFT's own rules can change only which votes count, never whether validators agree.
- **No forcing at the first height**, or at the first height after vote extensions are turned on: there is no extended commit before it. Once the chain is running, the minimum deadline of 3 blocks (§10.6.3 item 9) is unaffected. A restart after a recovery is neither: its first block forces from the recovery certificate (Amendment 5, §16.2 item 5).
- **Size.** Full extended votes add a few hundred bytes per validator to each block, and each extension carries up to `G_max` entries of 64 bytes, a 32-byte role key and a 32-byte operation id (Revisions 3 and 4). With `G_max` = 1,000 and four validators, that is about 256 KB per block (128 KB before Revision 4). Both count in the invariant of §10.6.3 item 6. The spike confirms CometBFT's limit on vote-extension size (§5.4), and `G_max` is chosen within it. *Spike:* the usable limit is below the advertised one; §12 item 2 sets the bound.

#### 10.6.7 Recovering the last extended commit (Revision 5)

The extended commit for h, the votes and their extensions, is what the proposer at h + 1 puts in `inclusionReports`. Until block h + 1 is committed, it is held only by CometBFT, and not in the application's state that §10.4 recovers. What follows depends on CometBFT behaving as §5.4 records; the spike confirms it.

1. **The extended commit of the latest height is part of a validator's durable state.** CometBFT stores it with the block, and the application does not need to: it receives it in `PrepareProposal`, and `ProcessProposal` verifies what the proposal carries (§10.6.6).
2. **A validator without it does not propose.** It votes as usual, and waits until block h + 1 is committed. A validator restored by state sync, or one whose store lost it, is in this case. Its proposal could not pass §10.6.3 item 4 anyway: §10.6.6 item 5 needs votes with more than two thirds of the power. *Spike:* CometBFT does not let such a validator vote; it does not start at all. §12 item 3 restates this item.
3. **One validator holding it is enough.** CometBFT moves to another proposer in each round, so block h + 1 is made once a validator holding the extended commit proposes. A failed round makes no block, and deadlines count blocks, so no deadline is missed (as in §11.6 item 3). A full restart of every validator between h and h + 1 keeps it, since each stored it with block h. (Amendment 5 Revision 1, §16.7: while one validator can produce it, there is no recovery, and no validator that holds it signs a recovery vote.)
4. **If no validator holds it, the chain stops.** That needs every validator's store to lose the same height, and is treated as a disaster, not a protocol case. The protocol never skips forcing because an extended commit is said to be missing: a proposer could say so falsely and censor. The only heights without forcing remain those of §10.6.6 (the first height, and the first after vote extensions are turned on). (Amendment 5, §16: the chain resumes only with a recovery certificate, from validators with more than two thirds of the power, each with a fresh extension, and the first block after the restart forces from it. The first version said that recovery is a coordinated restart the operators sign and publish, outside the state machine; a restart of CometBFT would then have made a first block without forcing.)

### 10.7 The single-validator orderer uses the same lifecycle

The single-validator orderer of §5.1 step 1 drives the state machine through the same calls (`InitChain`, `PrepareProposal`, `ProcessProposal`, `FinalizeBlock`, `Commit`, `Info`), in process. The lifecycle and crash tests then run in the first build, without CometBFT, and the CometBFT step only replaces the engine behind them.

### 10.8 Check, fixed before the build

In tests, on the single-validator orderer:

1. **Proposals change nothing.** Calling `PrepareProposal` and `ProcessProposal` repeatedly, on proposals that are rejected, never decided, or decided later, leaves the committed state and its app hash unchanged. A query made during `FinalizeBlock` sees committed state.
2. **`ProcessProposal` depends only on the proposal and committed state.** It accepts a proposal holding an operation that state would reject, and rejects one holding an undecodable operation, an `op_id` that does not match, another network's operation or an oversized block.
3. **Crash recovery.** A crash is injected at each point:
   - during `FinalizeBlock`;
   - between `FinalizeBlock` and `Commit`;
   - during the write at `Commit`;
   - after `Commit`.

   In every case the node restarts, catches up, and reaches the same height and app hash as a node that never stopped, with no partial block on disk.
4. **Unrecoverable gaps are refused.** A node whose written state is ahead of the engine, or behind it by more than one block, refuses to start. (Amendment 2, §11.6 item 7.)
5. **An unexpected exception stops the node.** An exception other than `RegistryError`, raised inside `FinalizeBlock`, stops the node, records nothing as rejected and writes nothing from the block.
6. **Forced inclusion** (§10.6, Revision 1). On a simulated network of four validators with equal voting power, one of them Byzantine. The network is simulated in process: a proposer per round in rotation, and a proposal committed only if validators with more than two thirds of the power accept it in `ProcessProposal`. It is not a consensus protocol; it exercises the application's side.
   1. **A censoring proposer.** The Byzantine validator, whenever it proposes, leaves out a checkpoint that every honest validator reports. Its block is rejected by the honest validators, and the checkpoint is recorded before the deadline.
   2. **Dropped extensions.** A proposal whose extensions carry two thirds of the voting power or less is rejected.
   3. **Forged or misattributed extensions.** A proposal carrying an extension with a bad signature, or one from a validator outside the set, is rejected.
   4. **A minority cannot force.** An operation reported by validators with a third of the power or less is not forced: a block without it is accepted.
   5. **Every forced operation is included** (Revision 3; replaces the quota test). A proposal that leaves out any forced operation is rejected, however many are forced.
   6. **The minimum deadline.** A `deadline` below 3 blocks is refused at registration.
   7. **One validator.** On the single-validator orderer, no `inclusionReports` operation appears, and §9 item 1 still holds.
   8. **Verifying the reports** (§10.6.6). Each of these proposals is rejected:
      - **the round attack:** honest validators' extensions from round 0 when the commit was in round 1, where the round 0 extensions leave out an operation that the round 1 extensions report;
      - **wrong height or chain id:** a vote from another height, or with another chain id;
      - **a vote for another block:** a valid extension on a precommit for a block other than the one recorded for h;
      - **a broken precommit:** a valid extension whose precommit signature does not verify;
      - **a broken extension:** a valid precommit whose extension signature does not verify;
      - **duplicates:** the same validator twice;
      - **the wrong validator set:** a vote from a validator not in the set at h, tested across a validator update so that the H + 2 lag is exercised.

      And the honest proposal, with the commit round's votes, is accepted.
   9. **Sign bytes.** The canonical precommit and vote-extension sign bytes reproduce test vectors taken from a real CometBFT node of the pinned version. This is tested in the CometBFT step, when the node is available.
   10. **Capacity** (Revision 3).
       - **A flood within one role:** a Byzantine holder submits 1,000 distinct checkpoints for its own role to every validator. An honest node's checkpoint for another role is still reported by every honest validator, forced, and recorded before its deadline.
       - **A full mempool:** with all `G_max` open roles holding a pending operation, the newest honest checkpoint is still reported and forced.
       - **The cap:** at `G_max` open roles, a new workflow's `roleAssignment` and an `assignCorroboration` are rejected, and a replacement after a missed deadline is applied.
       - **Same report:** two honest validators holding the same operations, received in different orders, produce identical extensions.
       - **The invariant:** a genesis file whose `G_max`, maximum operation size and block size limit break §10.6.3 item 6 is refused, and so is a later change of parameters that would break it.
       - **Oversized operations:** a deadline-sensitive operation above the maximum size is refused by `CheckTx`, and a proposal holding one is rejected.
   11. **One forced operation per role** (Revision 4).
       - **Split support:** four validators of equal power. For one role, the Byzantine validator and one honest validator report A, and two honest validators report B. Only the lower of A's and B's operation ids is forced: a proposal holding it and not the other is accepted, and one holding neither is rejected. This test fails on the rule of Revision 3, under which a proposal without both is rejected.
       - **Capacity under splits:** with `G_max` open roles, each with two operations split as above, the forced operations number `G_max` and fit the block, and the chain keeps making blocks.
       - **An honest role is not split:** for a role whose holder submitted one operation, a Byzantine validator reporting a different operation under the same role key does not make it a candidate.
       - **A wrong role key:** a proposal whose forced operation names a grant other than the role key it was forced under is rejected.
   12. **Answer-pending roles** (§11.5 Revision 6).
       - **A censoring proposer:** the Byzantine validator, whenever it proposes, leaves out a `publishAnswer` that every honest validator reports. Its block is rejected, and the answer is recorded below its answer deadline, so it is not recorded as missed (Revision 7).
       - **A minority cannot force:** a `publishAnswer` reported by validators with a third of the power or less is not forced.
       - **The role key:** a forced `publishAnswer` is checked against the grant of its role's contributing checkpoint, and a proposal where they differ is rejected.
       - **One operation per role:** two submissions of the same answer, by the node and by the requester, are one operation with one id, and a payload whose text does not match the checkpoint's `content_hash` fails `CheckTx` and is never reported.
       - **The cap:** open and answer-pending roles together never exceed `G_max`, and the forced operations of a block with `G_max` of them fit the invariant of §10.6.3 item 6.
       - **The deadline height** (Revision 7): a `publishAnswer` included in the block at the answer deadline is refused there, whoever proposes it, and the answer is recorded as missed in the same block; validators stop reporting it once that block is committed.
   13. **Applied, not only included** (§10.6 Revision 5). In every test of this item, each forced operation's result is *applied*, not only present. And:
       - **Reordering:** a node holds two open roles and submits a checkpoint for each; both are forced. A proposal that puts them in any order other than item 12's is rejected, and in the accepted block both are applied.
       - **Pre-emption:** a node submits a checkpoint and another of its signed operations. A Byzantine proposer includes the other one at h and leaves out the checkpoint; at h + 1 the checkpoint is forced and applied. This test fails on the rule before Revision 5, where the checkpoint is rejected as stale.
       - **A forced operation placed late:** a proposal that puts a non-forced operation before a forced one is rejected.
       - **Other operations in the block:** a block holding a forced checkpoint and other operations on the same workflow, placed after it, applies the checkpoint.
   14. **Recovering the last extended commit** (§10.6.7). On the simulated network:
       - every validator restarts after h is committed and before h + 1; block h + 1 carries the inclusion reports of h, and an operation they force is applied;
       - only one validator holds the extended commit of h; rounds with other proposers fail, and the block from that validator is committed, with no deadline missed;
       - a validator without it does not propose, and its votes still count.

   (Revised with §10.6 Revision 1; the first version tested n simulated validators in rotation against a deadline of n blocks. Items 8 and 9 added with Revision 2. Item 5 replaced and item 10 added with Revision 3. Item 11 added with Revision 4. Item 12 added with §11.5 Revision 6. Items 13 and 14 added with §10.6 Revision 5.)

With CometBFT (§5.1 step 2):
- item 3 is repeated by stopping one validator's process at each point, and it must rejoin with the same app hash as the others;
- item 6.1 is repeated with real proposers: a validator modified to leave out a reported checkpoint does not stop it being recorded before the deadline;
- item 6.8's round attack is repeated with real votes, from a height that committed in a later round;
- item 6.9 runs;
- item 6.14 is repeated with real processes: every validator is stopped between two heights and restarted, and the next block still forces; and a validator restored by state sync does not propose until it holds an extended commit (§10.6.7).

These items join step 1 of §9's build order (the split and the new clock). Item 6 uses the simulated network there; the CometBFT step repeats items 3, 6.1, 6.8 and 6.14 with real processes and runs item 6.9.

## 11. Amendment 2: blocks with several operations, the reveal, and determinism

- **Status:** **Accepted** (2026-12-17), by the owner, together with this ADR. Proposed 2026-12-16, from a review of §3 to §10 against the registry code. Nothing was built then. Its check (§11.7) is fixed here, before any code is written.

### 11.1 Context

The first build step runs one operation per block (§5.1), and under that condition the design reproduces Phase 1. A review of the design against `src/dgi/registry.py` found that several of its rules fail only once blocks hold several operations, and that the commit and reveal rules of §7 leave three gaps. Under the build order of §9, none of these would show until the CometBFT step. The findings, in order of weight:

1. **Some operations cannot be prepared for a block with other operations in it.** `roleAssignment`, `recordWithdrawal` and `assignCorroboration` carry the grants they issue. Each grant holds `valid_from` (the next height), `issuer_sequence` and `previous_state_hash` (the head hash just before the operation) (`_issue`). The registry recomputes the whole payload and refuses it unless it matches exactly. A client prepares the payload against committed state, so it is valid only if it is the first such operation in the very next block. Placed after another operation in the same block, or one block later, it is rejected, and preparing it again gives it a new operation id. This breaks:
   - forced inclusion (§10.6): `no_answer` and `withdrawn` are forced operations, two of them cannot both apply in one block, and an operation that is prepared again gets a new id, so the condition of §10.6.4 fails even for an honest node;
   - the second test of §9 item 2;
   - §4 item 2, which says that operations in a block share its height, while the head hash and the issuer sequence still change at every position.
2. **A requester can withhold the reveal selectively.** The requester sees the answers before it decides whether to reveal. A workflow without a reveal ends with no status and updates no records (§7.1). A requester working with a node can reveal only when the outcome helps that node, and so steer the paired records (configuration F) that decide eligibility in later draws. Requester keys are bound on first use (`_validate_workflow_registration`), so a rule that counts per requester id can be avoided with a new key.
3. **The reveal condition can leak the reference.** §7.1 allowed a reveal once every solving role "has recorded its contribution or reached a liveness event". After a liveness event, the role moves on to a replacement, who can still be answering.
4. **The comparison check has no deterministic bound.** The comparison checks call `sympy.simplify` (`verification/math_sympy.py`). It has no work counter, so §7.3's limit counted in work done does not exist yet. A node can submit an answer built to make it run for a long time, inside `FinalizeBlock`, on every validator. sympy's results can also depend on set iteration order, which depends on `PYTHONHASHSEED`.

Smaller findings are in §11.6.

### 11.2 Operations carry the request; the state machine works out the effects

1. **The request is the operation.** These operations carry only what their submitter decides:

   | Operation | Carries | Worked out by the state machine |
   |---|---|---|
   | `roleAssignment` | `network_id`, `workflow_id` | the draw, its proof and the grants |
   | `recordWithdrawal` | the withdrawal `body` and its `signature` (empty for a missed deadline) | the replacement and its grant |
   | `assignCorroboration` | `network_id`, `workflow_id`, `signature` (before ADR 0005 §6: `contents`) | the third solver and its grant |

   The state machine computes the effects when it applies the operation, from the state at the operation's position in the block, with the code that recomputes them today (`prepare_role_assignment`, `prepare_withdrawal`, `prepare_corroboration`). It records them in the state and as the operation's result.
2. **Grant fields at the block's height.** `valid_from` is the height of the block being executed (§4 item 2). `previous_state_hash` is the head of the operation hash chain at the end of the previous block, not at the previous position. `issuer_sequence` is still counted per position; the state machine counts it, so no submitter has to predict it.
3. **The operation id is the request's.** The ordering layer, the duplicate check and the inclusion reports (§10.6.3 item 2) use it. Two copies of one request are the same operation, whenever and by whomever they were submitted. A signed `no_answer` or `withdrawn` keeps one id from the moment its holder signs it, so the condition of §10.6.4 holds for an honest node. (Amendment 13, §30, accepted: the duplicate check keeps only the block's own ids; a later copy is refused by the one-time key its operation used up.)
4. **Only applied operations count as used.** A rejected operation stays in its block with its code (§3.4), but its id does not enter the set of used ids. A request refused at the open-role cap (§10.6.3 item 11), or a draw submitted before its seed exists, can be submitted again unchanged. A signed request is valid only while its signer holds the role it names, so this gives a replay nothing its signer did not sign for. (Amendment 13, §30, accepted: there is no set of used ids; an operation refused at the cap uses up no one-time key, so it can still be sent again.)
5. **The Phase 1 log is unchanged.** The applied-operations log of §3.5 writes each of these operations with its full payload, request and effects together, in the Phase 1 entry format. With one operation per block, `valid_from` is `height + 1` and the previous block's chain head is today's `head_hash`, so the log is identical to Phase 1's and §9 item 1 still holds.
6. **Clients.** The `prepare_*` functions stay as queries that show what a request would produce against committed state. Nothing requires a client to call them before submitting.

Checkpoints, registrations, calibration operations and syntheses need no change. Their validity does not depend on their position, apart from deadlines and signer sequences, which are meant to. A checkpoint for a role is deadline-sensitive and carries no signer sequence (§10.6.3 item 13), so for it only the deadline counts.

**Considered and not chosen.**
- **Proposers complete the payloads.** The proposer knows the positions, so it could fill in the effects. But then the operation id that validators report (§10.6) is not known until a proposer has placed the operation, and forced inclusion has nothing stable to report.
- **One such operation per block.** It keeps today's payloads, but a block could then hold one forced withdrawal, while §10.6.3 item 6 guarantees room for every forced operation.

### 11.3 The reveal waits until no role is open

(Revised by §11.5 Revision 4: the reveal waits until no role of the workflow is open, the review included, where the first version of this section said "no solving role". Revealing while the review is open would show the reviewer the reference and the answers before it reviews, and its calibration (ADR 0002) would measure nothing. Revision 4 first changed only this note and §7.1; the rule below is now worded to match.)

§7.1 item 2 now reads: the reveal is accepted only if **no role of the workflow is open**, the hypothesis, the derivation and the review alike, as §10.6.3 item 11 defines an open role. A role whose holder missed its deadline is not open, but its replacement's role is, so the reveal waits for the replacement too.

Once the reveal is accepted, no role can open again in that workflow:
- every role, the review included, has a contribution or a liveness event, so there is nothing to replace;
- a third solver is never drawn on a task with an objective check (ADR 0006 §7; `_check_agreed` refuses it), and only those tasks have a reveal.

### 11.4 A requester who does not reveal

The leak cannot be closed without taking the reveal out of the requester's hands (see the last item). This amendment makes withholding public and limits it.

1. **A missed reveal is recorded.** The reveal deadline counts from the workflow's **settlement height**: the height of the last `publishAnswer` if every contributed answer is published below the answer deadline, and otherwise the answer deadline itself (§11.5.2 item 1; Revision 5 of §11.5, made independent of anyone's act by Revision 7). So a node that withholds its answer does not shorten the requester's time, its silence is never the requester's missed reveal, and the reveal deadline starts whether or not anyone acts. Once a workflow's reveal deadline has passed without a reveal, anyone may submit `missedReveal` (unsigned and recomputed, like a missed deadline). The state machine checks it against the height. It ends the workflow with no status and adds one to the requester's operator's count of missed reveals. The solving nodes' contributions are not liveness events: they answered.
2. **Requesters of checked work are tied to an operator.** A workflow with a real check (§7.1 item 1) may be registered only by a requester that a registered operator has registered with a signed `registerRequester` operation. Workflows without a check keep today's rule.
3. **A gate on missed reveals.** Once the requesters of an operator have 20 workflows with a real check past their reveal deadline, an operator with more than 10% of them missed may not register new workflows with a real check until the share falls to 10% or less. This works like ADR 0004's liveness gate, and its numbers are fixed here in the same way: a published threshold that the owner may change with data. Revealing more later is how the share falls; a missed reveal is never removed. *Corrected by §44 (accepted 2026-12-26): refusing every registration left an operator no way to reveal more, so it may register one such workflow at a time.*
4. **What it leaves.** Below the gate, an operator can still withhold one reveal in ten, and choose which. Its missed reveals are public, with the workflows they concern. Removing the choice needs a reveal that happens without the requester: the checks encrypted at registration so that the network can decrypt them once no role of the workflow is open, the review included (§11.3), for example by a threshold of validators. That depends on the beacon ADR (§8), which may bring the threshold keys, and is left to it.

### 11.5 Comparison checks inside consensus

- **Revision 1** (2026-12-17), after the owner's review. The first version said that two rational expressions "are compared exactly" at points derived from the salt, and that "the range of the points makes a false match less likely than 2⁻⁶⁴". Comparing values at points is a probabilistic identity test, not a proof of equality, and a range alone does not give a bound: the bound depends on the degree of the polynomial tested and on the number of points. Revision 1 specifies the test (§11.5.1) and changes how records describe its result (§6.3).
- **Revision 2** (2026-12-17), after the owner's review: the points' randomness. Revision 1 derived the points from the requester's salt, and rested the bound on two assumptions the protocol cannot enforce. A 128-bit salt need not hold 128 bits of entropy; the protocol can check its length, not how it was chosen. And a requester can try as many salts as it can hash offline, so the grinding bound of 2⁻⁶⁸ followed from an assumed limit of 2⁴⁰ tries, not from the protocol. Revision 2 takes the points from a beacon round that is fixed by number when the last solving role closes, and published only after that (§11.5.1 item 3). The requester commits before the round exists, so it has nothing to grind, and the bound needs no limit on tries. The salt only hides the reference (item 6). Until the beacon ADR replaces the stand-in, whose rounds anyone with its seed can compute, there is no identity test (item 9).
- **Revision 3** (2026-12-17), after the owner's review: selective reveal. Under Revision 2, r\* was named when the last solving role closed, before the reveal, so the requester could compute the points, see whether a wrong answer would pass, and reveal only when it would. Withholding creates no false equality: each wrong answer still passes with probability at most ε. But it hides the failing tests, so among completed workflows the share of false equalities has no bound, and the ε in a record could be read as a statement it is not. The §11.4 gate does not prevent this, since wrong answers can be far fewer than the 10% an operator may withhold. Revision 3 names r\* from the height at which the reveal is committed (§11.5.1 item 3). Whenever the requester decides to reveal, r\* has not been published, so its decision cannot depend on the points, and ε bounds the chance of a false equality for every workflow that completes (item 6). Revision 2's text said withholding "cannot make a wrong answer pass"; that was true of one workflow and incomplete for the completed ones.
- **Revision 4** (2026-12-17), after the owner's review: completion, and the federation-wide bound.
  - **Completion.** Revision 3 treated the reveal as fixing whether a workflow completes. But the test needs the answers' contents, and until now only a synthesis carried them; checkpoints carry hashes. So the test could run only when someone submitted a synthesis, after r\* was public, and submitting syntheses selectively would choose which outcomes were ever recorded. That leaves each test's bound intact, but biases any dataset or report that counts synthesized workflows. Revision 4 separates three events (§11.5.2): the reveal fixes every input of the test and puts the workflow in the population; settlement is done by the state machine with no operation, and records update from it; a synthesis must use the settled outcomes and cannot remove or change them. The reveal also waits for the review role now (§11.3).
  - **The federation-wide bound.** ε bounds one test. Across N tests, the chance that at least one wrong answer passes is bounded by the sum of their bounds, not by ε (§11.5.1 item 8).
- **Revision 5** (2026-12-17), after the owner's review: who answers for a withheld answer. Under Revision 4, a reveal lacking a contributed answer was refused, so a solver that withheld its answer contents blocked the reveal, and the requester was charged with the missed reveal. That punished the wrong party, and let a solver keep its own answer from ever being tested. No rule can tell, from the ledger, whether a node failed to send its answer or a requester failed to pass it on. Revision 5 makes that question unnecessary: publishing a contributed answer is its node's duty, with a deadline; a node that misses it is charged with a liveness event (`missedAnswer`); and the reveal then proceeds without that answer (§11.5.2 item 1). The reveal deadline starts only once every answer is settled either way (§11.4 item 1). `publishAnswer` is forced like a checkpoint, so a proposer cannot make an honest node miss its answer deadline (§10.6.3 items 1 and 11).
- **Revision 6** (2026-12-17), after the owner's review: three inconsistencies left by Revision 5.
  - **§7.1** still required every contributed answer itself, which a missed answer cannot meet. It now accepts an answer carried, published or recorded as missed.
  - **Forced inclusion** reached `publishAnswer` only in §10.6.3 items 1 and 11. Items 2 to 6, which report and force operations, and the guarantee of §10.6.4 still spoke of open roles, so nothing forced a `publishAnswer` and an honest node could still be charged through censorship. They now speak of **roles with a deadline**, open or answer-pending, with each role's deadline defined in item 1.
  - **Carried answers.** §11.5.2 said that a requester carrying an answer never relieves the node, yet `missedAnswer` applied only to an answer neither published nor carried. Revision 6 keeps the second rule and states it as the duty: an answer must be on the ledger by its deadline, by whoever submits it. `publishAnswer` now needs no new signature (the checkpoint's `content_hash` already binds the text), anyone may submit it, and each answer-pending role has exactly one valid one, which is also what lets §10.6.4 cover it without the one-operation condition.
- **Revision 7** (2026-12-17), after the owner's review: the answer deadline bound nothing. Whether an answer was missed depended on someone submitting `missedAnswer`, not on the height, and no validity rule checked the deadline. So:
  - a reveal committed after the deadline could still carry the answer, and §7.1 accepted it;
  - a standalone `publishAnswer` after the deadline was valid too, and in a block with a `missedAnswer`, block order decided which counted;
  - with no `missedAnswer` submitted, the reveal deadline, counted from it, never started, so a requester could hold a workflow open and publish an answer late.

  Revision 7 makes the deadline a validity rule for `publishAnswer` and for carried answers (§7.1 item 2, §11.5.2 item 1), has the state machine record a missed answer itself at the deadline, and counts the reveal deadline from the workflow's settlement height, which no one can push past the answer deadline (§11.4 item 1). `missedAnswer` is no longer an operation.
- **Revision 8** (2026-12-17), after the owner's review: a round not yet recorded may already be published. Revision 3 named r\* as the highest round recorded at h_rev plus a margin Δ. But rounds reach the ledger only when submitted, nothing forces them in, and so the recorded rounds can lag the published ones by any amount. A requester can then see r\*'s value before it reveals, and reveal only when a wrong answer would pass. Revision 8 states what the beacon must provide, a round's value unknown anywhere at the height that names it (§11.6 item 1), names two designs that provide it, rejects naming from what is recorded, and changes §8 and §11.5.1 items 3 and 6 to match. The same holds for role draws. Nothing runs differently now: there is no identity test under the stand-in beacon (§11.5.1 item 9).
  - **A test correction** (2026-12-17), after the owner's review. §11.7 item 7 still tested selective reveal with a requester that could compute r\*'s points at its decision, and two of its tests still named rounds from what is recorded. The selective-reveal test is now two: one checks, under an adversary controlling the recording lag, that the round named at h_rev is unpublished, and one checks the bound for a requester that decides from everything published before h_rev. No rule changed.

1. **The state machine runs a bounded comparison, not today's `check`.** The build writes it, under these rules:
   - **Input limits before parsing.** Today's limits stay: 400 characters, and the character and identifier allow-lists of `safe_parse`. Parsing does not evaluate: integers and exponents above a fixed size, and expression trees above a fixed number of nodes, stop the comparison.
   - **No call without a bound.** The bounded comparison calls none of `simplify`, `nsimplify`, `solve` or any other function whose running time has no bound.
   - **A step counter.** The comparison counts its own steps, and stops at a fixed limit. The same input stops at the same step on every validator.
   - **Exact arithmetic, and a stated error.** It never uses floating-point arithmetic. Values without variables are compared exactly. Expressions with variables are compared by the probabilistic identity test of §11.5.1, which uses exact arithmetic and states its error bound in the record. (Revision 1. The first version called this an exact comparison.)
2. **What it cannot settle is attested.** If the bounded comparison stops, or does not cover a kind of check (an antiderivative, say), the check is settled as an executed check is: by checker attestations of today's comparison (§7.4). The record's `outcomes` is then `attested`, not `recomputed`. This replaces the `inconclusive` of §7.3's first version: a hard expression is a reason for slower settlement, not for a different outcome.
3. **The environment is part of the application's version** (§5.4): the Python version, the versions of sympy and mpmath, and `PYTHONHASHSEED=0`. A validator whose process differs in any of them refuses to start.
4. **Measured, not assumed.** §9 item 7 now also reports how many comparison checks were `recomputed`, by method (`exact` or `identity_test`), and how many fell back to `attested`. It sets no threshold for the shares. Outcomes must still differ in 0 cases.
5. **`high_stakes` does not rest on a probabilistic test.** Under `high_stakes` (ADR 0003 §7), an identity test that finds two expressions equal does not settle the check; it is settled by attestation (§7.4), as a check the bounded comparison does not cover. A finding that they differ settles it, since it is a proof. Other policies accept `identity_test`. (Revision 1.)

#### 11.5.1 The identity test (Revision 1)

The test decides whether an answer f and a reference g, both rational expressions, are the same rational function. It finds a difference with certainty, and equality with a stated probability of error.

1. **What it covers.** Expressions built from integer literals, the allowed variables of `safe_parse` (k ≤ 9 of them), `+`, `−`, `×`, `÷`, and integer literal exponents m with |m| ≤ 64. Anything else (`sqrt`, `sin`, `exp`, `log`, `Abs`, `pi`, `E`, `I`, `oo`, a symbolic or fractional exponent) is not covered, and the check falls back to attestation (§11.5 item 2). Numbers without variables are a case of it with k = 0.
2. **A degree bound, from the tree.** Each node of an expression tree gets a pair (n, d): a bound on the total degree of its numerator and of its denominator, written as a fraction of polynomials without cancelling anything. Bottom up:

   | Node | (n, d) |
   |---|---|
   | integer literal | (0, 0) |
   | variable | (1, 0) |
   | a + b, a − b | (max(nₐ + d_b, n_b + dₐ), dₐ + d_b) |
   | a × b | (nₐ + n_b, dₐ + d_b) |
   | a ÷ b | (nₐ + d_b, dₐ + n_b) |
   | aᵐ, m ≥ 0 | (m·nₐ, m·dₐ) |
   | aᵐ, m < 0 | (\|m\|·dₐ, \|m\|·nₐ) |

   With f = N_f / D_f and g = N_g / D_g written this way, f and g are the same rational function exactly when the polynomial P = N_f·D_g − N_g·D_f is the zero polynomial. P has total degree at most **D = max(n_f + d_g, n_g + d_f)**. The test never expands P; it only bounds its degree. If D > 2¹⁰, the check is not covered and falls back.
3. **The points.** The test uses **t = 2** points, drawn from a beacon round fixed after the answers and after the reveal (Revisions 2 and 3):
   - **h_close** is the height of the block in which the workflow's last solving role closes, by a contribution or a liveness event. After it, no solving role is open (§11.3), and every answer is fixed by its checkpoint.
   - **h_rev** is the height of the block in which the reveal is committed. A reveal is accepted only after h_close (§11.3), so h_rev > h_close.
   - **r\*** is a beacon round named by number at h_rev, by a rule the beacon ADR (§8) fixes, that meets the property of §11.6 item 1: its value is unknown at h_rev to anyone outside a coalition with less than a third of the voting power. A proposer cannot choose r\*, since it is named by number. (Revision 3. Revision 2 named r\* from committed state at h_close, before the reveal. Revision 8: Revision 3 named it as "the highest round recorded at h_rev plus a margin Δ", which does not meet the property; see §11.6 item 1.) (ADR 0009, §3 item 12: on a network whose genesis names drand, r\* is named by block time as ADR 0009 §3 item 3 fixes, and its value is unknown at h_rev to anyone outside a threshold of drand's members; the choice of r\* still needs a coalition with less than a third of the voting power.)
   - Coordinate i of point j is the integer formed by the first 64 bits of SHA-256(`"dgi-identity-test-v2"` ‖ network id ‖ workflow id ‖ the value of round r\* ‖ j ‖ the name of variable i), with each field length-prefixed. So each coordinate is taken from **S = {0, 1, …, 2⁶⁴ − 1}**, |S| = 2⁶⁴.
   - The test runs once round r\* is final in the ledger (§6.2); the reveal, which carries the answers, precedes it. It runs at settlement, with no operation submitted (§11.5.2, Revision 4).

   (Revision 1 derived the points from the salt.)
4. **Evaluation.** Both trees are evaluated at each point with integers as unreduced numerator and denominator pairs: no floating point and no gcd, so the work depends only on the tree and the point.
   - A point is **bad** if any division, or any negative power, meets a zero value on the way. If any point is bad, the test does not decide, and the check falls back to attestation. Bad points are never replaced by others, so the bound of item 5 needs no conditioning on which points were used.
   - If no point is bad, every syntactic denominator is nonzero there, so D_f·D_g is nonzero there, and f and g have equal values at the point exactly when P is zero there.
   - A denominator that is zero everywhere, such as `1/(x − x)`, makes every point bad, so the check always falls back.
5. **The decision, and its error.**
   - If f and g differ at any good point, P is not the zero polynomial: **they differ, with certainty.** The outcome's method is `exact`.
   - If they agree at both points, the outcome is that they are equal, with method `identity_test`. By the Schwartz–Zippel lemma, a nonzero polynomial of total degree at most D vanishes at a point drawn uniformly from Sᵏ with probability at most D / |S|. The two points are independent, so the probability that a wrong answer passes is at most **ε = (D / 2⁶⁴)ᵗ**. With D ≤ 2¹⁰ and t = 2, ε ≤ 2⁻¹⁰⁸.
   - The record stores the bound for the actual D, as log₂ ε = t·(log₂ D − 64), not a fixed figure.
   - With k = 0, P is a constant and D = 0: the comparison is plain exact rational arithmetic, and its method is `exact`.
6. **Why the points are unpredictable enough** (Revisions 2 and 3). The bound of item 5 holds if the points are uniform and independent of the answer f, the reference g, and whether the workflow completes. All three are fixed before round r\* is published: g by the commitment at registration (§7.1), f by its checkpoint at or before h_close, and completion by the reveal at h_rev. So the bound holds over the beacon's randomness alone. The assumptions are:
   - **The beacon is unpredictable and unbiasable:** no party, the requester, a node, a validator or a proposer included, can know or influence a round's value before it is published. The beacon ADR (§8) must provide this, for example with a threshold beacon. The record names the beacon.
   - **r\* is unknown when h_rev is committed** (item 3), in the sense of §11.6 item 1: published nowhere, on the ledger or off it, and not computable by a coalition with less than a third of the voting power. Being not yet recorded is not enough (Revision 8). Since h_rev > h_close, the answers are fixed before r\* is known too. (ADR 0009, §3 item 12: on a drand network, read "not computable outside a threshold of drand's members".)
   - **SHA-256 is modelled as a random oracle**, so its first 64 bits over the round's value are uniform on S and independent across j and i. The record names this assumption.
   - (ADR 0009, Amendment 1: on a drand network a coalition able to stall consensus at a boundary can choose r\* among a few candidate rounds, each unpublished when the answers were fixed. The record counts them as k, and the bound becomes k · ε by the union bound; the stated assumption names the stall and partial synchrony.)

   What the requester can and cannot do:
   - **It cannot grind.** It commits the reference and the salt before r\* exists, so no choice it makes can depend on the points. The bound needs no limit on how many salts it tries.
   - **It cannot select by the test's outcome** (Revision 3). Whenever the requester decides to reveal, and whenever a proposer includes the reveal, r\* is a round not yet published anywhere (§11.6 item 1). Choosing when to reveal only chooses which unpublished round becomes r\*, which tells it nothing. So its decision can depend on the answer and the reference, but not on the points, and for every workflow that completes, the probability that a wrong answer is recorded as equal is at most ε, whatever its strategy.
   - **It can withhold, without biasing the test.** A requester that expects an answer to be wrong can decline to reveal. That ends the workflow without a status, which §11.4 records and gates, and it produces no false record. If it reveals instead, the test finds a wrong answer with probability at least 1 − ε.

   (Revision 3. Revision 2 named r\* at h_close, so the requester learned r\*'s value before revealing. It said withholding "cannot make a wrong answer pass", which holds for one workflow, but a requester that revealed only when a wrong answer would pass made the share of false equalities among completed workflows unbounded.)
   - **It can leak,** as before. A requester can tell a node the reference answer, which §7.5 leaves trusted; nothing in the test depends on the requester beyond that.

   **The salt only hides the reference** in the commitment. Its entropy cannot be enforced: the protocol sees a string, not how it was chosen. A low-entropy salt lets anyone recover a small reference (an integer, say) from the commitment by trying candidates, which is the requester leaking the reference, a trust §7.5 already states. A reveal whose salt is shorter than 128 bits is refused, but this check only catches mistakes; it does not show entropy, and nothing in the error bound rests on it.
7. **Bounded work.** With 64-bit coordinates, D ≤ 2¹⁰ and the input limits of §11.5 item 1, every integer met in evaluation has a bounded bit length. The step counter charges each multiplication the product of its operands' bit lengths, and each addition or comparison their sum, so its limit bounds the real work done, not only the number of operations. The build fixes the limit and records it here.
8. **What the record claims.** An `identity_test` outcome is probabilistic verification with exact arithmetic. Reports and records name it so, with ε, the beacon round r\* (Revision 2) and the reveal's height h_rev (Revision 3), and never describe it as exact equality. Anyone can check from the ledger that r\* was named from committed state at h_rev. What ε bounds, precisely: for a workflow whose reveal was committed before r\* was published, the probability that a wrong answer is recorded as equal. It is not a claim about any one record after the fact, and it holds for completed workflows as a whole, since none was completed by a decision that could see the points. (ADR 0009, Amendment 1: on a drand network each identity test records its round's number of candidates k, and the bound it states, and each report's sum, uses k · ε.)

   **Per workflow and across the federation** (Revision 4). The bound above is per workflow: ε_i bounds the chance that a wrong answer passes test i, under the assumptions of item 6. It is not a bound on the chance that some wrong answer passes somewhere in the federation. For N settled identity tests:
   - **P(at least one false equality) ≤ Σ ε_i ≤ N · max ε_i**, by the union bound, which needs no independence between the tests;
   - **the expected number of false equalities is at most Σ ε_i**, by linearity of expectation, again with no independence.

   N is the number of identity tests settled in the ledger, which anyone can count. A report that makes a claim about a set of workflows states Σ ε_i over that set, not a single ε. With ε_i ≤ 2⁻¹⁰⁸, N = 2⁴⁰ tests give at most 2⁻⁶⁸. A federation that wants a smaller bound for its expected volume raises t, a protocol parameter: with D ≤ 2¹⁰, each further point multiplies ε_i by at most 2⁻⁵⁴.
9. **No identity test under the stand-in beacon** (Revision 2). The stand-in's rounds can be computed in advance by anyone with its seed (§8), so they meet neither assumption of item 6. Until the beacon ADR is accepted, the state machine does not run the identity test: a comparison of expressions with variables is not covered, and falls back to attestation (§11.5 item 2). Comparisons without variables, and the identity test as code, are unaffected; its unit tests (§11.7 item 7) use fixed round values. The replays of §9 item 7 therefore report every comparison of expressions with variables as `attested`. (ADR 0009, §3 item 12: this holds only on networks whose genesis names the stand-in; on a drand network the test runs on r\*.)

#### 11.5.2 Reveal, settlement and synthesis (Revision 4)

A workflow with a real check passes through three events. Each is fixed by the state machine, and none depends on a later choice by anyone.

1. **The reveal (h_rev) fixes the test's inputs, and puts the workflow in the population.**
   - `revealChecks` carries the checks and the salt (§7.1) and, for every solving role that contributed, the answer contents its node signed. The state machine checks each against the signed checkpoint, as it checks a synthesis's contents (ADR 0006 §2).
   - **The answer must reach the ledger by its deadline, and that is its node's responsibility** (Revisions 5 and 6). Once no role of the workflow is open, each solving role whose node contributed has an **answer deadline**, a number of blocks set in the workflow's requirements; the default is left to the build, and it is at least the 3 blocks of §10.6.3 item 9. Before it, the answer's text must be on the ledger: committed at a height **below the answer deadline**, the convention of role deadlines (§10.6.4). Every solving role of a workflow gets its answer deadline at the same height, counted from the block in which no role of the workflow is open any more, so it is one height per workflow, known as soon as that block is committed. The node is responsible because it is the one party certain to hold the text; but what counts is that the text is there, not who put it there.
   - **`publishAnswer` carries no new signature, and anyone may submit it** (Revision 6). Its payload is the network id, the workflow id, the role and the answer's text. It is valid if the text's `content_hash` equals the one in the role's contributing checkpoint, which the node signed when it answered, **and it is committed below the answer deadline**. At or after the deadline it is refused, by `CheckTx` and again when the block is applied, whoever submits it (Revision 7). The node, the requester or anyone else holding the text may submit it. Carrying the answer in the reveal is the same act, bundled, and has the same deadline (§7.1 item 2). So each answer-pending role has **exactly one valid `publishAnswer`**, its id fixed by the checkpoint; copies are duplicates (§3.4). It is a deadline-sensitive operation, forced like a checkpoint (§10.6.3 items 1 to 6 and 11).
   - **A missed answer is recorded by the state machine, at the deadline** (Revisions 5 and 7). When it applies the block at the answer deadline, the state machine records as missed every contributed answer whose text is not on the ledger. No operation triggers it and none can prevent it: whether an answer was missed is a function of the committed blocks and the height. (Revision 5 had anyone submit `missedAnswer` past the deadline. Until someone did, the answer stayed pending: a late `publishAnswer` or reveal could still put it on the ledger, so the deadline bound nothing, and the reveal deadline, counted from the last `missedAnswer`, never started.) A missed answer is a liveness event for that node under ADR 0004: never scored, counted in its liveness record, and counted by the liveness gate (ADR 0004 §3 item 9) as a grant that ended without its answer. The record keeps it apart from other liveness events, as **withheld after answering**: the node had committed to an answer in its checkpoint, which is a stronger signal than silence.
   - **The reveal needs every contributed answer settled, one way or the other** (Revision 5). It is accepted only if each is carried in it, published, or recorded as missed. Below the answer deadline, it may carry answers not yet published; at or after it, every answer is already published or missed, so it carries none it may add (Revision 7). A role whose answer was missed has nothing to test; its outcome is the liveness event, and nothing is scored for it.
   - **No one can make another party pay** (Revision 5). A node can always publish its own answer, so a requester cannot make an honest node look silent by leaving its answer out. A node cannot cause the requester's missed reveal, since the reveal deadline starts only at the workflow's settlement height (§11.4 item 1). No one can delay that height past the answer deadline, so the requester cannot hold a workflow open by waiting (Revision 7).
   - **A requester that publishes a node's answer shields nothing from the test** (Revision 6). If the requester carries or publishes an answer its node did not, the node is not charged with a missed answer: the answer is on the ledger and is tested and scored like any other. Revision 5 said carrying "never relieves the node", while `missedAnswer` applied only to an answer neither published nor carried; the two did not agree. The rule now is the second: the node is charged exactly when its answer is missing at its deadline, and it can always prevent that itself. What the requester can do for a node is only to put its answer to the test.
   - **The answers are still fixed before the points.** Each answer's hash is in its checkpoint, at or before h_close, and r\* is named at h_rev, after every answer is published or missed. A node decides whether to publish without knowing the reference or the points.
   - **What remains** (Revision 5). A node that expects its answer to fail can withhold it, and take a liveness event in place of a failure. This is the trade ADR 0004 accepted for silence: the liveness gate limits such a node, but nothing marks it as a weak solver. Closing it needs answers that no one can withhold: contents encrypted to the network at checkpoint time, decryptable once no role is open. That depends on the beacon ADR's threshold keys, as the automatic reveal of §11.4 item 4 does, and is left to it.
   - After h_rev nothing that the test reads can change: the checks, the answers and the round r\* are all fixed, and r\* is not yet published (§11.5.1 item 3). **A revealed workflow is in the population** that ε and every report counts, whatever happens to it afterwards.
2. **Settlement needs no operation.**
   - At the end of the first block in which r\* is final, the state machine runs the bounded comparison (§11.5) for every revealed workflow waiting on that round, and records its outcomes in state: the outcome, its method, ε, r\*, h_rev and the settlement height. (Amendment 9, §26, accepted: "at the end of the first block in which r\* is final" becomes "at the end of the first block from then on with room in the settlement queue". A revealed workflow joins the queue in reveal order, and each block runs at most `max_comparisons_per_block` comparisons from its front.)
   - A check the bounded comparison does not settle falls back to attestation (§11.5 item 2), and settles at the end of the block in which the attestations of §7.4 item 2 are met, in the same way.
   - A settled outcome is final and never changed. It is in the state, and in the app hash (§11.6 item 5), whether or not anyone ever submits a synthesis.
   - Settlement is bounded work: each comparison stops at its step limit. The build measures the most settlements one block can hold and records it here. (Amendment 9, §26, accepted: the build found no limit on the number of comparisons in a block (§24.3); the cap on comparisons per block bounds it.)
3. **Records update at settlement.** For a workflow with a real check, the solvers' records (ADR 0001, configuration F) update from the settled outcomes, in the block where they settle, not from the synthesis. This changes "the first synthesis counts" (START_HERE §3 item 6) for these workflows: a synthesis can no longer decide whether a solver's failure is counted. Workflows without a check are unchanged; their outcomes are derived from the answers when the synthesis is recorded (§6.3), as before.
4. **The synthesis consumes the outcomes and cannot change them.**
   - It is recomputed from the signed contents as today (ADR 0006 §2), and the state machine refuses one whose outcomes differ from the settled outcomes.
   - It adds what settlement does not: the review, its calibration, and the workflow's status under its acceptance policy.
   - The synthesis gets a deadline, in blocks after settlement, set in the workflow's requirements; the default is left to the build. Past it, anyone may submit `missedSynthesis` (unsigned and recomputed). It counts in the requester's operator's public record, next to its missed reveals (§11.4). The workflow's status is then the one the synthesis rules give from the settled outcomes with no review; a policy that requires a review accepts nothing. The review's calibration is not recorded, and the ledger shows that it is missing.
5. **Reports count by reveal.** A report over workflows with a real check counts every revealed workflow, and states separately the missed reveals and the missed syntheses. It never counts only the synthesized workflows.

**Considered and not chosen.**
- **Answers on the ledger with each checkpoint.** It would fix them earlier, but the derivation solver would then see the hypothesis's answer before answering, and the solvers must answer blind (ADR 0001).
- **Answers released only by their nodes after the reveal.** A node could then see r\* and withhold an answer that would fail.
- **The requester answers for every missing answer** (Revision 4). It charges the requester for the node's silence, and lets a node block a test of its own answer at no cost to itself.
- **Deciding blame from the parties' claims.** A requester saying it never received an answer, and a node saying it sent one, cannot be told apart from the ledger. Making publication the node's own act removes the question (Revision 5).
- **Keeping `missedAnswer` as an operation, with its validity set by the height** (Revision 7). A late publication would then be refused, but an answer missed with no `missedAnswer` submitted would stay pending, and the reveal deadline, which counts from it, would never start. Recording it at the deadline needs nobody to act.
- **Charging the node whenever it did not publish, even if the requester did** (Revision 6). The node's record would then depend only on its own act, but a node whose answer was tested and scored would be charged with a liveness event, though nothing was kept from the test. The liveness gate is for answers kept from tests.

### 11.6 Smaller changes

1. **The beacon round must not be steerable by the proposer.** `seed_for` takes the first round included at or after h + k. With a public beacon, a proposer knows a round's value before it decides whether to include it before or after h + k, and so chooses between two seeds: ADR 0001 §4.3's "decline to redraw", through block contents. The stand-in is predictable anyway, so nothing changes now.

   **One rule for every use of beacon randomness** (clarified with §11.5 Revision 5; the first version spoke of "the round a workflow uses" as if there were one):
   > A use of beacon randomness names its round **by number**, from committed state, at a height its own rule fixes. That height comes after every choice the round must not influence, and the round is published only after that height is committed. A round is never "the first one included after" a height.

   **What "published" means** (§11.5 Revision 8). A round is published once its value is available to anyone, anywhere: not once it is recorded on the ledger. The requirement is therefore:
   > At the height that names it, a round's value is unknown to everyone outside a coalition holding less than a third of the voting power, whatever has or has not been recorded.

   **Naming a round from what is recorded does not meet it.** Beacon rounds reach the ledger only when someone submits them, and nothing forces them in (§10.6 covers roles, not rounds). So the highest round recorded can lag the rounds already published, by any amount. A requester can refrain from submitting rounds, or a proposer can leave them out, until the round that a reveal would name is already public outside the chain. The requester then evaluates f and g at its points, and reveals only if they agree. No margin Δ fixed in advance bounds a lag that nothing bounds. (Revision 3 of §11.5 named r\* this way, with a Δ to cover "whatever the lag in including rounds"; that cannot be met.)

   **Two designs meet it.** The beacon ADR (§8) chooses one:
   - **(a) A threshold beacon run by the validators.** Their shares ride in vote extensions (§10.3 item 4). The value for height h exists only once shares carrying the threshold are combined, at h, so being produced and being published are the same event. With the threshold above a third of the voting power, no coalition below a third can compute it earlier.
   - **(b) An external beacon, with the round named by time.** The round is the one the beacon schedules at the block's BFT time, plus a margin for clock error. CometBFT's BFT time is bounded by the honest validators' clocks, so a round named this way is in the future, whatever was recorded. This would be the one place the state machine reads block time (§4), and the beacon ADR must say so.

   An external beacon whose rounds are named from what is recorded is not chosen. Until the beacon ADR is accepted, §11.5.1 item 9 holds: no identity test under the stand-in beacon. ADR 0009 (accepted 2026-12-23) chooses design (b) with drand `quicknet`: under it, the requirement reads "unknown to everyone outside a threshold of drand's members", and the round is chosen by block time, which a coalition with less than a third of the voting power cannot move outside the honest clocks. A named round is reported and forced like a role's operation (ADR 0009 §3 item 5). Vote extensions still carry inclusion reports and nothing else.

   The uses so far, each with its height:

   | Use | Its round is named at | Choices it must not influence |
   |---|---|---|
   | **Role draws** (ADR 0001) | the workflow's registration | the requester's choice to register, and the workflow's id and requirements (ADR 0001 §4.1) |
   | **Identity-test points** (§11.5.1 item 3) | h_rev, the reveal | the answers, the reference, and the requester's choice to reveal (§11.5 Revisions 2 and 3) |

   For role draws, the round must also be unpublished when the registration is committed. Otherwise a requester could see the round and then decide whether to register, and grind the draw as ADR 0001 §4.1 forbids. The requirement above applies to both uses, with the same two designs; a draw's round named from what is recorded fails it in the same way (§11.5 Revision 8). The beacon ADR (§8) fixes how each use names its round, and any new use of beacon randomness names its own height in this table.
2. **The first build step has two modes.** In **replay mode**, the single-validator orderer makes no empty blocks and the runner advances heights with beacon rounds, as today (`workflow.py`, `_assign` and `_wait_out`). Only in that mode can §9 item 1 come out identical: moving to empty blocks changes the heights of the beacon rounds, and so the draws. In **clock mode**, empty blocks advance time and no beacon round is submitted for the purpose; §9 item 6 runs in it. The CometBFT replays of §9 item 3 run in replay mode, with empty blocks turned off and one operation per block.
3. **A forced operation that the proposer does not hold.** Extensions carry operation ids. If more than a third of the voting power reports an operation that the next proposer has not received, that proposer cannot build a block that passes §10.6.3 item 4, and the round fails. The validators that reported the operation hold it, and CometBFT's mempool gossips it on, so a later round's proposer has it. Deadlines count blocks, and a failed round makes none, so no deadline is missed. The cost is a slower height, which a client that sends to only some validators, or a Byzantine validator working with one, can cause on purpose, once per operation. It is accepted, and tested (§11.7 item 4).
4. **What ABCI gives the application.** As far as this review can tell from ABCI 2.0, `PrepareProposal` receives each extended vote's extension, extension signature and validator, but not the precommit's signature, timestamp or block id. The spike checks this (*spike:* they are not given; §12 item 1). If they are not given, items 4.2 and 4.4 of §10.6.6 are dropped, rather than fetched from CometBFT outside ABCI. They are not needed:
   - item 4.5 binds the extension to height h, the commit round and the chain id;
   - CometBFT extends only non-nil precommits, and in the commit round every honest validator's non-nil precommit is for the committed block;
   - Byzantine validators' votes count toward the two-thirds total whether or not they name the committed block, and alone they carry less than a third.

   §10.8 item 6.8 then drops "a vote for another block" and "a broken precommit"; the round attack must still be rejected.
5. **The app hash covers the whole state** (§3.1). The hash chain of applied operations leaves out what is not an applied operation, such as `inclusionReports`, the block hashes and validator sets of §10.6.6 item 1, and anything derived from the log, such as records. A divergence there would not be "found one height later" (§10.3 item 5). The app hash is the hash of the chain head together with a canonical hash of the whole committed state. The build measures its cost per block in step 1 and records it here. (Measured: §13.3.)
6. **The context** (§3.1) includes the block's hash and its last commit's round, which §10.6.6 already needed.
7. **Crash recovery** (§10.4 item 4, §10.8 item 4). One rule: at CometBFT's height or one block behind; otherwise the node refuses to start.
8. **Checkers who disagree** (§7.4 item 2). A single checker could make any executed check `inconclusive` by attesting a different outcome. The outcome is now settled when attestations from at least two operators agree on it, and they outnumber the attestations of any other outcome. A differing attestation is kept in the record. `high_stakes` (ADR 0003 §7) does not accept an outcome with a differing attestation; other policies are unchanged.
9. **Hidden tasks used twice** (§7.5). The replays of §9 run the same tasks under 20 seeds, each with its own commitment and salt. A reveal makes a task's checks public, so a live run could not do this. The replays can, because every answer was recorded before any reveal. A live federation draws fresh tasks.

### 11.7 Check, fixed before the build

In tests, on the single-validator orderer, which may hold several operations in one block for these tests:

1. **Requests at any position** (§11.2). A role assignment, a third-solver draw and a `no_answer`, for three different workflows, each submitted against the same committed state, are all applied when they share one block, in each of the six orders. Each gives the same assignments as when it is alone in a block; only `valid_from`, `issuer_sequence` and `previous_state_hash` differ, as §11.2 item 2 says. This test fails on the code before this amendment, where the second operation's payload no longer matches.
2. **Resubmission** (§11.2 item 4). A role assignment refused at the open-role cap is applied later, submitted again with the same operation id.
3. **Two forced withdrawals.** On the simulated network of §10.8 item 6, two `no_answer` operations for different open roles, forced into one block, are both applied.
4. **A proposer without a forced operation** (§11.6 item 3). On the simulated network, a proposer that lacks a forced operation's contents makes a proposal that is rejected, a later round includes the operation, and the role's deadline is met.
5. **The reveal waits** (§11.3). A reveal is refused while a replacement holds an open solving role, and accepted once it has contributed or reached a liveness event. A reveal is also refused while the review role is open, including a replacement reviewer's, and accepted once the review has been recorded or reached a liveness event.
6. **Missed reveals** (§11.4).
   - Past the reveal deadline, a `missedReveal` is applied and the workflow ends with no status. Before it, it is refused.
   - A workflow with a real check from a requester no operator registered is refused; one without a check is accepted.
   - An operator over the gate may not register a workflow with a real check, and may again once its share is 10% or less.
7. **The bounded comparison** (§11.5).
   - An answer built to run long, within the input limits, stops at the same step count in two copies of the state machine, and the check falls back to attestation.
   - The state machine's comparison calls no unbounded function: the test replaces `sympy.simplify` with one that fails, and the comparison still settles what it covers.
   - A validator started with a different `PYTHONHASHSEED` refuses to start.
   - **The identity test** (§11.5.1, Revision 1):
     - the degree bound of item 2 is checked against sympy's total degree of the expanded P on a fixed set of expressions, and is never below it;
     - an answer that equals the reference as a rational function passes with method `identity_test`, and its record carries log₂ ε = t·(log₂ D − 64);
     - an answer that differs is found to differ with method `exact`, including one built to agree with the reference at points from a beacon round other than r\*;
     - an answer with a denominator that vanishes at one of the points falls back to attestation, and so does `1/(x − x)`;
     - an answer with D above 2¹⁰, or with a function outside item 1, falls back;
     - a reveal with a salt shorter than 128 bits is refused (a check on mistakes, not on entropy);
     - the points do not depend on the salt: the same answer, reference and round r\* give the same points under two different salts (Revision 2);
     - r\* is named at h_rev, the height of the reveal, not at h_close, by the rule of §11.6 item 1: what is recorded on the ledger, before or after h_rev, does not change it, and the test does not run until r\* is final (Revisions 2, 3 and 8; under Revision 3 this test said that rounds recorded between h_close and h_rev change r\*, which is the naming Revision 8 rejects);
     - the same reveal included at a later height gets a later r\* (Revision 3);
     - **selective reveal** (Revisions 3 and 8). Two tests, which hold together: the first checks that the protocol keeps r\* unknown at the decision, and the second that the bound holds whatever the requester decides with what it can know. (Under Revision 3 this was one test, in which the requester revealed "only when the answer would pass at the points of the round it can compute at its decision". Revision 8 says it can compute no such round, so that test gave the adversary information the protocol denies it, and did not test the threat Revision 8 addresses.)
       - **Naming.** A simulated beacon publishes rounds on its own schedule, independent of blocks. An adversary controls how far recording lags behind publication: it submits no rounds, and leaves rounds out of the blocks it proposes. Under each design of §11.6 item 1, as a stub until the beacon ADR chooses one, the round named at h_rev is unpublished when h_rev is committed, for every lag the adversary chooses. Under Revision 3's rule, the highest round recorded at h_rev plus Δ, the same adversary finds a lag at which the named round is already published, so this test fails on that rule.
       - **The bound.** In a simulation of many workflows with wrong answers, the requester sees everything published before h_rev is committed: f, g, the salt, every recorded round and every published round, recorded or not. It decides whether to reveal by any function of that view. Only then does the simulator draw r\*'s value, fresh and independent of it. The test runs with a reduced point domain (|S| = 2⁸) and answers of low degree, so that ε is large enough to measure; at the real parameters no false equality would appear, and the test could not fail. Among revealed workflows, the rate of false equalities stays within a binomial bound around ε. As a negative control, a requester also given r\*'s value before deciding completes only false equalities, so the test fails on any rule that lets the value be known at the decision, Revision 2's naming at h_close included.

       The second test alone passes by construction, since the simulator draws r\* after the decision; it checks that the bound is computed and holds under any choice of reveals. That r\* is in fact unknown at the decision is what the first test checks.
     - under the stand-in beacon, a comparison of expressions with variables falls back to attestation, and one without variables is settled `exact` (Revision 2);
     - under `high_stakes`, an `identity_test` equality does not settle the check, and an `exact` difference does.
   - **Reveal, settlement and synthesis** (§11.5.2, Revision 4):
     - a reveal while the review role is open is refused;
     - a reveal that lacks a contributed answer is refused, and accepted when the node has published it with `publishAnswer`; answer contents that do not match the signed checkpoint are refused;
     - outcomes settle at the end of the block in which r\* is final, with no synthesis submitted, and the solvers' records update in that block;
     - a synthesis whose outcomes differ from the settled outcomes is refused;
     - past the synthesis deadline, `missedSynthesis` is applied, the workflow's status comes from the settled outcomes, and a policy that requires a review accepts nothing; before the deadline it is refused;
     - **selective synthesis:** in a simulation, a requester that submits a synthesis only when the settled outcome suits it leaves the solvers' records exactly as when it submits every synthesis. This test fails on the rule before Revision 4, where records update only from a synthesis;
     - a report over a set of workflows counts revealed workflows, and states Σ ε_i over the set's identity tests.
   - **Answer publication** (§11.5.2 item 1, Revision 5):
     - at the answer deadline, the state machine records as missed every contributed answer neither published nor carried below it, with no operation submitted; an answer published below it is not recorded as missed (Revision 7);
     - a `publishAnswer` committed at or after the answer deadline is refused, and so is one in the block at the deadline; the node is still recorded as having missed (Revision 7);
     - a reveal committed at or after the answer deadline that carries an answer not already published is refused, and the node is recorded as having missed; a reveal below the deadline that carries an unpublished answer counts as publishing it (Revision 7);
     - the node's liveness record counts it as withheld after answering, and the liveness gate counts it;
     - a reveal with a missed answer is accepted, and the role with the missed answer has no outcome and is not scored;
     - the requester is not charged: the reveal deadline counts from the workflow's settlement height (§11.4 item 1), and `missedReveal` before then is refused; with an answer missed and nobody acting, the reveal deadline still starts at the answer deadline and `missedReveal` is applied on schedule (Revision 7). This test fails on Revision 4's rule, under which the reveal was refused and the requester's deadline kept running;
     - a node whose answer the requester leaves out, and that publishes it itself before the deadline, is not charged, and the reveal must then be accepted with it;
     - a `publishAnswer` submitted by a third party, holding the text, is applied; an answer carried by the requester in a reveal below the answer deadline, which its node never published, is not a missed answer (Revision 6);
     - a `publishAnswer` whose text does not match the contributing checkpoint's `content_hash` is refused, and the same answer submitted twice is one operation (Revision 6);
     - a reveal with a missed answer, and no text for that role, is accepted under §7.1 item 2 (Revision 6; it failed on §7.1's wording before);
     - on the simulated network of §10.8 item 6, a `publishAnswer` that every honest validator holds before its first precommit at the height before the answer deadline is forced and recorded, even when a Byzantine proposer leaves it out (the full set is §10.8 item 6.12, Revision 6);
     - an answer-pending role counts toward `G_max`, and a role turning from open to answer-pending does not change the count.
   - **Beacon rounds** (§11.6 item 1): a role draw's round and an identity test's round are named by number at registration and at h_rev, by the rule the beacon ADR adopts; neither depends on which rounds are recorded, before or after that height, and the naming test of the selective-reveal item above applies to role draws in the same way (Revision 8; this test said "from committed state… a round recorded later does not change either").
8. **The app hash covers state** (§11.6 item 5). Two copies of the state machine that differ only in one record value give different app hashes after the next block.
9. **Checkers who disagree** (§11.6 item 8). Two agreeing attestations from different operators and one differing attestation settle the outcome, and the record keeps the differing one; `high_stakes` does not accept it. One attestation against one is not settled.
10. **ABCI fields** (§11.6 item 4). The spike records which fields `PrepareProposal` gives. If items 4.2 and 4.4 of §10.6.6 are dropped, the round attack of §10.8 item 6.8 is still rejected, with real votes. (Built and checked in §20.)

Items 1 to 4 join step 1 of §9's build order, items 5 to 9 join step 2, and item 10 joins step 3. §9 item 7 now also reports how many comparison checks were `recomputed` and how many `attested` (§11.5 item 4).

## 12. Amendment 3: what the CometBFT spike found

- **Status:** **Accepted** (2026-12-17), by the owner. Proposed the same day, from the spike of §5.4 ([results](../results/cometbft-spike.md)). The ADR was accepted on the terms that a spike finding that changes a rule is proposed as an amendment; these are those findings. Nothing else was built then.

### 12.1 Context

The spike ran CometBFT v0.40.1 with four validators, each with a small Python application that verified every vote-extension signature and carried the extended votes in each block, as `inclusionReports` would. It confirmed most of what §10.6 assumed (757 of 757 extension signatures verified over sign bytes without a block id; the commit round in `ProcessProposal` matched the reports' in every block; a full restart kept the extended commit). Four findings change the text.

### 12.2 Decision

1. **Each extension names the block it was made for.** ABCI passes no precommit signature or block id to the application (so §10.6.6 items 4.2 and 4.4 are dropped, as that item provides), but `ExtendVote` receives the **hash of the block being precommitted**. So:
   - **An extension starts with that hash**, 32 bytes, followed by the reports of §10.6.3 item 2. The extension signature covers it (§10.6.6 item 4.5).
   - **`VerifyVoteExtension` refuses an extension whose first 32 bytes are not the hash of the block it is a precommit for**, or that is not well formed (§10.3 item 4 checked the form only). An honest validator always passes, so only malformed or misdirected Byzantine extensions are refused.
   - **§10.6.6 gets a new item 4.2:** *its extension's first 32 bytes are the block hash recorded for h.* This turns away a vote whose extension was made for another block, which is what the old item 4.2 did with the precommit's block id, and it rests on a signature the application can check.

   With item 4.1 (the commit round) and item 4.5 (the extension signature over height, round and chain id), each vote that counts is bound to the committed block, at height h, in the commit round. The argument of §10.6.6 "Why it is enough" holds as written, with the extension's hash in place of the precommit's block id.
2. **The application bounds its extensions.** CometBFT advertises a 1 MiB limit on an extension, but a precommit must also fit the consensus write-ahead log's limit of 1,048,600 bytes. In the spike, a 1,048,576-byte extension stopped every validator with a consensus failure, and the chain made no block; a 1,000,000-byte extension ran. So:
   - an extension is at most **`E_max` = 1,000,000 bytes**, a consensus parameter in the genesis file, and `ExtendVote` never returns more;
   - `G_max` is at most (`E_max` − 32) / 64 = **15,624**, since each report is 64 bytes (§10.6.6, Details); the state machine refuses a genesis file, or a change of parameters, that breaks this, as it does for the invariant of §10.6.3 item 6;
   - in that invariant, "the full extended votes" count each extension at `E_max` at most.
3. **A validator without the extended commit does not start** (restates §10.6.7 item 2). On start, CometBFT rebuilds the last commit from the stored extended commit, and stops if it is missing. After a state sync done offline, it starts without one, and its proposals carry no extensions, which fail §10.6.6 item 5. Either way, it makes no valid proposal, so items 3 and 4 of §10.6.7 stand. A validator that has lost its store rejoins by block sync and consensus gossip, from which it gathers the extended commits again (the spike wiped one and it was proposing valid blocks within a minute).
4. **`PrepareProposal` may be called for heights already decided.** A validator catching up through consensus gossip is asked to propose for heights the network has passed; those proposals go nowhere. `PrepareProposal` changes no state (§10.3 item 2), so nothing depends on these calls; the build must not log them as proposals made.
5. **Pinned.** CometBFT **v0.40.1** (Go 1.25), which includes the fix for GHSA-xhmq-g59g-c4cv to the median block time (relevant to design (b) of §11.6 item 1). The application speaks ABCI's socket protocol directly, from protobuf classes generated from that version's definitions, with no Python ABCI library.

### 12.3 Check, fixed before the build

1. **The extension names its block.** On the simulated network of §10.8 item 6: a proposal whose reports include a correctly signed extension that names another block is rejected; with all extensions naming the committed block, it is accepted. With CometBFT, `VerifyVoteExtension` refuses an extension naming another hash, and every block's reports name the block of the previous height.
2. **The bound.** A genesis file with `G_max` above (`E_max` − 32) / 64 is refused; `ExtendVote` never returns more than `E_max` bytes, at `G_max` roles with a deadline.
3. **A validator without the extended commit** does not start (CometBFT step), and the others go on making blocks.
4. **The round attack with real votes** (§10.8, CometBFT step) is still to run; the spike did not reach a height that commits in a later round.

These join the CometBFT step of §9's build order, except item 2, which joins step 1.


## 13. Build record: step 1, part 1 (the single-validator orderer)

- **Status:** built and merged, 2026-12-17. It is the first part of build step 1 (§9's build order). Part 2 follows (§13.4). §9 asks for each step in its own pull request; whether step 1 comes in two is the owner's decision.

### 13.1 What is built

1. **The state machine** (`StateMachine`, `src/dgi/registry.py`) holds the state and every handler, unchanged. It applies one operation at a time: `apply(operation, payload, context)` returns a result, *applied* (code 0) or *rejected* with a fixed code (1, a protocol rule; 2, a duplicate) and its message as a log outside the app hash (§3.1, §3.4). `begin_block` and `end_block` open and close a block. The op_id duplicate check is here. Inside a block, every rule that said "the next height" reads the block's height (§4 item 2), and `previous_state_hash` reads the chain head at the end of the previous block (§11.2 item 2); with one operation per block both are what Phase 1 computed. A `RegistryError` while validating is a rejection; any exception while the validated change is made, or any other exception, stops the node (§10.5).
2. **The application and the engine** (`src/dgi/orderer.py`). The application answers `InitChain`, `CheckTx`, `PrepareProposal`, `ProcessProposal`, `FinalizeBlock`, `Commit`, `Info` and `Query` (§10.3, §10.7). The engine, one validator in process, keeps the mempool and the block chain. A block's hash covers the chain id, height, previous block hash, previous app hash, commit round and its operations. `ProcessProposal` checks structure alone: canonical encoding, the fields, the op_id, the network, the sizes, and that the block extends the committed chain.
3. **The client interface** (`LocalRegistry`, §3.3) keeps the Phase 1 API, so no caller changed. Each operation is submitted, put in a block of its own and run to `Commit`; the call returns the applied entry. **Replay mode** is the default (§11.6 item 2): no empty blocks. **Clock mode** (`clock=True`, also on `build_federation`) makes empty blocks with `advance`. Waiting for a height to pass is `wait_past`: beacon rounds in replay mode, as in Phase 1, empty blocks in clock mode. The runner's `_wait_out` uses it.
4. **Persistence** (§10.4). Beside the Phase 1 log `registry.jsonl` are two SQLite stores: `registry.engine.sqlite`, the engine's decided blocks, written before `FinalizeBlock`; and `registry.blocks.sqlite`, the committed blocks with their results and app hash, written at `Commit` in one transaction. The Phase 1 log is appended after that transaction. On start the application replays its blocks from genesis, checking every result and app hash, then the engine and the application compare heights: equal, or the application one block behind and the engine's block replayed; anything else refuses to start. The engine's block is replayed only if it extends the application's chain: its chain id, its height, and the block hash and app hash it names as its parent must be the committed ones, or the node refuses to start. `FinalizeBlock` checks the same of every block it is given, and stops the node on a mismatch, which can only be corruption or a bug (§10.5). (Corrected after review: the first version checked the parents only of the application's own blocks, so a replayed engine block that was consistent with its own hash but named another parent was applied.) Then the log is checked against the blocks: a log that is behind (the process stopped while writing it) is completed, and one that differs is refused. A Phase 1 log with no stores beside it is read as one block per height and must apply in full; if it does not, it is left as it was.
5. **The app hash** (§3.1, §11.6 item 5) is the hash of the chain head and of a canonical hash of the whole state: one digest per state field, and for the four large maps (nodes, workflows, calibration sets, checkpoints) one digest per key. A key is hashed again only when an applied operation may have changed it; the state machine records which (`StateMachine.touched`). It is the same function of the state as a hash computed from nothing (`StateHasher.full`). The tests set `DGI_CHECK_APP_HASH`, and every block of the whole suite checks that the two agree. (Amendment 11, §28, accepted: one bucketed Merkle tree over every collection of the state, kept up to date from the changes each block makes, replaces the per-field digests.)

### 13.2 Choices the design left open

1. **Queries during `FinalizeBlock`** (§10.2, §10.8 item 1). The block draft is the live state, changed in place, not a copy: a copy of a 3 MB state costs about 43 ms, at every block. The application holds its lock from `FinalizeBlock` to `Commit`, and `Query` and `CheckTx` take it, so a query waits for the block and then sees committed state; it never sees the draft. `Info` returns the last committed height and app hash without waiting. In-process callers query between blocks. The CometBFT step serves its query connection under the same lock.
2. **Validated once.** `CheckTx` validates an operation in full against committed state. `FinalizeBlock` reuses that validation only when the state is the one it was checked against (the same height and chain head, so nothing was applied since); otherwise it validates again. Replaying blocks from disk, and every other copy, validate in full.
3. **A refused operation makes no block in replay mode**, as in Phase 1: `CheckTx` refuses it, and the client gets the `RegistryError`. An operation is rejected inside a block only when operations before it in the block change the state (§3.4); one operation per block never does.
4. **Sizes.** A block holds at most 21 MiB, and so does an operation. The CometBFT step sets the genesis parameters to match. Phase 1 operations are far smaller.
5. **The source hash.** A node's registration carries its runtime provenance, which includes a hash of the `dgi` package's source (`provenance.software_hash`). Any change to the code changes it, and so every signature, op_id and entry hash after it. The logs of §9 item 1 are therefore compared with that hash pinned to the same value on both sides; nothing else is pinned.
6. **Bounded resources** (added after review). The validations kept by `CheckTx` for reuse are the latest 256, the oldest dropped first, and only for operations up to 1 MiB; a dropped one is validated again in `FinalizeBlock`. The mempool holds at most 5,000 operations and 1 GiB, CometBFT's own defaults for `mempool.size` and `mempool.max_txs_bytes`. A full mempool refuses a new operation before `CheckTx`, with code 3 ("mempool full"), which is not a protocol rejection and never appears in a block. A cap keeps memory bounded but does not make admission fair: with no fees, a flood can still crowd out honest operations. For deadline-sensitive operations that is forced inclusion's work (§13.4).
7. **One lock for the mempool and blocks** (added after review). The orderer has its own lock, held for the whole of a submission (the room check, `CheckTx` and the append), the whole of a block (proposal, decision, `FinalizeBlock`, `Commit` and the mempool's recheck) and start-up. It is always taken before the application's lock, and the application never takes it, so the two cannot deadlock; queries take only the application's lock (item 1). `LocalRegistry` submits and waits for the block in one hold of it (`SingleValidatorOrderer.execute`). The mempool keeps a running byte total and a set of its operations. (The first version had no such lock: concurrent submissions could pass the limits of item 6, an operation submitted during a block could be lost, and two blocks made at once could build on the same parent and stop the node. No caller was concurrent then; part 2's simulated network will be.)

### 13.3 Checks

| Check | Test or run | Result |
|---|---|---|
| §9 item 1: the suite | `python -m pytest -q`, every block checking its app hash | passes: 796 tests, 24 of them new (`tests/test_orderer.py`); 807 after review, 35 in `tests/test_orderer.py` |
| §9 item 1: lint | `ruff check src` | 50 findings, as on `main` |
| §9 item 1: CI's mock runs | every evaluation, experiment, record-and-replay and persisted-ledger step of `ci.yml`, run on this branch and on `main` with the source hash pinned | all 33 output files byte for byte identical: evaluation reports, experiment tables, replays and both Phase 1 logs |
| §9 item 1: the real replays | math-confirm3 and nocheck-targeted, through `replay.yml`, on this branch and on `main` | **to run** (the owner dispatches them) |
| §9 item 2 | `test_four_copies_fed_the_same_blocks_reach_the_same_state_hash`, with the run's blocks and with three operations per block | passes |
| §9 item 6 | `test_a_deadline_passes_through_empty_blocks_alone`: the reviewer never answers; in clock mode its deadline passes through empty blocks, no beacon round is submitted, and the missed deadline is recorded and the role moves on | passes |
| §10.8 item 1 | `test_proposals_change_nothing`, `test_a_query_during_finalize_block_sees_committed_state` | passes |
| §10.8 item 2 | `test_process_proposal_checks_structure_not_validity` | passes |
| §10.8 item 3 | `test_crash_at_each_point_recovers_to_the_same_height_and_app_hash`: stopped after the block is decided, during `FinalizeBlock`, between `FinalizeBlock` and `Commit`, during the `Commit` write, after the write and before the log, and after `Commit`; the log and both stores end byte for byte as a node's that never stopped | passes |
| §10.8 item 4 | `test_the_application_ahead_of_the_engine_refuses_to_start`, `test_the_application_two_blocks_behind_refuses_to_start`; after review, `test_a_recovered_block_must_extend_the_committed_chain` (a wrong parent block hash, parent app hash or chain id) and `test_finalize_block_refuses_a_block_that_does_not_extend_the_chain`, both failing on the first version | passes |
| One lock (§13.2 item 7) | `test_concurrent_submissions_never_exceed_the_mempool_limits` (by count and by bytes), `test_an_operation_submitted_during_a_block_is_not_lost`, `test_two_blocks_made_at_once_are_made_one_after_the_other`, `test_concurrent_clients_each_get_their_own_entry`, all failing on the version before | passes |
| Bounded resources (§13.2 item 6) | `test_the_check_cache_keeps_only_the_latest_checks`, `test_a_large_operation_is_not_kept_for_reuse`, `test_a_full_mempool_refuses_and_nothing_of_it_reaches_a_block` | passes |
| §10.8 item 5 | `test_an_unexpected_exception_in_finalize_block_stops_the_node` | passes |

**The app hash's cost** (§11.6 item 5 asks for it here). On a pool-mock evaluation of math-120, 840 blocks to height 852 and a state of 2.96 MB at the end: 0.55 ms per block on average for the incremental hash, against 20 ms for a full hash at the end. The evaluation takes 7.5 s, against 6.5 s on `main`. The check against a full hash at every block, which only the tests turn on, makes the suite take 5 min 42 s, against 4 min 15 s on `main`.

### 13.4 Part 2

Built in part 2 (§14), with their checks:
- forced inclusion on the simulated network of four validators (§10.6, §10.8 item 6), with `inclusionReports`, the cap `G_max` and the ordering of §10.6.3 item 12;
- deadline-sensitive operations without a signer sequence (§10.6.3 item 13);
- operations that carry only the request (§11.2), and §11.7 items 1 to 4;
- the bound on extensions (§12.2 item 2, §12.3 item 2);
- room in the mempool kept for one pending deadline-sensitive operation per role with a deadline, so a flood of other operations cannot keep an honest checkpoint out (§10.8 item 6.10, "a full mempool").


## 14. Build record: step 1, part 2 (forced inclusion)

- **Status:** built on the branch for review, 2026-12-17. It is the second part of build step 1 (§9's build order), after part 1 (§13). It builds what §13.4 lists, and runs every check of §10.8 item 6 that does not need CometBFT or build step 2 (§14.4).

### 14.1 What is built

1. **Consensus parameters** (`src/dgi/consensus.py`). A genesis file holds the chain id, the validator set (Ed25519 keys and voting power) and the parameters: the block size limit (21 MiB), the largest deadline-sensitive operation (16 KiB), `G_max` (1,000), `E_max` (1,000,000 bytes), and whether vote extensions are on. A genesis file that breaks a rule is refused: `G_max` above (`E_max` − 32) / 64 (§12.2 item 2), `E_max` above 1,000,000, or the invariant of §10.6.3 item 6. The single-validator orderer's genesis has one validator and vote extensions off (§10.6.3 item 10).
2. **The extension** (§10.6.3 item 2, Amendment 3 item 1). `ExtendVote` returns the 32-byte hash of the block being precommitted, then one 64-byte entry per role with a deadline (the role key, the SHA-256 of the grant id, and the operation id): for each role, the lowest operation id among the deadline-sensitive operations held in the mempool that pass `CheckTx` against committed state, ordered by the role's deadline and then the role key. `VerifyVoteExtension` refuses an extension that is malformed or names another block. The extension signature is over CometBFT's `CanonicalVoteExtension` sign bytes, encoded by hand.
3. **`inclusionReports`** (§10.6.3 items 3, 4, 7 and 12, §10.6.6). With vote extensions on, every block after the first starts with it: the height, the commit round and the votes, each with its validator's address, its extension and its extension signature. `ProcessProposal` checks each vote (the commit round, the extension naming the block recorded for h, a validator of the set once, the signature, the form), that the votes carry more than two thirds of the power, and that the forced operations come next, in order, each for the role it was forced under. A candidate is reported by more than a third of the power; per role, only the lowest operation id is forced, and only for a role still open with its deadline at or after the block's height. `FinalizeBlock` makes the same checks against committed state before the block opens; if they fail, the reports are rejected and force nothing. Applied, the reports change no state and are not in the Phase 1 log; the block keeps them.
4. **Roles with a deadline in the state machine.** The state records the grants of open roles (`open_grants`: issued, neither used nor revoked; one past its expiry is not counted). `role_of` gives the role key and deadline of the open role a deadline-sensitive operation is for: the grant a checkpoint names, or the active grant for a withdrawal's workflow, role and node. A deadline-sensitive operation is, by its form, a checkpoint under a grant, or a `no_answer` or `withdrawn` event (`publishAnswer` comes with build step 2).
5. **The cap** (§10.6.3 item 11). A `roleAssignment` or `assignCorroboration` that would raise the open roles above `G_max` is rejected with its own code, 4 (`CODE_AT_CAP`). A replacement is never refused.
6. **Requests** (§11.2). `roleAssignment`, `recordWithdrawal` and `assignCorroboration` may carry their request alone (`network_id` and `workflow_id`; `body` and `signature`; `network_id`, `workflow_id` and `contents`). The state machine works out the effects at the operation's position, and the Phase 1 log writes the full payload. A full payload is still accepted if it matches what the state machine works out. The duplicate check uses the request's id, so two copies of one request are one operation in either form; a rejected request's id is not used (§11.2 item 4).
7. **Signer sequences** (§10.6.3 item 13). A checkpoint for a role is neither checked against nor advances its signer's sequence. Every other checkpoint keeps them.
8. **The minimum deadline** (§10.6.3 item 9). A workflow's `deadline` below 3 blocks is refused at registration, and so is a config that sets one.
9. **Room kept in the mempool** (§10.8 item 6.10). The first deadline-sensitive operation held for each open role takes room outside the mempool's bounds (§13.2 item 6), so a flood of other operations, or of further operations for one role, cannot keep it out. The kept room is bounded by `G_max` operations of at most 16 KiB.
10. **The simulated network** (`src/dgi/simnet.py`, §10.8 item 6). Validators of given power, each with its own application, mempool and key, in process. Each height runs rounds: the round's proposer proposes, every validator runs `ProcessProposal`, and the validators that accept it precommit with their extensions. A precommit counts only if its extension passes `VerifyVoteExtension`, as CometBFT's validators reject one that fails; the block is committed if the valid precommits carry more than two thirds of the power, and otherwise the round makes no block. Every running validator then writes the decided block **with its extended commit** (the valid votes of the commit round) to its engine store, in one transaction, before `FinalizeBlock` and `Commit`, as CometBFT saves a block with its extended commit (§10.6.7 item 1). With a directory, both stores are on disk, and a restart discards the validator and builds a new one from its directory alone: the application replays its committed blocks, a decided block not yet committed is replayed from the engine store, and the extended commit is read back from it. The mempool is not kept. The commit round of the last height comes from the stored commit, not the proposer. Byzantine validators are hooks that change their proposals or their extensions, and a fault hook stops a validator while it commits a block. Mempool gossip runs only when a test calls it. (Corrected after review, §14.5 items 1 and 2.)

### 14.2 Choices the design left open

1. **The extension's size in the invariant.** Amendment 3 counts each extension at `E_max` at most. An honest extension has at most `G_max` entries, as there are never more roles with a deadline, so a longer one is malformed and refused; the invariant counts each vote at 32 + 64 × `G_max` bytes, base64-encoded, plus 512 bytes. With the parameters above it holds for up to 65 validators; counting `E_max` it would hold for 4. Checkpoints in the mock runs are about 1.5 KB; a checkpoint carries hashes, not answers.
2. **Forced for a role whose deadline is at or after the block's height.** §10.6.3 item 14 says "above the block's height". A checkpoint at its deadline's height is still on time (late is after it, `_check_grant`), so a role whose deadline is the block's height is forced too. The extension made at h reads committed state at h − 1, so the rule is applied when forcing, at h + 1, against committed state at h.
3. **Two ids for one request in the log** (§11.2 items 3 and 5). The operation id of a request-only operation is the request's: the block, the duplicate check and the reports use it. The Phase 1 entry carries the full payload, and its `op_id` is the full payload's, as in Phase 1, so that the log stays identical (§9 item 1). The entry is a view; nothing reads its `op_id` but the log's own checks.
4. **The Phase 1 interface submits full payloads.** `LocalRegistry` passes on what its callers give it, and the runner gives full payloads, which the state machine accepts when they match. The tests of the simulated network and of §11.7 submit requests.
5. **A role checkpoint still carries `signer_sequences`.** It is part of the Phase 1 checkpoint format; it is not used (item 7 of §14.1). Removing the field would change every checkpoint, and so the logs of §9 item 1.
6. **When a workflow ends, its other roles stay open.** A workflow drawn `insufficient`, or whose last replacement found no node, keeps its other grants active, and by §10.6.3 item 11's definition those roles are open and count toward `G_max` until they contribute, are withdrawn or expire (10,000 heights). That is a question for the owner: whether the end of a workflow should close its roles. A grant past its expiry is not counted, but it stays in the record of open grants, which is hashed in full at every block; the same answer would say when to drop it. (Settled by Amendment 4, §15.)
7. **Gossip.** A forced operation's contents must reach the proposer. In the simulated network they reach it only if it was sent them or a test runs gossip; when the reports are split (§10.8 item 6.11), no proposer may hold every forced operation, and the chain makes no block until gossip has run. CometBFT gossips mempools, best effort; the guarantee of §10.6.4 already rests on the operation reaching every honest validator.
8. **The app hash changes.** The state now records open grants, and its set of used ids holds request ids. The stores written by part 1 (§13.1 item 4) do not replay under part 2; a Phase 1 log still imports.

### 14.3 Checks

On the simulated network of four validators with equal power (unequal in §14.6), validator 0 Byzantine where a test has one (`tests/test_forced_inclusion.py`), and on the single-validator application with several operations per block (`tests/test_requests.py`).

| Check | Test or run | Result |
|---|---|---|
| §10.8 item 6.1 | `test_a_censoring_proposer_is_rejected_and_the_checkpoint_is_applied_before_its_deadline` | passes |
| §10.8 item 6.2 | `test_dropped_extensions_carrying_two_thirds_or_less_are_rejected` | passes |
| §10.8 item 6.3, and 6.8's duplicates and validator outside the set | `test_forged_misattributed_and_duplicate_votes_are_rejected` | passes |
| §10.8 item 6.4 | `test_a_minority_cannot_force` | passes |
| §10.8 items 6.5 and 6.13, reordering | `test_every_forced_operation_is_included_first_and_in_order`: either forced checkpoint left out, both, or in the other order, each rejected; both applied | passes |
| §10.8 item 6.6 | `test_a_deadline_below_three_blocks_is_refused_at_registration` | passes |
| §10.8 item 6.7 | `test_one_validator_carries_no_inclusion_reports`, and §9 item 1 below | passes |
| §10.8 item 6.8 | `test_the_round_attack_is_rejected`, `test_votes_from_another_height_chain_or_round_are_rejected`, `test_an_extension_that_names_another_block_is_rejected`, `test_the_honest_proposal_with_the_commit_rounds_votes_is_accepted` | passes |
| §10.8 item 6.10 | `test_a_flood_within_one_role_does_not_crowd_out_another_role` (1,000 checkpoints), `test_a_full_mempool_keeps_room_for_a_checkpoint_per_open_role`, `test_at_the_cap_new_draws_are_refused_and_replacements_applied` (after a `no_answer` and after a missed deadline), `test_honest_validators_holding_the_same_operations_report_the_same`, `test_the_genesis_invariant_and_the_extension_bound`, `test_an_oversized_deadline_sensitive_operation_is_refused_and_its_proposal_rejected` | passes |
| §10.8 item 6.11 | `test_split_support_forces_only_the_lower_operation_id`, `test_capacity_under_splits`, `test_a_byzantine_report_does_not_split_an_honest_role`, `test_a_forced_operation_for_another_role_key_is_rejected` | passes |
| §10.8 item 6.13 | `test_pre_emption_by_a_later_signed_operation_does_not_make_a_forced_checkpoint_stale`, `test_a_forced_operation_placed_late_is_rejected_and_others_may_follow_it`; every forced operation in these tests is checked *applied* | passes |
| §10.8 item 6.14 | `test_every_validator_is_rebuilt_from_disk_between_two_heights_and_the_next_block_still_forces` (every validator discarded and rebuilt from its directory; the client sends the operation again, as mempools are not kept); `test_a_validator_stopped_while_committing_recovers_the_block_and_its_extended_commit`, stopped after the decided block is written and after `FinalizeBlock`; `test_only_one_validator_holds_the_extended_commit` (removed from three validators' stores on disk; rounds with their proposals make none, and their votes still count). Corrected after review (§14.5 item 1) | passes |
| Valid precommits (§14.5 item 2) | `test_a_block_without_a_quorum_of_valid_extensions_is_not_committed`, `test_a_precommit_with_an_invalid_extension_is_left_out_of_the_extended_commit` | passes |
| Exact integers (§14.5 item 3) | `test_report_height_and_round_must_be_integers` | passes |
| Unequal voting power (§14.6) | `test_a_block_commits_on_more_than_two_thirds_of_the_power_not_of_the_validators`, `test_inclusion_reports_need_more_than_two_thirds_of_the_power`, `test_forcing_needs_more_than_a_third_of_the_power`, `test_a_split_with_unequal_power_forces_only_the_operation_with_more_than_a_third`, `test_candidates_sum_voting_power`; powers 2, 2, 1, 1 | passes; each fails when the simulator ignores the powers it is given, and the unit test fails when `candidates` counts votes |
| §11.7 item 1 | `test_requests_are_applied_at_any_position_with_the_effects_they_have_alone`, all six orders; `test_full_payloads_prepared_against_committed_state_conflict_in_one_block` shows the conflict the requests remove | passes |
| §11.7 item 2 | `test_a_request_refused_at_the_cap_is_applied_later_with_the_same_id` | passes |
| §11.7 item 3 | `test_two_forced_withdrawals_in_one_block_are_both_applied` | passes |
| §11.7 item 4 | `test_a_proposer_without_a_forced_operation_is_rejected_and_a_later_round_includes_it` | passes |
| §12.3 item 1 | `test_an_extension_that_names_another_block_is_rejected` | passes |
| §12.3 item 2 | `test_the_genesis_invariant_and_the_extension_bound`, `test_extend_vote_never_returns_more_than_e_max_at_g_max_roles` | passes |
| Sign bytes | `test_sign_bytes_match_cometbfts_protobuf_encoding`: the hand encoding against the spike's classes generated from CometBFT v0.40.1 | passes |
| §9 item 1: the suite | `python -m pytest -q`, every block checking its app hash | passes: 917 tests, 33 of them new (884 on `main`), in 6 min 3 s; 922 after review (§14.5); 931 with §14.6 |
| §9 item 1: lint | `ruff check src` | 50 findings, as on `main` |
| §9 item 1: CI's mock runs | every output of `ci.yml`'s mock steps, on this branch and on `main`, the source hash pinned | all 33 output files byte for byte identical. The SQLite stores beside the two persisted logs hold the same blocks, operations and results; their app hashes differ, and so the block hashes that name them (§14.2 item 8) |
| §9 item 1: the real replays | math-confirm3 and nocheck-targeted, through `replay.yml` | **to run** (the owner dispatches them) |

### 14.4 Not built here

- **§10.8 item 6.8, the wrong validator set across an update.** No operation changes the validator set yet: it is fixed in the genesis file, and a vote from a validator outside it is refused (tested). The H + 2 lag comes with the first operation that updates the set.
- **§10.8 item 6.8, a broken precommit.** Dropped with §10.6.6 items 4.2 and 4.4 (Amendment 3 item 1): ABCI passes no precommit signature.
- **§10.8 item 6.9, sign-byte test vectors** from a real node: the CometBFT step. Here the encoding is checked against the spike's generated protobuf classes.
- **§10.8 item 6.10, "a later change of parameters".** No operation changes them. `check_params` is the check such an operation must call.
- **§10.8 item 6.12, answer-pending roles.** `publishAnswer` and the reveal are build step 2.
- **§12.3 items 3 and 4**, and the CometBFT repetitions of §10.8: the CometBFT step.

### 14.5 Corrected after review

1. **The restart test did not test recovery from disk.** The first version's `restart` rebuilt the application on the same object, from blocks held in memory, and the extended commit was an attribute that survived it. So it showed that the application replays its blocks, not that a restarted validator recovers the extended commit, which the next proposer needs for `inclusionReports`. Each validator now has an engine store that writes the decided block together with its extended commit (§14.1 item 10); a restart builds a new validator from its directory alone; and the tests rebuild every validator from disk, stop one after the block is decided and after `FinalizeBlock`, and remove the stored extended commit from three. Each of these tests fails on the first version.
2. **The simulator could commit without a quorum of valid extensions.** The first version decided on the power that accepted the proposal, then dropped the precommits whose extensions failed verification, and committed the block anyway, so a block could be committed with two thirds of the power or less behind it, and the next `inclusionReports` would fail §10.6.6 item 5. A precommit now counts only with a valid extension, and the block is committed only if those carry more than two thirds of the power. Both tests fail on the first version.
3. **Report height and round must be integers.** `verify_reports` compared them with `!=` and excluded booleans, so a float such as `1.0` passed. It now requires `int` exactly. A block could not carry a float, since canonical JSON refuses them, but the function is also given the proposer's own payload.

### 14.6 Unequal voting power (added after review)

The checks in §14.3 ran on four validators of equal power, where counting validators and summing their power give the same answers. The code sums power (`_precommits` and `step` in the simulator, `verify_reports` and `candidates` in `consensus.py`), but no test showed it. These tests run four validators with powers 2, 2, 1 and 1, a total of 6, so that two thirds (4) and one third (2) are exact, and each case where the two rules disagree is chosen so that the right one is shown:

1. **Commit.** Precommits with valid extensions from validators 1, 2 and 3 (three of four validators, but 4 of 6 power) do not commit the block, and a later round does; with validators 0 and 1 (4 of 6), no block either; with 0, 1 and 2 (5 of 6), the block is committed, and its extended commit holds exactly those three votes.
2. **Reports.** `inclusionReports` with the votes of validators 1, 2 and 3, or of 0 and 1 (4 of 6 each), are rejected by every validator; with 0, 1 and 2 (5 of 6), accepted.
3. **Forcing.** A checkpoint held by validators 2 and 3 (half of the validators, 2 of 6 power) or by validator 0 alone (2 of 6) is not forced, and a block without it is accepted; held by 0 and 2 (3 of 6), it is forced, and a block without it is rejected.
4. **A split.** The holder of one role submits A and B. A has the lower operation id and is held by validators 2 and 3 (2 of 6); B by 0 and 1 (4 of 6). Only B is forced: counting validators would force A.
5. **`candidates`**, called directly with the same powers, for the cases above and for both operations of a split above a third.

To show the tests depend on the powers, the simulator was changed to give every validator power 1 whatever it was given: every simulated-network test above failed, and passed again when the change was reverted. Changing `candidates` to count votes made test 5 fail. Neither change is committed.

The simulator's proposers rotate by index, while CometBFT gives each validator turns in proportion to its power. No rule here depends on who proposes, and these tests fix the proposer.

## 15. Amendment 4: the end of a workflow and expired grants

- **Status:** **Accepted** (2026-12-18), by the owner. Proposed the same day, with its build. It answers §14.2 item 6, which the owner settled: a workflow's end closes its roles, provided that this cannot invalidate an outstanding operation or change what a grant means, and expired grants leave the state's index of open roles.

### 15.1 Context

1. **Roles stay open after their workflow ends** (§14.2 item 6). A workflow whose withdrawal found no replacement keeps its other grants active, and they count toward `G_max` and can be forced for up to 10,000 heights, though nothing can use what they would record: the registry refuses its synthesis, withdrawals and third-solver draw. The same holds for a third solver's grant once the first synthesis is recorded without its answer: repeated syntheses are not counted.
2. **An expired grant is never removed.** It is not counted, but it stays in `open_grants`, which is hashed in full at every block, so the state and the work of hashing it grow without bound.
3. **A gap in §10.6.3 item 14.** Item 14 says that two forced operations are for different roles, so neither touches the state the other's validity reads. A workflow's end is state that every role of the workflow reads. Two forced withdrawals of one workflow (a `no_answer` and an operator's `withdrawn`, say) in one block: if the first finds no replacement, the workflow is `insufficient`, and the second is refused ("has no active role assignment"). No harm followed, since the second node then had no record to keep, but §10.6.4 is stated as a guarantee of application, and the build must keep item 14 true.

### 15.2 Decision

1. **A workflow ends** when a withdrawal of its hypothesis, derivation or review finds no replacement, or when its first synthesis is recorded. Nothing else ends it: a workflow whose roles have all contributed and has no synthesis yet is running, and a draw that is `insufficient` at registration issues no grants. Under the `wait` policy a later attempt is a new draw with new grants.
2. **The end takes effect at the end of the block** that holds the operation. Then:
   - the workflow's outcome becomes `insufficient` (first case of item 1);
   - every grant of the workflow still active is **closed** (`closed` is a grant status, beside `used` and `revoked`), and leaves `open_grants`.

   Until the end of the block the workflow runs: every operation valid when the block opened stays valid at its position, and a third solver's checkpoint after the synthesis in the same block is recorded. Forcing at h + 1 reads committed state at h (§14.2 item 2), so a role closed in block h is not forced, though it was reported, and `CheckTx`, and so the recheck after the block, refuse its operations: "grant … is closed".
3. **Closing records nothing about a node.** It is not a withdrawal and not a liveness event: no entry in the workflow's withdrawals, no change to any record or count of withdrawals, and the operator is not excluded from later draws. The nodes were not asked: the workflow stopped asking. This includes a third solver whose deadline had not passed when the synthesis was recorded without it (the owner's decision 1). *Changed by ADR 0005 §6.2 item 3: a synthesis is refused while the third solver's role is open, so none closes its grant. A workflow also ends when its requester's claim of agreement is not proved in time.*
4. **§10.6.3 item 14** gains a bullet: a workflow's state changes only at the end of a block (item 2), so no operation in the block ends the workflow under a later forced operation. With it, the paragraph that follows holds again.
5. **Expired grants.** A grant past its expiry (`expires_at`, 10,000 heights after it is issued) is not the role's deadline, which is earlier when the workflow has one.
   - **`open_grants` is an index of open roles.** After block h is committed it holds no grant with `expires_at ≤ h`: one that cannot be used at h + 1 is removed at the end of block h, and when empty blocks are skipped to h, as when a Phase 1 log is read (§3.5).
   - **The workflow keeps the grant**, with its status. Expiry is not a status: the rules read it from the grant (`_check_grant`, `open_role_count`, `roles_with_deadline`), as before. So the removal changes no result. A missed deadline is still recorded after the grant has expired, which Phase 1 does when a workflow has no `deadline` (its deadline is then the expiry, and `_wait_out` waits past it); an `expired` status would refuse it.
   - **The app hash.** `open_grants` stays hashed in full at every block. With closing and removal it holds the open roles only, at most `G_max` (the cap refuses a draw above it, and a replacement closes one role as it opens another): 1,000 entries, about 110 KB to hash. Workflows are hashed per key, and closing marks the workflow changed, so the incremental hash follows (`DGI_CHECK_APP_HASH` checks it at every block in the tests). A workflow itself is never removed from the state; archiving is not part of this amendment.
6. **For build step 2** (the owner's decision 2). A workflow that ended `insufficient` takes no `revealChecks` and has no answer-pending roles: closing makes "no role of the workflow is open" true as soon as it ends, and a reveal would score the hypothesis of a workflow that never ran. §7.1 item 2 and the definition in §10.6.3 item 11 say so. Nothing in step 1 builds the reveal.
7. **What does not change.** The Phase 1 log: closing and removal are not operations, and no Phase 1 workflow has an operation they refuse (the workflow driver stops at `insufficient`, and asks the third solver before the synthesis). The definition of a deadline-sensitive operation, the reports and the forcing rules. The stores written before this amendment do not replay under it, as the app hash changes (§14.2 item 8).

### 15.3 Build

- `StateMachine` (`src/dgi/registry.py`) records, per block, the workflows an operation ended (a withdrawal with no replacement, or a first synthesis), and at `end_block` sets their outcome and closes their active grants. `end_block` and `skip_to` then remove expired grants from `open_grants`.
- A withdrawal that finds no replacement now leaves the outcome to the end of the block. So a calibration-set reveal later in the same block still counts that workflow as unfinished and is refused (`revealCalibration`); submitted again after the block, it is applied.

### 15.4 Checks

| Check | Test | Result |
|---|---|---|
| Items 1 to 3: `insufficient` closes the other roles, frees room under the cap, records nothing about their nodes | `test_a_workflow_that_ends_insufficient_closes_its_other_roles` (simulated network) | passes; fails on `main` |
| Item 2: a role closed in block h is not forced at h + 1, though every validator reported it | `test_a_closed_role_is_not_forced` | passes; fails on `main` (the closed role's checkpoint is forced) |
| Item 4: two forced withdrawals, the first ending the workflow, are both applied | `test_two_forced_withdrawals_are_both_applied_when_the_first_ends_the_workflow` | passes; fails on `main` (the second is refused, code 1) |
| Items 1 and 3: the first synthesis closes a third solver's grant; its checkpoint and withdrawal are then refused, and nothing is recorded about it | `test_the_first_synthesis_closes_the_third_solvers_grant` | passes; fails on `main` |
| Item 2: in the synthesis's block the third solver's checkpoint is still recorded | `test_in_the_block_of_the_synthesis_the_third_solver_may_still_contribute` | passes (and on `main`) |
| Item 5: a grant leaves `open_grants` at the end of the block it expires in; the workflows keep every grant and status | `test_an_expired_grant_leaves_the_open_grants_at_the_end_of_the_block_it_expires_in` (grants expiring after 20 heights) | passes; fails on `main` |
| Item 5: `skip_to` removes them too | `test_skipping_empty_blocks_drops_expired_grants_too` | passes; fails on `main` |
| Item 5: the removal changes no result | `test_dropping_expired_grants_changes_no_result`: the same blocks with and without it, a missed deadline after the grant's expiry among them; every result, entry, count and role with a deadline equal, the app hash different | passes |
| §9 item 1: the suite | `python -m pytest -q`, every block checking its app hash | passes: 939 tests, 8 of them new (931 on `main`) |
| §9 item 1: lint | `ruff check src` | 50 findings, as on `main` |
| §9 item 1: CI's mock runs | every output of `ci.yml`'s mock steps, on this branch and on `main`, the source hash pinned | all 37 files byte for byte identical, the SQLite stores included: neither stored run ends a workflow with a role open or reaches a grant's expiry, so the app hashes agree |

## 16. Amendment 5: recovery when no validator holds the last extended commit

- **Status:** **Accepted** (2026-12-18), by the owner. Proposed the same day, with its build. The owner settled three choices before it was written (§16.3).

### 16.1 Context

§10.6.7 item 4 says that if no validator holds the extended commit of the last height H, the chain stops, and recovery is a coordinated restart that the operators sign and publish, outside the state machine. It does not say how the operators establish where the chain stopped, what they sign, how two recoveries are kept from conflicting, or how the chain resumes. And as written it leaves a gap: CometBFT restarted at H + 1 has no extended commit, so its first block is "the first height after vote extensions are turned on", which §10.6.6 exempts from forcing. A restart would then let one block go unforced, and a recovery could be called for to make one.

### 16.2 Decision

**No height is ever without forcing.** The chain resumes only with a **recovery certificate**, which stands for the lost extended commit, and the first block after the restart forces from it.

1. **The stop point.** Each validator's stop point is the last block its application committed, by height, block hash and app hash, as its application reports them (`Info`). A recovery is possible only if validators with more than two thirds of the power have the same stop point H. Honest validators apply only committed blocks, and fewer than a third of the power is Byzantine, so that block is the committed block at H. Otherwise there is no recovery under this procedure, and **the chain stays stopped**: no rule may roll back a block that may be final (owner's decision 2).
2. **The restart configuration** is the chain's genesis with every recovery so far, in order, the new one last: its number (1, 2, ...) and the stop point. It changes nothing else: not the chain id (owner's decision 3, kept for light clients; whether CometBFT allows it is the spike's question, §16.4), not the validators, not the parameters. The configuration of recovery *k* is the genesis with the first *k* recoveries, so every certificate stays verifiable when the chain's blocks are replayed after later recoveries.
3. **A recovery vote** is signed by a validator with its **consensus key** (owner's decision 1), so certificates are checked with the same keys and power as extensions, over sign bytes of its own: a domain tag, the chain id, the recovery number, H, the hashes of block H, of its app hash and of the restart configuration, and a fresh extension. The sign bytes start with the byte 0. CometBFT signs a body behind its length as a uvarint, and a length 0 makes the whole of its sign bytes that one byte; these are longer, so no vote, proposal or extension signature CometBFT makes or accepts can stand for a recovery vote, nor one for them. The extension is made as for a precommit on block H, with the same code (`ExtendVote`), over the validator's mempool at a cutoff the operators publish: clients send their deadline-sensitive operations to every validator again before it, as mempools were lost.
   A validator signs only for its own stop point: never for a height below a block it has applied, nor for another block at H. (Revision 1, §16.7: nor while it holds an extended commit of H that verifies.)
4. **One vote per recovery number.** A validator signs at most one recovery vote per recovery number, and keeps what it signed: asked again for the same configuration, it gives the same vote; asked for another, it refuses. Two certificates for one number need more than two thirds of the power each, so their signers share more than a third; with fewer than a third Byzantine, there is one certificate per number. Two certificates for one number name the validators that signed both, which is public evidence (`recovery_equivocations`). A validator that signed a recovery vote for H does not vote on the old chain at H + 1 again, and the signers hold more than two thirds of the power, so the old chain cannot continue either.
5. **The certificate** is `{"recovery", "height", "block_hash", "app_hash", "config_hash", "votes"}`, carried as `inclusionReports`, first in block H + 1. `ProcessProposal` and `FinalizeBlock` check it as §10.6.6 checks reports: it names the configuration's recovery, H, block H, its app hash and the configuration, and the validator's own committed block and app hash at H are the same; each vote is from a validator in the set, once, with a well-formed extension naming block H and a signature that verifies; the votes carry more than two thirds of the power. Block H + 1 without it is rejected, and so is block H + 1 with ordinary reports in its place, however validly signed. A certificate in any other block is rejected. Forcing then applies unchanged (§10.6.3 items 3, 5 and 12). Whoever assembles the certificate chooses which votes go in, as a proposer chooses the votes of its reports; any choice with more than two thirds of the power holds honest votes with more than a third, so what every honest validator reported is forced.
6. **Deadlines.** Heights do not advance while the chain is stopped, so no deadline passes. Mempools are lost at the restart too, and clients send again after it; an operation the certificate forces is included once it reaches a proposer, as any forced operation (§14.2 item 7).
7. **The procedure**, in order (Revision 1, §16.7, puts a step 0 first: every validator is asked for the extended commit of H, and the procedure ends if anyone produces one that verifies): the operators establish the stop point (item 1); publish the restart configuration and the cutoff; each validator signs its vote at the cutoff (items 3 and 4); the certificate is assembled, checked (item 5) and published with the configuration's hash; every validator restarts under the configuration with the certificate, refusing a package for another configuration. The operators also sign the published package, for accountability; the state machine counts only the consensus-key signatures, by power.

### 16.3 The owner's decisions

1. Recovery votes are signed with the consensus key. The cost: a validator that signs through an HSM or a remote signer needs a way to sign these domain-separated bytes.
2. If more than two thirds of the power cannot agree on the stop point, the chain stays stopped.
3. The chain id is kept at a restart.

### 16.4 Not settled here: the CometBFT side

How CometBFT v0.40.1 restarts at H + 1 without the extended commit of H (a new genesis with an initial height, or a repair of its stores), whether it accepts the same chain id, how the application puts the certificate first in block H + 1 (in `PrepareProposal`, where there is no last extended commit), and how a remote signer signs the recovery bytes, are the spike's questions in build step 2, when CometBFT is integrated. Nothing here depends on the answers but the mechanics of the restart. (Answered in §21, Amendment 7.)

### 16.5 Build

- `src/dgi/consensus.py`: `Recovery` and the genesis's `recoveries`; `genesis_hash`; `recovery_sign_bytes`, `make_recovery_vote`, `certificate`, `verify_certificate`, `recovery_equivocations`.
- `src/dgi/orderer.py`: `Application.forced` takes the certificate in the first block after each recovery, checked against that recovery's configuration, and refuses one anywhere else.
- `src/dgi/simnet.py`: `SimValidator.recovery_vote` (only for its own stop point; one per number, kept on disk; a `recover` hook for Byzantine votes); the recovery package on disk; `SimulatedNetwork.recover` runs item 7.

### 16.6 Checks

On the simulated network of four validators, each with its stores on disk (`tests/test_recovery.py`).

| Check | Test | Result |
|---|---|---|
| Items 5 and 6: with no extended commit anywhere the chain stops; the certificate resumes it, its first block forces, a censoring proposer is rejected, and the checkpoint is applied before its deadline | `test_a_certificate_resumes_the_chain_and_its_first_block_forces` | passes |
| Item 5: block H + 1 without the certificate, with only the certificate but not the forced operation, or with freshly and validly signed ordinary reports, is rejected | `test_the_first_block_after_a_recovery_must_carry_the_certificate` | passes |
| Item 5: a certificate in any other block is rejected | `test_a_certificate_is_refused_at_any_other_height` | passes |
| Item 5: more than two thirds of the power (powers 2, 2, 1, 1; three validators of four, 4 of 6, is not enough) | `test_a_certificate_needs_more_than_two_thirds_of_the_power` | passes |
| Item 5: the certificate's recovery, height, block, app hash and configuration; forged, duplicated, outside and misdirected votes; the validator's own committed block | `test_a_certificate_must_name_this_restart_and_the_block_each_validator_committed` | passes |
| Item 3: recovery votes and extension signatures cannot stand for each other | `test_recovery_votes_and_extension_signatures_cannot_stand_for_each_other` | passes |
| Item 5: a Byzantine recovery vote and a Byzantine assembler cannot drop a forced operation | `test_byzantine_recovery_votes_or_assembler_cannot_drop_a_forced_operation` | passes |
| Item 1: without two thirds of the power on one stop point the chain stays stopped | `test_without_agreement_on_the_stop_point_the_chain_stays_stopped` | passes |
| Item 3: a validator signs only for the block it committed | `test_a_validator_signs_only_for_the_block_it_committed` | passes |
| Item 4: one vote per recovery number, kept across a restart | `test_a_validator_signs_one_recovery_vote_per_recovery_number` | passes |
| Item 4: any two quorums share more than a third of the power; two certificates for one number name who signed both | `test_two_certificates_for_one_recovery_number_need_a_validator_to_sign_twice` | passes |
| Item 7: a validator restarted after the recovery still proposes block H + 1; a package for another configuration is refused | `test_a_validator_restarted_after_the_recovery_still_proposes_its_first_block` | passes |
| Item 2: a second recovery takes the next number; the first certificate stays valid for its own configuration, and every block replays | `test_a_second_recovery_takes_the_next_number` | passes |
| Revision 1, item 1: a validator that holds the extended commit of H refuses to sign, and keeps no vote; the same validator without it signs | `test_a_validator_that_holds_the_extended_commit_does_not_sign_a_recovery_vote` | passes |
| Revision 1, item 1: a stored commit that does not verify is as good as lost | `test_a_stored_extended_commit_that_does_not_verify_is_as_good_as_lost` | passes |
| Revision 1, item 2: with three of four validators without it, the procedure stops before anyone signs, and the holder's block forces the operation before its deadline | `test_no_recovery_while_one_validator_holds_the_extended_commit` | passes |
| Revision 1, item 2: a commit someone else brings stops the procedure; one said to exist, forged, from another round or height, or under the quorum does not | `test_only_an_extended_commit_that_verifies_stops_a_recovery` | passes |
| Revision 1, item 4: a holder that is down cannot object; after the recovery it makes the first block from the certificate, and its old commit is refused in place of it | `test_a_holder_that_is_down_does_not_stop_the_recovery` | passes |
| The gap of §16.1 | the same tests with `Application.forced` forcing nothing in the first block after a recovery (not committed) | 4 of them fail |
| §9 item 1: the suite | `python -m pytest -q`, every block checking its app hash | passes: 952 tests, 13 of them new (939 on `main`) |
| §9 item 1: lint | `ruff check src` | 50 findings, as on `main` |
| §9 item 1: CI's mock runs | every output of `ci.yml`'s mock steps, on this branch and on `main`, the source hash pinned | all 37 files byte for byte identical, the SQLite stores included: the single-validator orderer runs with vote extensions off, and no genesis there has a recovery |

### 16.7 Revision 1: no recovery while the extended commit can be produced

- **Status:** **Accepted** (2026-12-18), by the owner. Proposed the same day, with its build. Found by the owner: a validator that still held the extended commit of H could sign a recovery vote.

**Context.** The recovery is for the case in which no validator holds the extended commit of H (§10.6.7 item 4). As built, `recovery_vote` checked the stop point and the one vote per number, but not whether the validator still held the commit. A validator that held it could sign, and so stop voting on the old chain at H + 1 (§16.2 item 4). Safety held: one block H + 1 can be committed, and it forces from fresh extensions with more than a third of honest power. But a recovery made while the commit exists replaces the extensions the old chain reported with fresh ones, so an operation they reported is forced only if its client sends it again; and with signers holding more than two thirds of the power, the holder's own block H + 1 can no longer be committed. §10.6.7 item 3 says one holder is enough; a recovery must not override it.

**Decision.**

1. **A validator that holds the extended commit of H does not sign a recovery vote.** It refuses and keeps nothing, and the chain continues from its commit. A commit counts as held only if it passes the check of item 3; a stored commit that does not verify is as good as lost. The check of one vote per recovery number comes first: a validator that has signed keeps its vote, even if its commit turns up later.
2. **The procedure stops if anyone produces the commit** (a new first step of §16.2 item 7). Before a restart configuration is published, every validator is asked for the extended commit of H, and anyone else may bring one. If one passes item 3, there is no recovery: the holder proposes block H + 1 in its turn, and it forces as usual.
3. **Only a commit that verifies counts:** it names block H, and votes in its round with more than two thirds of the power, each from a validator in the set, once, with an extension that names block H and a signature that verifies, as §10.6.6 checks reports (`verify_extended_commit`). One said to exist stops nothing, as forcing is never skipped because a commit is said to be missing (§10.6.7 item 4).
4. **What this cannot enforce.** A certificate cannot prove that the commit is gone. Item 1 binds honest validators and item 2 binds the procedure. A holder that is down while the procedure runs cannot object. Once the recovery is made, its commit no longer counts: the signers hold more than two thirds of the power and do not vote on the old chain at H + 1, so a block from it cannot be committed; the holder restarts under the restart configuration, and block H + 1 must carry the certificate (§16.2 item 5). A Byzantine signer is covered by §16.2 items 4 and 5. A statement "I do not hold it" in the sign bytes was considered and not adopted: a signed claim of absence proves nothing and cannot be checked later.

**Build.** `src/dgi/consensus.py`: `verify_extended_commit`. `src/dgi/simnet.py`: `SimValidator.extended_commit_of` (the commit it holds for H, if it verifies); `recovery_vote` refuses while it holds one; `SimulatedNetwork.recover` runs the new first step over every running validator and the commits in `presented`, and raises `RecoveryError` if one verifies. The checks are the Revision 1 rows of §16.6. Each new rule, removed in turn, makes at least one of them fail.

## 17. Build record: step 2, part 1 (CometBFT with four validators)

- **Status:** **Accepted** (2026-12-21), by the owner. Proposed 2026-12-18, with its build. It is the first part of step 2 of §5.1: the state machine behind CometBFT v0.40.1, with four validators as local processes, in CI. It comes before the commit and reveal of §7, which §9's build order puts first (§17.6).

### 17.1 What is built

1. **An ABCI adapter** (`src/dgi/cometbft/app.py`). It serves the same `Application` as the single-validator orderer (§10.7) over ABCI 2.0's socket protocol, from protobuf classes generated from CometBFT v0.40.1's own definitions, with no Python ABCI library (§12.2 item 5). The generated classes are committed (`src/dgi/cometbft/proto`, made by `gen_protos.sh`), so running it needs only the protobuf runtime, the extra `cometbft`. Each request is handled under one lock, on any of CometBFT's four connections.
2. **The block hash is CometBFT's.** CometBFT gives the hash of each block in `ProcessProposal`, `ExtendVote` and `FinalizeBlock`, and checks the header chain itself. The adapter builds the application's `Block` with that hash (`engine_hash`, written `sha256:<hex>` like every hash in the ledger), the committed block and app hash as its parent, and the commit round CometBFT gives (`proposed_last_commit` or `decided_last_commit`). Extensions name it (Amendment 3 item 1), and the next block's reports are checked against it. In process, `engine_hash` is unset and nothing changes: with the software hash pinned, a ledger run, a mock evaluation and a mock experiment give byte-identical files on `main` and on the branch, SQLite stores included.
3. **The reports** are made in `PrepareProposal` from `local_last_commit`: one vote per validator that precommitted the block (`BLOCK_ID_FLAG_COMMIT`), with its extension and extension signature, in the payload of §10.6.6. `ProcessProposal`, `FinalizeBlock` and the rest of §10.6 are the application's, unchanged.
4. **The operations an extension reports.** `ExtendVote` receives no mempool, so the adapter keeps the operations CometBFT's mempool admitted: every new operation that passes `CheckTx` (under the mempool limits of §13.2 item 6), less those a committed block included or that no longer pass. `CheckTx` of type `RECHECK` is answered from that copy.
5. **The genesis.** The application reads CometBFT's `genesis.json`: the chain id and the validators (Ed25519 keys and voting power) from it, the consensus parameters of §10.6.3 from its `app_state` (`{"dgi": {"params": ...}}`). Vote extensions must be on from height 1 exactly when the parameters say so. `InitChain` refuses a request that differs. CometBFT's block size limit is the application's plus 1 MiB for the header and the last commit. A restart configuration (Amendment 5) is refused: its CometBFT side is §16.4's question and is not built (§17.5).
6. **An unexpected error ends the process** (§10.5). CometBFT loses its connection and stops, and the validator restarts from disk: the application replays its blocks (§10.4 item 6) and CometBFT's handshake gives it what it lacks.
7. **A local network** (`src/dgi/cometbft/net.py`): four validators, each a CometBFT process and an application process with their own directory, ports taken free, `timeout_commit` 300 ms (set from the genesis's `block_interval_ms` since Amendment 6, §18). Blocks come at that pace even when there is nothing to order, so deadlines in blocks run with the clock (§17.2); `create_empty_blocks` is left at CometBFT's default, since turning it off changes nothing once the first block is made. It submits operations through RPC, reads blocks, results and the application's state (ABCI queries `/state` and `/workflow`), stops validators with SIGKILL, and wipes one's store.
8. **Test hooks.** A validator becomes Byzantine with `byzantine.json` in its application's directory (it leaves the operations named out of its proposals, forced ones too if told), and crashes at a point of a block with `crash.json`. They are read only if present. A production build would leave them out; until there is one, they stay, named here.
9. **CI** runs the CometBFT tests in a job of their own: it builds CometBFT v0.40.1 with Go 1.25 (the binary is cached), installs the extra, and runs `tests/test_cometbft.py` with `DGI_COMETBFT_BIN` set. Without the binary, the module is skipped.

### 17.2 A finding: heights advance with the clock

The state's height is part of the state, so every block changes the app hash. CometBFT makes a block after every block whose app hash changed, even with `create_empty_blocks = false`. So once the chain has started, blocks come at the pace of the consensus timeouts (`timeout_commit`, 300 ms in the tests; 1 s is CometBFT's default), work or no work.

That is what §9 item 6 needs: deadlines are kept by blocks alone. But it has two consequences, for the owner to decide in part 2:

1. **A deadline counted in blocks is a time span set by the timeouts.** The tests use a deadline of 400 blocks. The deadline parameter, and the timeouts, belong together in the genesis. Settled by Amendment 6 (§18): the interval is the consensus parameter `block_interval_ms`, and each application checks its node's `timeout_commit` against it.
2. **§9 item 3 cannot hold as written.** It asks the two replays of item 1, run through four validators, to "give the same tables as item 1, with one operation per block". Under CometBFT, which heights operations land at depends on timing, and so do the deadlines reached. A proposal: run the replays with deadlines long enough that no role of an honest replay reaches one; then the experiment tables and evaluation results must be identical to item 1, and every validator must reach the same app hash at every height. Item 6's test of deadlines reached through blocks alone stays on the single-validator orderer, where heights are exact.

### 17.3 Checks

On four CometBFT v0.40.1 validators with equal power, as local processes (`tests/test_cometbft.py`). Each test feeds them a federation's operations (12 node registrations and activations, a workflow, a beacon round once the seed delay has passed, and the role assignment as a request), then submits checkpoints signed by the role holders.

| Check | Test | Result |
|---|---|---|
| The federation's operations are applied, each after its block's reports; from height 2 every block starts with reports from the commit round, with more than two thirds of the power, whose extensions all name the previous block (§12.3 item 1); every validator's header has the same app hash at every height | `test_four_validators_order_the_federation_with_reports_in_every_block` | passes |
| §10.8 item 6 with real votes: a checkpoint every proposer leaves out unless forced is forced in by the reports of validators with more than a third of the power, at position 1, applied before its deadline | `test_an_operation_no_proposer_wants_is_forced_in_by_the_reports` | passes |
| §10.8 item 6.1 with real proposers: validator 0 leaves the checkpoint out even when forced. It is sent so that the height that must carry it is validator 0's; the others reject validator 0's proposal in round 0, round 1 commits the checkpoint at position 1, before its deadline, and no honest proposal is ever rejected | `test_a_proposer_that_leaves_out_a_forced_operation_is_rejected` | passes (and fails if the adapter accepts every proposal) |
| §10.8 item 6.14 with real processes: every validator is killed with SIGKILL between two heights and restarted; the next block carries the reports of the last height, and an operation they force is applied; every application's store then replays from genesis to the app hash in CometBFT's headers | `test_a_full_restart_keeps_the_extended_commit_and_the_next_block_still_forces` | passes |
| §12.2 item 3: a validator that lost its store (keys and last signed height kept) rejoins by block sync, its application replaying every block, with the same app hash as the others, which never stopped | `test_a_validator_that_lost_its_store_rejoins_by_block_sync` | passes |
| §10.8 item 3 with real processes: validator 3's application is killed during `FinalizeBlock`, between `FinalizeBlock` and `Commit`, during the write at `Commit`, and after `Commit`; each time the others go on, and validator 3 restarts from disk and reaches the same app hash | `test_a_validator_killed_at_each_point_of_a_block_rejoins_with_the_same_state` | passes |
| §10.8 item 6.9: extension signatures made by the real nodes, from heights that committed in round 0 and in round 1, verify over `vote_extension_sign_bytes`, and not over another height, round or chain id. The vectors are in `tests/data/`, and this test runs in the main suite, without the binary | `tests/test_extension_vectors.py` | passes |

The whole module takes about two and a half minutes. The censoring test passed four times in a row locally.

### 17.4 What the ADR assumed, and what was found

- The commit round in `ProcessProposal` matched the reports' in every block, round 1 included (as the spike found, §12.1).
- `PrepareProposal` is called for heights a catching-up validator has passed (§12.2 item 4). The adapter's calls change no state, and the tests never count them.
- A validator's application killed after `Commit`, before CometBFT saved its state, is one block ahead of CometBFT at restart; CometBFT's handshake handles it, and the app hashes agree.

### 17.5 Not in this part (part 2)

- **§9 items 3 and 4** (built in §19): the replays through four validators (with item 3 restated, §17.2), and one faulty validator of four (a workflow finishes with one stopped; a forged synthesis in a proposal is rejected). They need the workflow runner on this network.
- **§10.8 item 6.8, the round attack with real votes** (built in §20). An application never receives another validator's round 0 extension signature: `VerifyVoteExtension` gives the extension without it, and `local_last_commit` holds the commit round only. A proposer presenting round 0 extensions needs a modified CometBFT node. Part 2 decides whether to build one, or to rest on the simulated network's test together with CometBFT giving the commit round (shown above).
- **§12.3 item 3:** a validator without the extended commit does not start. It needs a store without it, as after an offline state sync.
- **Amendment 5's CometBFT side** (§16.4; built in §21, but for the remote signer): restarting at H + 1 with a certificate, the chain id, and a remote signer for recovery votes.
- **§11.7 item 10** (ABCI fields), with the round attack (built in §20).

### 17.6 The build order

§9's build order puts commit and reveal (§7; §9 items 5 and 7, §11.7 items 5 to 9) before CometBFT. They are not built yet: `publishAnswer` and the reveal of reference answers still wait. This part brings CometBFT in first. It does not depend on commit and reveal, and they do not depend on it: both run on the same state machine. **The owner's decision** (2026-12-18): keep this order. CometBFT comes first, and commit and reveal follows as its own step. §9's build order is amended to match: (1) the split and the new clock; (2) CometBFT, items 3 and 4 and §10.8's repeats; (3) commit and reveal, items 5 and 7. §9 item 3's replays, restated as §17.2 proposes, wait for commit and reveal only where item 7 needs them.

## 18. Amendment 6: the block interval is a consensus parameter

- **Status:** **Accepted** (2026-12-18), by the owner. Proposed the same day, with its build. It settles §17.2 item 1 as the owner decided: deadlines stay counted in blocks, and the time a block takes is fixed in the genesis. It changes §10.6.3 (a new parameter) and §17.1 item 7.

### 18.1 Context

1. **A deadline is a number of blocks, and a block's length is set by each node.** Blocks come at the pace of CometBFT's `timeout_commit` (§17.2), but that is a line of each validator's own `config.toml`. The genesis fixed the deadlines and nothing about how long they last. Validators could agree on every height and still mean different spans of time by a deadline.
2. **CometBFT v0.40.1 has no chain-wide setting for it.** Its documentation describes `FinalizeBlock`'s `next_block_delay`, which lets the application set the pause in place of `timeout_commit`, but the v0.40.1 code does not have the field (neither its `.proto` files nor its Go code): it is documented for a later release. `timeout_commit` is the only control.
3. **Who sets the pace.** A height starts once validators with more than two thirds of the power have committed the last one and waited their `timeout_commit`; the proposer of the height then proposes. A validator with a longer `timeout_commit` delays mostly the heights it proposes, by up to `timeout_propose` (3 s by default), after which the next round's proposer takes over. Failed rounds and network delay lengthen blocks whatever the settings.

### 18.2 Decision

1. **Deadlines stay counted in blocks** (§9 item 6, unchanged). The alternative, counting them in the block header's time (agreed by every validator), was considered and not taken: it would change item 6 and the simulated network, which has no clock.
2. **A new consensus parameter, `block_interval_ms`** (§10.6.3): the pause after each block, in milliseconds, a non-negative integer, 1,000 by default (CometBFT's default `timeout_commit`). It is in the genesis's `app_state`, with the other parameters, and so in the genesis hash a recovery vote signs (§16). Like the other parameters, it is not in the app hash: nothing changes it after genesis.
3. **Every validator runs with it.** The application does not start unless its node's `config.toml` sets `consensus.timeout_commit` to exactly `block_interval_ms` (any Go duration of the same length) and leaves `skip_timeout_commit` off. The ABCI adapter reads the file named by its `--config` argument, which is required. This catches an honest operator's mistake. It cannot show what another validator runs with: a faulty validator can still change its own timeouts, and, by item 1.3, slow mainly the heights it proposes.
4. **What a deadline means in time.** A deadline of N blocks lasts at least about N × `block_interval_ms`, plus the time to agree on each block, and longer when rounds fail or proposers are slow. A deadline that must give a member a certain time sets N from that minimum. The local network uses 300 ms; the tests' deadline of 400 blocks is therefore at least about two minutes.
5. **When CometBFT has `next_block_delay`.** If the pinned version moves to one that has it, `FinalizeBlock` returns `block_interval_ms` there, and the check of item 3 is dropped. That is a version change (§12.2), proposed when it comes.

### 18.3 Build

- `ConsensusParams.block_interval_ms` and its check in `check_params` (`src/dgi/consensus.py`).
- `parse_duration`, which reads a Go duration as CometBFT does, and `check_node_config`, in `src/dgi/cometbft/app.py`. `serve` checks the node's configuration before it opens its port; the command line takes `--config`.
- The local network (`src/dgi/cometbft/net.py`) writes every node's `timeout_commit` from the genesis parameter (300 ms) and passes `--config` to each application. Its own `timeout_commit` setting is gone.
- CI's CometBFT job also runs `tests/test_block_interval.py`.

### 18.4 Checks

| Check | Test | Result |
|---|---|---|
| `block_interval_ms` is a non-negative integer (0 allowed, as CometBFT allows `0s`); 1,000 by default | `tests/test_block_interval.py::test_the_block_interval_is_a_non_negative_integer_of_the_genesis` | passes |
| It is part of the genesis hash | `test_the_block_interval_is_part_of_the_genesis_hash` | passes |
| Go durations are read as CometBFT reads them (`0`, `300ms`, `1.5s`, `1m0.5s`, `10µs`, ...), and malformed or negative ones are refused | `test_go_durations_are_read_as_cometbft_reads_them`, `test_a_malformed_duration_is_refused` | passes |
| A node whose `timeout_commit` equals the interval may run, however it is written; one with another value, a value that is not a duration, no value, or `skip_timeout_commit` on is refused | `test_a_node_whose_timeout_commit_is_the_genesis_interval_may_run`, `test_a_node_configured_otherwise_is_refused` | passes |
| CometBFT's `genesis.json` carries the interval to the application | `test_the_genesis_file_carries_the_interval` | passes |
| On a real node: each node's `timeout_commit` is set from the genesis, and a validator set to 1 s against a genesis of 300 ms does not start, with the reason in its log | `tests/test_cometbft.py::test_a_validator_configured_with_another_block_interval_does_not_start` | passes |
| With nothing submitted, heights advance and an open role's remaining blocks shrink (§17.2) | `test_heights_and_so_deadlines_advance_with_no_operations_submitted` | passes |
| The other CometBFT tests, with the interval now from the genesis | `tests/test_cometbft.py` | pass |

## 19. Build record: step 2, part 2 (the workflows on four validators)

- **Status:** **Accepted** (2026-12-18), by the owner. Proposed the same day, with its build. It builds §9 items 3 and 4 on CometBFT, which §17.5 left for part 2, with §9 item 3 restated as the owner decided (§19.2 item 3).

### 19.1 What is built

1. **A network orderer** (`src/dgi/cometbft/orderer.py`, `NetworkOrderer`). It stands in for the single-validator orderer behind `LocalRegistry`, so the workflow runner, the evaluation and the experiments run unchanged. Operations go to every running validator through RPC, as a client sends them (§10.6.3 item 8). Every validator is sent each operation, whatever the earlier ones answered: not only until one admits it, and past one that cannot be reached. Each validator reports from its own mempool, so an operation one validator admits and does not pass on is still reported, and forced, by the others (§10.6.4). The first version stopped at the first validator that admitted it, which left that validator alone able to bury it; corrected before this part was merged. The sends go to all validators at once, each through its own sender, which keeps the order the client sent its operations in: a signer's sequence must arrive in order at every validator. A validator whose endpoint accepts the connection and does not answer delays only its own sends, by up to the RPC timeout (10 s); the call returns as soon as one validator admits the operation. The version merged first sent to one validator after another, so a hung validator delayed every validator after it by that timeout: at 100 ms a block, about 100 blocks each. One that CheckTx refuses everywhere is returned refused, with no block, and the call fails only if no validator can be reached. A refusal is returned only once every validator's answer is final. A CheckTx refusal is final, and so is a failure before the operation could arrive (the connection refused). A validator that has not answered, or whose call failed after the operation may have reached it (a timeout, a connection cut off), may still admit it. The outcome is then undetermined (`SubmissionUndetermined`), and the operation is watched for up to the orderer's timeout: its result if it is committed, the refusal once every answer is final, and otherwise an error saying the outcome is unknown. The version merged first returned the first refusal when the wait ended, even with a validator yet to answer, so a client could take as refused an operation that was then committed, and send its next operation with the same signer sequence. One that is admitted is waited for, and the call returns its result in the block that holds it. When the network stops, the senders stop first, and no send starts after that: the copies still queued are dropped, each answered "not sent", since every operation already has its outcome by then, and stopping waits for any send in progress (an RPC call gives up after 10 s). No sender outlives its network, so none can send to a stopped validator or to the next network's, which may be given the same ports. The version merged first only queued a stop marker and did not wait. Closing is atomic with sending: a copy is either queued before a sender's stop marker, and answered, or dropped as "not sent", never left behind the marker with no answer; and once the orderer is closed it takes no operation and starts no sender (`OrdererClosed`). Shutting down closes the senders, waits for them (up to 15 s), stops the validators, and, for a sender still in a call, waits up to 5 s more, since stopping its validator ends the call. A sender still running then stops the shutdown with an error (`ShutdownError`): the next network is not started and the run's directory is kept. At exit it is a warning. The version merged before only warned, then started the next network, so a sender still running could send to it on the same ports. A submission is queued for every validator or for none: the fan-out holds the orderer's senders lock throughout, so `OrdererClosed` means the operation was sent to no validator, and a submission that began first is sent, or answered "not sent", by every validator, with a normal outcome. The version merged before took the lock for one validator at a time, so closing could come between two: the caller was told the orderer was closed, as if nothing had been sent, while an earlier validator might still admit the operation. A network whose shutdown fails stays tracked until its shutdown succeeds: every later start, or stop, first retries it (closing and stopping again do nothing more; the senders are waited for again; agreement is not checked again), and fails again while a sender still runs. The version merged before forgot the network before shutting it down, so a caller that caught the error and started another network got one, beside a sender still running.
2. **A follower.** The registry reads committed state from an `Application` of the client's own, which takes no part in consensus. It follows the height the source validator's application has committed (ABCI query `/state`), not the height CometBFT reports: CometBFT saves a block, and reports its height, before its application commits it. A follower one block ahead let a client build a checkpoint on a state no validator's CheckTx had yet, and every validator refused it; the parallel sends made this show in CI. It runs every committed block, empty ones included, through `FinalizeBlock` and `Commit`, and checks its app hash after each block against the next block's header. `check_agreement` then checks every validator's headers, at every height, against the follower's app hashes.
3. **Requests on the network** (§11.2). A full `roleAssignment`, `recordWithdrawal` or `assignCorroboration` payload is prepared for the next height: its grants carry heights. Where heights pass by themselves (§17.2) it lands later and no longer matches, and the operation is dropped. The first run on the network stalled on this. On the network orderer, `LocalRegistry` therefore sends the requests, and the state machine works out the effects at the operation's position. On the single-validator orderer nothing changes: the full payloads are sent, as before.
4. **`DGI_ORDERER=cometbft`.** `build_federation` then starts four local validators for each federation (`start_network_orderer`). One network runs at a time: starting the next one, or the end of the process, first checks that the last one's validators agree with what its follower served, and stops it. A disagreement ends the process with an error. The block interval is `DGI_COMETBFT_BLOCK_INTERVAL_MS`, 100 ms by default. A run keeps nothing between processes, so a state directory is refused.
5. **The replay workflow** (`replay.yml`) takes `orderer: cometbft`. It builds CometBFT v0.40.1, installs the extra and sets `DGI_ORDERER`. On CI's machines an operation takes about half a second, so a replay on four validators should run one configuration at a time (the job's limit is raised to 6 hours). A randomised configuration with 20 seeds can still take longer than that, so the workflow also takes a range of seeds (`seeds`, `first_seed`), and the runs of a range are the same as those of the whole experiment for those seeds. The sealed calibration run keeps a ledger between commands and is refused with it.
6. **A test hook, added to §17.1 item 8's.** `byzantine.json` may hold `{"insert": [tx, ...]}`: the validator adds those operations to its proposals though CheckTx would refuse them (`LocalNet.insert`).
7. **Gossip on one machine.** The local network sets CometBFT's `peer_gossip_sleep_duration` to 10 ms (100 ms by default). It changes how fast a block is agreed, not what is agreed; the smoke evaluation took 62 s with it and 68 s without.

### 19.2 Choices

1. **Why a follower, not queries.** The registry's reads are many and synchronous (draws, grants, deadlines, records). Querying a validator for each would need a query for every read the registry makes. A follower serves them from a full copy of the state, which is checked against the chain at every block, so it serves exactly what the validators committed.
2. **The beacon rounds.** In replay mode the runner submits beacon rounds until a workflow's seed exists. With `seed_delay = 1`, as in every configuration here, that is one round per workflow on both orderers, so the draws are the same. With a longer delay the single-validator orderer needs more rounds than the network, where heights pass by themselves, and the draws would differ. This is noted for any configuration that changes it.
3. **§9 item 3, restated** (the owner's decision of 2026-12-18, proposed in §17.2 item 2). The replays through four validators must give experiment tables and evaluation results identical to the single-validator orderer's, and every validator must reach the same app hash at every height. The ledger's height and head hash may differ, because which heights operations land at depends on timing. Item 6's test of deadlines reached through blocks alone stays on the single-validator orderer, where heights are exact.

### 19.3 Checks

| Check | Test or run | Result |
|---|---|---|
| §9 item 3 (restated), in a test: four workflows (math, code, general) give the same records on four validators as on the single-validator orderer; the ledger replays; every validator's header at every height names the follower's app hash | `tests/test_cometbft_workflow.py::test_four_validators_give_the_records_of_the_single_validator_orderer` | passes |
| §9 item 3 (restated), CI's mock runs: the smoke evaluation and an experiment (configurations A and F, 2 seeds), each run on both orderers | the CometBFT job's last step | the experiment's files are identical byte for byte; the evaluation's report and progress are identical except the ledger's height and head hash (for example 111 heights against 128) |
| §9 item 3 (restated), the real replays: math-confirm3 (A, F and H, 20 seeds) and nocheck-targeted (F, 20 seeds, `high_stakes`) on four validators, each against the same replay on the single-validator orderer | `replay.yml` with `orderer: cometbft`. A: run #37. F and H, which take about 32 minutes a seed on four validators, past GitHub's 6-hour job limit for 20 seeds, in ranges of seeds (`first_seed`, `seeds`): math-confirm3 F as #43 (seeds 1–7), #44 (8–14) and #45 (15–20); H as #46, #47 and #48; nocheck-targeted F as #49 (1–10) and #50 (11–20). Against single-validator runs #41 (math-confirm3: A, F and H) and #42 (nocheck-targeted F). #37 and #41–#42 from `main` at `e9defdf`, #43–#50 at `310043e` | **passes**. Every seed's results are identical to the same seed's on the single-validator orderer: A, and all 20 seeds of math-confirm3 F, math-confirm3 H and nocheck-targeted F. Put back together, each configuration's 20 seeds give exactly the single run's summary measures. Reviews and gating are identical byte for byte. The evaluation report differs only in the ledger's height and head hash, the network's empty blocks included (about 2,150 to 2,270 heights on math-confirm3 against 1,149, and about 2,750 to 2,850 on nocheck-targeted against 1,488). In #43–#50, each node's runtime provenance id also differs, in the report and in the evaluation's progress: it hashes the DGI source, which PRs 127 and 128 changed between the two commits. Runs #38–#40, the first attempt at F and H with 20 seeds in one job, stopped at the time limit; what they finished matched as well |
| A range of seeds gives exactly the runs a longer experiment gives for those seeds | `tests/test_role_assignment.py::test_a_range_of_seeds_gives_the_runs_a_longer_experiment_gives_for_them` | passes |
| §9 item 4: with validator 3 stopped, the chain goes on, two workflows give the same records as on the single-validator orderer, the three running validators agree at every height, and validator 3 restarted reaches the same app hash at every height | `test_with_one_validator_stopped_the_chain_goes_on_and_a_workflow_finishes` | passes |
| §9 item 4: ADR 0006's forged third-solver agreement. No honest validator admits it; validator 3 puts it in its proposal; the block is accepted (§10.8 item 2); the operation is rejected in it ("does not follow from the signed contents"); nothing is recorded; the honest synthesis is then recorded; all four validators agree at every height | `test_a_forged_synthesis_in_a_proposal_is_rejected_in_the_block` | passes |
| A client sends each operation to every running validator: past the first admission, past an unreachable validator; admitted if any admits it, else the first refusal; an error only if none answers | `tests/test_submit_fanout.py` | passes |
| The sends go to all validators at once: with one validator taking 3 s to answer, the others are sent the operation at once and the call returns admitted within a second; a slow validator is sent a client's operations in the order sent; a refused operation waits for answers no longer than its limit. With sends one after another, these fail | `tests/test_submit_fanout.py::test_an_unresponsive_validator_delays_only_its_own_sends`, `test_a_slow_validator_is_sent_a_clients_operations_in_order`, `test_a_refused_operation_waits_for_answers_no_longer_than_the_limit` | passes; the first and third fail with sends one after another, as they must |
| A refusal only once every answer is final. With validator 0 refusing and validator 1 yet to answer, or failed after the operation may have reached it, the outcome is undetermined, not a refusal; if validator 1 then admits it and it is committed, the client gets its result in the block; if every validator refuses, the refusal; still undetermined at the limit, an error saying so. A timeout or a connection cut off counts as "may have arrived"; a refused connection does not | `tests/test_submit_fanout.py`: the tests on undetermined outcomes | passes; five fail with the code merged first, as they must |
| Stopping the senders: with a validator taking 1 s to answer and five copies queued behind the send in progress, `close()` starts no new send, drops the five ("not sent"), and returns in under 2.5 s with every sender thread ended; a send after `close()` is dropped at once; a sender still in a call past the limit is returned, with a warning | `tests/test_submit_fanout.py::test_close_drops_queued_copies_and_returns_once_every_sender_has_ended`, `test_close_reports_a_sender_still_in_a_call_after_its_limit` | passes; both fail with a `close()` that only queues the stop marker, as they must |
| A copy sent while its sender closes is answered: `put()` paused between its check and its enqueue while `close()` runs; the thread ends and the ticket holds an answer. Without the lock, the copy is left behind the stop marker, unanswered. After `close()`, a submission raises `OrdererClosed` and no sender is started. Shutting down with a sender in a call until its validator is stopped completes and removes the directory; with one that keeps running, it raises `ShutdownError`, keeps the directory, and the next network is not started | `tests/test_submit_fanout.py::test_an_operation_put_while_its_sender_closes_is_answered_not_stranded`, `::test_no_operation_is_taken_after_close_and_no_sender_is_started`, `::test_stopping_the_validators_ends_a_call_still_in_progress_and_the_network_stops`, `::test_a_sender_running_after_its_validators_stopped_makes_shutdown_fail` | passes; each fails with its part of the change taken out |
| A submission is queued for every validator or for none: `submit()` paused once it has queued for validator 0 while `close()` runs gets an outcome, not `OrdererClosed`, and every validator sends it or answers "not sent"; after `close()`, `OrdererClosed` and no validator is sent it. With the lock taken per validator, the caller gets `OrdererClosed` with the operation already queued for validator 0. A network whose shutdown failed stays tracked: a start, and a second start by a caller that caught the error, both raise `ShutdownError`, start nothing and keep the old directory, with agreement checked once; once the sender ends, the next start shuts the old network down, removes its directory and goes on. With the network forgotten before shutting down, the second start goes on | `tests/test_submit_fanout.py::test_a_submission_is_queued_for_every_validator_or_for_none_while_the_orderer_closes`, `::test_no_operation_is_taken_after_close_and_no_sender_is_started`, `::test_a_network_whose_shutdown_failed_stays_tracked_until_its_sender_ends` | passes; each fails with its part of the change taken out |
| The follower stops at the height the source validator's application has committed, not the height CometBFT reports, which was ahead of it in 37 of 447 samples on a local network | `tests/test_submit_fanout.py::test_the_follower_stops_at_the_height_the_application_has_committed`; the workflow tests | passes |
| On four validators, with no mempool gossip and validator 0 leaving the checkpoint out of every proposal, it is committed in another validator's block. With the old submission, stopping at the first admission, it never is | `tests/test_cometbft.py::test_a_client_sends_to_every_validator_so_one_that_keeps_an_operation_cannot_bury_it` | passes; fails with the old submission, as it must |
| The single-validator orderer is unchanged | the suite, and CI's mock runs on `main`'s path | passes |
| Before the requests (§19.1 item 3), the first run stalled: a full `roleAssignment` was admitted, never committed, and left every mempool | the smoke evaluation on four validators | fixed |

### 19.4 Still to do in part 2

The round attack with real votes (§10.8 item 6.8) and §11.7 item 10, built in §20; §12.3 item 3; and Amendment 5's CometBFT side (§16.4), as its own amendment. §17.5's other items are built here.

## 20. Build record: step 2, part 2 (the round attack with real votes)

- **Status:** **Accepted** (2026-12-18), by the owner. Proposed the same day, with its build. It builds §10.8 item 6.8's round attack with real votes and §11.7 item 10, which §17.5 left for part 2, with a test-only patched CometBFT, as the owner decided.

### 20.1 What is built

1. **A test-only CometBFT** (`tests/cometbft/round-attack.patch`, built by `tests/cometbft/build-attack.sh`). The patch adds `consensus/dgi_round_attack.go` and `state/dgi_round_attack.go` to CometBFT v0.40.1, with three one-line hooks: in `signAddVote`, in `updateToState` and in `CreateProposalBlock`. A validator runs the attack only when `DGI_ROUND_ATTACK_FROM` is set. The binary is never used outside the tests, and nothing in `src/` depends on it.
2. **The attack it makes.** At the first height H at or above `DGI_ROUND_ATTACK_FROM` whose next height the validator proposes in round 0:
   - in round 0 of H it precommits nil in public, and signs a precommit for the block, with its vote extension, which it keeps back. It signs this one with the key itself, since the signer's double-sign protection would refuse a second precommit for the round: it equivocates, as a Byzantine validator can;
   - if a later round commits the same block, it keeps H's round 0 extended votes: the others' precommits for the block and the one it kept back;
   - proposing H + 1 in round 0, it gives its application those votes as `local_last_commit`, in place of the commit round's. The application is not changed: it reports what CometBFT gives it, as an honest application does.
3. **Why it needs a stopped validator.** For round 0 to fail while honest validators precommit the block, fewer than two thirds of the power may precommit it, and more than two thirds must precommit something so that the round times out. With four validators of equal power, one honest validator is stopped: the other two precommit the block, the attacker precommits nil, and round 0 fails. With it running, its precommit would commit the block in round 0. The attacker must propose H + 1 in round 0, so the validator before it in the proposer rotation must propose H and be running. With equal power CometBFT rotates proposers in the order of their addresses, which come from keys made for each run, so the test stops the validator two places from the attacker in that order. A first version always stopped validator 3. When validator 3 came just before the attacker in the rotation, the attack never started and the test failed; it was found and fixed before this part was merged. The attacker's own round 0 extension is what lifts the reports above two thirds: honest validators' round 0 extensions alone cannot pass two thirds without committing round 0.
4. **Why a proposal is rejected, in the log.** `Application.proposal_error` gives the reason `process_proposal` rejects a block (`process_proposal` is now `proposal_error(...) is None`), and the ABCI adapter logs it with the rejected block's reports.
5. **A per-validator binary in the local network.** `LocalNet` takes `node_binary` and `node_env`, so one validator runs the test binary with its own environment.
6. **CI** builds the binary in the CometBFT job, cached by the patch's hash, and runs `tests/test_round_attack.py` with `DGI_COMETBFT_ATTACK_BIN` set.

### 20.2 What the run shows (§11.7 item 10)

On four validators (`tests/test_round_attack.py`), in a run here: the attacker kept back its round 0 precommit at height 5, and round 1 committed the block. It proposed height 6 in round 0 with reports from round 0 holding three votes. Both honest validators rejected the proposal, with the reason "inclusion reports refused: inclusion reports from round 0, not the commit round 1". Height 6 was committed in a later round, with reports from round 1.

The fields this rests on, as ABCI gives them: `ProcessProposal` and `FinalizeBlock` give the round of the last commit (`proposed_last_commit.round`, `decided_last_commit.round`), and `PrepareProposal` gives the proposer's `local_last_commit` with its round and each vote's extension and extension signature (§17.1). The application checks the reports against the round CometBFT gives, never the round the reports claim. Items 4.2 and 4.4 of §10.6.6 were dropped with Amendment 3, and the attack is still rejected, for the round alone:

- the reports verify in full for round 0: every extension names block 5, every signature verifies, and they carry three quarters of the power;
- against the commit round they fail, at the round field, and also at the signatures if the round field is rewritten, because an extension's signature covers its round.

### 20.3 Checks

| Check | Test | Result |
|---|---|---|
| §10.8 item 6.8 with real votes: the attacker's round 0 reports are rejected by both honest validators, for the round alone; the height is then committed with the commit round's reports, and the running validators agree on the app hash | `tests/test_round_attack.py::test_the_round_attack_with_real_votes_is_rejected` | passes |
| The test catches the hole: an application that took the reports' own round in place of CometBFT's commit round accepts the attack | the same test, with `forcing_error` reading the round from the reports | fails, as it must (the honest validators accept the proposal) |
| `proposal_error` changes no decision | `tests/test_orderer.py`, `tests/test_forced_inclusion.py`, the suite | passes |

### 20.4 Still to do in part 2

§12.3 item 3 (a validator without the extended commit does not start). Amendment 5's CometBFT side is Amendment 7 (§21).

## 21. Amendment 7: the CometBFT side of recovery

- **Status:** **Accepted** (2026-12-19), by the owner. Proposed 2026-12-18, with its build. It answers the questions §16.4 left to build step 2, and builds Amendment 5 on CometBFT v0.40.1. It changes no rule of §16.2. It adds what CometBFT needs (item 2.3), and one duty for a validator that signs a recovery vote (item 2.5).

### 21.1 Context

Amendment 5 restarts a chain that no validator can continue: every validator has lost the extended commit of the last height H, so no proposer can make the reports of H + 1. A recovery certificate stands in for them. §16.4 left four questions to CometBFT's integration: how CometBFT restarts at H + 1 without the extended commit of H, whether it keeps the chain id, how the certificate gets first into block H + 1, and how a remote signer signs a recovery vote. Until now the ABCI adapter refused a genesis with recoveries.

### 21.2 Decision

1. **The restart configuration is CometBFT's `genesis.json`.** It is the chain's genesis with:
   - the new recovery appended to `app_state.dgi.recoveries`, after any earlier ones;
   - `initial_height` set to H + 1;
   - `app_hash` set to the app hash at H (hex).

   The chain id, the validators and the consensus parameters are unchanged (§16.2 item 2). CometBFT accepts the same chain id: it keeps no record of past chains. The application refuses a genesis whose `initial_height` and `app_hash` are not those of its last recovery, or, without a recovery, not 1 and empty. CometBFT writes `initial_height` "0" for 1, and so does the check.
2. **The validators restart from an empty CometBFT store.** Each validator replaces its `genesis.json`, clears CometBFT's store and its signer's last-signed state (`cometbft unsafe-reset-all`), keeps its application's store, and starts. Clearing the signer's state lets a validator sign at H + 1 again, though it may have signed prevotes or precommits at H + 1 on the old chain before it stopped. Those were for a block that was never committed, and no block of the old chain at H + 1 can be committed after the recovery (§16.2 item 4). CometBFT could still treat an old vote and a new one as a duplicate vote if someone submits them as evidence. The state machine takes no action on evidence. The application must hold the blocks up to H: one whose store ends below H does not start, and says so. CometBFT's block sync cannot give it those blocks, since the new store begins at H + 1. It needs a copy of another validator's application store, which it checks block by block as it loads (§10.4).
3. **What CometBFT v0.40.1 needs: `InitChain` at H + 1.** If CometBFT starts with an empty store and an application that reports height H, its handshake only checks the app hash against the genesis. It saves no state, and the node then fails with a nil validator set before it starts. So, under a restart configuration and until the application commits past H, the adapter reports no block (`Info` height 0). CometBFT then calls `InitChain` with the genesis, and the adapter answers with the app hash at H. It checks that `InitChain`'s initial height is H + 1, and leaves the application's state as it is. This is what a chain that begins at `initial_height` H + 1 is to CometBFT. After the first block it reports its height as before.
4. **The certificate is first in block H + 1.** `PrepareProposal` at H + 1 gives no `local_last_commit`. The adapter puts the certificate of the recovery package in its place. The operators install the package as `recovery.json` in each application's directory (§16.2 item 7). The application refuses to start with a package for another configuration. A validator without a package proposes no certificate: its proposal is rejected and a later round's proposer proposes, and the adapter logs the reason. `ProcessProposal` and `FinalizeBlock` check the certificate as §16.2 item 5 says, as before.
5. **A validator keeps the operations its recovery vote reports.** A recovery vote's extension is made over the operations clients sent again before the cutoff (§16.2 item 3). Mempools are empty after the restart. If nobody sent a forced operation again, no proposer would hold it, every honest validator would reject a block H + 1 without it, and the chain would wait until a client sent it again, forever if none did. §11.6 item 3 rests on "the validators that reported the operation hold it". To keep that true, a validator keeps the operations it reported with its vote (`recovery-votes.json`), and its proposal for H + 1 offers them. More than a third of the power reported each forced operation, so a later round's proposer holds it.
6. **The tool.** `python -m dgi.cometbft.recovery` gives the procedure's steps (§16.2 item 7) as commands:
   - `stop-point`: a validator's stop point, from its application's store;
   - `restart`: the restart configuration, from the genesis and the stop point;
   - `vote`: a validator's recovery vote, with its consensus key and the operations sent again;
   - `certificate`: the recovery package, checked.

   `vote` keeps §16.2 items 1 and 4 and Revision 1. It refuses while the validator's CometBFT store is present (the extended commit may be in it; §16.7). It refuses a key that is not a validator's, and a stop point that is not the validator's own. It gives the same vote again for the same configuration, and refuses another configuration for the same number.
7. **A remote signer cannot sign a recovery vote.** Recovery bytes are not a message CometBFT's signer protocol carries (§16.2 item 3 makes them unlike any). The tool signs with the key in `priv_validator_key.json`. A validator whose key is held by a remote signer (a KMS) signs with the key's holder's own tool, outside CometBFT. This is not built.

### 21.3 Build

- `src/dgi/cometbft/recovery.py`: the tool of item 2.6, and `load_package` and `kept_operations` for the adapter.
- `src/dgi/cometbft/app.py`:
  - `load_genesis` reads the recoveries and checks `initial_height` and `app_hash` (item 2.1);
  - the adapter loads the package and the kept operations at start, and refuses an application store that ends below H (item 2.2);
  - `Info` and `InitChain` follow item 2.3;
  - `PrepareProposal` at H + 1 follows items 2.4 and 2.5.
- `src/dgi/cometbft/net.py`: `LocalNet.lose_engine` deletes a stopped validator's CometBFT store and keeps its application's; `LocalNet.install_restart` installs the configuration and package and resets the store.
- CI's CometBFT job runs `tests/test_cometbft_recovery.py` and `tests/test_restart_genesis.py`.

### 21.4 Checks

| Check | Test | Result |
|---|---|---|
| On four validators: the chain stops at a height all four committed, every validator loses its CometBFT store, the tool gives the stop point, the configuration, four votes and the package. CometBFT restarts at H + 1 under the same chain id. Block H + 1 carries the certificate first and the operation it forces at position 1, applied, although every proposer leaves it out unless forced and no client sends it again. The chain goes on, and the validators agree on the app hash | `tests/test_cometbft_recovery.py::test_a_chain_no_validator_can_continue_recovers_under_a_certificate` | passes |
| The tool refuses a vote while the CometBFT store is present, gives the same vote again for the same configuration, and refuses a second configuration for the same number. The application refuses a package for another configuration | the same test | passes |
| A validator whose application store ends below the stop point does not start under the restart configuration, and says why | `tests/test_cometbft_recovery.py::test_an_application_refuses_a_restart_it_cannot_serve` | passes |
| The restart configuration keeps the chain id, validators and parameters, starts at H + 1 on the app hash at H, and a second recovery leaves the first's configuration hash unchanged | `tests/test_restart_genesis.py::test_the_restart_configuration_keeps_the_chain_and_starts_after_the_stop_point` | passes |
| A genesis whose `initial_height` or `app_hash` disagrees with its last recovery, or that is not 1 and empty without one, is refused; so are unknown fields of `app_state.dgi` | `test_a_restart_configuration_whose_start_disagrees_with_its_recovery_is_refused`, `test_a_genesis_without_a_recovery_starts_at_height_one_on_no_state`, `test_unknown_fields_of_the_application_state_are_refused` | passes |
| A package is loaded only for its configuration, and votes with two thirds of the power, not more, make none | `test_a_package_is_installed_only_for_its_configuration` | passes |
| The rest of the CometBFT tests, with the genesis check | `tests/test_cometbft.py` and the others | pass |

### 21.5 Not settled here

1. **A remote signer** (item 2.7).
2. **A validator whose application store was lost too** (item 2.2) restarts from a copy of another's. Copying and checking are not built.
3. **Light clients across a restart.** Block H + 1 has no last block id, and its header does not link to block H. A light client that follows headers one by one needs the restart configuration to cross it. It is not tested here; a light client is not part of the build.

## 22. Build record: step 3, part 1 (commit and reveal: requesters, answers and the reveal)

- **Status:** **Accepted** (2026-12-21), by the owner. Proposed 2026-12-20, with its build. It is the first of three parts of step 3 of §9's build order (amended by §17.6), commit and reveal, as the owner decided on 2026-12-20: part 1 builds the commitment, the answers, the reveal and the missed reveal (§7.1 items 1 and 2, §11.3, §11.4, §11.5.2 item 1); part 2 builds settlement (§7.1 items 3 and 4, §7.3, §7.4, §11.5, §11.5.2 items 2 to 5), with a checker registration proposed as Amendment 8; part 3 runs §9 item 7. It changes no rule. It fixes the defaults §7.1 and §11.5.2 left to the build (§22.2 item 1), and records one finding (§22.3).

### 22.1 What is built

1. **Requesters tied to an operator** (§11.4 item 2). `registerRequester`, signed by a registered operator, with the requester's proof of possession, ties a requester id and key to that operator. Only such a requester may register a workflow with a real check; a workflow without one keeps today's rule.
2. **The commitment** (§7.1 item 1). A workflow for a task with a real check (one whose comparison type is not `none`, `check_is_derivable`) carries `checks_commitment`: the hash of the network id, the workflow id, the task id, the task's checks and a salt. The checks are the verifier fields answer comparison does not read (`checks_of`: everything but `COMPARISON_KEYS`): the reference expression, integrand or equation, or the hidden tests. A workflow without a real check carries none. Registration is refused without one, and with one where there is no real check.
3. **h_close and the answer deadline** (§11.3, §11.5.2 item 1). At the end of the block in which a workflow's last role closes, the state machine records h_close, makes each solving role that contributed answer-pending, and fixes the workflow's one answer deadline, h_close plus the answer window.
4. **`publishAnswer`** (§11.5.2 item 1). The network id, the workflow id, the role and the answer's text, with no signature: anyone holding the text may submit it. It is valid for an answer-pending role, if the text's hash is the content hash in the role's checkpoint, and if it is applied below the answer deadline. It is deadline-sensitive and carries no signer sequence (§10.6.3 items 1 and 13).
5. **Missed answers, recorded by the state machine** (§11.5.2 item 1, Revision 7). When the block at the answer deadline opens, before any of its operations, the state machine records every contributed answer not on the ledger as missed: a liveness event, `withheld_answer`, counted by the liveness gate with the others (`selection.liveness_rate`) and kept apart from them in the node's record. Empty blocks record it too, and so does reading a Phase 1 log (`skip_to`): whether an answer was missed depends only on the height. A `publishAnswer` for the block at the deadline is refused by `CheckTx`, and in that block by the state machine.
6. **The settlement height and the reveal deadline** (§11.4 item 1). The settlement height is the height at which the last owed answer reached the ledger, if all did below the answer deadline, and otherwise the answer deadline. The reveal deadline is the settlement height plus the reveal window. A workflow whose roles all closed with no solving contribution is settled at h_close.
7. **`revealChecks`** (§7.1 item 2). The network id, the workflow id, the checks, the salt, and the answers it carries, by role. Unsigned: matching the commitment is what authorizes it. It is accepted only if:
   - the workflow has a real check, is neither revealed nor missed, and did not end `insufficient`;
   - no role is open: h_close is recorded (§11.3);
   - it is applied below the reveal deadline, once there is one;
   - the salt is 32 to 128 lowercase hex digits, 128 to 512 bits (§11.5.1 item 6);
   - the checks and the salt match the commitment;
   - each answer it carries matches its checkpoint, and is not one recorded missed; an answer already published may be carried again, and changes nothing;
   - every contributed answer is published, carried or missed;
   - an answer not yet published is carried only below the answer deadline (Revision 7).
   Carrying an answer is publishing it, at the reveal's height. The reveal stores the checks and the salt; part 2 settles from them.
8. **`missedReveal`** (§11.4 item 1). Unsigned, valid at or after the reveal deadline for a workflow neither revealed nor missed. It ends the workflow with no status: a later reveal or synthesis is refused. It adds one to the requester's operator's missed reveals.
9. **The missed-reveal gate** (§11.4 item 3). When the block at a workflow's reveal deadline opens, the state machine adds one to its requester's operator's workflows past their reveal deadline, revealed or not. An operator with 20 or more of them and more than 10% missed may not register a workflow with a real check.
10. **Roles with a deadline** (§10.6.3 items 1, 2, 11 and 14). An answer-pending role is reported, forced and capped like an open role, under its own role key (§22.3), with the answer deadline less one as the last height its `publishAnswer` can be applied. For the cap, an answer owed counts from its contribution, not from h_close, so a role turning from open to answer-pending never raises the count (§10.6.3 item 11): a hypothesis that contributed while the review is still open keeps its place under `G_max`.
11. **The runner** (`Workflow`). It derives a salt from the requester's key and the workflow id (256 bits, secret until the reveal, and the same in every run), registers with the commitment, and once the review is recorded publishes each contributed answer and reveals. An answer larger than a deadline-sensitive operation may be (16 KB, §13.2 item 4) is carried in the reveal instead, which has the same deadline. `build_federation` registers the requester under the operator of the first node in the configuration. Synthesis is unchanged in this part: it still takes the outcomes of a real check from the record, and part 2 changes that.

### 22.2 Choices

1. **Defaults** (the owner's decision of 2026-12-20). The answer window (§11.5.2 item 1) and the reveal window (§7.1, §11.4) are each set in the workflow's requirements (`answer_deadline`, `reveal_deadline`), from 3 to 10,000 heights, and default to the workflow's role `deadline`, else `GRANT_TTL` (10,000 heights). In replay mode an honest runner never reaches them. The synthesis window comes with part 2.
2. **The deadline convention.** As §11.5.2 item 1 says for answers: an operation is on time if applied at a height below its deadline, and the state machine acts when the block at the deadline opens. The reveal deadline follows the same convention: a reveal is accepted below it, and `missedReveal` at or after it.
3. **Who submits.** `publishAnswer`, `revealChecks` and `missedReveal` name no submitter, so copies are one operation (§3.4). Only `registerRequester` is signed, by the operator and by the requester.
4. **Identical results** (§9 item 7, as the owner decided on 2026-12-20). The mock evaluation and experiment (smoke tasks; configurations A and F, 2 seeds) give, on this branch, the same experiment files byte for byte as on `main`, and the same evaluation report and progress except the runtime provenance id, which hashes the source (§13.3). The ledger gains `registerRequester`, `publishAnswer` and `revealChecks`; draws are unchanged, since every workflow still uses one beacon round (§19.2 item 2).

### 22.3 A finding: an answer-pending role needs its own key

The first version reported an answer-pending role under the key it had while open, the hash of its grant id. That stopped the chain in `test_capacity_under_splits`: the extended commit of the block that applied the hypothesis checkpoint reported the other checkpoint the split had made for that role, valid against the state before it. The next proposer, reading state in which the role had turned answer-pending under the same key, was forced to include that checkpoint, which no longer passes `CheckTx`, and no proposal could be accepted. An answer-pending role now has its own key, the hash of `answer:` and the grant id (`consensus.answer_role_key`), so reports made while a role was open never force anything for it once it has turned answer-pending.

### 22.4 Checks

| Check | Test or run | Result |
|---|---|---|
| §9 item 5 and §11.7 item 5: a reveal is refused while a replacement holds an open solving role, and accepted once it contributed; refused while the review is open, and while a replacement reviewer holds it, and accepted once the review is recorded. Answers are published only once no role is open | `tests/test_commit_reveal.py::test_the_reveal_waits_for_a_replacement_solver`, `::test_the_reveal_waits_for_the_review_and_a_replacement_reviewer`, `::test_answers_are_published_only_once_no_role_is_open` | passes; the first fails with the wait taken out |
| §9 item 5: a reveal whose checks or salt do not match the commitment is refused; a second reveal is refused | `::test_a_reveal_that_does_not_match_the_commitment_is_refused` | passes; fails with the commitment check taken out |
| §11.7 item 7: a salt shorter than 128 bits is refused, with a matching commitment | `::test_a_salt_shorter_than_128_bits_is_refused` | passes |
| A registration for a task with a real check carries a commitment, and one without a real check carries none | `::test_a_registration_for_a_task_with_a_real_check_carries_a_commitment_and_only_then` | passes |
| §11.7 item 6: a requester no operator registered may register a workflow without a check, not one with; a requester registration with a wrong operator signature is refused | `::test_a_requester_no_operator_registered_may_register_only_work_without_a_check` | passes |
| §11.7 item 6: `missedReveal` below the reveal deadline is refused, and at it applied; the workflow ends with no status, and a reveal or synthesis after it is refused; the operator's count of workflows past their reveal deadline and of missed reveals is one each | `::test_missed_reveal_before_the_deadline_is_refused_and_after_it_ends_the_workflow` | passes; fails with the scheduled events taken out |
| §11.7 item 6: an operator over the gate (3 missed of 20) may not register a workflow with a real check, and may one without; at 10% (2 of 20) it may; below 20 workflows there is no gate | `::test_an_operator_over_the_missed_reveal_gate_may_not_register_checked_work` | passes |
| §11.7 item 7: at the answer deadline the state machine records a missed answer with no operation, and not an answer published below it; a `publishAnswer` for the block at the deadline is refused by `CheckTx` and, once that block exists, by the state machine; the node's record counts `withheld_answer`, and the liveness gate counts it; the settlement height is the answer deadline | `::test_the_state_machine_records_a_missed_answer_at_the_deadline_with_no_operation` | passes; fails with the deadline check taken out |
| Missed answers are recorded through empty blocks too, and the log replays (`verify_log`) | `::test_a_missed_answer_is_recorded_even_if_no_block_is_made_at_the_deadline` | passes |
| §11.7 item 7: a reveal at or after the answer deadline carrying an answer not published is refused, and the node is recorded missed; the reveal with the missed answer and no text for it is accepted; a reveal below the deadline carrying an unpublished answer publishes it, and the node is not charged | `::test_a_reveal_after_the_deadline_cannot_carry_an_answer_and_one_before_it_publishes` | passes; fails with the carrying deadline taken out |
| §11.7 item 7: the requester is not charged: `missedReveal` is refused before the settlement height, and with every answer missed and nobody acting, the reveal deadline starts at the answer deadline and `missedReveal` applies on schedule | `::test_the_requester_is_not_charged_while_answers_are_pending` | passes |
| §11.7 item 7: a node whose answer the requester leaves out publishes it itself; the reveal lacking it is refused, then accepted with it, and the node is not charged. The payload names no submitter, so a third party holding the text submits the same operation | `::test_a_node_whose_answer_the_requester_leaves_out_publishes_it_itself` | passes |
| §11.7 item 7: a `publishAnswer` whose text does not match its checkpoint is refused, and the same answer submitted twice is one operation | `::test_a_publication_that_does_not_match_its_checkpoint_is_refused_and_a_copy_is_one_operation` | passes |
| §11.7 item 7: an answer owed counts toward `G_max` from its contribution, and the count of roles with a deadline never rises (3, 3, 3, 2, 1, 0 through a workflow); the answer-pending roles have the answer deadline less one as their last height | `::test_answers_owed_count_toward_the_cap_from_their_contribution_and_the_count_never_rises` | passes; fails with the count from the contribution taken out |
| §10.8 item 6.12 (§11.7 item 7): on the simulated network, a `publishAnswer` every honest validator holds is forced when the Byzantine proposer leaves it out, and applied below its answer deadline; it is not recorded missed, and every validator agrees | `tests/test_forced_inclusion.py::test_a_censoring_proposer_cannot_make_a_node_miss_its_answer_deadline` | passes |
| §22.3: reports made while a role was open force nothing for it once it is answer-pending | `tests/test_forced_inclusion.py::test_capacity_under_splits` | passes; stopped the chain under one key |
| The incremental app hash equals the full hash after every block of these tests | `DGI_CHECK_APP_HASH=1` on `tests/test_commit_reveal.py` | passes |
| §9 item 7, in CI's mock runs: the results of `main` are unchanged (§22.2 item 4) | the mock evaluation and experiment, on `main` and on this branch | identical but for the runtime provenance id |

### 22.5 Not in this part

Settlement, checkers, the bounded comparison, the identity test, records updating at settlement, the synthesis consuming the settled outcomes, `missedSynthesis`, the environment check, and reports counting by reveal: part 2. §9 item 7's replays: part 3.

## 23. Amendment 8: registering checkers

- **Status:** **Accepted** (2026-12-20), by the owner, as written, with item 23.2.2: `registerChecker` binds a new operator's key, as `registerNode` does. Proposed 2026-12-20, with its build (§24). It adds the operation §7.4 item 1 assumes ("any registered checker") and nothing registers. The owner decided on 2026-12-20 that it mirrors `registerRequester` (§22.1 item 1), apart from item 23.2.2. What it does not settle, operators' independence (§23.4), is left to a later amendment.

### 23.1 Context

§7.4 lets registered checkers attest executed checks, and counts their support by operator (item 2), excluding operators that hold a solving role (item 3). No operation registered a checker, an operator or an environment for one. Settlement (§24) needs all three.

### 23.2 Decision

1. **`registerChecker`.** Its body is the network id, the checker id, the checker's public key, the operator id, the operator's public key, and the checker's **environment** (at least `software_hash` and `dependencies`). It carries two signatures over the body: the operator's (`registerChecker`) and the checker's, as proof that it holds its key (`registerChecker/proof-of-possession`). The checker id must be new: not a node, requester or checker id.
2. **A new operator's key is bound by it, as `registerNode` binds one** (the point that differs from `registerRequester`). If the operator is registered, the key in the body must be its key. If it is not, the registration binds the key, as a node registration does. `registerRequester` instead needs an operator already registered. The reason: §7.4 item 3 bars every operator that holds a solving role in a workflow from attesting it, so the checkers best placed to attest are operators that run no solving nodes at all. Under `registerRequester`'s rule such an operator would first have to register a node it does not run. This changes nothing anyone can do: `registerNode` already lets anyone create an operator (§23.4).
3. **The environment is named once, at registration.** `attestChecks` names the checker, and through it the registered environment. A checker that changes its environment registers again under a new id. §7.4 item 1 said the attestation names the environment; it now names it by reference.
4. **The operator is what counts.** A checker's support counts for its operator (§7.4 item 2), and a checker whose operator holds a solving role in the workflow, the replacements' included, may not attest it (§7.4 item 3).
5. **It is strict, like the other registrations** (§3.1's authorization and lifecycle row): it takes effect when its block commits, and is not deadline-sensitive.

### 23.3 Considered and not chosen

- **Only a registered operator may register a checker** (`registerRequester`'s rule). It forces an operator that runs only checkers to register a node first, and protects nothing, since anyone can register a node (item 23.2.2).
- **The environment in each attestation.** It repeats an unchecked claim in every attestation, and a checker could name a different environment per workflow.

### 23.4 What it does not settle

**Operators are not attested independent** (§8, START_HERE §3 item 8). (Amendment 10, §27, accepted: a genesis may name the operators whose checkers may attest; then this holds only in the open mode, with no list.) Anyone can register two operators, by `registerNode` as by `registerChecker`, and two checkers under them settle an attested outcome. An attested outcome is therefore as sound as the assumption that its operators are independent. That is the same assumption the draws already make for solving roles, and Amendment 8 neither weakens nor strengthens it. Under the current rule, a party that wants to forge an executed check's outcome needs two operators that agree and that outnumber every other outcome's operators (§7.4 item 2). `high_stakes` refuses an outcome with any differing attestation (§11.6 item 8), so for that policy one honest checker that attests is enough to block a forgery from settling as accepted.

## 24. Build record: step 3, part 2 (commit and reveal: settlement)

- **Status:** **Accepted** (2026-12-21), by the owner. Proposed 2026-12-20, with its build. It is the second of the three parts of step 3 (§22): settlement (§7.1 items 3 and 4, §7.3, §7.4, §11.5, §11.5.2 items 2 to 5), with Amendment 8 (§23). Part 3 runs §9 item 7. It changes no rule beyond Amendment 8. It fixes the defaults and limits §7.3, §11.5 and §11.5.2 left to the build (§24.2), and records one finding (§24.3).

### 24.1 What is built

1. **The bounded comparison** (§7.3, §11.5; `dgi.verification.bounded`). The state machine does not call today's `check` or sympy's solver. It has its own parser, evaluator and step counter:
   - **What it covers.** `sympy_equivalent` (without a required form other than expanded) and `integer_condition`. Every other comparison type, and pytest, is left to attestation. An answer that is not text is left to attestation (since §47: it is no answer, and fails). An empty answer fails `exact`, as today's check fails it.
   - **Input limits, before any work.** The text passes today's limits and allow-lists (`math_sympy.prepare`, split out of `safe_parse`). Then: literals of at most 40 digits; an exponent only as an integer literal, of absolute value at most 64; at most 512 nodes and depth 64; no implicit products (they are not covered, rather than guessed). An expression outside these is not covered, and left to attestation. One that today's check calls unparseable fails, with today's detail.
   - **Work counted in steps, not time.** Values are exact rationals, kept as unreduced pairs of integers. Each arithmetic operation costs steps by the bit lengths of its operands, and a power costs its square-and-multiply steps. At 10⁸ steps the comparison stops and the check is left to attestation, at the same step in every copy. A zero division, or a negative power of zero, is not covered either.
   - **The identity test** (§11.5.1). With variables, the comparison bounds the total degree D of the numerator of f − g (the table of §11.5.1 item 2, with `degree_bound`), refuses D above 2¹⁰, and evaluates both sides at t = 2 points of 64 bits each, drawn by SHA-256 from the network id, the workflow id, r\* and the point and variable indexes, each field length-prefixed. All points are evaluated before deciding. A difference at any point settles `exact` not equal; equality at every point settles `identity_test`, with D, t and log₂ ε = t·(log₂ D − 64) in the outcome; D = 0 settles `exact`. Without variables there are no points, and the comparison is `exact`.
   - **No identity test under the stand-in beacon** (§11.5.1 item 9). `IDENTITY_TEST_BEACON` is `None` until the beacon ADR names r\*. Comparisons with variables are then left to attestation; those without variables are settled `exact`. The code and tests of the identity test are built against a beacon given by the test.
   - **`high_stakes`** (§11.7 item 7). An `identity_test` equality does not settle the check under it, and is left to attestation; an `exact` difference does settle it.
2. **Settlement needs no operation** (§11.5.2 item 2). At the end of the block that applied a reveal, the state machine runs the bounded comparison on each published answer of the workflow, and records the outcome, its method, D, t and log₂ ε, and the height. Under the stand-in beacon that block is the first in which the round, if any, is final: no comparison waits for one. Roles it does not settle are listed as the roles left to attestation.
3. **`attestChecks`** (§7.4). The network id, the workflow id, the checker id and the outcomes, signed by the checker. It is valid only if:
   - the workflow is revealed in an earlier block (the roles left to attestation are fixed at the end of the reveal's block), has roles left to attestation, and is not settled;
   - the checker is registered (§23), its signature is valid, and it has not attested this workflow before;
   - the checker's operator holds no solving role in the workflow;
   - the outcomes are given for exactly the roles left to attestation, each as a check result (an outcome among `passed`, `failed`, `error`, `not_applicable` and `skipped`, a method and a detail of at most 2,000 characters each, and `complete`).
4. **Attested settlement** (§7.4 item 2, §11.6 item 8). At the end of a block that applied an attestation, the state machine counts, for each distinct set of outcomes, the distinct operators that attested it. The set with the most operators settles if it has at least the required number (2 by default; `requirements.attestations` may raise it to at most 16) and strictly more than any other set. Every outcome it settles records the number of operators behind it and how many attestations differed on that role.
5. **Records update at settlement** (§11.5.2 item 3). When a workflow's last outcome settles, the solvers' records update from the settled outcomes in that block (`records.apply_settlement`), and the synthesis deadline starts. A synthesis later adds only the review's record (`records.apply_review`). A workflow without a check updates every record from its synthesis, as before.
6. **The synthesis consumes the outcomes** (§11.5.2 item 4). A synthesis is refused before the outcomes settle, at or after the synthesis deadline, and after a missed synthesis. It is recomputed from the signed contents and the **settled** outcomes (`settled_checks`), so one built on other outcomes is refused, whatever its record says. The record carries a new field, `outcomes` (§6.3; in `verification_record.schema.json`): for each solving role, how its outcome was settled (`derived`, `recomputed` with its method, or `attested` with its counts), with `settled_at` and `revealed_at`. Under `high_stakes`, an outcome that a checker attested differently is not accepted (`acceptance.decide`, §11.7 item 9).
7. **`missedSynthesis`** (§11.5.2 item 4). Unsigned: the network id and the workflow id. Valid at or after the synthesis deadline for a settled workflow with no synthesis. It records the status the synthesis rules give from the settled outcomes and the published answers with a review verdict of `none`, so a policy that requires a review accepts nothing, and no calibration is recorded. It adds one to the requester's operator's missed syntheses, and ends the workflow.
8. **Reports count by reveal** (§11.5.2 item 5). `settlement_report` gives, over a set of workflows with a real check: revealed, settled, synthesized, missed reveals, missed syntheses, outcomes by how they settled (recomputed `exact`, recomputed `identity_test`, attested), the number of identity tests, and log₂ of Σ ε over them.
9. **The environment is in the genesis** (§7.3 "the libraries are pinned"; §11.7 item 7). The genesis's `app_state.dgi.environment` names the Python, sympy and mpmath versions and `PYTHONHASHSEED` (`dgi.environment`). The ABCI application refuses to start in an environment that differs, and the local network starts every application with `PYTHONHASHSEED=0`.
10. **The runner.** `Workflow` takes the federation's checkers. After a reveal, it runs today's `check` for each role left to attestation and attests as each checker in turn until the outcomes settle. `build_federation` registers the configuration's checkers (`[[checkers]]`; two by default, under two operators with no nodes) before any workflow. Every configuration in `configs/` names them.

### 24.2 Choices

1. **Defaults** (the owner's decision of 2026-12-20). The synthesis window is set in the requirements (`synthesis_deadline`, 3 to 10,000 heights) and defaults to the role deadline, else `GRANT_TTL` (10,000), as the answer and reveal windows do (§22.2 item 1). It counts from the height at which the workflow's last outcome settled.
2. **The limits** (item 24.1.1): 10⁸ steps, 40-digit literals, exponents to 64, 512 nodes, depth 64, D up to 2¹⁰, t = 2, 64-bit points. On every benchmark task with candidate answers, wherever the bounded comparison settles a check it gives the outcome today's `check` gives, with and without a test beacon (0 differences).
3. **Records wait for the workflow's last outcome.** §11.5.2 item 3 updates records "in the block where they settle". A workflow with one role recomputed and one attested updates both when the second settles, because the pair's record (both solvers right or wrong together) needs both outcomes.
4. **An attestation agrees or differs as a whole.** Support is counted for the whole set of outcomes, not role by role, so one attestation is one vote. The count of differing attestations is kept per role.
5. **One attestation per checker per workflow.** A second, changed attestation by the same checker is refused. An identical one is a duplicate operation (§3.4). (Amendment 13, §30, accepted: in a later block, an identical one is refused as already attested.)

### 24.3 A finding: how many settlements one block can hold

§11.5.2 item 2 asks the build to measure the most settlements one block can hold. One comparison stops at 10⁸ steps. Crafted worst cases within the input limits take, on the build machine:

| Case | Worst time per comparison | Result |
|---|---|---|
| products near the step limit | 0.36 ms | stopped at the step limit |
| nested powers | 0.07 ms | stopped at the step limit |
| deep sums | 0.10 ms | `exact` |
| identity test, D = 2¹⁰ | 0.11 ms | stopped at the step limit |
| identity test, 9 variables | 0.15 ms | `exact` |

Random adversarial answers peaked at 0.38 ms. The step counter charges by bit length, so no expression within the limits runs long between two charges.

Nothing else limits the number of comparisons in a block. A reveal that carries no answers is about 152 bytes, and a block holds 21 MiB (§13.2 item 4), so one block can hold about 144,000 reveals and, at two solving roles each, about 290,000 comparisons. At 0.38 ms each, that is about 110 seconds of settlement in one block, against a 1-second block interval (§18). Reaching it needs that many workflows registered, closed and answered with crafted answers, so it needs the answering nodes as well as the requesters. It is not a safety fault, since every validator computes the same, but it can stall the chain. **A cap on comparisons per block**, as `G_max` caps roles with a deadline, would bound it: at 0.38 ms, a cap of 1,000 keeps settlement under 0.4 seconds. It is not built. Deciding it is a rule change and is the owner's. (Amendment 9, §26, accepted, built with it: a cap of 256 comparisons per block, with a queue for the rest.)

### 24.4 Checks

| Check | Test or run | Result |
|---|---|---|
| §11.7 item 7: an answer built to run long, within the input limits, stops at the same step count in two copies, and the check falls back to attestation | `tests/test_bounded.py::test_an_answer_built_to_run_long_stops_at_the_same_step_in_two_copies_and_is_attested` | passes |
| §11.7 item 7: with sympy's `simplify`, `nsimplify`, `solve`, `solveset`, `expand`, `factor`, `sympify` and `parse_expr` replaced by functions that fail, the comparison still settles what it covers | `::test_the_comparison_calls_no_unbounded_function` | passes |
| The input limits stop the comparison before any work | `::test_input_limits_stop_the_comparison_before_any_work` | passes |
| Where it covers a check, the bounded comparison gives what today's `check` gives | `::test_where_it_covers_a_check_it_gives_what_todays_check_gives`, and a run over every benchmark task with candidate answers | passes; 0 differences |
| §11.7 item 7: the degree bound is never below sympy's total degree of the expanded P | `::test_the_degree_bound_is_never_below_sympys_total_degree_of_p` | passes |
| §11.7 item 7: an equal rational function passes with `identity_test` and log₂ ε = t·(log₂ D − 64); an answer that differs is found `exact`, including one built to agree at another round's points | `::test_an_equal_rational_function_passes_with_its_error_bound`, `::test_an_answer_that_differs_is_found_exact_even_one_built_for_another_round` | passes |
| §11.7 item 7: a denominator vanishing at a point, `1/(x − x)`, D above 2¹⁰ and a function outside the class fall back | `::test_a_denominator_vanishing_at_a_point_falls_back_and_so_does_one_vanishing_everywhere`, `::test_a_degree_above_the_limit_or_a_function_outside_the_class_falls_back` | passes |
| §11.7 item 7: the points do not depend on the salt | `::test_the_points_do_not_depend_on_the_salt` | passes |
| §11.7 item 7: under the stand-in beacon, variables fall back and no variables settle `exact`; under `high_stakes` an `identity_test` equality does not settle and an `exact` difference does | `::test_no_identity_test_under_the_stand_in_beacon_and_exact_values_still_settle`, `::test_under_high_stakes_an_identity_test_equality_does_not_settle_and_a_difference_does` | passes |
| §11.7 item 7, naming: under stubs of the two designs of §11.6 item 1 the round named at h_rev is unpublished for every recording lag; under Revision 3's rule a lag is found at which it is published | `::test_the_round_named_at_the_reveal_is_unpublished_whatever_the_recording_lag` | passes; fails on Revision 3's rule, as it must |
| §11.7 item 7: the same reveal at a later height names a later round, and what is recorded changes nothing | `::test_the_same_reveal_at_a_later_height_names_a_later_round_and_recording_changes_nothing` | passes |
| §11.7 item 7, the bound: \|S\| = 2⁸, t = 2, D = 16, 6,000 workflows with wrong answers, the requester revealing by a function of its view; the rate of false equalities among revealed workflows is within the bound, and a control in which the requester knows r\*'s value and reveals only false equalities exceeds it | `::test_selective_reveal_the_bound_holds_whatever_the_requester_decides` | passes; the control exceeds the bound |
| §11.7 item 7: a validator in another environment refuses to start: the application's `check_environment`, under `PYTHONHASHSEED=1`, with another sympy version, or with no environment in the genesis, exits with `GenesisMismatch`; the environment check alone does the same in a process without protobuf | `tests/test_restart_genesis.py::test_a_validator_with_another_hash_seed_refuses_to_start` (CometBFT job), `tests/test_bounded.py::test_a_process_with_another_hash_seed_refuses_the_environment` | passes. It runs the check the application runs at start, not a validator of `LocalNet`. Since ADR 0016 §12 the first test is `test_a_validator_in_another_environment_refuses_to_start`: it starts the application itself, which exits with code 3 |
| §11.7 item 7: outcomes settle at the end of the reveal's block with no synthesis, and the solvers' records update in that block | `tests/test_settlement.py::test_a_recomputed_check_settles_at_the_end_of_the_reveal_block_and_records_update_there` | passes |
| §7.3, §11.7 item 7: a synthesis whose outcomes differ from the settled outcomes is refused | `::test_a_synthesis_built_on_a_forged_outcome_is_refused` | passes; fails when the record's outcomes are trusted |
| A synthesis before settlement is refused | `::test_a_synthesis_before_settlement_is_refused` | passes |
| §7.4 item 2: an attested check settles with two operators, not with one, and not with one operator's two checkers; a second attestation by a checker, and one after settlement, are refused | `::test_an_attested_check_settles_with_two_operators_and_not_one_or_one_operator_twice` | passes; fails when checkers are counted in place of operators |
| §11.7 item 9: two agreeing operators and one differing settle, and the record keeps the differing one; `high_stakes` does not accept it; one against one is not settled | `::test_checkers_who_disagree` | passes; fails with `high_stakes` ignoring the differing one |
| §7.4 item 2: agreeing operators must outnumber the operators behind another outcome (two against two in one block is not settled) | `::test_agreeing_operators_must_outnumber_those_behind_another_outcome` | passes; fails with the rule taken out |
| §7.4 item 3: a checker whose operator holds a solving role may not attest | `::test_a_checker_of_an_operator_holding_a_solving_role_may_not_attest` | passes; fails with the rule taken out |
| An attestation gives exactly the roles left to attestation | `::test_an_attestation_gives_exactly_the_roles_left_to_attestation` | passes |
| §23: a checker registration binds a new operator's key and refuses a wrong key for a registered one | `::test_a_checker_registration_binds_a_new_operator_and_refuses_a_wrong_key` | passes |
| §11.7 item 7: `missedSynthesis` before the deadline is refused, and after it gives the status from the settled outcomes with no review; a policy that requires a review (`reviewed`, on a partial check) accepts nothing, and no review calibration is recorded; a synthesis at the deadline, and after `missedSynthesis`, is refused | `::test_missed_synthesis_before_the_deadline_is_refused_and_after_it_gives_the_status_without_review` | passes; fails with the deadline taken out |
| §11.7 item 7: selective synthesis leaves the solvers' records exactly as when every synthesis is submitted | `::test_selective_synthesis_leaves_the_solvers_records_as_they_are` | passes; fails when records update only from a synthesis |
| §11.7 item 7: a report counts every revealed workflow and states Σ ε | `::test_a_report_counts_every_revealed_workflow` | passes |
| §11.7 item 8 and §11.5.2 item 2: a settled outcome is in the app hash | `::test_a_settled_outcome_is_in_the_app_hash`, and `tests/test_orderer.py::test_the_app_hash_covers_state_that_no_operation_shows` | passes |
| The incremental app hash equals the full hash after every block of these tests | `DGI_CHECK_APP_HASH=1` on `tests/test_settlement.py` and `tests/test_commit_reveal.py` | passes |
| The four validators give the records of the single-validator orderer | `tests/test_cometbft_workflow.py::test_four_validators_give_the_records_of_the_single_validator_orderer` | passes, comparing records without the settlement heights, which differ between the two orderers as every height does |
| §9 item 7, in CI's mock runs, with two checker operators added to every configuration: the draws and results of `main` are unchanged | the mock evaluation and experiment (smoke tasks; configurations A and F, 2 seeds), on `main` and on this branch | experiment files identical byte for byte; the report and progress identical but for the runtime provenance id and the ledger. The ledger gains 2 checker registrations and 24 attestations. All 12 checked smoke workflows were attested and none recomputed: their checks are antiderivatives (4), roots (3) and pytest (4), which the bounded comparison does not cover, and one expression with a variable, which falls back under the stand-in beacon |

### 24.5 Not in this part

- §9 item 7's replays on both orderers, with the counts of recomputed and attested outcomes (§11.5 item 4): part 3.
- A cap on comparisons per block (§24.3).
- The identity test in production: it waits for the beacon ADR (§8).
- A validator of `LocalNet` started in another environment: the check is the application's own, tested directly (§24.4).

## 25. Build record: step 3, part 3 (commit and reveal keeps honest results: §9 item 7)

- **Status:** **Accepted** (2026-12-21), by the owner. Proposed 2026-12-20, with its build. It is the last of the three parts of step 3 (§22): §9 item 7, which reports how many comparison checks were recomputed and how many attested (§11.5 item 4). It changes no rule. The owner dispatched the replays on 2026-12-20 (runs #51 to #63, from `main` at `8ebf376`); all pass (§25.3, §25.4).

### 25.1 What is built

1. **The evaluation reports settlement.** The evaluation report's `ledger` gains `settlement`: `settlement_report` over the run's ledger (§24.1 item 8), with the outcomes split by comparison type (`outcomes_by_comparison`). The markdown report shows it under "Ledger". The ledger section already differs between orderers and between runs; nothing outside it changes.
2. **Checks run again are compared with the settled outcomes too.** `reproduce_checks` runs every recorded workflow's checks again from the signed answers, as before, and compares the result with the record and, for a workflow with a real check, with the outcome settled in state. Each mismatch names its source (`record` or `settled`). §9 item 7 requires 0 of either.

### 25.2 Choices

1. **What "identical" means** (the owner's decision of 2026-12-20). The experiment tables, the evaluation results, the reviews and the gating comparison must be identical to the replays of §9 item 1 (runs #41 and #42, from `main` at `e9defdf`), apart from the new fields that say how each outcome was settled: the record's `outcomes`, and the report's `ledger.settlement`. These are reported separately (§25.3). Anything else that differs is reported.
2. **Which replays.** §9 item 7 names "the two replays of item 1": math-confirm3 (configurations A, F and H, 20 seeds, with the math-confirm warm-up, `default`) and nocheck-targeted (configuration F, 20 seeds, `high_stakes`), on the single-validator orderer. As the owner decided, they also run on four validators, against the runs of §19.3. A checked workflow now takes about 54% more operations (the smoke evaluation: 117 heights at `310043e` against 180 now): its answers, its reveal and the attestations. At about 36 minutes a seed on four validators before (#43), a math-confirm3 seed should take about 55 minutes, so F and H run in ranges of 5 seeds to stay under the job's 6 hours. nocheck-targeted has no real check, so its operations are unchanged, and it keeps its ranges of 10.
3. **What to expect under the stand-in beacon** (§11.5.1 item 9). math-confirm3 has 81 `sympy_equivalent` tasks, 39 `sympy_antiderivative` and 39 `sympy_roots`. The bounded comparison covers only `sympy_equivalent`, and only an expression without variables settles; the rest fall back to attestation. Given the reference answer itself as the answer, the bounded comparison settles 28 of the 81 (`exact`) and leaves 53 to attestation, so for right answers about 56 of the 318 outcomes (two solving roles per task) should be recomputed; answers written differently from the reference may fall back more often. So most outcomes are expected `attested`, and none `identity_test`. nocheck-targeted's 200 tasks have no real check (`none`), so its outcomes are all `derived`, and its report counts no workflow with a real check.

### 25.3 Checks

| Check | Test or run | Result |
|---|---|---|
| Checks run again are compared with the settled outcome, and a settled outcome that differs from the rerun is reported though the record agrees | `tests/test_settlement.py::test_checks_run_again_are_compared_with_the_settled_outcomes_too` | passes |
| The report splits the outcomes by comparison type | `tests/test_settlement.py::test_a_report_counts_every_revealed_workflow` | passes |
| CI's mock runs: the single-validator orderer and four validators give the same reports, the settlement section included | the CometBFT job's last step | passes |
| §9 item 7, single-validator orderer: math-confirm3 (A, F and H, 20 seeds, warm-up, `default`) and nocheck-targeted (F, 20 seeds, `high_stakes`), against #41 and #42 | `replay.yml`: #51 (math-confirm3) and #52 (nocheck-targeted) | **passes**. Every seed of every configuration is identical to #41 and #42, and to the four-validator runs of §19.3. The experiment, the reviews and the gating comparison are identical byte for byte. The evaluation differs only in the runtime provenance id, which hashes the source (§13.3), and in the ledger: its height and head hash, and the new `settlement` section |
| §9 item 7, four validators: math-confirm3 A; F and H in ranges of 5 seeds; nocheck-targeted F in ranges of 10 seeds, against #37 and #43 to #50 | `replay.yml` with `orderer: cometbft`: #53 (A); #54 to #57 (F, first seeds 1, 6, 11, 16); #58 to #61 (H, the same); #62 and #63 (nocheck-targeted F, first seeds 1 and 11). Each run's inputs checked in its log | **passes**. Every seed is identical to the same seed in the old four-validator runs (#37, #43 to #50) and in both single-validator runs, before (#41, #42) and after (#51, #52). Each run's reviews, gating comparison and evaluation are identical to #51's or #52's, but for the ledger's height and head hash |
| §9 item 7: checks run again differ in 0 outcomes, recorded or settled; counts of recomputed and attested outcomes | the same runs' `ledger.checks_reproduced` and `ledger.settlement` | **passes**: 0 mismatches in every run (159 workflows of math-confirm3, 200 of nocheck-targeted). The counts are in §25.4 |

### 25.4 What the replays show

1. **How the outcomes settled** (§11.5 item 4). The same in every math-confirm3 run, on either orderer. All 159 workflows with a real check were revealed, settled and synthesized: no missed reveal, no missed synthesis. Of their 318 outcomes (two solving roles each):

   | Comparison | Recomputed `exact` | Recomputed `identity_test` | Attested |
   |---|---|---|---|
   | `sympy_equivalent` (81 tasks) | 60 | 0 | 102 |
   | `sympy_antiderivative` (39) | 0 | 0 | 78 |
   | `sympy_roots` (39) | 0 | 0 | 78 |
   | **all** | **60** | **0** | **258** |

   §25.2 item 3 expected about 56 recomputed, from the reference answers alone. There is no identity test under the stand-in beacon, so Σ ε is not stated (§11.5.1 item 9). nocheck-targeted has no workflow with a real check: its 200 workflows' outcomes are all `derived`.
2. **The ledger grows.** math-confirm3 on the single-validator orderer reaches 1,905 heights against 1,149 before (#41): the answers, the reveals and two attestations for each attested workflow. nocheck-targeted reaches 1,491 against 1,488: only the requester's and the two checkers' registrations. On four validators, heights include the network's empty blocks (2,785 to 3,739).
3. **Time on four validators.** A took 75 minutes (#53). F took 283 to 311 minutes for 5 seeds, and H 292 to 318: about 1 hour a seed, against about 36 minutes before (#43). The slowest, #58, finished 42 minutes inside the job's 6-hour limit. A replay of more than 5 seeds of F or H on four validators would pass it. nocheck-targeted took 196 and 206 minutes for 10 seeds, about as before.


## 26. Amendment 9: a settlement queue and a cap on comparisons per block

- **Status:** **Accepted** (2026-12-20), by the owner, as written, with its build, including the default K = 256 and no shares per operator (§26.5 item 2). Proposed 2026-12-20. Its Revision 1 (§26.8), a workflow with no answer to compare counts as one comparison, was proposed with its build and is accepted. It answers the finding of §24.3, as the owner decided on 2026-12-20, and changes §11.5.2 item 2.

### 26.1 Context

§11.5.2 item 2 runs the bounded comparison for every workflow revealed in a block, at the end of that block. §24.3 found nothing that limits how many that is. A block of 21 MiB holds about 144,000 reveals, and so about 290,000 comparisons. At the worst measured 0.38 ms each, that is about 110 seconds of work at the end of one block, against a block interval of 1 second (§18). Every validator computes the same, so it is not a safety fault. But `FinalizeBlock` must finish before the next height starts, so the chain stops for that long, and an attacker can do it again with every block it fills.

### 26.2 Decision

1. **Reveals stay unlimited.** A reveal is accepted as before. It no longer settles in its own block: the revealed workflow joins the **settlement queue**, which is held in state.
2. **The queue has a fixed order:** reveal height, then position in the block. The state machine appends a workflow when it applies its reveal.
3. **Each block runs at most K comparisons, from the front of the queue.** At the end of each block, before the attested outcomes are settled, the state machine runs the bounded comparisons of the workflows at the front of the queue, in order, one per published answer, until it has run K or the queue is empty. A workflow can be split across blocks: some of its answers compared in one block, the rest in the next. A workflow leaves the queue in the block in which its last comparison runs. If the comparisons left nothing to attestation, its outcomes settle in that block (§11.5.2 item 2), its solvers' records update there (item 3), and its synthesis deadline starts (item 4). A workflow whose answers were all missed has nothing to compare and leaves the queue when it reaches the front. (Revision 1, §26.8, accepted: it counts as one comparison, so at most K workflows leave the queue in a block.)
4. **K is a consensus parameter,** `max_comparisons_per_block`, in the genesis with the others (§10.6.3 item 6, §18). It is a positive integer, and the default is **256**.
5. **K's budget is a tenth of the block interval at the worst measured time per comparison.** 256 × 0.38 ms = 97 ms, under 100 ms. A network that changes the block interval, or runs on slower machines, sets K to keep within the same budget. The measurement it rests on is §24.3's: the crafted worst cases and random adversarial answers, on the build machine. The cap counts comparisons, not the steps they use: a comparison that stops at its step limit counts as one, and so does one that ends at once. The step limit bounds each one (§11.5). (Revision 1, §26.8, accepted: a workflow with no answer to compare counts as one comparison too.)
6. **A checker can attest a workflow only after its comparisons have run.** They fix which roles are left to attestation. Before they have all run, `attestChecks` is refused, as it was before in the reveal's own block.
7. **The queue is a plain queue.** It gives no requester operator a share of K. A fair share per operator stays with §8's open question of shares.

So §11.5.2 item 2's "at the end of the first block in which r\* is final" becomes "at the end of the first block from then on with room in the settlement queue". Under the stand-in beacon r\* is not used (§11.5.1 item 9), and nothing else changes.

### 26.3 Why the queue is safe

1. **A delay changes when a comparison runs, not what it computes.** The checks, the answers and r\* are all fixed at h_rev (§11.5.2 item 1). A comparison run at a later height reads the same inputs and gives the same outcome. The record keeps both heights: `revealed_at` and `settled_at`.
2. **No one chooses which workflows settle first.** The order is the order of the reveals in the committed blocks. A proposer orders a block, as it always has, but it cannot reorder the queue, and a later block cannot move a workflow ahead of one revealed earlier.
3. **A delayed workflow keeps its full synthesis window.** The synthesis deadline counts from settlement (§11.5.2 item 4), so a workflow that waits in the queue loses none of it, and a requester cannot be charged with a missed synthesis because of a backlog.
4. **A flood delays other workflows' settlements, not the chain.** A block's settlement work is at most K comparisons, whatever the reveals. (Revision 1, §26.8, accepted: this did not hold for workflows with nothing to compare, which used none of K; it now holds for them too.) Filling the queue costs the attacker the same as before: the workflows, registered, closed and answered. What it gains is a delay to settlements behind it, and the queue shows that delay to everyone.
5. **The queue is state, so the app hash covers it,** and anyone can see a backlog and how long it is.

### 26.4 Considered and not chosen

- **A cap on reveals per block.** It bounds the work just as well, but a reveal has a deadline (§11.4 item 1). Whoever fills the cap, block after block, can push honest requesters' reveals past their deadlines and charge them with missed reveals. The queue moves the waiting to settlement, which has no deadline before it.
- **A cap on steps per block.** It would charge a comparison by the steps it uses, so a block could run more cheap comparisons. But a comparison's steps are known only once it has run, so the block's last comparison could overshoot the cap. With a cap on comparisons, the worst case is K comparisons that each stop at the step limit, known in advance.
- **A higher default, such as 1,000** (§24.3's example, about 0.4 seconds). It leaves less of the block interval for the operations themselves. 256 drains a queue of 1,000 two-answer workflows in 8 blocks.

### 26.5 What it does not settle

1. **The backlog's size.** A full block of reveals (about 144,000 workflows, 290,000 comparisons) takes about 1,130 blocks to drain at K = 256: about 19 minutes at a 1-second interval. Every workflow behind it waits that long to settle. (Revision 1, §26.8: a workflow with nothing to compare now takes one unit of K, so a queue of such workflows drains at K a block too.) The queue is hashed in full with each block, like every state field but the four large maps (§13.1 item 5); a queue of 144,000 workflows takes about 25 ms to hash on the build machine. (Amendment 11, §28, accepted: the queue is a map in the state tree, and a block rehashes only the entries it adds and removes.)
2. **Shares between operators** (item 26.2.7). One requester operator can fill the queue ahead of the others. Bounding that needs the shares §8 leaves open.

### 26.6 What is built

1. **`max_comparisons_per_block`** in `ConsensusParams` (`src/dgi/consensus.py`), default 256, checked as a positive integer with the other parameters. It is in the genesis, so a genesis file names it; a genesis written before it reads as 256.
2. **`settlement_queue`** in the registry's state (`src/dgi/registry.py`): the workflow ids, in reveal order. `revealChecks` appends to it. (Amendment 11, §28, accepted: a map from position to workflow, with a head and a tail.)
3. **Settlement runs from the queue.** At the end of each block, `_settle` runs the comparisons of the workflows at the front of the queue, at most K, then settles the attested outcomes whose attestations are met. A workflow's comparisons that have run are those whose roles have an outcome or are left to attestation, so no other field is added to a workflow's state. The transient set of the block's reveals is gone.
4. **`attestChecks` is refused while the workflow's comparisons are pending** (`comparison_pending`).
5. **The runner waits for the comparisons.** After the reveal, the runner's checkers attest only once its workflow has left the queue; while it waits, blocks pass (in replay mode, beacon rounds, as for a deadline).

### 26.7 Checks

| Check | Test or run | Result |
|---|---|---|
| With K = 3 and two workflows of two answers each revealed in one block, exactly three comparisons run at its end, in the order of the reveals in the block, not of the workflow ids; the fourth runs in the next block, where that workflow settles and its synthesis deadline starts; its outcomes are those it would have settled to at once | `tests/test_settlement.py::test_more_comparisons_than_the_cap_run_in_queue_order_and_the_rest_settle_later` | passes |
| Under the cap, every reveal of a block settles in it, as before | `::test_with_room_every_reveal_of_a_block_settles_in_it` | passes |
| An attestation is refused until the workflow's comparisons have run; once they have, checkers attest and it settles; the runner waits for them before it attests | `::test_an_attestation_is_refused_until_the_comparison_has_run` | passes |
| The app hash covers the queue | `::test_the_settlement_queue_is_in_the_app_hash` | passes |
| K at the worst measured time is within a tenth of the block interval (256 × 0.38 ms = 97 ms); a block whose queue holds more than K comparisons built to run to the step limit runs exactly K of them | `::test_the_worst_block_under_the_cap_stays_within_its_budget` | passes. The block took about 42 ms on the build machine; the test allows a quarter of the interval, for slower machines |
| The settlement tests with `DGI_CHECK_APP_HASH=1` (the incremental app hash agrees with the full one after every block) | `tests/test_settlement.py` | passes |
| The whole suite, with the CometBFT tests | `pytest` with `DGI_COMETBFT_BIN` | passes: 1,096 tests |
| CI's mock runs, unchanged: the evaluation and the experiment on both orderers, against `main` | the CometBFT job's last step, and the same runs on `main` and on this branch | passes. The experiment is identical to `main`'s, byte for byte, and so are the evaluation's results and heights. The evaluation differs only in the runtime provenance id, which hashes the source, and the ledger's head hash. (The head hash chains the operations, and the registrations carry the source's hash, so any change of source changes it. §27.6 corrects this row, which said the new state field caused it.) |
| §9 item 7's replays reveal one workflow per block, at most two comparisons, so they never reach the cap and are unchanged | argued from the runner, which reveals one workflow at a time and waits for each; the mock runs above confirm it | not run again |

### 26.8 Revision 1: a workflow with no answer to compare counts as one comparison

- **Status:** **Accepted** (2026-12-21), by the owner, as written, with its build. Proposed 2026-12-20. The owner found the gap on 2026-12-20 and decided the fix proposed here. It changes §26.2 items 3 and 5.

1. **The gap.** A workflow can be revealed with no published answer, when every contributed answer was recorded missed (§11.5.2 item 1). It entered the queue, and when it reached the front it left at once, settled with no outcome, and used none of K. So nothing bounded how many such workflows one block settled. Within one block that is about as much work as the reveals the block applied. But a backlog releases them all at once: workflows that need comparisons fill the queue, the attacker adds reveals with every answer missed in each block while it drains, and in the block in which the last workflow that needs a comparison leaves the queue, every workflow behind it settled. Each settlement updates records, starts a synthesis deadline and has the workflow hashed again. Over a backlog of 1,000 blocks that could be over a hundred million workflows in one block. Reaching it costs what §24.3 says: the workflows registered and closed, with answering nodes that sign their checkpoints and then withhold their answers. §26.2 item 3 named the case; the budget and the checks of §26.7 left it out.
2. **The fix.** A workflow with no answer to compare **counts as one comparison**. A workflow with answers counts its comparisons, as before. So at most K workflows leave the queue in a block, and at most K comparisons run.
3. **The budget holds.** Settling a workflow with nothing to compare costs much less than the worst comparison: 256 of them, in one block, took about 21 ms on the build machine, block overhead included, against 97 ms for 256 worst comparisons (§26.2 item 5).
4. **The parameter keeps its name.** `max_comparisons_per_block` now counts comparisons, a workflow with none counting as one. Renaming a genesis parameter would refuse the genesis files written with it, for no gain.
5. **Considered and not chosen.** A second cap, on workflows settled per block: it bounds the same work with a second genesis parameter. Settling a workflow with nothing to compare at its reveal, outside the queue: it would move it ahead of workflows revealed before it, which §26.3 item 2 rules out.
6. **What is built.** `_settle` (`src/dgi/registry.py`) stops when the block's budget is spent. A workflow at the front of the queue with no answer to compare uses one unit of it and settles. A workflow at the front with answers to compare runs as many as the budget allows, as before. The tests below fail on the code before the revision.

| Check | Test or run | Result |
|---|---|---|
| With K = 3 and five workflows revealed in one block with every answer missed, three settle at its end and two in the next, in reveal order | `tests/test_settlement.py::test_a_workflow_with_no_answer_to_compare_counts_as_one_comparison` | passes; fails before the revision (all five settled at once) |
| A backlog: with K = 2, a workflow whose two comparisons use the budget, then six with every answer missed, revealed in one block: two of the six settle in each of the next three blocks, in queue order, and no block settles more than K | `::test_a_backlog_of_workflows_with_nothing_to_compare_drains_at_most_k_a_block` | passes; fails before the revision (all six settled with the first) |
| A block whose queue holds more than K workflows with nothing to compare settles exactly K of them, within a tenth of the block interval | `::test_k_workflows_with_nothing_to_compare_settle_within_the_budget` | passes, in about 21 ms; fails before the revision. *Note (2026-12-22, at the owner's request):* the test now allows a quarter of the interval, as the test of the worst block does. The timed block also runs the checks the tests turn on (the full hash and `check_indexes`), and it took 116 ms once on a CI runner. The budget of §26.2 item 5 is unchanged and still checked. |
| The settlement tests with `DGI_CHECK_APP_HASH=1` | `tests/test_settlement.py` | passes |
| The whole suite, with the CometBFT tests | `pytest` with `DGI_COMETBFT_BIN` | passes: 1,115 tests |
| CI's mock runs against `main` | the same runs on `main` and on this branch, and the CometBFT job's last step | passes. The experiment is identical to `main`'s byte for byte, and so are the evaluation's results and heights; the evaluation differs only in the runtime provenance id and the head hash, which hash the source. CI's runs reveal one workflow at a time, so they never reach the cap. The CometBFT job's last step runs on the PR |

## 27. Amendment 10: checker operators named in the genesis

- **Status:** **Accepted** (2026-12-20), by the owner, as written, with its build: a checker operator may register requesters, and a genesis with no list runs in the open mode. Proposed 2026-12-20. It answers what Amendment 8 left open (§23.4), as the owner decided on 2026-12-20, when Amendment 8 was accepted as written.

### 27.1 Context

An attested outcome settles when at least two operators attest it and they outnumber the operators behind any other outcome (§7.4 item 2). Under Amendment 8 anyone can create operators, by `registerNode` or `registerChecker`. So one party with two operators settles a forged outcome of an executed check unless an honest checker attests otherwise; under `high_stakes`, one differing attestation blocks it (§11.6 item 8). The soundness of an attested outcome rests on operators being independent, and nothing on the ledger supports that assumption.

### 27.2 Decision

1. **The genesis may list the checker operators:** `checker_operators`, a list of operator ids, each with its public key. It is part of the genesis and of its hash, like the consensus parameters (§10.6.3 item 6). In CometBFT's `genesis.json` it is `app_state.dgi.checker_operators`, a list of `{operator_id, public_key}`.
2. **With a list, only listed operators register checkers.** `registerChecker` is refused for an operator the genesis does not list, and for a listed operator whose key in the registration is not the one the genesis gives. The genesis pins each key, so no one can bind a listed operator's id first. Amendment 8's rule still holds: the registration binds the listed operator's key (§23.2 item 2).
3. **The list changes only with a new genesis.** No operation changes the consensus parameters yet, and none changes the list; Phase 2 keeps it fixed, like the parameters.
4. **A list names at least two operators, each once,** since two operators' attestations are the least that settles an outcome (§7.4 item 2). **A listed operator runs no nodes.** The genesis has no nodes to check against, so `registerNode` refuses an operator the genesis lists. This also keeps a node registration from binding a listed operator's id to another key.
5. **With no list, the network runs in the open mode,** which is Amendment 8 alone. A genesis without the field reads as the open mode, and its hash is unchanged: the field is written only when the list is not empty. The evaluation report states which mode the run used and names the listed operators, so an outcome attested in the open mode is visibly weaker.
6. **Everything else is unchanged.** §7.4 items 2 and 3 apply to the listed operators' checkers, and `high_stakes` still refuses an outcome with a differing attestation.

### 27.3 What it settles and what it does not

It replaces "anyone can make two operators" with "the genesis names who may attest". Independence becomes a stated choice, visible to everyone, which the validators accept when they run the genesis. It does not prove that the listed operators are independent: whoever writes the genesis vouches for that. Nor does it penalize a false attestation. A stake or bond, forfeited on proof of a false attestation, would do both. It needs economics, and a way to prove an attestation false, that Phase 2 does not have, and it is left to a later amendment.

### 27.4 Considered and not chosen

- **The validators as the checkers.** It ties two roles together, and a validator need not run the environment the checks need.
- **A bond now** (§27.3).
- **The open mode as the default for configs.** Every config lists the operators of its checkers, so the runs of CI and of §9 use the list.

### 27.5 What is built

1. **`Genesis.checker_operators`** (`src/dgi/consensus.py`), checked when the genesis is made (item 27.2.4), and in `to_dict`, and so in `genesis_hash`, only when not empty.
2. **The state machine** (`src/dgi/registry.py`) takes the list from the genesis, as it takes the parameters. `registerChecker` and `registerNode` apply items 27.2.2 and 27.2.4. `verify_log` replays the ledger with the same list.
3. **CometBFT:** `load_genesis` reads `app_state.dgi.checker_operators` and refuses a malformed list; `LocalNet` writes it. A restart configuration keeps it, so its hash, and recovery certificates, cover it.
4. **The federation's genesis.** `build_federation` lists the operators of the config's checkers, with their keys, on either orderer; `checker_operators=()` gives the open mode. The tests of Amendment 8 that register checkers of new operators run in the open mode.
5. **The report.** The evaluation report's `ledger.settlement` names the listed operators (`checker_operators`, empty in the open mode), and the markdown report says who may attest.

### 27.6 Checks

| Check | Test or run | Result |
|---|---|---|
| By default the genesis lists the config's checker operators, with their keys; `()` gives the open mode | `tests/test_checker_operators.py::test_by_default_the_genesis_lists_the_configs_checker_operators` | passes |
| An operator the genesis does not list cannot register a checker, so two listed operators settle; in the open mode, the same party's two new operators settle a forged outcome alone | `::test_two_listed_operators_settle_and_an_unlisted_party_cannot_register_to_tip_the_outcome` | passes |
| A listed operator registers only under the key the genesis gives it, and a wrong key binds nothing | `::test_a_listed_operator_registers_only_under_the_key_the_genesis_gives_it` | passes |
| `registerNode` refuses a listed operator; the open mode accepts it | `::test_a_listed_operator_runs_no_nodes` | passes |
| The genesis refuses a list of fewer than two operators, one named twice, or one without an id or a key | `::test_the_genesis_refuses_a_list_of_fewer_than_two_operators_or_one_named_twice` | passes |
| The list is in the genesis hash, and a genesis in the open mode keeps its old hash | `::test_the_list_is_in_the_genesis_hash_and_the_open_mode_keeps_the_old_hash` | passes |
| `verify_log` replays the ledger with the list | `::test_a_replay_of_the_log_keeps_the_genesis_list` | passes |
| The runner's checkers belong to the listed operators and settle as before | `::test_the_runners_checkers_are_the_listed_operators_and_settle_as_before` | passes |
| `genesis.json`: the list is read, is in the hash, and is kept by a restart configuration; a malformed list is refused | `tests/test_restart_genesis.py::test_the_checker_operators_are_read_from_the_genesis_and_kept_by_a_restart`, `::test_a_malformed_list_of_checker_operators_is_refused` (CometBFT job) | passes |
| The open mode is Amendment 8: its tests, run in it, pass unchanged | `tests/test_settlement.py` (the tests with `checker_operators=OPEN`) | passes |
| The whole suite, with the CometBFT tests | `pytest` with `DGI_COMETBFT_BIN` | passes: 1,112 tests |
| CI's mock runs against `main` | the same runs on `main` (`8fac6c1`) and on this branch | passes. The experiment is identical byte for byte; the evaluation's results and heights are identical. The evaluation differs in the runtime provenance id and the ledger's head hash, both of which hash the source (the head hash chains the operations, and the registrations carry the source's hash), and in the new `checker_operators` line of `ledger.settlement` |
| CI's mock runs on four validators, whose `genesis.json` carries the list, give the same reports as the single-validator orderer | the CometBFT job's last step | passes. Both reports name the two listed operators |
| A correction to §26.7: the head hash differed there because the source changed, not because of the new state field | — | corrected in §26.7 |

## 28. Amendment 11: a state commitment whose cost per block is bounded

- **Status:** **Accepted** (2026-12-21), by the owner, as written, with its build. Proposed 2026-12-21. The owner found the gap on 2026-12-21 and decided the design proposed here. It changes §13.1 item 5 and §26.6 item 2, and answers what §26.5 item 1 left about hashing the queue.

### 28.1 Context

Amendment 9 bounded the comparisons a block runs, but not the cost of committing to the state they leave. The app hash (§13.1 item 5) digests four large maps per key, and hashes every other field in full at every block. Two of those fields grow without a bound:

- **the settlement queue** (§26.6 item 2). A flood of reveals can make it grow faster than K a block drains it, and a full block of reveals adds about 144,000 workflows;
- **the set of used operation ids** (`op_ids`, §8.10), which grows with every operation and never shrinks.

So every validator rehashes them at every block, whatever the block did. On the build machine, a queue of 1,000,000 workflows takes about 120 ms to hash, and 1,000,000 operation ids about 0.9 s, against a block interval of 1 second (§18). The four keyed maps are not bounded either: each block compares their keys with the digests it holds, which costs as much as there are keys. Bounded settlement computation did not bound the cost of committing to settlement state.

### 28.2 Decision

1. **One bucketed Merkle tree commits to every collection in the state.**
   - Every entry of a collection is a leaf `(path, key, value)`. The path names the collection: a state field, or `records/<kind>` (item 4).
   - A leaf's id is the sha256 of the canonical JSON of `[path, key]`. Its first two bytes choose its bucket, one of 65,536.
   - A bucket's digest is the sha256 of its leaves' `leaf id || value digest`, in the order of their ids. A value digest is the sha256 of the value's canonical JSON. An empty bucket's digest is the sha256 of nothing.
   - 256 level-one nodes each hash 256 bucket digests, in order. The root hashes the 256 level-one digests.
   - **The app hash** is the hash of the chain head, the root, and the scalar fields: the height, the head hash, the authorization epoch, the beacon seed, the issuer sequence, and the queue's head and tail (item 2).
   - **At each block, only what changed is rehashed:** the changed leaves, their buckets, and the level-one nodes above those buckets, then the root.
2. **The settlement queue becomes a map from position to workflow,** with two counters, a head and a tail. A reveal adds its workflow at the tail and moves the tail on. A workflow that leaves the queue is removed at the head, and the head moves on. Positions are never reused. The order is unchanged: reveal height, then position in the block (§26.2 item 2). A block that settles k workflows and admits r reveals changes k + r leaves, and the list's shift on removal is gone.
3. **The used operation ids and the beacon rounds go into the tree.** `op_ids` is keyed by operation id. `beacons` is keyed by position from 1, which is the round, and is append-only.
4. **Every field's changes are tracked.**
   - Each collection is held in a container that records the key of each entry it writes or removes, and of each mutable value it hands out to be changed in place.
   - The four keyed maps (nodes, workflows, calibration sets, checkpoints) are changed in place after a read through the map. Their in-place changes are recorded as before, by the state machine (`StateMachine.touched`). Adding and removing their keys is now recorded by their containers, so a block no longer compares all of their keys.
   - **The records are tracked at their second level.** Each kind (`liveness`, `review`, `contribution`, `pairing`, `co_failure`) is a leaf `("records", kind)`, and each node's records of that kind are one leaf, `("records/<kind>", node)`. A changed counter rehashes one node's records of one kind.
   - A field replaced whole is tracked too: all of its old and new keys count as changed.
5. **The reference stays.** `StateHasher.full` builds the same tree from nothing. With `DGI_CHECK_APP_HASH` set, as `tests/conftest.py` sets it for every test, every block checks that the incremental and the full hash agree (§13.1 item 5).
6. **The app hash changes value for every ledger.** No network is running, so no chain has to move from one hash to the other. The stores written before this amendment do not replay under it (§14.2 item 8). A Phase 1 log still imports, since its blocks are replayed and hashed afresh. §9 item 7's replays compare reports, not app hashes, so they are unchanged.

### 28.3 The cost

A block's cost is the leaves it changed, each hashed once, plus their buckets. A bucket holds about n / 65,536 leaves for n entries in the state. Then come the level-one nodes above the changed buckets, at most 256, each 256 digests long, and the root. Nothing else depends on the size of the state.

Measured on the build machine, for a block that settles 256 workflows, admits 256 reveals and applies 256 operations (768 changed leaves), the hash alone:

| State | Per block (median) | Before the amendment |
|---|---|---|
| 10,000 operation ids and a queue of 10,000 | about 5 ms | — |
| 1,000,000 operation ids and a queue of 1,000,000 | about 11 ms | about 1 s (0.9 s for the ids, 0.12 s for the queue) |

At 2,000,000 leaves a bucket holds about 30, and sorting and hashing them is most of the difference between the two rows. Building the tree from nothing at that size takes about 9 s. That happens only once, when a node replays its blocks from genesis or a test checks a block.

### 28.4 Considered and not chosen

- **A cap on the queue's length.** It bounds the hash, but a reveal that finds the queue full has to be refused or wait. Whoever fills the queue then pushes honest requesters past their reveal deadlines, the attack that §26.4 rules out for a cap on reveals.
- **A rolling hash of the queue alone.** It bounds the queue and leaves `op_ids` and every other field hashed in full.
- **A sparse Merkle tree of depth 256.** It needs 256 hashes for each change, which costs too much in Python at hundreds of changes a block.
- **A multiset hash (AdHash, LtHash).** It updates in constant time, but its security rests on parameters chosen with care (AdHash is broken at small sizes), for a gain the bucketed tree already gives.

### 28.5 What it does not settle

1. **The state's growth in memory and on disk.** The tree bounds the cost of committing to the state per block, not the state's size. `op_ids` still grows with every operation. Pruning it needs operations with an expiry height (§8.10), so that an id past its expiry can be dropped and a replay of it refused by the height alone. (Amendment 13, §30, accepted: `op_ids` is removed, since state refuses replays without it; its build is recorded in §30.8.) Workflows are never removed from the state (§15.2 item 5). Both stay open. (Amendment 14, §31, accepted as a design: a finished workflow retires from the state, and a registration expires so that it cannot be replayed once its workflow has gone.)
2. **The buckets' size.** At tens of millions of entries a bucket holds hundreds of leaves, and a block's cost grows with them. A third level, or more buckets, would keep them small; either changes the app hash. Not needed at Phase 2's sizes. (Amendment 12, §29, accepted: a measured threshold reopens it, and the tree's shape is fixed before any public network starts, §29.4.)
3. **Other work that grows with the state,** found while building this, outside the app hash:
   - `registerWorkflow` checks that its id is new against every recorded checkpoint, not only against the workflows;
   - a role's checkpoint (`_role_checkpoint`) is found by a scan of every checkpoint;
   - a workflow's seed (`seed_for`) is found by a scan of the beacon rounds.

   Each costs as much as the checkpoints or the rounds recorded so far, at every operation that uses it. An index kept in state would bound each. They are recorded here and left to a later amendment. (Amendment 12, §29, accepted: two indexes kept in state and a binary search bound all three, and a fourth found then, the workflows of a calibration set's tasks.)

### 28.6 What is built

1. **`dgi.statetree`** (`src/dgi/statetree.py`): the tree (`StateTree`, `full_root`), and the tracked containers. `TrackedDict` records writes, removals and the reads of mutable values. `RecordsDict` holds the records at their second level. `TrackedSet` holds `op_ids`. `TrackedList` holds `beacons`, which is append-only and refuses any other change.
2. **The registry's state** (`src/dgi/registry.py`). `RegistryState` wraps each collection field in its container when it is made, and again when a field is replaced. Its change log is not a state field. `settlement_queue` is a map with `settlement_head` and `settlement_tail`. `enqueue` adds at the tail, and `queued()` lists the queue from the front. `_settle` removes at the head, and the reveal enqueues.
3. **The app hash** (`StateHasher`, `src/dgi/orderer.py`) keeps the tree. At each block it takes the state's change log and `StateMachine.touched`, rehashes what they name, and seals the root with the chain head and the scalar fields. `StateHasher.full` builds it from nothing.

### 28.7 Checks

| Check | Test or run | Result |
|---|---|---|
| Every collection field is tracked and has leaves in the tree, the records at both levels | `tests/test_state_tree.py::test_every_collection_field_is_tracked_and_in_the_tree` | passes |
| After a thousand random writes, removals and in-place changes in fifty blocks, the incremental hash equals the full one at every block | `::test_the_incremental_root_equals_the_full_root_after_random_changes` | passes |
| A field replaced whole is tracked | `::test_a_collection_replaced_whole_is_tracked` | passes |
| Changing any one entry changes the root: a queued workflow, an operation id, a beacon, a nested record, a record kind, an operator, a signer sequence, a reveal record, a schedule entry, an unclosed workflow, a checker, the queue's head, the height | `::test_changing_any_one_entry_changes_the_root` (13 cases) | passes |
| The root does not depend on the order entries were added, and the same key in two fields is two leaves | `::test_the_tree_is_the_same_function_of_the_entries_whatever_the_order` | passes |
| The queue keeps reveal order across head and tail; emptied positions leave the map; positions keep counting once the queue is empty | `::test_the_queue_keeps_reveal_order_across_head_and_tail`, `::test_positions_keep_counting_after_the_queue_empties` | passes |
| A block of 768 changes costs about the same at 10,000 as at 1,000,000 entries in `op_ids` and in the queue (§28.3) | `::test_a_block_costs_about_the_same_at_ten_thousand_and_a_million_entries` | passes: about 5 ms and 11 ms. The test allows four times the small case, plus 5 ms, and a tenth of the block interval |
| The settlement tests, with the queue as a map | `tests/test_settlement.py` | passes |
| The whole suite, with the CometBFT tests, every block checking the incremental hash against the full one | `pytest` with `DGI_COMETBFT_BIN` | passes: 1,135 tests (1,115 on `main`) |
| CI's mock runs against `main` | the same runs on `main` (`f2ee248`) and on this branch | passes. The experiment is identical byte for byte; the evaluation's results and heights are identical. The evaluation differs only in the runtime provenance id and the ledger's head hash, which hash the source |
| CI's mock runs on four validators give the same reports as the single-validator orderer | the CometBFT job's last step | passes |

## 29. Amendment 12: no scans of what grows with the ledger's history

- **Status:** **Accepted** (2026-12-21), by the owner, as written, with its build, including the index of a calibration set's tasks (§29.1). Proposed 2026-12-21. It answers §28.5 item 3, as the owner decided on 2026-12-21, and adds a threshold to §28.5 item 2. No rule changes: every operation is accepted or refused as before, with the same effects.

### 29.1 Context

Amendment 11 bounded the cost of committing to the state per block. Building it found three operations whose own work grows with the ledger's history (§28.5 item 3): `registerWorkflow` checked its id against every recorded checkpoint, a role's checkpoint was found by a scan of every checkpoint, and a workflow's seed by a scan of the beacon rounds. A fourth was found while building this amendment: `revealCalibration` collected the workflows of the set's tasks by a scan of every registered workflow. Checkpoints, rounds and workflows are never removed, so each of these grows without a bound, and every validator runs it for the operation. At 1,000,000 of each, on the build machine, the three scans of §28.5 took about 0.27 s, 0.31 s and 0.14 s.

### 29.2 Decision

1. **Two indexes, kept in state.**
   - **`checkpoints_by_workflow`:** for every recorded checkpoint, whether or not its workflow is registered, its workflow id maps to `"<role>/<node_id>"` of its first participant, which maps to the checkpoint's id. The first checkpoint recorded for a key keeps it, as the scan returned the first in recording order. `registerWorkflow` refuses an id the index holds, and a role's checkpoint is one lookup.
   - **`workflows_by_task`:** a task hash maps to the ids of the workflows registered for it, in registration order, the order the scan gave. `revealCalibration` reads the set's tasks from it.

   The operation that records a checkpoint or registers a workflow updates the index in the same commit. Both indexes are collections of the state tree (§28.2 item 1), so the app hash covers them. They are not a cache outside the state, which a validator could get wrong unseen.
2. **The seed by binary search.** Beacon rounds are recorded at the height of their block, so their heights never decrease. The first round at or after a height is found by a binary search, with no new state.
3. **A check of the indexes.** `StateMachine.check_indexes` rebuilds both indexes from the checkpoints and the workflows and compares them, and checks that the rounds are in height order. With `DGI_CHECK_APP_HASH` set, as for every test, every block runs it after the app hash check.
4. **The app hash changes value for every ledger,** by the two new fields. As in §28.2 item 6, no network is running, and replays compare reports.

### 29.3 What is not changed

- **The pool snapshot.** `registerWorkflow` lists every Active node into the workflow's pool (ADR 0001). Its cost grows with the active nodes, not with history, and the pool is what the draw is defined over. It is kept as it is.
- **The other loops over state at each block** run over `open_grants`, `unclosed` and `answer_pending`. These hold open roles and roles with deadlines only, bounded by `G_max` (§15.2 item 5, §10.6.3 item 11), so they are not history.
- **`skip_to`** sorts the schedule, but it is used only to read a Phase 1 log.

### 29.4 The tree's size: a threshold (§28.5 item 2)

The tree keeps its shape. The question reopens when either of these happens, whichever comes first:

- a measurement like §28.3's, of a block of 768 changes, passes **25 ms**, a quarter of the budget of a tenth of the block interval;
- the state passes **10,000,000 leaves**.

**The tree's shape is fixed before any public network starts.** Until then a change of shape costs only a new app hash; after launch it would need a migration.

### 29.5 What is built

1. **The state** (`src/dgi/registry.py`): `checkpoints_by_workflow` and `workflows_by_task`, in `COLLECTIONS`. `recordCheckpoint` and `registerWorkflow` update them in their commits.
2. **The lookups:**
   - `registerWorkflow`'s id check is `wid in checkpoints_by_workflow`;
   - `_role_checkpoint` reads the index;
   - `revealCalibration` reads `workflows_by_task`;
   - `seed_for` runs `bisect` over the rounds' heights.
3. **The check:** `StateMachine.check_indexes`, called by the application after every block when `DGI_CHECK_APP_HASH` is set.
4. **Tests that put workflows into the state directly** (two settlement timing tests) keep `workflows_by_task` as well.

### 29.6 Checks

| Check | Test or run | Result |
|---|---|---|
| A role's checkpoint is the one the scan finds, for every holder of every workflow of a run | `tests/test_indexes.py::test_a_roles_checkpoint_is_the_one_the_scan_finds` | passes |
| The indexes follow the ledger, and the check agrees | `::test_the_indexes_follow_the_ledger` | passes |
| A workflow id named only by a checkpoint cannot be registered, and a fresh one can | `::test_a_workflow_id_named_by_a_checkpoint_cannot_be_registered` | passes |
| The seed is the first round at or after the target, for every target, rounds of equal height included | `::test_the_seed_is_the_first_round_at_or_after_the_target` | passes |
| The check catches a wrong checkpoint index, a wrong task index, and rounds out of height order | `::test_the_check_catches_an_index_that_differs` (3 cases) | passes |
| The lookups cost about the same at 10,000 as at 1,000,000 checkpoints, rounds and tasks | `::test_the_lookups_cost_about_the_same_at_ten_thousand_and_a_million_entries` | passes: about 4 µs at both, against 0.27 s, 0.31 s and 0.14 s for the scans at 1,000,000 |
| Calibration sets, revealed through the index | `tests/test_calibration.py` | passes |
| The whole suite, with the CometBFT tests, every block checking the indexes and the app hash | `pytest` with `DGI_COMETBFT_BIN` | passes: 1,143 tests (1,135 on `main`) |
| CI's mock runs against `main` | the same runs on `main` (`7d058a0`) and on this branch | passes. The experiment is identical byte for byte; the evaluation's results and heights are identical. The evaluation differs only in the runtime provenance id and the ledger's head hash, which hash the source |
| CI's mock runs on four validators give the same reports as the single-validator orderer | the CometBFT job's last step | passes |

## 30. Amendment 13: replay protection by state, and no set of used operation ids

- **Status:** **Accepted** (2026-12-21), by the owner, as a design, as written. Proposed 2026-12-21. Its build is recorded in §30.8 (**Accepted**). It answers §28.5 item 1 for `op_ids`, as the owner asked on 2026-12-21. It departs from the approach agreed then, expiry heights on every operation, for the reason in §30.2; that approach is recorded in §30.6. It changes §3.4, §11.2 items 3 and 4, and §24.2 item 5.

### 30.1 Context

The state machine refuses an operation whose request id is in `op_ids`, the set of every request id ever applied (§11.2 item 3). That set grows with every operation and never shrinks (§28.1). Amendment 11 bounded the cost of committing to it per block, but not its size. Nothing can be dropped from it, because nothing says when an old operation stops being valid.

The agreed plan was to give every operation an expiry height, refuse an operation past it, and drop its id once it expires. Before designing that, it was checked which operations actually need `op_ids` to be refused a second time.

### 30.2 What was found

A probe re-validated every applied operation at once, at the next position, with the `op_ids` check left out. It ran on the flows of the settlement, commit and reveal, checker, calibration, liveness, role assignment, registry and workflow tests: about 30,000 applied operations of 17 kinds. **State alone refused every replay but one kind:**

| Operation | Replays | Refused by state, with |
|---|---|---|
| `registerNode` | 1,102 | "node … already registered" |
| `activateNode` | 1,101 | "cannot activate node in state Active" |
| `recordCheckpoint` | 5,283 | "duplicate checkpoint id" |
| `registerWorkflow` | 1,785 | "workflow … already exists" |
| `beaconRound` | 1,819 | the round is not the next one |
| `roleAssignment` | 1,779 | "already has a role assignment" |
| `recordWithdrawal` | 16 | the node no longer holds the role (its grant is no longer issued) |
| `publishAnswer` | 3,385 | "has no answer pending" |
| `revealChecks` | 1,705 | "is already revealed" |
| `registerRequester`, `registerChecker` | 205, 421 | the id is already registered |
| `attestChecks` | 3,118 | "already attested" |
| `commitCalibration`, `revealCalibration` | 6, 4 | "already exists", "already revealed" |
| `missedReveal`, `missedSynthesis` | 2, 2 | already recorded |
| **`recordSynthesis`** | **1,705** | **none: accepted again** |

The three operations the probe did not reach are refused by state too, by reading their checks:

- `updateProvenance` needs the next provenance version;
- `assignCorroboration` refuses a workflow whose third solver was already drawn;
- `scoreCalibration` refuses a workflow already scored.

The reason is the same for all of them. **Each operation uses up a one-time key in state:**

- an id that is never removed (node, checkpoint, workflow, requester, checker, calibration set);
- a number that must be the next one (beacon round, provenance version, signer sequence);
- a status that moves only one way (a node's activation, a grant's use, a role's answer, a workflow's assignment, reveal, third solver, score, missed reveal and missed synthesis);
- an (attesting checker, workflow) pair.

`recordSynthesis` is the exception. A workflow keeps every synthesis submitted for it: the first counts, and the others, from another environment or a fault, are recorded and not counted (§11.5.2 item 3). So an identical second copy is refused only by `op_ids`.

So `op_ids` is the only protection for one operation, and an extra check for the others.

### 30.3 Decision

1. **Every operation names its one-time key, and its handler refuses an operation whose key is used up.** The table of §30.2 is the rule. A new operation is admitted only with its key named in that table, and with a test that its replay is refused (§30.5).
2. **`recordSynthesis` gets a key: the synthesis's operation id, per workflow.** A workflow keeps the ids of the syntheses recorded for it, and refuses one already there. That set grows only with syntheses of that workflow, not with the ledger, and is looked up in constant time.
3. **`op_ids` is removed from the state.** The state machine no longer keeps a set of used ids, and the app hash no longer covers one.
4. **Duplicates in one block keep their code.** Two copies of one request in a block are told apart as today: the second gets code 2, "duplicate", from the block's own set of applied request ids. That set is transient: it is emptied at the end of the block and is not state. A replay in a later block is refused by state with code 1 and the state's reason. `CheckTx` (`check`) does the same against committed state.
5. **What does not change:**
   - the operation id, which is still the request's hash: blocks, mempools, the inclusion reports and forcing still name operations by it (§11.2 item 3, §10.6.3);
   - signed bodies, clients and the Phase 1 log, which never held a duplicate;
   - §11.2 item 4: an operation refused at the open-role cap uses up no key, so it can be sent again.

### 30.4 Why this is safe, and what it costs

- **The specification asks for replay protection, not for a set of ids** (spec §8.10). It asks for unique operation identifiers, per-signer sequences, network ids, canonical hashes and idempotent processing, and that "a repeated submission of the same valid operation must not produce duplicate effects". Under this amendment:
  - each operation's one-time key is its unique identifier;
  - signer sequences stay as they are;
  - a repeated submission has no effect, because its key is used up.
- **The risk is an operation added later without a key.** Item 30.3.1 makes the key part of admitting an operation, and §30.5 item 2 tests that every operation in the handler table has one.
- **Every one-time key is permanent state already.** The ids, numbers and statuses are kept by Amendment 11's tree for their own sake, so removing `op_ids` adds nothing in their place but the per-workflow synthesis ids. **The state shrinks by one entry per applied operation.**
- **The app hash changes value**, because the field is removed. As in §28.2 item 6, no network is running.

### 30.5 Checks, fixed before the build

1. **The probe becomes a test.** For every operation of the flows of §30.2, a replay at the next position, and again at the end of the run, is refused by state with code 1, with no set of used ids.
2. **Every operation in the handler table names its one-time key** in a table the test reads; an operation missing from it fails the test.
3. **The three operations the probe did not reach** (`updateProvenance`, `assignCorroboration` and `scoreCalibration`): a replay of each is refused.
4. **`recordSynthesis`:** an identical synthesis is refused, and a different synthesis of the same workflow is still recorded and not counted.
5. **Two copies in one block:** the first is applied and the second gets code 2. In the next block a copy gets code 1. The inclusion reports and forcing are unchanged (their tests pass).
6. **`op_ids` is gone:** the state has no set of used ids. A state with 1,000,000 applied operations holds no entry for them beyond their own effects.
7. **The whole suite, CI's mock runs and the replays** are unchanged, apart from the hashes and the code of a later replay.

### 30.6 Considered and not chosen

- **An expiry height on every operation** (the plan agreed on 2026-12-21). Every operation would carry a height past which it is refused, at most a window W ahead, and its id would be dropped at that height through an index from height to ids. It bounds `op_ids` to the operations of the last W heights. But it changes what every client signs, adds a consensus parameter, keeps a set of ids, and makes a valid operation fail once its window passes. All that buys protection that state already gives. It remains the fallback for a future operation that cannot have a one-time key.
- **A bounded window of recent ids with no expiry in the operation.** It drops ids that state does not otherwise protect, which today means `recordSynthesis` could then be replayed.
- **Keeping `op_ids` and pruning it by height.** Without an expiry in the operation, no height says when an id may go.

### 30.7 What it does not settle

1. **Syntheses per workflow are not bounded.** Anyone may submit a different synthesis for a workflow, and each is kept. That is growth by submission, not by history, and bounding it needs a rule on who may add a synthesis or how many. Proposed for a later amendment.
2. **Workflows, checkpoints and the other permanent ids are never removed** (§28.5 item 1). Archiving them, and state sync for new validators, stay open. (Amendment 14, §31, accepted as a design: workflows and their checkpoints.)

### 30.8 Build record

- **Status:** **Accepted** (2026-12-21), by the owner, as written. Proposed 2026-12-21, with the build.

1. **The one-time keys** (`ONE_TIME_KEYS`, `src/dgi/registry.py`): each operation in the handler table and the key it uses up, as in §30.2. `StateMachine.handlers()` lists the handler table, so a test can compare the two.
2. **`recordSynthesis`'s key.** `WorkflowState.synthesis_ids` holds the operation ids of the syntheses recorded for the workflow. `recordSynthesis` refuses one already there, with "this synthesis is already recorded", and its commit adds the id. The facade's `submit_synthesis` reads the same set.
3. **No set of used ids.** `op_ids` is gone from `RegistryState` and from the state tree's collections.
   - `apply` keeps the block's own request ids (`_block_ids`, emptied when a block opens and closes): a second copy in the block gets code 2.
   - `check` (`CheckTx`) has no duplicate check of its own: a copy of an applied operation is refused by its handler, with code 1.
4. **The replay check.** With `DGI_CHECK_REPLAY` set, as `tests/conftest.py` sets it for every test, `apply` validates every applied operation again at once (`_refuses_replay`). The replay must be refused with a protocol rule, and a refusal at the open-role cap does not count, since a cap frees and a used key does not. Anything else stops the node.
5. **Tests changed.** Three tests asserted the old "duplicate" refusal of a copy sent in a later block; they now assert the state's reason:
   - `test_cannot_register_twice_or_with_bad_signature`: "already registered";
   - an attestation sent twice: "already attested";
   - a publication sent twice: "no answer pending", code 1.

   The tests of the state tree that used `op_ids` as their example of a set or of a large field use other fields. A unit test now covers the tracked set, which no state field uses any more.

| Check (§30.5) | Test or run | Result |
|---|---|---|
| Item 2: every operation in the handler table names its key | `tests/test_replay_protection.py::test_every_operation_names_its_one_time_key` | passes |
| Item 6: the state keeps no set of used ids | `::test_the_state_keeps_no_set_of_used_operation_ids` | passes |
| Item 1: whole runs replayed against committed state, every applied operation, are refused by state with code 1: a mock run; a commit and reveal run with attestations | `::test_whole_runs_replayed_against_committed_state_are_refused_by_state`, `::test_a_commit_and_reveal_run_replayed_is_refused_by_state` | passes |
| Item 3: `assignCorroboration` (a `high_stakes` run), `commitCalibration`, `revealCalibration` and `scoreCalibration` (a sealed set), and `updateProvenance`, replayed | `::test_a_third_solver_and_a_sealed_score_replayed_are_refused_by_state`, `::test_a_provenance_update_replayed_is_refused_by_state` | passes |
| Item 4: an identical synthesis is refused; a different one is recorded and not counted | `::test_a_synthesis_is_refused_once_recorded_and_another_is_recorded_not_counted` | passes |
| Item 5: two copies in one block give codes 0 and 2; a copy in the next block, code 1 | `::test_two_copies_in_one_block_are_a_duplicate_and_a_later_copy_is_refused_by_state`; `tests/test_orderer.py::test_a_duplicate_in_a_block_is_rejected_not_an_error` | passes |
| Item 1: every operation applied in the whole suite, replayed at once | `pytest` with `DGI_CHECK_REPLAY` | all 20 operations reached; about 92,000 replays, none applied again and none refused only at the cap (most: `recordCheckpoint` 15,319; fewest: `missedReveal` and `missedSynthesis`, 2 each) |
| Item 7: the whole suite, with the CometBFT tests | `pytest` with `DGI_COMETBFT_BIN` | 1,189 passed, 1 failed: `test_assignment_can_be_recomputed_and_tampering_is_rejected` still expected the old "duplicate operation" refusal for a copy in a later block. It now expects the state's reason, "already has a role assignment", and its file passes. |
| Item 7: CI's mock runs against `main` | the same runs on `main` and on this branch | the same outcomes; only the state's hashes differ, as expected now that `op_ids` has left the state. The CI CometBFT step passes. |

## 31. Amendment 14: finished workflows leave the state

- **Status:** **Accepted** (2026-12-21), by the owner, as a design, as written, with the workflow id carrying its expiry (§31.3 item 2) and the defaults of §31.3 item 8, which the build measures. Proposed 2026-12-21. Its build is recorded in §31.8 (accepted). It answers §28.5 item 1 and §30.7 item 2 for workflows, as the owner asked on 2026-12-21. It changes the workflow registration (§31.3 items 1 and 2) and adds a reveal deadline to calibration commitments (§31.3 item 5).

### 31.1 Context

A registered workflow stays in the state for good. It keeps its body, a copy of the pool frozen at registration, the role assignment, grants, syntheses and checks. Its checkpoints stay as well.

Amendment 11 bounded the cost of committing to the state per block, but not the state's size (§28.5 item 1). Amendment 13 removed `op_ids` (§30) and left workflows open (§30.7 item 2).

A measurement on the mock federation (20 math tasks, a pool of 6) found:

| Part of the state | Bytes (as JSON) | Per workflow |
|---|---|---|
| `workflows` | 441,634 | 22,082 |
| `checkpoints` | 83,678 | 4,184 |
| `checkpoints_by_workflow`, `workflows_by_task`, `schedule` | 7,797 | 390 |
| everything else (nodes, records, beacons, …) | 19,900 | |
| **total** | **553,009** | |

**About 96% of the state is workflows and their checkpoints.** The pool's copy grows with the pool, by about 730 bytes per node; the rest grows with the roles. At a million workflows, the state would be about 27 GB at a pool of 6, and more at real pool sizes.

### 31.2 What was found

Three facts constrain how a workflow can be removed.

1. **A workflow is the one-time key of its own registration** (§30.3, `ONE_TIME_KEYS`: "the workflow id, never removed"). A registration has no expiry. If the workflow were deleted, anyone holding the old signed registration could submit it again. It would be applied again under the requester's signature: a new pool frozen, roles drawn and work assigned.

2. **A workflow id must never name two workflows.** Grant ids are derived from it (`{workflow_id}.grant.{role}`). Most operations on a workflow name it only by its id:
   - publishing an answer;
   - attesting checks;
   - recording a synthesis;
   - the missed operations.

   If an id were registered again after its workflow left, an old signed operation could apply to the new workflow. For example:
   - an old attestation would attest the new workflow's outcomes;
   - an old synthesis would be recorded and counted for it;
   - an old role checkpoint could use a new grant with the same id.

   Remembering every retired id would keep a set that grows with history, which is what §30 removed.

3. **The state still reads finished workflows** in three places:
   - **revealing a calibration set:** every task of the set must have a finished workflow registered after the commitment (`_validate_calibration_reveal`);
   - **scoring a sealed answer:** the workflow must have a synthesis and no score yet (`scoreCalibration`);
   - **reports outside consensus:** `settlement_report`, the calibration recount (`calibration.py`) and the CLI totals.

   A calibration commitment has no reveal deadline, so the state cannot tell when a finished workflow is no longer needed for a reveal.

What does not depend on finished workflows:
- **Reputation:** `records` is updated when a workflow synthesizes, not recomputed from the workflows.
- **The operator counters:** `reveal_records` and `missed_syntheses`.
- **A retired workflow's role checkpoints.** Each names a grant, its replay protection, and a checkpoint that names a grant of an unregistered workflow is refused. So a replayed role checkpoint is still refused once its workflow and its checkpoint id are gone.

### 31.3 Decision

1. **A registration expires.** The signed registration body gains `register_by`, a height. A registration is refused once `register_by` is behind the block being executed, and refused if `register_by` is more than `registration_window` heights ahead.

2. **A workflow id carries its expiry.** A workflow id must end in `.r<register_by>`, with the body's own `register_by` (for example `wf-42.r18000`). So once a registration's `register_by` has passed, no registration with that id can be valid again. A replay of the old one, or a new one reusing the id, is refused by the height alone, without the state remembering the id. Item 31.2.2 is then met by construction. Grant ids, and every operation that names a workflow, keep their form.

3. **A finished workflow retires.** It leaves the state once all of these hold:
   - **it has ended** (Amendment 4, §15): synthesized, `insufficient`, missed reveal or missed synthesis;
   - **nothing of it is open:**
     - no active grant;
     - not in the settlement queue;
     - no answer pending;
     - no deadline scheduled;
   - **no calibration set still needs it.** Either no unrevealed set was committed at or before its registration height, or the set it belongs to is revealed and the workflow is scored, or that set's score window has passed (item 5);
   - **`workflow_retention` heights have passed since it ended,** and its `register_by` has passed.

   With it go:
   - its checkpoints;
   - its entry in `checkpoints_by_workflow`;
   - its id in `workflows_by_task` (the task's entry, once empty);
   - its synthesis ids;
   - any remaining entry naming it in `unclosed`, `answer_pending` or `schedule`.

   `check_indexes` (§29) checks that no index names a retired workflow.

4. **Retirement runs at the end of a block, not by an operation.** No one submits anything, and every validator does the same thing.
   - **The queue.** A workflow joins a retirement queue when it ends. The queue is built like the settlement queue (§28.2 item 2): a map from position to id, with a head and a tail.
   - **Each block.** At the end of each block, the state machine retires workflows from the head, at most `max_retirements_per_block` of them. It stops at the first workflow not yet eligible.
   - **Holds.** A workflow held by a calibration set holds the queue behind it. The hold is bounded by the calibration windows (item 5).
   - **Cost.** A block retires at most a fixed number of workflows and changes a bounded number of leaves.

5. **Calibration sets get deadlines.**
   - **Reveal.** A commitment must be revealed within `calibration_reveal_window` heights of its commit. After that, it is recorded as missed: it scores nothing and holds nothing, as a missed checks reveal (`missedReveal`) does.
   - **Scoring.** A revealed set's workflows can be scored within `calibration_score_window` heights of the reveal. After that, they can retire unscored.

   Both deadlines are checked at the end of the block, from a schedule by height, so no operation has to be submitted.

6. **Nothing that records keep is lost.**
   - Records, the operator counters and the requesters are untouched.
   - The blocks remain the full history.
   - The app hash covers the state without the retired workflows. A block's hash still covers the workflows that block changed, up to the block that retired them.

7. **Reports read an archive.** Each node writes a retired workflow, with its checkpoints, to a local archive as it retires it. The archive is outside the app hash and can be rebuilt by replaying blocks. `settlement_report`, the calibration recount and the CLI totals read both the state and the archive.

8. **The parameters are consensus parameters in the genesis,** as the block interval is (Amendment 6, §18). Their defaults are below; the build measures them (§31.5 item 7) and may propose other values.

   | Parameter | Default | Why |
   |---|---|---|
   | `registration_window` | 1,000 heights | A registration is submitted within about 17 minutes at one block a second. A longer window only delays retirement. |
   | `workflow_retention` | 10,000 heights | The same as a grant's lifetime (§15.2 item 5). Every grant has expired before its workflow retires, and clients have about 3 hours to read a finished workflow from the state. |
   | `max_retirements_per_block` | 256 | The same bound as `max_comparisons_per_block` (Amendment 9). |
   | `calibration_reveal_window` | 100,000 heights | About 28 hours for every task of a set to run and finish. |
   | `calibration_score_window` | 10,000 heights | Scoring follows the reveal. |

### 31.4 Why this is safe, and what it costs

- **Replays stay refused, with no set of ids.** Each operation that names a retired workflow is refused:
  - a registration, by its `register_by` (item 31.3.1), as is any registration of the same id (item 31.3.2);
  - a role checkpoint, because its grant's workflow is not registered (§31.2);
  - every other operation, because its workflow is unknown.

  §30.5 item 1's replay test is extended to replays after retirement.
- **Ids cannot be reused,** by item 31.3.2, without a set of retired ids.
- **The state's size follows live work, not history.** A workflow stays for at most:
  - its run;
  - `workflow_retention`;
  - any calibration hold.

  So the state holds the workflows of about the last `workflow_retention` heights, plus those still running.
- **What it costs.**
  - **Clients.** A requester signs `register_by`, and the workflow id carries it. Existing workflow ids do not have this form, and a registration in the Phase 1 log has no `register_by`. As in §28.2 item 6 and §30.4, no network is running, and the mock runs register new workflows.
  - **Calibration suppliers** get a reveal deadline.
  - **Clients and auditors** read a finished workflow from the state only for `workflow_retention` heights. After that they read the archive or the blocks.
- **The app hash changes value,** because registrations change and the state no longer holds retired workflows.

### 31.5 Checks, fixed before the build

1. **Registration expiry:** a registration past its `register_by`, more than `registration_window` ahead, or whose id does not end in `.r<register_by>` is refused with code 1.
2. **Retirement:** a finished workflow retires exactly when §31.3 item 3 holds, and not one height before. It is gone from the state and from every index, and `check_indexes` passes.
3. **Replays after retirement** are refused by state for every operation of a retired workflow, including:
   - its registration;
   - a role checkpoint;
   - an attestation;
   - a synthesis.

   A new registration reusing the id is refused.
4. **The cap and the holds:**
   - a block retires at most `max_retirements_per_block` workflows;
   - a workflow held by an unrevealed calibration set is not retired, nor is anything behind it in the queue;
   - a set past its reveal window is recorded missed and the hold ends;
   - a revealed set's unscored workflows retire after the score window.
5. **Calibration still works:** a set revealed and scored within its windows is accepted and scored as today.
6. **Reports:** `settlement_report`, the calibration recount and the CLI totals give the same numbers from the state and the archive as from a state with nothing retired. The archive rebuilt from blocks equals the one written.
7. **Measured:**
   - the state's size and the cost of a block with retirements, after 100,000 workflows, against the same run with retirement off;
   - the per-block cost with `max_retirements_per_block` retirements due.
8. **The whole suite, CI's mock runs and the replays** are unchanged, apart from the hashes, the workflow ids and the registrations' new field.

### 31.6 Considered and not chosen

- **Tombstones: keep each retired id.** This is simpler, and retirement would need no `register_by`. But it keeps an entry per workflow forever, a set that grows with history, which §30 removed for operations.
- **Derive grant ids, and the workflow every operation names, from the registration's hash.** This would also prevent id reuse. But it changes every operation that names a workflow, and it still needs `register_by` to refuse a replayed registration.
- **An operation that retires a workflow,** submitted by anyone. It needs no work at the end of a block. But it adds a key and a cap of its own, and a workflow nobody retires stays.
- **A per-task summary kept for calibration reveals** in place of the reveal deadline (§31.3 item 5). It keeps an entry per task forever.
- **Pruning only the pool's copy.** The pool is the largest single part, but `pool_hash` is all the role assignment needs once the draw is recorded. This saves about 20% of a workflow and does not bound the state. It can be done as well, separately.

### 31.7 What it does not settle

1. **Other state that grows with history:**
   - beacon rounds (about 110 bytes a round);
   - checkpoints of workflows never registered (Phase 1's path, protected by signer sequences);
   - nodes, requesters, checkers and calibration sets, which are never removed.

   They are small beside workflows, and recorded for a later amendment.
2. **State sync for new validators.** A new validator still replays every block. With the state bounded, a snapshot becomes small enough to offer; that is a separate amendment.
3. **Syntheses per workflow** (§30.7 item 1) stay unbounded while the workflow is in the state. Retirement bounds how long they are kept.

### 31.8 Build record

- **Status:** **Accepted** (2026-12-21), by the owner, as written, with the departures and additions of items 9 to 14. Proposed 2026-12-21, with the build.

**What is built**

1. **The parameters** (`ConsensusParams`, `src/dgi/consensus.py`): `registration_window` 1,000, `workflow_retention` 10,000, `max_retirements_per_block` 256, `calibration_reveal_window` 100,000 and `calibration_score_window` 10,000, the defaults of §31.3 item 8. `check_params` requires each to be a positive integer.
2. **Registration expiry** (`src/dgi/registry.py`). The signed body carries `register_by`. A registration is refused with code 1:
   - without `register_by`, or with one that is not an integer;
   - when the id does not end in `.r<register_by>` ("must end in .r…");
   - once `register_by` is behind the block being executed ("the registration expired at height …");
   - when `register_by` is more than `registration_window` heights ahead.

   `expiring_workflow_id`, `register_by_of` and `latest_register_by` build and read the suffix. `build_workflow_registration` reads `register_by` from the id and refuses an id without one. `ONE_TIME_KEYS["registerWorkflow"]` now says the key is the workflow id while it is in the state, and its `register_by` once it has retired.
3. **What a workflow records for retirement.** `WorkflowState` gains:
   - `checkpoint_ids`: the role checkpoints committed for it;
   - `ended_at`: the height it ended (§15);
   - `scheduled_until`: the latest height of a deadline scheduled for it.
4. **The retirement queue.** `RegistryState` gains `retire_queue`, `retire_head` and `retire_tail`, built like the settlement queue. A workflow joins it when it ends. At the end of each block, after expired grants are dropped, `_retire` takes workflows from the head, at most `max_retirements_per_block` of them. It stops at the first workflow that ended less than `workflow_retention` heights ago. `retirement_hold` gives the first reason a workflow cannot yet retire:
   - it has not ended, or its `register_by` has not passed;
   - a role or an answer of it is still open, or it is in the settlement queue;
   - a deadline of it is still scheduled, or a grant of it is still open;
   - an unrevealed calibration set was committed at or before its registration;
   - it can still be scored on its sealed answer.
5. **What retirement removes** (`_retire_one`): the workflow, its checkpoints, its `checkpoints_by_workflow` entry and its id in `workflows_by_task` (the task's entry once empty). Its synthesis ids go with it. The other indexes no longer name it once it is eligible, so nothing else needs removing; `check_indexes` checks this.
6. **Calibration deadlines.** A commitment records `reveal_deadline` and joins `calibration_open` (set id → commit height), and a `calibration` deadline is scheduled at the reveal deadline. If the set is still unrevealed there, it is marked `missed`, leaves `calibration_open`, and a later reveal is refused ("missed its reveal deadline"). A revealed set leaves `calibration_open`. The oldest entry of `calibration_open` is what holds later workflows.
7. **The archive.** `StateMachine.archive` holds each retired workflow with its checkpoints and its retirement height. It is not state and not in the app hash. A node rebuilds it on restart, since `Application.load()` replays every stored block. `all_workflows()` and `any_workflow()` read the state and then the archive. `settlement_report`, `reproduce_checks`, the calibration recount (`calibration.py`), the harness reports and the CLI totals use them. The CLI's `score` command reads the state only: a retired workflow can no longer be scored.
8. **`check_indexes`** (§29), run after every block in the tests, also checks that:
   - the retirement queue holds exactly the workflows that have ended, with no gaps;
   - no index or queue names a workflow that is not in the state;
   - the archive and the state share no workflow;
   - every checkpoint a live workflow lists is present;
   - `calibration_open` holds exactly the sets neither revealed nor missed.

**Departures and additions, for the owner to decide**

9. **A held workflow moves to the back of the queue.** §31.3 item 4 says a held workflow holds the queue behind it. Built so, one calibration set held by a slow supplier would stop every retirement for up to `calibration_reveal_window` heights, and the state would grow for that long. The build instead takes a held workflow off the head and puts it at the tail, so it holds up no other; it costs one retirement of the block's budget. The queue still stops at the first workflow that ended less than `workflow_retention` ago, so the order and the per-block cost are unchanged.
10. **`task_first_registered`** (`task_hash` → the height its first workflow was registered, never removed). A calibration reveal is refused when a task of the set was registered before the commitment (`_validate_calibration_reveal`). It read the task's workflows, which retirement removes, so a set could cite a task already run and retired. The map keeps the rule exact. It grows by one entry, about 90 bytes, per distinct task, not per workflow: state that grows with history, as in §31.7 item 1, but by task.
11. **The runner rounds `register_by`** (`rounded_register_by`): to a multiple of half of `registration_window`, at least half the window ahead. The id seeds the role draw, so an id with the exact height would change the draws whenever a run starts one block later. Rounding keeps ids, and the draws, stable across small differences in height, and a registration has at least half the window to land.
12. **A missed reveal, and a role assignment that is insufficient from the start, end a workflow** for retirement, as §31.3 item 3 lists. Before this build neither was added to the workflows ending in the block; a workflow made insufficient later, by a withdrawal, already was.
13. **Checked workflows wait for their schedule.** A workflow is held while `scheduled_until` is ahead. A checked workflow's answer and reveal deadlines default to about 10,000 heights after it closes (`GRANT_TTL`), and stay scheduled when its answers settle early. Such a workflow then retires about `workflow_retention` after its last deadline, not after it ended. Removing settled deadlines from the schedule would shorten this; it is left for a later amendment, since it touches the schedule's rules.
14. **The ids now carry their expiry, so the draws changed.** Ids seed the role draw, so every run draws different roles from `main`. Effects:
   - CI's mock comparison assigns different roles; its outcomes differ only in the experiment's configuration F (below);
   - the end-to-end test of paired contributor eligibility sets the sign test's bound at 100 per mille; with the new draws, no node reaches it within the test's run, so nothing it checks is exercised. The bound is raised to 150 per mille, with a note citing this section;
   - two forced-inclusion tests assumed one draw gave them the scenario they test. They now search a few tasks and withdrawals for it.

**Checks**

| Check (§31.5) | Test or run | Result |
|---|---|---|
| Item 1: a registration past `register_by`, too far ahead, or whose id does not carry it, is refused with code 1 | `tests/test_retirement.py::test_a_registration_is_refused_past_its_register_by_too_far_ahead_or_with_an_id_not_carrying_it` | passes |
| Item 2: retirement exactly when §31.3 item 3 holds, not one height before; gone from the state and every index; `check_indexes` passes | `::test_a_finished_workflow_retires_exactly_when_it_may_with_its_checkpoints_and_index_entries`, `::test_a_workflow_waits_for_its_registration_to_expire` | passes |
| Item 3: every operation of a retired workflow replayed is refused by state; a new registration of the id is refused | `::test_every_operation_of_a_retired_workflow_is_refused_again_and_its_id_cannot_be_registered_again` | passes |
| Item 4: the cap; a calibration hold, ended by a missed reveal; a revealed set's workflows retire unscored after the score window | `::test_a_block_retires_at_most_the_cap`, `::test_an_unrevealed_calibration_set_holds_later_workflows_until_its_reveal_window_passes`, `::test_a_held_workflow_holds_up_no_other_and_retires_unscored_after_the_score_window` | passes |
| Item 5: calibration still works; a task run before the commitment is refused after its workflow retired | the existing calibration tests; `::test_a_task_that_ran_before_the_commitment_is_refused_even_once_its_workflow_has_retired` | passes |
| Item 6: reports give the same numbers; the archive rebuilt from blocks equals the one written | `::test_reports_read_the_archive_and_give_the_same_numbers_as_with_nothing_retired`, `::test_the_archive_is_rebuilt_by_replaying_the_blocks` | passes |
| Item 8: the defaults, checked in the genesis | `::test_the_defaults_are_the_designs_and_are_checked_in_the_genesis` | passes |
| Item 8: the whole suite, with the CometBFT tests, `DGI_CHECK_APP_HASH` and `DGI_CHECK_REPLAY` | `pytest` | 1,163 passed, none failed or skipped. |
| Item 8: CI's mock runs against `main` | the same runs on `main` and on this branch | with the `.r<register_by>` suffix taken out of the ids, and the hashes, provenance ids and fingerprints set aside, the evaluation runs are identical. The experiment's configuration F differs, as its roles are drawn differently (item 14): for example accuracy 0.7 (0.6–0.8) against 0.7 (0.6667–0.7333) on `main`. The CI CometBFT step passes. |
| Item 7: measured | below | |

**Measured** (§31.5 item 7; `ConsensusParams` defaults). A finished workflow of a pool-mock run (a pool of 6, a math task with a real check: 20,008 bytes, and 3 checkpoints of 4,132 bytes in all) was copied 100,000 times, one ending a block, into a state machine run with retirement on and with it off. Sizes are bytes as JSON.

| | Retirement on | Retirement off |
|---|---|---|
| Workflows in the state | 10,000 (90,000 retired) | 100,000 |
| `workflows` | 199,550,011 | 1,995,377,845 |
| `checkpoints` | 41,320,000 | 413,200,000 |
| indexes (`checkpoints_by_workflow`, `workflows_by_task`, `task_first_registered`, `retire_queue`) | 10,538,907 | 31,544,525 |
| **total** | **251,408,918** | **2,440,122,370** |

- **The state holds about `workflow_retention` heights of workflows,** and its size stays there. With retirement off it grows by about 24 KB a workflow. Of the 10.5 MB of indexes kept with retirement on, about 9 MB is `task_first_registered`, one entry per task, since every copy had its own task (item 10).
- **A block's cost:**
  - a block with nothing due, at 100,000 workflows: under 0.1 ms, with the incremental app hash;
  - a block retiring 256 workflows, the cap, all due at once: 18.8 ms, and the incremental hash equals the full hash;
  - the steady state with retirement on, one retirement a block: 0.2 ms.

The defaults stand; the build proposes no other values.

## 32. Amendment 15: beacon rounds, task hashes and checkpoints without a grant

- **Status:** **Accepted** (2026-12-21), by the owner, as a design, as written, with the defaults of §32.3 item 5. Proposed 2026-12-21. Its build is recorded in §32.8 (accepted). It answers three items of §31.7 item 1, as the owner asked on 2026-12-21: beacon rounds, the record of first registrations that Amendment 14's build added (§31.8 item 10), and checkpoints of workflows never registered. It also closes a gap that Amendment 14 opened (§32.2 item 3) and one it left (§32.2 item 2). It changes role assignment (§32.3 item 1), the calibration reveal's check (§32.3 item 3) and `recordCheckpoint` (§32.3 item 4). Calibration sets, also in §31.7 item 1, are left for a later amendment (§32.7).

### 32.1 Context

Amendment 14 bounds what workflows and their checkpoints take, which was about 96% of the state (§31.1). What still grows with history, measured on pool-mock runs of 20 and 60 workflows (bytes as JSON):

| Part of the state | Grows by | Per workflow |
|---|---|---|
| `beacons` | one round each time a workflow waits for its seed (in replay mode, one a block) | about 114 bytes |
| `task_first_registered` | one entry per distinct task | about 80 bytes |
| checkpoints with no grant | each one recorded, by any Active node | none in these runs |
| `nodes`, `requesters`, `checkers`, `suppliers`, `signer_sequences`, `records` | one entry per participant, or per pair of nodes | does not grow with workflows |

The first two together are under 1% of a live workflow (about 24 KB), but they are what retirement leaves: about 190 MB per million workflows. Beacon rounds are worse where a round is recorded every block: at one block a second, about 3.5 GB a year.

### 32.2 What was found

1. **Only a workflow without a role assignment reads beacon rounds.** `seed_for` gives the first round at or after the workflow's registration height plus its `seed_delay`. The role assignment records that round's value in the workflow (`assignment["seed"]`), and every later draw reads it from there: replacements, the corroborator and the withdrawal previews (`prepare_withdrawal`, `assignCorroboration`). Reports outside consensus read the assignment too. So a round is needed only while some workflow still waiting for its assignment could choose it.

2. **A workflow that is never assigned never ends.** Nothing requires a role assignment to arrive. A workflow registered and never assigned is not ended by any of Amendment 4's ends (§15), so it never joins the retirement queue (§31.3 item 3) and stays in the state for good. It could also still choose any round at or after its own target, which is what keeps old rounds needed.

3. **A retired workflow's checkpoint id can be used again, with no grant.** A checkpoint with no grant is accepted when its workflow is not in the state: the path kept for ledgers written before ADR 0001. Once a workflow has retired, it is not in the state. A test against `main` (01492e0) showed that:
   - an Active node of the federation signed a checkpoint with no grant, naming the retired workflow `wf-math-001-1.r11`, with the id `wf-math-001-1.r11.cp1`;
   - the checkpoint was applied with code 0, though the archive holds a checkpoint with the same id;
   - `checkpoints_by_workflow` gained an entry for the retired workflow, and `check_indexes` did not object, since that index may name unregistered workflows.

   The node signs alone; no requester or grant is involved. The reports, which read the state before the archive (§31.3 item 7), could then read the new checkpoint in place of the archived one. Without Amendment 14 this could not happen, since a registered workflow requires a grant.

4. **No consensus run writes a checkpoint without a grant.** The runner registers every workflow, and the CI and test runs record none (§32.1). The path is used only to read ledgers written before ADR 0001. It is kept forever, protected by signer sequences, and any Active node can add to it.

5. **`task_first_registered` cannot be bounded in time.** The calibration reveal refuses a set with a task registered before its commitment, however long before (§31.8 item 10). Dropping old entries would admit old tasks, whose outcomes are public. But the check only needs to refuse, so it can read a shorter key: a collision can wrongly refuse an honest task and never admit an early one.

### 32.3 Decision

1. **A role assignment has a deadline.** A consensus parameter `assignment_window` (default 1,000 heights). A workflow registered at height `h` with `seed_delay` `k` must be assigned before height `h + k + assignment_window`.
   - At that height, if it has no assignment, it ends as **unassigned**, from the schedule, with no operation, as missed deadlines do (§11.5.2). It issues nothing and changes no record. It then retires as any finished workflow does (§31.3 item 3).
   - A `roleAssignment` at or after that height is refused with code 1 ("its assignment window has passed").
   - Its status in reports is `unassigned`.

2. **Beacon rounds are pruned.** At the end of each block at height `H`, after retirement, the rounds whose height is below `H − assignment_window − MAX_SEED_DELAY` are removed from the oldest, at most `max_retirements_per_block` of them a block.
   - Why this is safe: every workflow without an assignment ends by `h + k + assignment_window`, with `k ≤ MAX_SEED_DELAY`. A live one at height `H` therefore has a target `h + k ≥ H − assignment_window`. No round below that is the first at or after its target, and every round below `H − assignment_window − MAX_SEED_DELAY` is below that.
   - The beacon list becomes a map from round to round, with the lowest kept round and the next round number, as the settlement and retirement queues are kept (§28.2 item 2, §31.3 item 4). The next round's number comes from the counter, not from the list's length.
   - `seed_for` searches the kept rounds. If a workflow's target is below the lowest kept round, which by item 1 cannot happen for a live workflow without an assignment, it is an error, as a missing index entry is (§29).
   - Each node's archive keeps a retired workflow's seed, which its assignment already holds. No report reads a beacon round.

3. **First registrations are keyed by a 64-bit prefix.** `task_first_registered` keys each task by the first 16 hexadecimal digits of its `task_hash`, and keeps the earliest height for that key.
   - The calibration reveal refuses a set when a task's prefix was first registered before the commitment.
   - A collision can only refuse an honest task: with a billion distinct tasks, the chance that a given task collides with an earlier one is about 1 in 18 billion. A supplier refused this way can replace the task.
   - (§42 item 2: that is the chance of an accidental collision. A registration names any hash, so anyone who knows a task's hash, or its prefix, before the commitment can refuse its reveal; the owner kept this key and recorded that as a limit.)
   - An entry is about 30 bytes, against about 80.

4. **A checkpoint needs a registered workflow and its grant.** `recordCheckpoint` refuses a checkpoint with no grant, with code 1 ("a checkpoint needs a registered workflow and a grant"), whatever workflow it names. With that:
   - a retired workflow's checkpoint ids cannot be used again (§32.2 item 3);
   - every key of `checkpoints_by_workflow`, and every checkpoint, belongs to a workflow in the state, and `check_indexes` checks it;
   - signer sequences are no longer the replay protection of any new checkpoint: a role checkpoint's is its grant (§30.2). They stay in the state for old ledgers and are not removed here.

   A consensus parameter, `checkpoints_without_grant` (default false), keeps the old path. Only re-reading a ledger written before ADR 0001 sets it, so those ledgers still verify; no network sets it.

5. **The parameters are consensus parameters in the genesis,** as the others (§18, §31.3 item 8):

   | Parameter | Default | Why |
   |---|---|---|
   | `assignment_window` | 1,000 heights | The same as `registration_window`: an assignment needs only the seed's beacon round and one operation. A longer window keeps more beacon rounds and delays the end of an abandoned workflow. |
   | `checkpoints_without_grant` | false | Only for re-reading ledgers written before ADR 0001 (item 4). |

### 32.4 Why this is safe, and what it costs

- **Draws are unchanged.** A workflow assigned within its window chooses the same round as before, since every round it could choose is kept. Every later draw reads the recorded seed.
- **No replay is opened.** Rounds are numbered by the counter, so a replayed `beaconRound` is still refused, as is one with a round number already used. A `roleAssignment` replayed after its workflow retired is refused as before ("unknown workflow"), and one late within the window is refused by item 32.3.1.
- **The state stops growing with beacon rounds:** it keeps about `assignment_window + MAX_SEED_DELAY` heights of them.
- **What it costs.**
  - A requester whose assignment is not submitted within the window loses the workflow. A new registration, with a new id, can run the task again.
  - A checkpoint with no grant can no longer be recorded, except when re-reading an old ledger. No current run records one (§32.2 item 4).
  - A calibration task can be refused by a prefix collision (item 32.3.3), very rarely, and only in the safe direction.
  - The state still grows by about 30 bytes per distinct task (`task_first_registered`).
- **The app hash changes value,** as the beacon list's shape and `task_first_registered`'s keys change.

### 32.5 Checks, fixed before the build

1. **Unassigned:** a workflow not assigned within `assignment_window` ends as unassigned at exactly that height, from the schedule, and retires; a `roleAssignment` then is refused with code 1. One assigned at the last height before is assigned as before.
2. **Beacon rounds:**
   - rounds below `H − assignment_window − MAX_SEED_DELAY` are removed, at most the cap a block, and no others;
   - a workflow with the largest `seed_delay`, assigned at the last height of its window, draws the same seed as with nothing pruned;
   - the next round's number comes from the counter, and a replayed round is refused;
   - `check_indexes` checks that the kept rounds are contiguous and in height order.
3. **First registrations:** a reveal is refused for a task registered before the commitment, after its workflow retired, as in §31.5; and refused for a task whose prefix only matches one registered before (a constructed collision), with the same message.
4. **Checkpoints with no grant:** the test of §32.2 item 3 is refused with code 1; so is one naming a workflow never registered. With `checkpoints_without_grant` set, a ledger with checkpoints that have no grant still verifies. `check_indexes` checks that every key of `checkpoints_by_workflow` is a workflow in the state.
5. **Measured:** the state's size, per part, after 100,000 workflows with one beacon round a block, against `main`.
6. **The whole suite, CI's mock runs and the replays** are unchanged, apart from the hashes. A test that records a checkpoint with no grant is changed to expect the refusal, or to set `checkpoints_without_grant` if it reads an old ledger, and is listed in the build record.

### 32.6 Considered and not chosen

- **Pruning beacon rounds below the oldest unassigned workflow's target.** This needs no new deadline, but it needs an index of unassigned workflows by target, and one abandoned workflow would keep every round after it for good. The deadline (item 32.3.1) bounds both and ends the abandoned workflow.
- **Recording the seed's round at registration** (a later beacon round chosen by the requester). It changes registration again, and the seed must not be known when the workflow is registered.
- **Keeping only the last round.** The first round at or after a target may not be the last; a workflow waiting with a small `seed_delay` would draw from a different round.
- **A time limit on `task_first_registered`.** It admits tasks whose outcomes are public once they are old enough (§32.2 item 5).
- **A fixed-size filter** (a Bloom filter) for first registrations. It is bounded, but it fills: after enough tasks it refuses every reveal.
- **Retiring checkpoints with no grant** instead of refusing them. They have no workflow whose end could start a retirement, and nothing current reads them.

### 32.7 What it does not settle

1. **Calibration sets** stay in the state for good, with sealed tasks in full. They can retire as workflows do, with the set id carrying an expiry; that is a later amendment.
2. **`task_first_registered`** still grows by about 30 bytes per distinct task (item 32.3.3).
3. **Nodes, requesters, checkers, suppliers, signer sequences and records** grow with participants, not with history. Removing a participant that has left is a separate question.
4. **State sync for new validators** (§31.7 item 2), and **checked workflows held about 10,000 heights by their schedule** (§31.8 item 13), are unchanged.

### 32.8 Build record

- **Status:** **Accepted** (2026-12-22), by the owner, as written, with the additions and departures of items 7 to 10. Proposed 2026-12-21, with the build.

**What is built**

1. **The parameters** (`ConsensusParams`, `src/dgi/consensus.py`): `assignment_window` 1,000 and `checkpoints_without_grant` false, the defaults of §32.3 item 5. `check_params` requires the first to be a positive integer and the second to be true or false.
2. **The assignment deadline** (`src/dgi/registry.py`). A registration schedules an `assignment` entry at `assignment_deadline(wf)`: its height, plus its `seed_delay`, plus `assignment_window`. When that height's block opens, a workflow still without an assignment gets the outcome `unassigned` and ends at the end of the block, as other ends do (§15). A `roleAssignment` from that height on is refused with code 1: "its assignment window has passed at height …".
3. **Beacon rounds as a map.** `beacons` maps a round's number to the round. `beacon_head` is the lowest kept round, and `beacon_next` the next round's number, which `beaconRound` and `beacon_round` read in place of the list's length. `seed_for` searches the kept rounds by height.
4. **Pruning** (`_prune_beacons`). At the end of each block, after retirement, rounds whose height is below `H − assignment_window − MAX_SEED_DELAY` are removed from the head, at most `max_retirements_per_block` of them.
5. **First registrations by a prefix.** `task_key(task_hash)` gives the first 16 hexadecimal digits of the hash. A registration records `task_first_registered[task_key(…)]`, and the calibration reveal reads the same key.
6. **Checkpoints with no grant.** `recordCheckpoint` refuses one, with code 1, "a checkpoint needs a registered workflow and a grant", unless `checkpoints_without_grant` is set. With it unset, `check_indexes` also checks that:
   - every key of `checkpoints_by_workflow` is a workflow in the state;
   - every checkpoint in the state is listed by exactly one workflow in the state.

   `check_indexes` also checks that the kept beacon rounds are exactly `beacon_head` to `beacon_next − 1`, each under its own number, in height order, and above the last round pruned.

**Additions and departures, for the owner to decide**

7. **`beacon_pruned_height`** (a scalar): the height of the last round pruned. It makes `seed_for`'s error exact. A target at or below it may have chosen a pruned round, so `seed_for` stops the node, as a missing index entry does (§29). It cannot happen for a workflow still waiting for its assignment.
8. **`unassigned` is recorded as the workflow's `outcome`,** beside `assigned`, `assigned_weaker` and `insufficient`: the field reports read for how a workflow's roles were filled.
9. **The `assignment` entry holds nothing.** It is not counted in `scheduled_until`, so it does not delay retirement (§31.8 item 13). When it comes due it is skipped if the workflow is assigned or has retired. `check_indexes` lets it name a retired workflow, as a `calibration` entry names a set.
10. **The forced-inclusion test of a pre-empted checkpoint** (§10.8 item 6.13) now runs with `checkpoints_without_grant` set. Its "later signed operation" is a checkpoint with no grant, the only operation that advances a node's signer sequence. On a network that never sets the parameter, a role checkpoint can no longer be pre-empted this way; the test keeps the rule checked for the old path.

**Tests changed.**
- `tests/test_registry.py` tests spec §8.14's rules for checkpoints of unregistered workflows. Its registries are built with `checkpoints_without_grant` set, through the genesis, so a stored log reloads under the same rule.
- `tests/test_indexes.py::test_a_workflow_id_named_by_a_checkpoint_cannot_be_registered` injects such a checkpoint, and sets the parameter too.
- Two settlement tests clone a workflow to fill the queue; the clones now list none of the original's checkpoints, which the new check of item 6 caught.
- The tests that built beacon rounds as a list (`test_indexes`, `test_state_tree`, `test_orderer`) build the map.

| Check (§32.5) | Test or run | Result |
|---|---|---|
| Item 1: unassigned at exactly the deadline, then retired; a late `roleAssignment` refused; one at the last height before assigned as before | `tests/test_history_bounds.py::test_a_workflow_not_assigned_within_its_window_ends_as_unassigned_and_retires`, `::test_a_workflow_assigned_at_the_last_height_of_its_window_is_assigned_as_before` | passes |
| Item 2: rounds below the floor pruned, no others; at most the cap a block | `::test_beacon_rounds_behind_the_window_are_pruned_and_no_others`, `::test_at_most_the_cap_of_rounds_is_pruned_in_a_block` | passes |
| Item 2: the largest `seed_delay`, assigned at the last height, draws the seed it would have | `::test_the_longest_seed_delay_assigned_last_draws_the_seed_it_would_have` | passes |
| Item 2: rounds numbered by the counter; a pruned round, or a kept one, replayed is refused | `::test_rounds_are_numbered_by_the_counter_and_a_pruned_round_cannot_be_replayed` | passes |
| Item 3: keys by prefix; a constructed collision refuses the reveal; a task registered before the commitment is refused after its workflow retired | `::test_first_registrations_are_kept_by_a_64_bit_prefix`, `::test_a_task_whose_prefix_matches_an_earlier_registration_is_refused`; `tests/test_retirement.py::test_a_task_that_ran_before_the_commitment_is_refused_even_once_its_workflow_has_retired` | passes |
| Item 4: §32.2 item 3's checkpoint refused; one of a workflow never registered refused, and accepted with the parameter set | `::test_a_retired_workflows_checkpoint_id_cannot_be_used_again_without_a_grant`, `::test_a_checkpoint_of_a_workflow_never_registered_is_refused_unless_reading_an_old_ledger`; `tests/test_registry.py` | passes |
| Item 5: measured | below | |
| Item 6: the defaults, checked in the genesis | `::test_the_defaults_are_the_designs_and_are_checked_in_the_genesis` | passes |
| Item 6: the whole suite, with the CometBFT tests, `DGI_CHECK_APP_HASH` and `DGI_CHECK_REPLAY` | `pytest` | 1,174 passed, none failed or skipped |
| Item 6: CI's mock runs against `main` (a0b59b5) | the same runs on `main` and on this branch | the experiment is identical; the evaluation differs only in the runtime provenance id, which the code's change moves, and the head hash. The CI CometBFT step passes. |

**Measured** (§32.5 item 5). 100,000 blocks, each with one beacon round, through the operation, and one new task's first registration (bytes as JSON):

| | This build | `main` |
|---|---|---|
| Beacon rounds kept | 1,017 (130,179 bytes) | 100,000 (11,877,790 bytes) |
| First registrations | 100,000 (2,688,895 bytes; about 27 a task) | 100,000 (8,188,895 bytes; about 82 a task) |
| A block with one beacon round (median of the last 2,000) | 0.40 ms | 0.34 ms |

- **Beacon rounds stay at `assignment_window + MAX_SEED_DELAY + 1`** whatever the history. The block cost rises by about 0.06 ms, the pruning of one round.
- **First registrations take about a third** of what they took, and still grow by one entry per distinct task (§32.7 item 2).

The default stands; the build proposes no other value.

## 33. Amendment 16: what holds a finished workflow

- **Status:** **Accepted** (2026-12-22), by the owner, as a design, as written, with the default of §33.3 item 6. Proposed 2026-12-22. Its build is recorded in §33.8 (accepted). It answers §31.8 item 13, as the owner asked on 2026-12-22, and closes a gap in Amendment 14's calibration hold (§33.2 item 1). It adds `registerSupplier`, changes `commitCalibration` and `revealCalibration` (§33.3 items 1 to 4), and changes the reveal deadline's schedule entry (§33.3 item 5).

### 33.1 Context

Amendment 14 retires a finished workflow once nothing holds it (§31.3 item 3). Two of the holds are wider than they need to be:

- **An unrevealed calibration set** holds every workflow registered after its commitment, for up to `calibration_reveal_window` (100,000 heights). The hold is needed because the commitment hides which tasks are in the set. A task's workflow must still be in the state when the set is revealed, and its sealed answer must be scorable.
- **A scheduled deadline** holds a workflow until it is due (`scheduled_until`, §31.8 item 13). A checked workflow's answer and reveal deadlines stay scheduled after its answers settle, so it retires up to about 10,000 heights after it could.

### 33.2 What was found

1. **Anyone can stop every retirement, at no cost.** `commitCalibration` needs no operator. A `supplier_id` never seen before is accepted with any key, and bound to it at its first commitment. A test against `main` (c5fea3a), on pool-mock with `calibration_reveal_window` set to 60, showed that:
   - a key that nobody registered committed a set of one task as supplier `nobody`, and the commitment was applied;
   - a workflow registered afterwards, due to retire at height 28, was still in the state at height 33, held because "an unrevealed calibration set may hold its task";
   - it retired only after the set's reveal window had passed.

   With the default window, one commitment holds every later workflow for about 28 hours. A new commitment before each one is missed keeps every workflow held, so the state holds `calibration_reveal_window` heights of workflows (ten times `workflow_retention`), and each commitment also adds a supplier and a set that stay for good (§32.7 item 1).

2. **Who runs a set's tasks is not checked.** The reveal accepts any finished workflow of a task registered after the commitment, whoever its requester is. That is why the hold must cover every workflow, and not only those the supplier's side runs.

3. **The leftover deadlines need nothing from the workflow.**
   - **The answer deadline** (`answers`) does nothing once the workflow's answers have settled: it acts only while the workflow is in `answer_pending`, which already holds its retirement.
   - **The reveal deadline** (`reveal`) always adds one to the `due` count of the requester's operator, the missed-reveal gate's denominator (§11.4 item 3), whether the workflow revealed early or not. It reads the workflow only to find that operator.

   A workflow that has not revealed has not ended, since it ends with its synthesis, which needs the reveal, or with a missed reveal. So a workflow that has ended is never one a later deadline could still act on.

### 33.3 Decision

1. **Suppliers are registered by an operator.** A new operation, `registerSupplier`, mirrors `registerRequester` (§22):
   - its body is `{network_id, operator_id, supplier_id, supplier_public_key}`, signed by the operator and by the supplier's key (proof of possession);
   - `supplier_operators` (supplier → operator) records it. A supplier is registered once, by one operator;
   - `commitCalibration` is refused with code 1 unless its supplier is registered by an operator, with the key the commitment names.

2. **A set's tasks are run by its own operator's requesters.** At the reveal, a task counts as run only by a finished workflow registered after the commitment by a requester of the supplier's operator (`requester_operators`). A task with no such workflow is refused, as a task that has not run is today. The rule that no task was registered before the commitment still reads every registration (`task_first_registered`), since any earlier run makes the task's outcome public.

3. **An open set holds only its own operator's workflows.** A finished workflow is held by an unrevealed set only when its requester's operator is the set's operator and it was registered after the set's commitment. `calibration_open` becomes a map from operator to its open sets and their commitment heights, so the hold reads one operator's entry. A workflow whose requester has no operator is never held by a set.

4. **Each operator has at most `max_open_calibration_sets` unrevealed sets** (default 1). A further `commitCalibration` from a supplier of that operator is refused with code 1 until one is revealed or missed.

5. **No schedule entry holds a workflow.**
   - The `reveal` entry carries the requester's operator, `[reveal, workflow_id, operator_id]`, read when the entry is scheduled (a checked workflow's requester always has one, §11.4 item 2). When it comes due it adds to that operator's `due` count without reading the workflow, so it acts the same whether the workflow is in the state or retired.
   - When an `answers` entry comes due, it is skipped if its workflow is not in `answer_pending`, which includes a workflow that has retired.
   - `scheduled_until` is removed from `WorkflowState`, with its hold (§31.8 item 13). `check_indexes` lets an `answers` or `reveal` entry name a retired workflow, as it lets `assignment` and `calibration` entries do (§32.8 item 9).

6. **The parameter is a consensus parameter in the genesis,** as the others (§18, §31.3 item 8, §32.3 item 5):

   | Parameter | Default | Why |
   |---|---|---|
   | `max_open_calibration_sets` | 1 | A set holds up to 10,000 tasks (`MAX_SET_SIZE`), which is enough for one operator at a time in Phase 2. A larger value lets an operator keep more of its own workflows held, and more sets in the state. |

### 33.4 Why this is safe, and what it costs

- **Calibration is unchanged for a supplier whose operator runs its tasks.** The reveal finds the same workflows, and they are held the same way until the set is revealed and scored.
- **A stall now holds only the staller.** A set holds only its own operator's workflows, so a set left unrevealed, or a chain of them, keeps only that operator's workflows in the state, at most `max_open_calibration_sets` sets at a time. It cannot be done anonymously: every set names a supplier registered by an operator.
- **Blindness is kept.** A node sees a workflow's requester, as before. Since an operator runs its ordinary work and its calibration tasks through the same requesters, the requester does not show which tasks are calibration.
- **The missed-reveal gate counts as before.** Each reveal deadline adds one to the same operator's `due` count at the same height (§33.2 item 3), whether or not the workflow has retired.
- **Checked workflows retire up to about 10,000 heights sooner:** `workflow_retention` after they end, as other workflows do.
- **What it costs.**
  - A calibration supplier needs an operator, and its tasks must be run by that operator's requesters. In the tests and the mock runs, the supplier and the requester belong to one federation, so its operator can register both.
  - An operator can have only `max_open_calibration_sets` sets open at a time.
  - `supplier_operators` adds one entry per supplier, as `requester_operators` does per requester.
- **The app hash changes value,** as `calibration_open`'s shape, the `reveal` entries and `WorkflowState` change.

### 33.5 Checks, fixed before the build

1. **The gap:** the test of §33.2 item 1 is refused with code 1 at the commitment; so is a commitment by a supplier registered with a different key.
2. **Registering a supplier:** `registerSupplier` with a bad operator signature, a bad proof of possession, an unregistered operator, or a supplier already registered is refused with code 1. A supplier id cannot be a node id.
3. **The cap:** an operator's second commitment while its first is open is refused; after the first is revealed or missed, it is accepted.
4. **Who runs the tasks:** a set whose task was run only by another operator's requester is refused at the reveal as not run; the same set, its task run by its own operator's requester, is revealed and scored as today.
5. **The narrowed hold:** an open set holds its own operator's later workflows and no other operator's; another operator's workflow retires at exactly the height it would with no set open.
6. **Deadlines:** a checked workflow whose answers settled early retires `workflow_retention` after it ended, not after its last deadline. A reveal entry that comes due after its workflow retired adds one to the operator's `due` count. The missed-reveal gate's counts over a whole run equal those on `main`.
7. **Measured:** the height at which each checked workflow of a pool-mock run retires, against `main`.
8. **The whole suite, CI's mock runs and the replays** are unchanged, apart from the hashes. Tests and runs that commit a calibration set register their supplier first; the build record lists them.

### 33.6 Considered and not chosen

- **Keeping anonymous suppliers and shortening `calibration_reveal_window`.** It shortens each hold but leaves it free and anonymous, and still covers every workflow.
- **A gate on missed set reveals,** like the missed-reveal gate (§11.4 item 3), with suppliers left anonymous. A new supplier id evades it, so it needs the operator anyway; with item 33.3.3, a staller harms only its own workflows, so the cap is enough.
- **Declaring a workflow's set at its registration,** so that only declared workflows are held. It tells the solvers which tasks are calibration, and a solver that knows a task is a test can treat it differently.
- **Recording, for each retired workflow, what a reveal needs** (a per-task summary) instead of holding it. The reveal would pass, but a sealed answer is scored from the workflow, which would be gone.
- **Removing an entry from the schedule when its workflow's answers settle** instead of letting it name a retired workflow. It changes the schedule from a map by height to one also searched by workflow, and the reveal entry must still count at its height.

### 33.7 What it does not settle

1. **Calibration sets and suppliers** still stay in the state for good (§32.7 item 1). With suppliers registered by operators and the cap of item 33.3.4, their number grows with participants and their sets, not freely. Retiring sets, with a set id carrying an expiry as workflow ids do (§31.3 item 2), is a later amendment.
2. **State sync for new validators** (§31.7 item 2) is unchanged. It needs a design of the snapshot, its verification against the state tree (§28), and what a synced node lacks: the archive (§31.3 item 7), the stored blocks, and the last extended commit that recovery needs (§16, §21). It is left until validators join a running network.

### 33.8 Build record

- **Status:** **Accepted** (2026-12-22), by the owner, as written, with the additions of items 8 and 9. Proposed 2026-12-22, with the build.

**What is built**

1. **The parameter** (`ConsensusParams`, `src/dgi/consensus.py`): `max_open_calibration_sets` 1, the default of §33.3 item 6. `check_params` requires a positive integer.
2. **`registerSupplier`** (`src/dgi/registry.py`). Its body is `{network_id, operator_id, supplier_id, supplier_public_key}`, signed by the operator (`registerSupplier`) and by the supplier's key (`registerSupplier/proof-of-possession`); `build_supplier_registration` builds it. It is refused, with code 1, with either signature invalid, an unregistered operator, a supplier id that is a node id, or a supplier already registered. It records `suppliers` (the key) and `supplier_operators` (the operator), a new collection of the state tree.
3. **`commitCalibration`** is refused, with code 1, unless its supplier is in `supplier_operators` with the key the commitment names ("is not registered by an operator", "is bound to a different key"), and while the supplier's operator has `max_open_calibration_sets` sets open. It no longer binds a supplier's key itself.
4. **`calibration_open`** is a map from operator to its open sets and their commitment heights. A set leaves it when it is revealed or missed, and an operator with no open set leaves it.
5. **The reveal** counts, for each task, only workflows registered after the commitment by a requester of the supplier's operator. A task with none is refused: "has not run for operator …". The check of earlier registrations reads `task_first_registered` and every workflow of the task, as before.
6. **The hold.** `retirement_hold` reads the open sets of the workflow's requester's operator only: "an unrevealed calibration set of its requester's operator may hold its task". A workflow whose requester has no operator is never held by a set.
7. **The schedule.** A `reveal` entry is `[reveal, workflow_id, operator_id]`; when it comes due it adds one to that operator's `due` count without reading the workflow. An `answers` entry is skipped unless its workflow is in `answer_pending`. `scheduled_until` and its hold are removed. `check_indexes` lets any schedule entry name a retired workflow, checks `calibration_open` against the sets neither revealed nor missed, by operator, and checks that every `reveal` entry names a registered operator.

**Additions and departures, for the owner to decide**

8. **`Federation.register_supplier`** (`src/dgi/config.py`) registers a supplier under the operator of the federation's requester, with that operator's key. `Federation` now keeps its operators' keys (`operator_keys`) for it.
9. **`dgi calibration commit` takes `--config`** (and `--replay`, if the run replays a recording). It builds the federation as the run will, which registers its nodes and its requester, registers the supplier under the requester's operator, then commits. Before, the commitment was the first operation of a fresh ledger; now the nodes' and the requester's registrations come first, and still no task has run. `.github/scripts/replay.sh` passes both for its sealed run.

**Tests changed.**
- The tests that commit a set register the supplier first: `test_calibration` (a helper, `supplier(fed)`, with a fixed key), `test_sealed_answers`, `test_retirement`, `test_replay_protection`. The CLI tests pass `--config`.
- `test_retirement.due` and one test of `test_history_bounds` no longer read `scheduled_until`; one expected hold reason names the operator.
- `test_state_tree`'s populated state fills `supplier_operators` and the new shape of `calibration_open`.

| Check (§33.5) | Test or run | Result |
|---|---|---|
| Item 1: §33.2 item 1's commitment refused; a commitment with a different key refused | `tests/test_holds.py::test_a_supplier_no_operator_registered_cannot_commit` | passes; before, the commitment was applied |
| Item 2: `registerSupplier`'s refusals | `::test_a_supplier_registration_is_checked_like_a_requesters` | passes |
| Item 3: a second open set refused; accepted after a reveal and after a miss; another operator's set not counted | `::test_an_operator_has_at_most_the_cap_of_open_sets` | passes |
| Item 4: a task run only by another operator's requester refused at the reveal; run by its own, revealed and scored | `::test_a_task_run_only_by_another_operators_requester_has_not_run_for_the_set`, `::test_a_task_run_by_its_own_operators_requester_is_revealed_and_scored` | passes |
| Item 5: another operator's open set holds nothing, and the workflow retires at exactly its height with no set open; its own operator's set holds it | `::test_an_open_set_holds_only_its_own_operators_later_workflows` | passes |
| Item 6: a checked workflow retires `workflow_retention` after it ended, its entries still scheduled; its reveal entry counts after it retired; every reveal deadline counted once | `::test_a_checked_workflow_retires_before_its_deadlines_and_its_reveal_entry_still_counts`, `::test_the_missed_reveal_gate_counts_every_reveal_deadline_once` | passes |
| Item 7: measured | below | |
| §33.3 item 6: the default, checked in the genesis | `::test_the_cap_is_a_genesis_parameter_with_the_designs_default` | passes |
| Item 8: the whole suite, with the CometBFT tests, `DGI_CHECK_APP_HASH` and `DGI_CHECK_REPLAY` | `pytest` | 1,183 passed, none failed or skipped |
| Item 8: CI's mock runs against `main` (45b08c6) | the same runs on `main` and on this branch | the experiment is identical; the evaluation differs only in the runtime provenance id, which the code's change moves, and the head hash. The CI CometBFT step passes. |
| Item 8: the sealed run of `replay.sh` (not in CI), on a fresh pool-mock recording of `nocheck-confirm` | `SEALED=true bash .github/scripts/replay.sh` | passes: 200 workflows labelled, 400 answers scored, all agreeing with the harness |

**Measured** (§33.5 item 7). A pool-mock run of the first 20 tasks of `math-120`, all with a real check, with the short windows of the retirement tests (`workflow_retention` 5, role deadline 30, so answer and reveal windows of 30):

| | This build | `main` |
|---|---|---|
| Heights from a workflow's end to its retirement | 5 for each | 26 to 29 (mean 28.7): until its last deadline |
| The operator's missed-reveal counts once every deadline passed | due 20, missed 0 | due 20, missed 0 |

- **A checked workflow retires `workflow_retention` after it ends,** as others do. With the default windows (a role deadline of `GRANT_TTL`, 10,000 heights, when none is set), `main` held it up to about 10,000 heights longer (§31.8 item 13).
- **The missed-reveal gate counts the same.**

The default stands; the build proposes no other value.

## 34. Amendment 17: the validator set

- **Status:** **Accepted** (2026-12-22), by the owner, as a design, as written, with the recommended answers to the three decisions of §34.8 and the defaults of §34.3 item 10. Proposed 2026-12-22. Nothing is built yet. It answers two of the owner's findings of 2026-12-22: the validator set needs an explicit design (B), and the independence of validators needs more than distinct keys (C). The third, state sync for new validators (A, §31.7 item 2), is left for Amendment 18, which needs the state this amendment defines (§34.7 item 1). The owner's three decisions are set out in §34.8.

### 34.1 Context

The intelligence work and consensus are separate roles (§3). A node registers, is activated, and is assigned roles; validators order operations and agree on the state. Until now, only the first half has been in the ledger. The validators are fixed by CometBFT's genesis file, and nothing records who runs them.

### 34.2 What was found

1. **The validator set never changes.** The validators come only from CometBFT's `genesis.json`. `InitChain` checks that CometBFT's validators are the file's (`src/dgi/cometbft/app.py`), and `FinalizeBlock` never returns a validator update. Adding, removing or re-weighting a validator takes a coordinated restart outside the protocol.
2. **Node registration does not make a validator, but nothing says so.** The registry has no notion of a validator. That separation is right, and this amendment keeps it, but the ledger does not record it.
3. **A validator is not tied to an operator.** A validator is a key and a power (`Validator`, `src/dgi/consensus.py`). Solvers have operator rules (`contributor_min_operators`, the `strict` independence setting), and so do checkers (Amendment 10); validators have none. In the local testnet and in CI, one process makes all four validator keys. Four keys can be one operator on one machine, and nothing on the ledger would show it.
4. **Forcing and recovery read the genesis's validators.** The inclusion reports of a block are checked against the genesis's validators and its total power (`verify_reports`, `candidates`), and so is a recovery certificate (`verify_certificate`, §16.2 item 3). With a set that changes, these must read the set that signed the votes, at the height they signed.
5. **The block-size rule depends on the number of validators.** The space kept for inclusion reports grows with the number of validators (`reports_bound`), and `check_params` refuses a genesis whose deadline-sensitive operations and reports cannot fit in a block (§10.6.3 item 6). A validator added later must meet the same rule.

### 34.3 Decision

1. **Validators are in the state.** A new map, `validators`, keyed by consensus public key, records for each validator its operator, its power, its status (`active`, `suspended` or `exited`) and the height of its last change. The validators of the genesis name their operators: CometBFT's `genesis.json` keeps the keys and powers, and the application's genesis state adds `validator_operators`, a list of `{public_key, operator_id, operator_public_key}` that must name every genesis validator once. `InitChain` checks both. Each operator's key is bound to it as a node registration binds one: an operator that registers a node later must use the same key.

2. **A consensus key is a key of its own.** It is never a node, operator, checker, requester or supplier key, and a key once used by a validator is never used again, by any validator. Every operation that brings in a consensus key carries a proof of possession, signed by it.

3. *(Amended by [ADR 0015](0015-validator-admission-and-terms.md) §3.1: `applyValidator`, public votes and a trial replace `proposeValidator`; a removal and a return give a reason; an operator's approval of its own power or return doesn't count; and missed blocks stay with a validator that changes its key.)* **Five operations change the set.** Each is signed by the operator it concerns, and each but the last two is applied only once approved (item 4):

   | Operation | Signed by | Approval | What it does |
   |---|---|---|---|
   | `proposeValidator` | the operator, and the new key (proof of possession) | yes | admits a validator with a power |
   | `proposeValidatorPower` | any active validator's operator | yes | changes a validator's power |
   | `proposeValidatorRemoval` | any active validator's operator | yes | removes a validator (`exited`), or brings a suspended one back (`active`) |
   | `rotateValidatorKey` | the validator's operator, and the new key | no | replaces the key; the power moves to the new key in one update |
   | `exitValidator` | the validator's operator | no | the validator leaves (`exited`) |

   A registered AI node, activated or not, is never a validator by that fact, and a validator needs no node. One operator may run both (owner's decision 3, §34.8).

4. **Approval: more than two thirds of the current power** (owner's decision 1). An approval is an operation, `approveValidatorChange`, signed by an active validator's consensus key over the proposal's id, as recovery votes are (§16.2 item 3). A proposal is applied at the end of the block in which its approvals pass two thirds of the total power of the active validators at that height. It expires, unapplied, `validator_proposal_window` heights after it was made. A validator approves at most once per proposal. Only one proposal per validator key is open at a time.

5. **The rules checked on every change.** A change that would break one is refused at its proposal, and again when it would be applied (the set may have changed in between):
   - **No operator holds more than `max_operator_power_permille` of the total power** (250, a quarter; owner's decision 2), nor does any declared affiliation group (item 6).
   - **At least `min_validator_operators` distinct operators** (4) have active validators.
   - **A block changes at most a third of the total power,** so a light client that skips heights stays sound. A larger change takes several proposals over several blocks.
   - **The block-size rule of §10.6.3 item 6 holds** for the new number of validators (§34.2 item 5).

   An exit is always accepted, since no one can be made to validate. If it leaves an operator above the cap, nothing is reduced by itself, but no change that raises that operator's share is accepted, and the report of item 9 flags it. If it leaves fewer than `min_validator_operators` operators, the report flags it too.

6. **Affiliations are declared.** An operator may declare, with a signed operation, `declareAffiliation`, the group it belongs to: operators under common control, ownership or infrastructure. Any active validator's operator may also propose that two operators be in one group, and the proposal is applied with the approval of item 4. The cap of item 5 applies to each group. A declaration is a claim, not a proof (§34.4). *(Amended by [ADR 0014](0014-operator-dependencies.md) §3.1: a group means common control only, a member signs when another joins, nobody leaves by its own word, and `min_validator_operators` counts groups.)*

7. **When a change takes effect.** CometBFT applies a validator update returned at height H from height H + 2. The state records each change with the height it takes effect, and keeps the sets of the last heights that forcing and recovery may still read: the set that signed a block's precommits, which the next block's inclusion reports carry (§34.2 item 4), and, for a recovery, the set at the stop point. `verify_reports`, `candidates` and `verify_certificate` read the set at the height the votes were cast, not the genesis's.

8. **Misbehaviour suspends a validator.** CometBFT passes evidence of double signing to `FinalizeBlock`. A validator with evidence against it is suspended in that block: its power goes to 0 (an update), and it stays in `validators` as `suspended`. Only an approved `proposeValidatorRemoval` brings it back, or removes it. Missed blocks are counted per validator from `decided_last_commit` (`validator_missed`), but they suspend no one in this amendment: the counts are measured first (§34.7 item 3).

9. **A diversity report, off the ledger.** `dgi validators` reports, for the current set:
   - each operator's and each affiliation group's share of the power, against the cap;
   - what the operators declared about where they run (`declareAffiliation` also carries an optional region and hosting provider; since [ADR 0014](0014-operator-dependencies.md) §3.2 item 7, a list of dependencies by kind);
   - what a node sees of its peers: from CometBFT's peer list, the network prefix of each validator's address.

   It flags any operator, group, declared provider or observed network prefix holding more than the cap. It is evidence, not proof, and is not consensus (§34.4).

10. **Parameters, in the genesis** (as §18, §31.3 item 8, §32.3 item 5 and §33.3 item 6):

   | Parameter | Default | Why |
   |---|---|---|
   | `max_operator_power_permille` | 250 | Owner's decision 2. Below a third, so no one operator, or declared group, can stop the chain or keep an operation out; with four equal operators, each is at the cap. |
   | `min_validator_operators` | 4 | The smallest set in which one operator at the cap is under a third. |
   | `validator_proposal_window` | 10,000 | About as long as a role grant (`GRANT_TTL`): long enough for operators to approve by hand. |

### 34.4 What it proves, and what it does not

- **Proved by the ledger:** who admitted each validator, with what power, and when; that every validator key is held by the operator that brought it; that no change was applied without more than two thirds of the power; that no declared operator or group was let past the cap by a change.
- **Not proved:** that two operators are independent. A person can register two operators, with two keys, and declare no affiliation. The cap then counts them as two. Distinct keys show distinct keys, nothing more.
- **Evidence, not proof:** the declared region and provider, and the observed network prefixes, of item 9. Both can be wrong, by mistake or on purpose, and a validator behind a proxy hides its prefix.
- **Trusted hardware does not help here.** Remote attestation shows what code runs, not who runs it.
- **What would prove more** is accountability outside the protocol: operators who are known legal entities under an agreement, or who stand to lose a stake. That is the owner's governance decision, not a protocol rule (§34.7 item 2). Until then, admission by more than two thirds of the power is the check: the validators admitting a new operator are the ones who answer for having done so.

### 34.5 Checks, fixed before the build

1. **The genesis:** a genesis whose `validator_operators` misses a validator, names one twice, or gives one operator two keys is refused at `InitChain`; a node registration whose operator key differs from the genesis's is refused.
2. **Admission:** a proposal with a bad proof of possession, a key used before, or a key that is a node, operator, checker, requester or supplier key is refused. One approved by two thirds of the power or less is not applied, and expires after the window; one approved by more is applied in that block, and CometBFT's validator set includes it from two heights later. A node registered and activated is not a validator.
3. **The rules of item 5:** an admission or power change that puts an operator, or a declared group, above the cap is refused; so is one that leaves fewer than the minimum of operators, one that changes more than a third of the power in a block, and one that breaks the block-size rule. An exit that leaves an operator above the cap is accepted and flagged.
4. **Power and removal:** both applied only when approved, from two heights after.
5. **Rotation:** the new key validates from two heights after; the old key's precommits are refused from then on; the old key can never be used again.
6. **Forcing and recovery across a change:** inclusion reports of a block signed by the set before a change, and forced in the block where the new set takes effect, are checked against the set that signed them; a recovery certificate is checked against the set at its stop point.
7. **Misbehaviour:** a double sign, from CometBFT's test tool or a validator patched to sign twice (as the round attack's patched binary does, §20), suspends the validator in the block that carries the evidence.
8. **Four validators on four operators** run the CometBFT tests as before, a fifth is admitted, then one exits, with the workflows running throughout.
9. **The report** flags an operator above the cap, and a declared provider or a network prefix holding more than the cap.
10. **The whole suite, CI's mock runs and the replays** are unchanged, apart from the hashes. Tests that start CometBFT name an operator for each validator.

### 34.6 Considered and not chosen

- **Approvers listed in the genesis** (owner's decision 1, option 1). Simplest, but it puts the set in a few hands for good, and changing the approvers would need another rule.
- **Staking** (option 3). Open entry with a cost to misbehave, but it needs a token, slashing and its economics: a much larger project, and a governance decision first (§34.7 item 2).
- **Validators from activated nodes.** It ties consensus to the intelligence work, which §3 separates, and lets anyone who registers an AI node into consensus.
- **Approval by operators' keys, not consensus keys.** It counts operators, not power, while every other check of the chain counts power; and an operator may hold several validators.
- **Suspension for missed blocks now.** Without measured rates, a threshold could suspend honest validators on a slow network and stop the chain.

### 34.7 What it does not settle

1. **State sync for new validators** (the owner's finding A; §31.7 item 2): Amendment 18. Its snapshot must carry this amendment's state, and a validator admitted here will need it to join without replaying the chain.
2. **Accountability outside the protocol:** legal entities, agreements, or a stake. It is the owner's governance decision; the protocol records operators and their claims.
3. **Liveness penalties:** once `validator_missed` is measured on a real network, a rule for suspending a validator that does not sign.
4. **Changes of the consensus parameters** themselves, which still only the genesis sets.

### 34.8 The owner's decisions

The owner took the recommended answer to each, on 2026-12-22.


1. **Who approves a change of the set.** Recommended: **more than two thirds of the current power** (item 4). The alternatives are approvers listed in the genesis, and staking (§34.6).
2. **The cap on one operator's power.** Recommended: **a quarter** (`max_operator_power_permille` 250). Any value below a third keeps one operator from stopping the chain; a lower one needs more operators to start (`min_validator_operators`).
3. **Whether one operator may run both validators and AI nodes.** Recommended: **yes**. Forced inclusion (§10.6) already keeps validators holding less than a third of the power from keeping a role's deadline-sensitive operation out of the ledger, and the cap keeps every operator below a third, so running both does not let one operator censor the intelligence work that way. Forbidding it would also need the independence §34.4 says the ledger cannot prove.

### 34.9 Build record

- **Status:** **Accepted** (2026-12-22), by the owner, as written, with the additions and departures of items 13 to 21 and item 22 left open. Proposed 2026-12-22, with the build.

**What is built**

1. **The parameters** (`ConsensusParams`, `src/dgi/consensus.py`): `max_operator_power_permille` 250, `min_validator_operators` 4, `validator_proposal_window` 10,000, the defaults of §34.3 item 10. `check_params` requires positive integers, and a cap below a third.
2. **The genesis.** `Genesis.validator_operators` lists `(validator key as hex, operator_id, operator public key)`. When it is given it must name every validator once, and give each operator one key; `genesis_hash` covers it. CometBFT's `genesis.json` carries it as `app_state.dgi.validator_operators`, a list of `{public_key, operator_id, operator_public_key}`; the adapter refuses to start on a list that breaks those rules (`load_genesis`, before `InitChain`). The state machine records each genesis validator, in effect from height 1, and binds each operator's key as a node registration binds one.
3. **The state** (`src/dgi/validators.py`, mixed into `StateMachine`). Three new collections of the state tree: `validators` (consensus key → operator, status, power history, last change, address, missed blocks), `validator_proposals` (open proposals, with their approvals) and `validator_affiliations` (operator → group, version, region, provider, CometBFT node id).
4. **The operations**, each with its builder: `proposeValidator`, `proposeValidatorPower`, `proposeValidatorRemoval` (`remove` or `reinstate`), `rotateValidatorKey`, `exitValidator` (§34.3 item 3); `approveValidatorChange` (item 4); `declareAffiliation`, and `proposeAffiliation` for the approved grouping of item 6. A new consensus key comes with a proof of possession, signed by it (`<operation>/proof-of-possession`), and is refused if any validator or open proposal has used it, or if it is a node, operator, checker, requester or supplier key. Those registrations in turn refuse a key that is a validator's.
5. **Approval.** An approval is signed by an active validator's consensus key over the proposal id. At the end of each block, after the block's operations, every open proposal whose approvers hold more than two thirds of the active power at that height is applied, in proposal-id order, if it still meets the rules; one that no longer does is dropped. A proposal expires at its `valid_until`, through a schedule entry that names no workflow.
6. **The rules** (§34.3 item 5) are checked at the proposal and again when it is applied: an operator's and a group's share against the cap; the number of operators against the minimum; the power moved in one block against a third of the set's power at the block's start; and `check_params` for the new number of validators. An exit is never refused by them.
7. **Changes take effect two heights later.** A change applied at height h writes `[h + 2, power]` into the validator's power history, and `FinalizeBlock` returns it to CometBFT as a `ValidatorUpdate`. `StateMachine.validator_set(height)` reads the set at any height still needed; the history keeps the entry in effect at h and later ones.
8. **Forcing and recovery read the set that signed** (§34.3 item 7). `verify_reports`, `verify_certificate` and `verify_extended_commit` take the set as an argument, the genesis's by default. `Application.forced` passes the set at the height of the votes for reports, and at the stop point for a recovery certificate; `candidates` counts against that set's power.
9. **Misbehaviour and missed blocks** (§34.3 item 8). The adapter passes `FinalizeBlock`'s `DUPLICATE_VOTE` evidence and the signers of `decided_last_commit` to the state machine, with the block, which stores them, so a replay applies them again. At the end of the block, a validator with evidence is suspended: its power goes to 0 and is remembered, for a `reinstate` proposal. A validator in the set of the previous height that did not sign has `missed` raised by one; nothing more follows (§34.7 item 3).
10. **The report** (§34.3 item 9). `validator_report` gives each validator, the shares by operator, group, declared provider and region, and flags every share above the cap and a number of operators below the minimum. The adapter answers it at the ABCI query path `/validators`. `dgi validators --rpc URL` prints it, adds the share behind each network prefix (a /24, or a /48), from the peers the node sees in `net_info` and the CometBFT node ids operators declared, and exits 1 if anything is flagged.
11. **The CometBFT client's follower** (`src/dgi/cometbft/orderer.py`) reads the last commit's signers and the duplicate-vote evidence from each block, as `FinalizeBlock` gives them to the validators, so it reaches the same app hash.
12. **The harnesses.** The CometBFT testnet (`src/dgi/cometbft/net.py`) names an operator for each validator (`validator-operator-<i>`), and can start nodes that are not validators at the genesis (`extra`), and a second copy of a validator (`twin`). The simulated network takes `operators=True`, reads each validator's power at each height from the state, and a validator with no power at a height does not vote.

**Additions and departures, for the owner to decide**

13. **A genesis that names no validator operators keeps its set fixed,** as before this amendment, and refuses every operation of item 4: "its validator set is fixed". The in-process tests and the single-validator orderer use this. Every CometBFT network the harness starts names them.
14. **The genesis is not held to the cap or the minimum.** A one-validator chain, or one with fewer than four operators, still starts; the report flags it, and no change that makes it worse is accepted.
15. **Only a change that makes a breach worse is refused.** §34.3 item 5 says so for a share an exit left above the cap; the build does the same for a share a declaration put above it, and for a number of operators below the minimum. A change that lowers a share above the cap, though not below it, is accepted.
16. **The power moved in a block is counted by operator, net.** A rotation moves power within one operator and counts nothing; an admission of 10 counts 10.
17. **One open proposal per proposing operator,** as well as one per subject (§34.3 item 4 asks only the second). It bounds what one operator can open. *(One per subject was dropped by ADR 0012 §3.1 item 1: it let one validator keep the others from proposing. One per proposing operator is one per owner since ADR 0019 §18.)*
18. **Proposals carry their replay protection.** A proposal names `valid_until`, at most `validator_proposal_window` ahead, and, for a change to an existing validator, the height of its last change; an affiliation names its next version. Each operation's one-time key is in `ONE_TIME_KEYS`, and every applied operation is replayed under `DGI_CHECK_REPLAY`.
19. **`declareAffiliation` carries an optional CometBFT node id** (`p2p_id`), so the report can map the peers a node sees to validators. Region and provider are free text of at most 200 characters.
20. **Checking that a new consensus key is no other kind of key reads every registered key.** That is linear in nodes, checkers, operators, requesters and suppliers, which Amendment 12 avoids for operations. The operations are rare and signed by a registered operator, who has one open proposal at a time; an index of keys would remove the scan.
21. **Only `DUPLICATE_VOTE` evidence suspends.** CometBFT's `LIGHT_CLIENT_ATTACK` evidence is ignored for now.
22. **A recovery whose stop point changed the set.** At a restart, `InitChain` answers with the set at H + 1 from the state when it differs from the genesis file's *(since §45, the set at H + 2)*. A change applied in block H itself, due at H + 2, is not returned to CometBFT again after the restart: it stays in the state and not in CometBFT's set. The build did not handle that case. *(§45 fixes it.)*

**Tests changed.**
- `test_state_tree`'s populated state fills the three new collections.
- The CometBFT harness writes `validator_operators` into every test network's genesis.

| Check (§34.5) | Test or run | Result |
|---|---|---|
| 1: `validator_operators` missing a validator, naming one twice, two keys for an operator | `tests/test_validators.py::test_the_genesis_names_every_validator_once_and_each_operator_with_one_key`, `::test_a_genesis_file_missing_a_validators_operator_does_not_start` | passes |
| 1: a node registration with another key for a genesis operator | `::test_a_node_registration_with_another_key_for_a_validators_operator_is_refused` | passes |
| 2: proof of possession, a used key, a node or operator key | `::test_an_admission_needs_a_proof_of_possession_and_a_key_never_used_for_anything`, `::test_a_key_proposed_as_a_validator_is_never_registered_as_another_kind_of_key` | passes |
| 2: two thirds or less is not applied and expires; more is applied, in the set two heights later | `::test_an_admission_approved_by_two_thirds_or_less_is_not_applied_and_expires`, `::test_an_admission_approved_by_more_than_two_thirds_takes_effect_two_heights_later`; on CometBFT, `tests/test_cometbft_validators.py::test_a_fifth_validator_is_admitted_then_one_exits_with_a_workflow_running` | passes: CometBFT's set at h + 1 is the genesis's, at h + 2 it has the fifth validator, which then signs commits |
| 2: a node registered and activated is not a validator | `::test_a_node_registered_and_activated_is_not_a_validator` | passes |
| 3: the cap for an operator and a group, the minimum, a third per block, the block-size rule | `::test_a_power_change_above_the_cap_is_refused`, `::test_an_admission_putting_a_declared_group_above_the_cap_is_refused`, `::test_a_removal_leaving_fewer_than_the_minimum_of_operators_is_refused`, `::test_a_change_of_more_than_a_third_of_the_power_in_a_block_is_refused`, `::test_an_admission_that_breaks_the_block_size_rule_is_refused` | passes |
| 3: an exit that breaks the rules is accepted and flagged; then only changes that raise a share are refused | `::test_an_exit_is_accepted_though_it_breaks_the_rules_and_the_report_flags_it`, `::test_after_an_exit_leaves_shares_above_the_cap_only_changes_that_raise_them_are_refused` | passes |
| 4: power and removal, only when approved, from two heights after | `::test_power_changes_and_removals_take_effect_two_heights_after_approval` | passes |
| 5: rotation: the new key from two heights after, the old one's precommits refused, never used again | `::test_a_rotated_key_validates_from_two_heights_later_and_the_old_one_never_again` | passes |
| 6: reports signed by the set before a change, forced where the new set takes effect | `tests/test_forced_inclusion.py::test_reports_are_checked_against_the_set_that_signed_them_across_an_exit` | passes: the leaving validator's report counts at h + 2, where it has no power, and the same reports checked against the set at h + 2 are refused |
| 6: a recovery certificate against the set at its stop point | `::test_a_recovery_certificate_is_checked_against_the_set_at_its_stop_point` | passes, on the function the application calls; not run as a whole recovery across a change (item 22) |
| 7: a double sign suspends the validator in the block with the evidence | `tests/test_cometbft_validators.py::test_a_double_sign_suspends_the_validator_in_the_block_that_carries_the_evidence`; in the state machine, `tests/test_validators.py::test_double_sign_evidence_suspends_the_validator_and_missed_blocks_are_counted` | passes: a second copy of validator 3 (the same key, another node) proposes its turns too; CometBFT commits the duplicate-vote evidence, and the validator is suspended in that block and leaves CometBFT's set two heights later |
| 8: four validators on four operators, a fifth admitted, one exits, a workflow running | `tests/test_cometbft_validators.py::test_a_fifth_validator_is_admitted_then_one_exits_with_a_workflow_running` | passes: checkpoints of all three roles are committed before, between and after the changes, and the five nodes agree on the app hash |
| 9: the report flags an operator above the cap, a provider and a network prefix | `tests/test_validators.py::test_the_report_flags_a_provider_and_a_network_prefix_above_the_cap`, `::test_an_exit_is_accepted_though_it_breaks_the_rules_and_the_report_flags_it`; `dgi validators` against a running node in check 8's test | passes |
| 10: tests that start CometBFT name an operator for each validator | the harness (item 12) | every CometBFT test runs with `validator_operators` |
| 10: the whole suite, with the CometBFT tests, `DGI_CHECK_APP_HASH` and `DGI_CHECK_REPLAY` | `pytest` | 1,207 passed, none failed or skipped |
| 10: CI's mock runs against `main` (9dd9599) | the same runs on `main` and on this branch | the experiment is identical; the evaluation differs only in hashes: the runtime provenance id, which the code's change moves, and the head hash. The CI CometBFT step, with this amendment's tests added to it, passes. |

The replays of `.github/scripts/replay.sh` were not run again: this build changes no operation they use, and CI's mock runs pass.

**What the first suite run found.** The CometBFT client's follower diverged from the validators at height 2: it did not pass the last commit's signers, so its missed-block counts differed (item 11 fixes it). A genesis error in `load_genesis` is raised as `GenesisError`, as before; the build had briefly wrapped it.

## 35. Amendment 18: state sync

- **Status:** **Accepted** (2026-12-22), by the owner, as a design, as written, with the recommended answers to the four decisions of §35.8. Proposed 2026-12-22. Its build is recorded in §35.9 (accepted), with a hardening addendum (accepted), its item 26 included. It answers the owner's finding A of 2026-12-22: state synchronization is not implemented (§31.7 item 2, §34.7 item 1). A validator admitted under Amendment 17 must today replay every block from the genesis before it can vote. The owner's decisions are set out in §35.8.

### 35.1 Context

CometBFT can bring a new node to a recent height without replaying the chain: it finds snapshots that other nodes offer, verifies a recent header with its light client, and hands the snapshot to the application in chunks through four ABCI calls (`ListSnapshots`, `OfferSnapshot`, `LoadSnapshotChunk`, `ApplySnapshotChunk`). The application must make the snapshots, and must refuse any snapshot that does not restore the state the header commits to. Amendments 14 to 16 bounded the state; Amendment 11's tree commits to all of it. Both make snapshots practical now.

### 35.2 What was found

1. **The four snapshot calls answer nothing.** `ListSnapshots` returns no snapshot, and the other three return empty responses (`src/dgi/cometbft/app.py`). A node started with state sync on would find no snapshot to restore.
2. **A node rebuilds its state only from the genesis.** `Application.load` replays every committed block of the application's store, and `BlockStore` holds blocks from height 1 with no gaps (`src/dgi/orderer.py`). Nothing can start from a state at a later height.
3. **The app hash does not cover the last block's hash.** The app hash seals the chain head, the tree's root and the scalar fields (`StateHasher`). The application also keeps the hash of the last block it committed: the next block's parent check uses it, and so does the check of the next block's inclusion reports, whose extensions name the block they were cast for (`verify_reports`). A node restored from a snapshot would have to take that hash from whoever sent the snapshot, unchecked. A wrong one makes it refuse the reports of honest proposals, so it computes a different state and stops.
4. **Two things a node holds are not state.** The archive of retired workflows (`StateMachine.archive`, Amendment 14) and the Phase 1 log (`StateMachine.entries`, and the view file derived from it, §3.5) are rebuilt only by replaying blocks. The app hash does not commit to them, so a snapshot cannot carry them verifiably.
5. **The state is small.** On a pool-mock run of 40 tasks of `math-120` (measured for this design), the state tree held 532 leaves and 1.07 MB while the 40 workflows were in the state, almost all of it the workflows (about 21 KB each) and their checkpoints. The largest of the tree's 256 level-one subtrees held 44 KB, and serializing every leaf took 16 ms. Once the workflows had retired, the state was 143 KB. So the size of a snapshot follows the number of workflows in the state, not the length of the chain.
6. **Amendment 17's state is enough for the first blocks after a snapshot.** The validators' power history keeps the set at every height a block may still check votes against. A node restored at height H can check the reports of block H + 1 against the set at H.

### 35.3 Decision

1. **A snapshot is the state tree at a height.** Every `snapshot_interval` heights (a local setting, default 1,000), each node that offers snapshots writes one from its committed state at `Commit`, in its application's directory, and keeps the last `snapshot_keep_recent` (default 2). These are local settings, not consensus parameters: a node may offer none. The format is numbered; this amendment defines format 1.

2. **What a snapshot holds** (owner's decision 1). Its metadata holds the format, the chain id, the genesis hash, the height, the chain head, the scalar fields, the 256 level-one digests of the tree, and the number of chunks each level-one subtree takes. Chunk i holds the leaves of level-one subtree i (`[path, key, value]`, the value as canonical JSON), sorted by leaf id. A subtree larger than 8 MB is split into several chunks at bucket boundaries; a subtree with no leaves still takes one empty chunk. CometBFT v0.40.1 carries a chunk in a message of at most 16 MB, and a snapshot's metadata in one of at most 4 MB (`statesync/messages.go`): 8 MB leaves room, and the metadata is about 17 KB. The snapshot's hash, which CometBFT compares between peers, is the hash of the metadata.

3. **Refused before anything is restored.** `OfferSnapshot` rejects a snapshot whose format is not 1, whose chain id or genesis hash is not this chain's, whose metadata exceeds a fixed size, or whose metadata does not seal to the app hash CometBFT's light client verified: the chain head, the root of the 256 level-one digests and the scalars must hash to that app hash.

4. **Each chunk is checked as it arrives.** `ApplySnapshotChunk` rejects a chunk whose leaves are malformed, unsorted, repeated, or outside its subtree's buckets. When the last chunk of a subtree arrives, the application recomputes that subtree's level-one digest from its leaves; if it differs from the metadata's, it asks CometBFT to fetch that subtree's chunks again and to reject the peer that sent them. A wrong leaf is therefore found at its own subtree, not only at the end.

5. **The last block's hash enters the app hash** (owner's decision 2). The app hash after a block also seals the hash of that block, as the engine gives it (CometBFT's header hash; in process, the block's own hash). A snapshot then carries a last block hash that the light client's header vouches for, and §35.2 item 3 is closed. Every app hash changes once.

6. **Restoring.** Once every chunk is checked, the application builds the registry state from the leaves, the inverse of how the tree lists them, and recomputes the full app hash, which must equal the trusted one. `check_indexes` must pass. The state machine takes its parameters and checker operators from the genesis, and its validators from the restored state, not from the genesis. If any of this fails, the whole snapshot is rejected, and CometBFT tries another.

7. **A restored node keeps the snapshot as its base.** Its application store starts at H + 1 and records H as its base height. On a restart, the node loads the base snapshot and replays the blocks after it, as it now replays from the genesis. CometBFT then block-syncs from H + 1, extended commits included, so a validator restored at H can propose with inclusion reports once it is caught up.

8. **What a restored node does not hold** (owner's decision 3). It holds no workflow retired before H and no Phase 1 log entry before H. A query for one says it is before the node's base height. Its view file starts at H, its first entry linked to the chain head at H, and `dgi verify-ledger` checks from the base. A node that must serve the whole history replays from the genesis, which remains the default.

9. **Off by default.** State sync is turned on in a node's CometBFT configuration, with the light client's trust height and hash and its RPC servers. The test harness can start a node that way, trusting a header from a running node.

### 35.4 What it proves, and what it does not

- **Proved:** the restored state is exactly the state the validators committed at H. Its metadata seals to the app hash in header H + 1, which validators with more than two thirds of the power at H + 1 signed, and every leaf is checked against that hash before the node runs a block.
- **Assumed:** the light client's root. A node that state-syncs trusts the header hash it was given and the validators of the trust period, as every light client does; a node that replays from the genesis trusts only the genesis. Amendment 17's rule of at most a third of the power changed per block keeps the light client's skipping verification sound.
- **Not proved:** anything before H. A restored node cannot show, by itself, that the history before H was valid; it relies on the validators that committed H.
- **Not guaranteed:** that a snapshot is available. Nodes offer them by local choice.

### 35.5 Checks, fixed before the build

1. **Round trip:** for states taken at many heights of the suite's runs, a state restored from a snapshot has the same app hash. Then, fed the same blocks, the restored node and a node that replayed from the genesis give the same results and app hashes for every block.
2. **Refusals:** a snapshot whose metadata does not seal to the trusted app hash, or names another chain, genesis or format, is rejected at `OfferSnapshot`. A chunk with one leaf changed, added, removed, out of order or in the wrong subtree is rejected, its subtree fetched again, and the peer rejected. Oversized metadata or chunks are refused before they are parsed.
3. **The last block's hash:** a snapshot that is right but for the block hash is rejected. A restored node checks block H + 1's inclusion reports against the right hash.
4. **On CometBFT:** a fifth node joins by state sync while four validators run a workflow. It holds no block before H, catches up by block sync, and agrees on the app hash. It is then admitted as a validator (Amendment 17), proposes with inclusion reports, and forces an operation the others leave out.
5. **Restarts:** a restored node, stopped at each crash point of §10.8 item 3, restarts from its base snapshot and its blocks with the same state.
6. **Recovery:** a recovery (Amendments 5 and 7) on a network with a restored validator succeeds.
7. **What it does not hold:** a query for a workflow retired before H, and `dgi verify-ledger`, say what is before the base height. The view file starts at H.
8. **Measured:** snapshot size and the time to write one at `Commit` on a pool-mock run, against the default interval.
9. **The whole suite, CI's mock runs and the replays** are unchanged, apart from the app hashes (item 5).

### 35.6 Considered and not chosen

- **Fixed-size chunks with a hash list in the metadata** (owner's decision 1, option 2). Simpler to cut, but it adds a commitment beside the app hash that the application would have to trust until the last chunk.
- **Trusting the last block's hash from the snapshot's sender** (decision 2, option 2). A wrong one stops the node (§35.2 item 3), and nothing on the node could tell why.
- **Carrying the archive in the snapshot.** The app hash does not commit to it, so a node could not check it. Committing to it would put retired workflows back into the state, against Amendment 14.
- **A snapshot at every height.** Its cost is the size of the state at every block, for no gain: CometBFT block-syncs from any recent snapshot.
- **Writing the snapshot in the background.** The state lives in memory and changes at the next block; a background copy would need copy-on-write that the measured cost (§35.2 item 5) does not justify yet.

### 35.7 What it does not settle

1. **Pruning.** A node restored from a snapshot needs no block before its base. Pruning the stores of a node that replayed, and how long blocks must be kept for others to block-sync, is a separate decision.
2. **Serving history.** How nodes that hold the archive and the Phase 1 log from the genesis offer them to others, off the ledger.
3. **A state larger than memory.** Snapshots are written from the state in memory, as the state machine runs.
4. **Operating the light client:** where operators get a trusted header, and the trust period.
5. **Amendment 17's open case** (§34.9 item 22), a recovery whose stop point changed the set, is unchanged.

### 35.8 The owner's decisions

The owner took the recommended answer to each, on 2026-12-22.

1. **How a snapshot is cut.** Recommended: **by the tree's level-one subtrees** (item 2), so each chunk is checked against the app hash as it arrives. The alternative is fixed-size chunks with a hash list in the metadata (§35.6).
2. **The last block's hash.** Recommended: **seal it into the app hash** (item 5). It changes every app hash once. The alternative is to trust the snapshot's sender for it (§35.6).
3. **History before the snapshot.** Recommended: **a restored node does not hold it** (item 8), and says so; nodes that need it replay from the genesis. The alternatives are serving the archive off the ledger, which the app hash cannot vouch for, or requiring validators to replay.
4. **When snapshots are taken.** Recommended: **every 1,000 heights, keeping 2**, as local settings, not consensus parameters (item 1).

### 35.9 Build record

- **Status:** **Accepted** (2026-12-22), by the owner, as written, with the additions and departures of items 7 to 16. Proposed 2026-12-22, with the build.

**What is built**

1. **The last block's hash is in the app hash** (§35.3 item 5). `StateHasher.seal` hashes the block hash, the chain head, the tree's root and the scalar fields; `app_hash` and `full` take the hash of the block just applied, CometBFT's header hash on CometBFT and the block's own hash in process. Every app hash changed once.
2. **The snapshot format** (`src/dgi/snapshot.py`, format 1). `make_snapshot` lists the state's leaves by level-one subtree and bucket, sorted by leaf id, as canonical JSON; a subtree above 8 MB is cut at bucket boundaries. The metadata holds the format, chain id, genesis hash, height, block hash, chain head, scalar fields, the 256 level-one digests and each subtree's number of chunks; the snapshot's hash is the sha256 of the metadata. `parse_metadata` refuses metadata above 1 MB, metadata that is not canonical JSON, has other fields, names another format, chain, genesis or height, or gives a subtree 0 or more than 64 chunks. `Restorer` checks chunks in order: a chunk above 15 MB, or not canonical JSON, or a leaf that is malformed, outside its subtree, out of order or repeated, is wrong; at a subtree's last chunk its level-one digest is recomputed and compared. `restore_state` decodes each value to the type its field declares, dataclasses and sets included.
3. **The application** (`src/dgi/orderer.py`). `take_snapshot` writes the committed state into a `SnapshotStore` at `Commit`, every `snapshot_interval` heights, keeping the last `snapshot_keep` (defaults 1,000 and 2; local settings, given to the CometBFT adapter as `--snapshot-interval` and `--snapshot-keep`). `offer_snapshot` accepts only into an application that holds nothing, and only metadata that seals to the trusted app hash. `apply_snapshot_chunk` answers accept, retry (the wrong subtree's chunks to fetch again, and their senders to reject) or reject (the whole snapshot). After the last chunk, `_install` builds a state machine on the restored state (`StateMachine.restore`), checks its incremental and full app hash against the metadata's, runs `check_indexes`, and only then makes it the application's state. The snapshot is written as the base of the application's store.
4. **The base** (`BlockStore`). The store keeps a restored snapshot in a table `base`; its blocks then start at the snapshot's height + 1. `Application.load` restores the base, checked chunk by chunk as when it arrived, then replays the blocks after it. A damaged base stops the restart.
5. **The CometBFT adapter** (`src/dgi/cometbft/app.py`) answers `ListSnapshots` and `LoadSnapshotChunk` from the snapshot store, outside the application's lock, and `OfferSnapshot` and `ApplySnapshotChunk` through the application, with `REJECT_FORMAT`, `REJECT`, `RETRY` with `refetch_chunks` and `reject_senders`, and `REJECT_SNAPSHOT`. It logs each offer and the restore. The `/workflow` query of a workflow the node does not hold names its base height when it has one.
6. **The harnesses.** The CometBFT testnet passes the snapshot settings to every application and can configure a node to join by state sync (`state_sync`: two RPC servers, a trusted height and its header hash). The simulated network can replace a validator by one restored from another's snapshot (`state_sync`): its stores are emptied, its application restores through `offer_snapshot` and `apply_snapshot_chunk`, and its engine store starts at the snapshot's height, as CometBFT's does.

**Additions and departures, for the owner to decide**

7. **Limits.** At most 64 chunks per subtree, 15 MB per chunk and 1 MB of metadata. A state that does not fit is not offered, and the node goes on. 64 chunks of 8 MB per subtree allow a state of about 128 GB.
8. **Every sender of a wrong subtree is rejected.** When a subtree spans several chunks, the application cannot tell which chunk was wrong, so it rejects the senders of all of them. Every state measured fits one chunk per subtree, where only the sender of the wrong chunk is rejected.
9. **The genesis hash a snapshot names is the chain's own genesis, without recoveries** (`genesis.restart(0)`). A node under a restart configuration offers and accepts the chain's snapshots.
10. **A restored state is checked whole.** Besides the app hash, `check_indexes` must pass; a snapshot whose leaves hash right but break an index is refused at its last chunk.
11. **Snapshots are written at `Commit`, under the application's lock.** On the measured states this takes milliseconds (item 18), so writing in the background (§35.6) is not needed.
12. **Catch-up after a restore on CometBFT v0.40.1 is slow at 300 ms blocks.** Block sync starts from the peer heights it heard before the restore, and has no extended commit for height H. It applies a few blocks and hands over to consensus catch-up early, while the chain is still well ahead. At the harness's 300 ms blocks, catch-up barely outpaced the chain: 193 s. At 1 s blocks it took 14 s. The CometBFT test runs at 1 s blocks. This is the node software's behaviour, for §35.7 item 4.
13. **A snapshot must outlive its restore.** With 300 ms blocks, an interval of 10 and 2 kept, the validators dropped the snapshot while the new node was still fetching it, and the restore stalled. The test keeps 10. At the defaults, 1,000 heights and 2 kept, a snapshot lasts at least 1,000 blocks.

**What §35.5 asked, and what was done instead**

14. **Restarts (item 5).** §10.8 item 3's six crash points are those of the in-process orderer, whose engine store is its own. A restored application has three of its own: during the block, during the store write, and after it. Each is tested in process. A restart on CometBFT, a kill and a start, is tested once.
15. **Recovery (item 6)** is tested on the simulated network, not on CometBFT. A validator restored there signs the recovery vote, and the chain resumes under the certificate.
16. **What a restored node does not hold (item 7).** On CometBFT the application keeps no Phase 1 view file, and `dgi verify-ledger` reads a local registry's directory, which is never restored from a snapshot. Neither part applies. What is tested: a restored state machine holds no archive and no log, and the `/workflow` query names the base height.

**Tests.**

| Check (§35.5) | Test or run | Result |
|---|---|---|
| 1: round trip, same types | `tests/test_state_sync.py::test_a_snapshot_restores_the_same_state_with_the_same_types_at_every_height` (all 51 heights of a three-workflow run), `::test_every_collection_round_trips_with_its_types`, `::test_a_large_subtree_is_cut_at_bucket_boundaries` | passes |
| 1: the same blocks give the same results and app hashes | `::test_a_restored_node_and_a_replaying_node_agree_on_every_later_block` (from every seventh height and the last) | passes |
| 2: metadata | `::test_a_snapshot_whose_metadata_is_wrong_is_refused_before_any_chunk` (9 cases), `::test_metadata_that_is_too_large_or_not_canonical_is_refused_unparsed`, `::test_a_node_that_holds_state_refuses_a_snapshot` | passes |
| 2: chunks | `::test_a_wrong_chunk_is_fetched_again_and_its_sender_rejected` (changed, added, removed, out of order, wrong subtree, repeated, not canonical, too large), `::test_a_wrong_subtree_cut_into_several_chunks_is_fetched_again_whole`, `::test_chunks_out_of_order_drop_the_snapshot`, `::test_a_restored_state_whose_indexes_fail_is_refused` | passes |
| 3 | `::test_a_snapshot_right_but_for_the_block_hash_is_refused`, `::test_a_restored_validator_checks_the_next_reports_against_the_right_block_hash` | passes |
| 4, 5 and 7 on CometBFT | `tests/test_cometbft_state_sync.py::test_a_node_joins_by_state_sync_is_admitted_and_forces_an_operation`: restored at height 20, it holds no earlier block, catches up in 14 s and agrees. It is admitted and signs, proposes with inclusion reports, and an operation every proposer leaves out unless forced enters by forcing. Killed and started, it loads its base and its blocks and agrees. | passes |
| 5 in process | `tests/test_state_sync.py::test_a_restored_node_stopped_at_each_crash_point_restarts_from_its_base` (3 points), `::test_a_damaged_base_snapshot_stops_the_restart` | passes |
| 6 | `::test_a_recovery_succeeds_on_a_network_with_a_restored_validator` | passes |
| item 1 of §35.3 | `::test_a_node_offers_a_snapshot_every_interval_and_keeps_the_last_ones` | passes |
| 8 | item 18 below; `::test_a_snapshot_of_a_pool_mock_run_is_small_and_quick_to_write` | passes |
| 9 | the whole suite, CI's mock-run step, the mock comparison against `main` | item 19 |

**Measured** (pool-mock, 40 tasks of `math-120`, the build machine)

17. **Size.** With the 40 workflows in the state (height 495): 532 leaves, a snapshot of 1.07 MB in 256 chunks, the largest 44 KB, and metadata of 18 KB. With the workflows retired (short windows, height 1,495): 1,094 leaves and 146 KB, the largest chunk 2.5 KB. The metadata's size does not depend on the state: 256 digests and counts, and the scalar fields.
18. **Time.** Writing the snapshot took 35 ms with the workflows in the state, and 22 ms with them retired (best of five). At the default interval, that is one write of tens of milliseconds every 1,000 blocks. A restore on CometBFT applied 256 chunks in about 4 s on the test network.

**The whole suite**

19. **The suite:** 1,243 tests, none skipped. The first full run had 2 failures, the two settlement tests fixed in item 20; it passed 1,241. CI's mock-run step passes: the mock runs on four CometBFT validators equal the single-validator orderer's. The mock comparison against `main` (0ff6fbd): the experiment is identical; the evaluation differs only in the runtime provenance id, as the software changed, and the ledger's head hash. Ruff: 53 findings, as on `main`.
20. **Tests changed.** The callers of `StateHasher.app_hash` and `full` in `test_orderer`, `test_state_tree` and `test_settlement` pass a block hash.

**Addendum: hardening after review** (**Accepted** 2026-12-23, by the owner, as written. Proposed 2026-12-23.)

The owner reviewed the build on 2026-12-23 and raised two findings. The first was that an out-of-range chunk index could end the application process. That proved not to happen over ABCI: `Restorer.apply` refused any index but the next one, and the snapshot was dropped while the node ran on. Near it, though, a restart from a store holding more chunks than its metadata lists stopped with a bare `IndexError`. The second was that the trusted app hash a snapshot was accepted against is not kept beside it, so a restart checks the base only against itself. A swapped base is still caught by CometBFT, which compares the app hash `Info` reports with its own state at the handshake and checks every later header against the application's hashes. On the owner's request, four changes:

21. **A chunk index outside the snapshot is refused by name.** `Restorer.apply` refuses any index outside 0 to the chunk count less one before anything else. Over ABCI the snapshot is dropped (`REJECT_SNAPSHOT`), as before.
22. **The offered chunk count must be the metadata's.** `OfferSnapshot` refuses a snapshot whose `chunks` differs from the sum of its metadata's counts. A peer that names a wrong count is refused before any chunk is fetched, not when the restore times out.
23. **A restart requires exactly the metadata's chunks.** `_load_base` refuses a base with more or fewer chunk rows than its metadata lists. Every failure to restore the base is a `RecoveryError` naming the base snapshot.
24. **The trusted app hash is kept with the base.** The store has a `trusted` table, holding the height and the app hash the light client verified, written in the same transaction as the snapshot. A restart refuses a base whose metadata does not seal to it, or a store that has no trusted hash. Stores written by the build before this change have no `trusted` row and do not restart; there are none outside tests. This guards against a fault, or a cut-short write, that stored a base other than the one accepted. It is no defence against someone who can write the store, who can change the trusted row too; that holds equally for the stored blocks of a node that replayed from the genesis. CometBFT's own checks remain the guard there.

Tests, in `tests/test_state_sync.py`: `::test_a_chunk_index_outside_the_snapshot_drops_it_and_the_node_runs_on` (−1, the chunk count, beyond it, 2³²−1), `::test_a_restorer_that_is_done_refuses_another_chunk`, `::test_a_snapshot_offered_with_another_chunk_count_is_refused` (one fewer, one more), `::test_a_base_with_another_number_of_chunks_stops_the_restart` (an extra chunk, a missing one), `::test_the_trusted_app_hash_is_kept_with_the_base_and_checked_on_restart` and `::test_a_base_swapped_for_another_valid_snapshot_stops_the_restart`. `tests/test_cometbft_state_sync.py` passes with CometBFT's chunk count checked.

25. **The suite:** 1,254 tests (11 new), all pass, the CometBFT tests included. Ruff finds nothing in the changed files, and as many findings in all as on `main`.

26. **A trusted app hash without its base is refused** (**Accepted** 2026-12-23, by the owner, as written. Proposed 2026-12-23.) The owner found that a store whose snapshot rows were lost, but whose trusted row was kept, restarted silently from the genesis when no block had followed the restore; with later blocks it stopped, but on a height gap that hid the cause. The base and its trusted app hash are written in one transaction, so one without the other is a damaged store. `BlockStore` now refuses to open a file that keeps a trusted app hash and no base, for the application and the engine store alike, and `_load_base` makes the same check for a store in memory. Tests, in `tests/test_state_sync.py`: `::test_a_trusted_app_hash_without_its_base_stops_the_restart` (no later block, two later blocks), `::test_a_trusted_app_hash_on_an_otherwise_empty_store_stops_it` and `::test_an_in_memory_store_with_a_trusted_hash_and_no_base_does_not_load`. The suite: 1,258 tests (4 new), all pass, the CometBFT tests included.

## 36. Amendment 19: the node lifecycle, and finality on the record

- **Status:** **Accepted** (2026-12-23), by the owner, as a design, as written, with the recommended answers to the four decisions of §36.8. Proposed 2026-12-23. Its build is recorded in §36.9 (accepted). It answers the owner's review of Phase 2 on 2026-12-23: of the specification's Phase 2 deliverables (v0.4, Phase 2), key rotation, capability revocation, and suspension, reinstatement and exit are built for validators (Amendment 17) but not for the nodes that do the work, and every checkpoint still states a finality it does not have. It settles §8's "key rotation, suspension, reinstatement and exit" for nodes. The owner's decisions are set out in §36.8.

### 36.1 Context

The specification gives a node a lifecycle (§8.4): `Unregistered → Registered → Active → Suspended → Active`, with `Exited` terminal for the node's identity. It names nine operations (§8.5) and who may call each (§8.6). Three are built: `registerNode`, `activateNode` and `recordCheckpoint`, with `updateProvenance` beside them. Capability grants exist as the role grants the selection protocol issues (ADR 0001 §5), checked on every checkpoint. §6.2 of this ADR already places the missing operations in the strict class: final when their block commits, and in effect from their position in the block. Amendment 17 built the same lifecycle for validators, with approval by more than two thirds of the power; this amendment reuses that approval rather than adding a new authority.

### 36.2 What was found

1. **A node cannot change its key.** `NodeRecord.public_key` is set at registration and never changes (`src/dgi/registry.py`). A node whose key leaks can only be abandoned, and it cannot be abandoned on the ledger either (item 3).
2. **A node cannot be suspended.** Its status is `Registered` or `Active`, and nothing moves it back. A node that misbehaves, or whose operator believes it compromised, stays in every pool drawn after it, and keeps its open roles.
3. **A node cannot leave.** There is no exit. A node that stops answering is moved off each of its roles one at a time, as its deadlines pass (ADR 0004), and stays in later pools.
4. **No one but the node and its operator can revoke a grant.** A grant is revoked only by `recordWithdrawal`, signed by the node's operator, by the node, or by the ledger when the deadline passes. The specification's narrower measure, revoking one capability (§11.7), has no operation.
5. **A replacement can be drawn from a node that is no longer Active.** A workflow's pool is frozen at registration (`WorkflowState.pool`), and `selection.replacement` excludes operators whose role moved on, not nodes whose status changed. Today no node can leave `Active`, so this cannot happen yet; with suspension and exit it would.
6. **Every checkpoint says `finality_status: "local_mock"`.** The node writes it (`src/dgi/node.py`), the schema allows only it, and the state machine refuses anything else. Since step 1 (§13), every registry runs behind an orderer that commits blocks, the single-validator orderer or CometBFT. A checkpoint's `ledger_height` can only name a committed height, since the state machine refuses one above the last committed height (`state.height`, which a block's own height replaces only at its end). That height is final under §6.1, so the label is wrong in every record.

### 36.3 Decision

1. **The lifecycle.** A node's status is `Registered`, `Active`, `Suspended` or `Exited`. `Suspended` is entered only from `Active`, and holds while any suspension of item 4 is in force. `Exited` is entered from any of the other three, and is terminal: the node's id and every key it has used are never used again, by any node, operator, validator, checker, requester or supplier. Only an `Active` node is drawn, signs a checkpoint, publishes an answer, or authenticates a message through the registry (`sender_key`).

2. **Seven operations.** Each takes effect from its position in its block (§6.2), and each that changes what a node may do raises `authorization_epoch`, as `activateNode` does.

   | Operation | Signed by | Approval | Prior status | What it does |
   |---|---|---|---|---|
   | `rotateKey` | the node's operator, and the new key (proof of possession) | no | Registered, Active or Suspended | replaces the node's key (item 3) |
   | `suspendNode`, by the operator | the node's operator | no | Active, or already Suspended | suspends the node until its operator reinstates it |
   | `suspendNode`, by the validators | any active validator's operator | yes | Active, or already Suspended | suspends the node until a height (item 4) |
   | `reinstateNode`, by the operator | the node's operator | no | Suspended by its operator | lifts the operator's own suspension |
   | `reinstateNode`, by the validators | any active validator's operator | yes | Suspended by the validators | lifts the validators' suspension before it expires |
   | `revokeCapability` | any active validator's operator | yes | a grant that is active | revokes one role grant (item 5) |
   | `exitNode` | the node's operator | no | Registered, Active or Suspended | the node leaves (item 6) |

   **Approval** is Amendment 17's: a proposal is applied at the end of the block in which approvals, `approveValidatorChange` over its id, pass two thirds of the active validators' power at that height, and expires after `validator_proposal_window` heights (§34.3 item 4). A proposal names its node, or its grant, and carries `reason_hash`, the hash of an incident record kept off the ledger (spec §11): the ledger holds the reference, not the evidence. The operator's own operations need no approval: they restrict only the operator's own node, except `reinstateNode`, which lifts only what the operator itself imposed.

3. **Key rotation.** `rotateKey` carries the new key and its proof of possession, signed by the operator (owner's decision 3). From its position in the block, the node's checkpoints, answers and withdrawals are checked against the new key, and a signature by the old key is refused, even on a checkpoint signed before the rotation and included after it: the node signs again. The record keeps `key_history`, each key with the height from which it held, so a checkpoint recorded earlier can still be checked off the ledger against the key it was signed with. Rotation changes neither status nor provenance. It is allowed while suspended, since a suspected leak is a reason to do both.

4. **Suspension.** A node holds at most two suspensions at once, one by its operator and one by the validators, each recorded with its `reason_hash`, the height it began, and how it ends.
   - **By the operator:** in force until the operator's `reinstateNode`. It does not expire. It is the fast path for a leaked key or a broken node: one signed operation, no approval.
   - **By the validators:** in force until a height `until`, which the proposal names and which may be at most `node_suspension_max` heights after the proposal is applied (owner's decision 2). At `until` it ends with no operation: the specification's rule that emergency authority expires by itself (§11.8). The status is read against the height, so no queue is processed at block end. To keep a node suspended longer, the validators approve a new suspension, which replaces the old one's `until`; to end it sooner, they approve a `reinstateNode`. The operator cannot lift it.
   - **While suspended,** the node is in no new pool, is skipped by every replacement and corroboration draw (item 7), signs no checkpoint and publishes no answer. What it did before stays on the ledger: a suspension undoes nothing already committed.
   - **Its open roles move on.** Anyone may submit `recordWithdrawal` with the new reason `suspended`, signed by the ledger (`signer_kind` `ledger`, as for `missed_deadline`), for each role the node holds; the state machine checks the node's status and recomputes the replacement. The node's operator is excluded from the rest of the workflow, as for every role that moves on (ADR 0004). Until it is recorded, the role is held but cannot be used, and its deadline runs as before. One withdrawal per role keeps each operation's cost bounded (Amendment 12): no operation revokes an unbounded number of grants at once.

5. **Capabilities are the role grants** (owner's decision 4). The selection protocol is the issuer: `roleAssignment`, replacements and corroboration draws are `grantCapability`, recomputed by every validator, and no separate operation is added. `revokeCapability` revokes one grant, for the narrower case of the specification's §11.7, where the node keeps its other roles. Once approved, the grant is `revoked` at the end of its block; the role then moves on by `recordWithdrawal` with the reason `revoked`, signed by the ledger, as in item 4. A node or its operator gives up a grant as before, with `recordWithdrawal`. A general capability system, with subjects, resources, actions and scopes enforced at gateways, is Phase 3's (§36.7 item 3).

6. **Exit.** `exitNode` is voluntary and signed only by the operator (spec §11.7: an involuntary restriction is never recorded as an exit). It is accepted whatever the node's suspensions, since no one can be made to stay; the record keeps the suspensions in force when it exited, so an exit under suspension reads as one. The node's open roles move on by `recordWithdrawal` with the reason `exited`, signed by the ledger. An exited node stays in `nodes`, with its status, `key_history`, `exited_at` and its last suspensions, and without its model and runtime records: its id and keys must stay known for item 1.

7. **Draws skip nodes that are not Active.** New pools already take only `Active` nodes. Replacement and corroboration draws read the frozen pool, and now also skip any node that is not `Active` at the height of the draw. The draws stay deterministic: every validator reads the same status at the same position. *(Amended by ADR 0012 §3.1 item 2: a draw from a frozen pool skips only nodes that the validators suspend. What a node's operator did since does not change it. Amended again by §3.2 there: it also skips a node for a role that the validators bar it from.)*

8. **Finality on the record.** A checkpoint's `authorization.finality_status` is `finalized`. Its `ledger_height` stays at most the last committed height, as today, so the label is true of every checkpoint the state machine accepts. The node reads both from the committed state. The state machine refuses `local_mock` from now on, with one exception: a ledger written before this amendment is re-read under a flag, as Amendment 15 did for checkpoints without a grant (§32.3 item 4). The schema allows both values, and the record says which applied.

9. **A parameter, in the genesis** (as §34.3 item 10):

   | Parameter | Default | Why |
   |---|---|---|
   | `node_suspension_max` | 100,000 | Owner's decision 2. Ten times a role grant (`GRANT_TTL`): long enough for a review by hand, short enough that a suspension the validators forget ends by itself. |

### 36.4 What it proves, and what it does not

- **Proved by the ledger:** who suspended, reinstated or revoked, under what approval, from what position, and until when; that no suspended or exited node was drawn, signed a checkpoint or published an answer after that position; which key signed each checkpoint, and that it was the node's key at that height; that an exit was signed by the operator, and whether the node was suspended when it left.
- **Not proved:** that a suspension or revocation was justified. The ledger holds the hash of the incident record, and the approval of more than two thirds of the power, not the evidence. A coalition with that power can suspend an honest node, for at most `node_suspension_max` heights at a time.
- **Not covered:** a message from a suspended node that a peer accepts before it sees the suspension's block. Revocation reaching gateways without waiting for finality (spec §8.9) is Phase 3's.
- **Unchanged:** a leaked operator key. The operator signs rotations, suspensions and exits for all its nodes, so whoever holds it can rotate a node's key to their own, or make it exit. Operator keys have no rotation yet (§36.7 item 1). (Since built for a key that its operator still has: [ADR 0019 §15](0019-the-economic-layer.md).)

### 36.5 Checks, fixed before the build

1. **Rotation:** the new key signs from the rotation's position; a checkpoint, answer or withdrawal signed by the old key is refused after it, in the same block too; the old key is refused for any new node, operator or validator; a rotation without the new key's proof, or by another operator, is refused; `key_history` names the key that held at each height, and every recorded checkpoint verifies against it.
2. **Suspension by the operator:** in force from its position; the node's checkpoints and answers are refused after it; it is in no new pool and in no replacement or corroboration draw; each of its open roles moves on by a `suspended` withdrawal, which is refused while the node is Active, and whose replacement excludes the operator; the operator's `reinstateNode` returns it to Active.
3. **Suspension by the validators:** a proposal whose `until` is past `node_suspension_max` is refused; one approved by two thirds of the power or less is not applied; one approved by more is applied in that block; the node is Active again at `until`, with no operation; a second approved suspension extends it; an approved `reinstateNode` ends it sooner; the operator's `reinstateNode` does not; with both suspensions in force, the node is Active only once both have ended.
4. **Revocation:** an approved `revokeCapability` revokes the one grant; the node's checkpoint on that grant is refused after it; its other roles are untouched; the role moves on by a `revoked` withdrawal.
5. **Exit:** from Registered, Active and Suspended; terminal; the node's id and keys are refused for any later registration; its roles move on by `exited` withdrawals; an exit under a validators' suspension keeps that suspension in the record; an exit signed by anyone but the operator is refused.
6. **Draws:** a replacement in a workflow whose frozen pool holds a suspended or exited node never draws it, and every validator draws the same.
7. **Finality on the record:** a checkpoint with `local_mock` is refused; one whose `ledger_height` is the height of its own block is still refused; a re-read of a ledger written before this amendment, under the flag, accepts both.
8. **On CometBFT,** with the workflows running on four validators: an operator suspends its own node, and its roles move on; the validators suspend another by approval, it is reinstated at `until`; a third node rotates its key mid-workflow, and its next checkpoint is signed with the new key; a fourth exits.
9. **State sync:** a snapshot taken with nodes suspended, rotated and exited restores the same state (§35.5 item 1).
10. **The whole suite, CI's mock runs and the replays** are unchanged, apart from the hashes and the finality label.

### 36.6 Considered and not chosen

- **Rotation signed by the current node key** (the specification's §8.6). It fails exactly when rotation is needed: a leaked node key lets the holder rotate the node to a key of their own, and locks the operator out. The operator's signature with the new key's proof is the safer default; the owner may require both (§36.8 decision 3).
- **Suspension without expiry.** The specification requires emergency authority to expire by itself (§11.8). A suspension the validators forget would otherwise last for ever, which is permanent exclusion without the process the specification reserves for it.
- **A genesis-named security authority** for suspension and revocation, with its own keys and threshold. It is faster than approval by the validators' operators, but it is a new root of trust, and who holds it is a governance decision (Phase 5). Amendment 17's approval is built and already trusted with the validator set.
- **Suspension by a third of the power.** Easier to apply in an emergency, but a third of the power could then suspend any node, and could not be outvoted before `until`. The operator's own suspension already covers the urgent case.
- **Moving every open role in the suspending operation.** It revokes and redraws as many grants as the node holds, in one operation, against Amendment 12. One withdrawal per role, by anyone, keeps each operation bounded, and the deadline still moves a role nobody withdraws.
- **Automatic suspension on evidence**, as Amendment 17 does for a double-signing validator. No form of node misbehaviour is yet defined that the state machine can check from the ledger alone.
- **A general capability system now.** Grants with subjects, resources, actions and scopes matter where gateways enforce them, which is Phase 3. Today the ledger's capabilities are role grants, and those are what this amendment revokes.

### 36.7 What it does not settle

1. **Operator keys.** An operator key cannot be rotated, and it controls all the operator's nodes (§36.4). It needs its own operation, and a rule for who may approve it when the old key is lost. (Since built, signed by the old key and the new one: [ADR 0019 §15](0019-the-economic-layer.md). A lost key still can't be replaced.)
2. **Permanent exclusion.** The specification allows it only under a constitutional procedure (§11.7). Suspension here always ends.
3. **Capability enforcement and revocation at gateways** (spec §8.9, §10): Phase 3.
4. **Declared capabilities.** A node's declared task kinds are fixed at registration. Changing them, or revoking one, is left open.
5. **Evidence of node misbehaviour** that the state machine can check, and what it should trigger.

### 36.8 The owner's decisions

The owner took the recommended answer to each, on 2026-12-23.

1. **Who may suspend a node.** Recommended: **its operator, at once, and the validators, by more than two thirds of the power** (§36.3 items 2 and 4). The alternatives are a genesis-named security authority, or a third of the power (§36.6).
2. **How a suspension by the validators ends.** Recommended: **by itself at a height the proposal names, at most `node_suspension_max` (100,000) heights on**, or sooner by an approved reinstatement; longer only by a new approved suspension. The alternative is no expiry, against the specification's §11.8.
3. **Who signs a key rotation.** Recommended: **the operator, with the new key's proof of possession**. The alternatives are the current node key with the new key's proof, as the specification's §8.6 has it, which fails when the node key has leaked; or both, which needs the node key to be intact.
4. **What a capability is, for now.** Recommended: **the role grants**, issued by the selection protocol, with `revokeCapability` revoking one; a general capability system in Phase 3. The alternative is a standing capability record per node, with its own grant and revocation operations, now.

### 36.9 Build record

- **Status:** **Accepted** (2026-12-23), by the owner, as written, with the additions and departures of items 10 to 14. Proposed 2026-12-23, with the build.

**What is built**

1. **The node lifecycle** (`src/dgi/nodes.py`, mixed into the state machine as `NodeRules`, as Amendment 17's `ValidatorRules` is). A node record keeps `suspensions` (by authority, `operator` or `validators`, each with `reason_hash`, `from` and `until`), `key_history` (each key with the height from which it held), `operator_version`, `validators_version` and `exited_at`. The stored status is `Registered`, `Active` or `Exited`; `Suspended` is read against the height: an `Active` node with an operator's suspension, or a validators' one whose `until` is still ahead (§36.3 items 1 and 4). `node_status` gives it, and `is_active`, `sender_key`, new pools, checkpoint participants, `no_answer` withdrawals and the draws all read it.
2. **The operations** `rotateKey`, `suspendNode`, `reinstateNode`, `revokeCapability` and `exitNode`, with a builder each. The operator's own operations name the node's `operator_version`, which each bumps; the validators' proposals name its `validators_version`, checked when proposed and again when applied, and bumped on apply. Neither side can block the other's operation by changing the node (item 9). Each raises `authorization_epoch` when it changes the node, and each is in `ONE_TIME_KEYS`.
3. **Approval.** The validators' suspensions, reinstatements and revocations are proposals in `validator_proposals`, with the subjects `node:<id>` and `grant:<id>`, approved by `approveValidatorChange` and applied at the end of the block by `_apply_proposal`, which passes them to `_apply_node_proposal`. A proposal that no longer holds when approved (the node exited, the grant closed, `until` passed, the version moved on) is dropped unapplied.
4. **Keys are never used again.** The state's new collection `node_keys` maps every key a node has held to the node. A registration or rotation with a key in it is refused; a rotation's new key must also be no operator, requester, supplier, checker or validator key, and carry its proof of possession. `check_indexes` checks that `node_keys` holds exactly the keys of every node's `key_history`.
5. **Revocation.** A workflow's new field `authority_revoked` lists the grants the validators revoked. `_check_grant` refuses a checkpoint on one, and the `revoked` withdrawal requires it.
6. **Withdrawals the ledger signs.** `recordWithdrawal` takes the reasons `suspended`, `exited` and `revoked`, with `signer_kind` `ledger`, an empty signer and no signature; the state machine checks the node's status or the grant's revocation, and recomputes the replacement, which excludes the operator.
7. **Draws skip nodes that are not Active.** `selection.draw`, `replacement` and `corroborator` take `excluded_nodes`, the frozen pool's nodes that are not Active at the draw's height. They keep their place in the rankings, so the order of the others does not change, and are not drawn. The result names them as `inactive_nodes` only when there are some, so draws without them, and their hashes, are unchanged.
8. **Finality on the record.** `FINALITY_STATUS` is `finalized`; nodes write it. The parameter `local_mock_finality` (default false) accepts `local_mock` for re-reading a ledger written before this amendment. `node_suspension_max` (100,000) is a parameter, checked by `check_params` with the others.
9. **The `/node` query.** The CometBFT adapter answers `/node` (data: the node's id) with its operator, key, status at the next height, suspensions, `key_history` and `exited_at`; `LocalNet.node` reads it.

**Additions and departures, for the owner to decide**

10. **Two versions per node.** §36.3 names no replay key for the node operations. One version for both authorities would let an operator stall an approved suspension by changing its node between proposal and approval. The operator's operations carry `operator_version`; the validators' carry `validators_version`, which only an applied proposal changes.
11. **A revoked grant stays `active` in `grant_status`, listed in `authority_revoked`.** §36.3 item 5 has it `revoked` at the end of its block. It is unusable from then, as the design asks, but it stays the role's active grant until the `revoked` withdrawal moves the role on, since a withdrawal closes the active grant and draws the replacement. Marking it `revoked` at once would leave the role with no grant to withdraw.
12. **Withdrawals for `suspended`, `exited` and `revoked` are not liveness events.** They follow an authority's act, not the node's silence. They are counted in the workflow's withdrawals and the operator's withdrawal count, not in the node's liveness record. *(Amended by ADR 0012 §3.1 items 2 and 3: an operator's own suspension or exit counts as `withdrawn`, and nothing counts if the validators had stopped the node.)*
13. **A suspended node's answer is still published.** `publishAnswer` is unsigned and only reveals an answer whose hash a checkpoint committed before the suspension. Refusing it would hide what is already on the ledger, against §36.3 item 4's "a suspension undoes nothing already committed", and would count against the operator's reveal record. §36.3 items 1 and 4 say a suspended node publishes no answer; this departs from them.
14. **Former node keys are refused for operators, requesters, checkers and suppliers too.** §36.3 item 1 asks this; before, nothing kept a requester or supplier key apart from a node key.

**Tests**

| Check (§36.5) | Test | Result |
|---|---|---|
| 1: rotation | `tests/test_node_lifecycle.py::test_a_rotation_replaces_the_key_and_the_old_key_is_never_used_again`, `::test_a_rotation_needs_the_operator_and_the_new_key`, `::test_a_former_node_key_is_no_operator_or_requester_key`, `::test_a_suspended_or_registered_node_may_rotate_but_an_exited_one_may_not`, `::test_after_a_rotation_only_the_new_key_signs` | passes |
| 2: suspension by the operator | `::test_an_operator_suspends_its_own_node_at_once_and_lifts_it`, `::test_only_an_active_node_is_suspended`, `::test_a_suspended_node_signs_nothing_and_its_roles_move_on` | passes |
| 3: suspension by the validators | `::test_a_suspension_by_the_validators_needs_more_than_two_thirds_and_ends_by_itself`, `::test_the_validators_extend_or_lift_their_suspension`, `::test_a_node_suspended_by_both_is_active_only_once_both_have_ended`, `::test_only_an_active_validator_s_operator_proposes`, `::test_an_operator_cannot_block_the_validators_by_changing_its_node` | passes |
| 4: revocation | `::test_the_validators_revoke_one_grant` | passes |
| 5: exit | `::test_a_node_exits_from_any_status_for_good`, `::test_an_exit_is_signed_by_the_operator_and_keeps_the_validators_suspension`, `::test_an_exited_node_s_roles_move_on` | passes |
| 6: draws | `::test_a_replacement_never_draws_a_node_that_is_not_active` (the node the draw would take is suspended; every validator draws the same) | passes |
| 7: finality | `::test_a_checkpoint_states_finalized_and_names_a_committed_height`, `::test_a_ledger_written_before_amendment_19_is_re_read_under_its_flag`; `tests/test_registry.py` runs under the flag | passes |
| 8: on CometBFT | `tests/test_cometbft_nodes.py::test_rotation_suspensions_and_an_exit_with_a_workflow_running` | passes, in local full-suite runs; CI's CometBFT job did not list the file until ADR 0009 §9 item 36 |
| 9: state sync | `::test_a_snapshot_with_suspended_rotated_and_exited_nodes_restores_the_same_state`; `tests/test_state_sync.py::test_every_collection_round_trips_with_its_types` with the new fields | passes |
| 10 | the whole suite, CI's mock runs, the mock comparison against `main` | item 15 |

**The whole suite**

15. **The suite:** 1,280 tests (22 new), all pass, none skipped, the CometBFT tests included. No existing test needed more than two changes: `tests/test_registry.py` writes `local_mock` checkpoints and now runs under `local_mock_finality`, and `tests/test_state_tree.py`'s populated state fills the new fields, so that the round trip of §35.5 item 1 covers them. The mock comparison against `main` (2ae561d): the experiment is identical; the evaluation differs only in the runtime provenance id, as the software changed, and the ledger's head hash. The finality label is not in either output. Ruff finds nothing in the changed files.

## 37. Fix: a malformed payload is refused, and never stops a node

- **Status:** **Accepted** (2026-12-24), by the owner, as written. Proposed 2026-12-24. Found while writing JSON Schemas for the operations, after the registry split. It changes rules of the state machine for payloads that are not well formed. It changes nothing for a payload an honest client or proposer makes.

1. **What was found.** Any exception that is not a rejection (`RegistryError`) stops the node that meets it (§10.5), so that a bug halts a node instead of letting it diverge. A malformed payload could cause such an exception. The orderer's structure check (§10.3 item 3) passes any canonical JSON payload to the state machine, and several handlers read a payload's fields without checking their type. Two consequences:
   - **In `check_tx`**, anyone able to submit an operation to a node could stop it. One example is an `activateNode` whose payload is `[]`.
   - **In a block**, any one validator could halt the chain. `process_proposal` checks only structure, so honest validators accept a block holding such an operation, and `finalize_block` then stops every one of them.

   Mutating, one field at a time, the payloads that 16 test modules apply found 41 such points in 22 of the 32 operations reached. Simple malformed payloads sent to all 34 found one more operation, `scoreCalibration`, failing on a payload that is not an object. `proposeAffiliation` was applied by no test; reading it found one more point. They fell into three kinds:
   - **a signature or key that is not text** (26 points): `keys.verify` raised `TypeError`, where it returns false for any signature that does not verify;
   - **a payload or body that is not an object** (7 points, and `scoreCalibration`'s payload): in `activateNode` (payload and body), `beaconRound`, `commitCalibration`, `revealCalibration`, `registerWorkflow` and `recordSynthesis`, the handler called `.get` on it, or iterated it;
   - **an id that is a list or an object** (8 points, and `proposeAffiliation`'s): looking it up in state raised `TypeError` (unhashable). The ids were `activateNode`'s `node_id`, `attestChecks`'s `checker_id`, `revealCalibration`'s `set_id`, `recordSynthesis`'s input `checkpoint_id`s, `registerRequester`'s and `registerSupplier`'s `operator_id`, and `proposeAffiliation`'s `subject`.
2. **The fix.**
   - **Every operation's payload is an object.** `StateMachine.apply` and `check` refuse any other payload before a handler reads it (`StateMachine._validate`), with the message "the payload of `<operation>` is not an object".
   - **A key or signature that is not text does not verify.** `keys.verify` returns false for it, as it does for one that does not decode.
   - **Each id is checked to be text before it is looked up**, at the seven points above. `activateNode` also checks that its body is an object naming its node.
3. **Honest operation is unchanged.** Every payload an honest client makes is an object, with text signatures and text ids, so it is validated as before. The ledgers, app hashes and mock runs are unchanged (item 6). Only the message of some rejections of malformed payloads changes.
4. **The standing check.** Every test now also checks malformed payloads (`tests/conftest.py`, with the mutations in `tests/malformed.py`). In each test module, the first time an operation the state would apply is applied, each of its malformed copies is validated against the same state, as `apply` would validate it. It is also read as the orderer reads it (`used_id`, `deadline_sensitive`, `role_of`). Each must be refused; any other exception fails the test. A copy replaces one value anywhere in the payload with one of eleven others (`null`, `true`, `0`, `-1`, `2**64`, `""`, `"x"`, `[]`, `["x"]`, `{}`, `{"x": 1}`), deletes one field, or adds one to an object. Lists are copied through their first three items. A copy is always canonical JSON, so the orderer would pass it on. A new handler is therefore checked as soon as a test applies it. The end of a run states how many copies of how many operations were refused, and which operations no test applied. It is on by default and turned off with `DGI_CHECK_MALFORMED=0`.
5. **What it does not cover.** The check changes one thing at a time, so a crash needing two changes together could be missed. It checks only operations that some test applies, at the states those tests reach. It is not a proof that no payload raises: it is a regression check that makes the class hard to reintroduce. The JSON Schemas for the operations, next, will state each payload's shape. They can then also drive the malformed copies.
6. **Tests.**

| Check | Test | Result |
|---|---|---|
| 1: `check_tx` | `tests/test_malformed_payloads.py::test_every_operation_refuses_malformed_payloads_in_check_tx_and_the_node_runs_on` (13 malformed payloads for each of the 34 operations, through the application's `check_tx`) | passes; fails on the code before this fix, which stops the node on the first |
| 2: a block | `::test_a_block_holding_a_malformed_operation_is_applied_with_it_refused` (`process_proposal` accepts a block with three malformed operations; `finalize_block` refuses each, and the node commits and runs on) | passes; fails before this fix |
| 3: `verify` | `::test_a_key_or_signature_that_is_not_text_does_not_verify` | passes; fails before this fix |
| 4: the standing check finds what it is for | `::test_the_check_finds_a_handler_that_raises_on_a_malformed_copy`, `::test_each_copy_changes_one_thing_and_is_canonical_json` | pass |
| 5: `proposeAffiliation` applied | `tests/test_validators.py::test_an_affiliation_proposed_and_approved_by_more_than_two_thirds_puts_an_operator_in_a_group`, so the standing check reaches it | passes; under the standing check, its malformed copies include the `subject` that raised before this fix |
| 6: the whole suite | every test, with the standing check | item 7 |

7. **The suite:** 1,359 tests (6 new), all pass, none skipped, the CometBFT tests included. The standing check refused 219,339 malformed copies of all 34 operations, and found nothing else; the suite's running time is about the same as before. The mock comparison against `main` (b5c82b0): the experiment is identical, and the evaluation is the same up to the runtime provenance id and the hashes that follow from it. Ruff finds nothing new.

## 38. Fix: a payload compared with what the state machine computes is compared as encoded

- **Status:** **Accepted** (2026-12-25), by the owner, as written. Proposed 2026-12-24. Found while checking the operation schemas
  (`docs/phase2/OPERATION_SCHEMAS.md`) against the rules. Built with this record.

1. **What was found.** Four handlers accept a payload only if it equals a value the state machine computes:
   - the full form of `roleAssignment`, `assignCorroboration` and `recordWithdrawal` (§13), compared
     with the assignment the state machine draws;
   - a stand-in `beaconRound`, compared with the stand-in beacon's next round.

   They compared with Python's `==`, which treats JSON `true` as equal to `1` and `false` as equal to
   `0`. So a payload that wrote `"allowed": 0` for `false` in a grant, or `"round": true` for round 1,
   was accepted.

   No harm followed. The three request-only operations record the value the state machine computes,
   not the payload. The stand-in beacon exists only on local networks (ADR 0009 §3 item 9), and its
   state takes the round from the state, not the payload. But one operation could be accepted in two
   encodings, and the second would be recorded as sent in a stand-in round's ledger entry. Each
   validator does the same, so the app hashes still agree.

2. **The fix.** These four comparisons compare the canonical encodings (`canonical_bytes`) instead of
   the values. A payload is accepted only if it is, byte for byte, what the state machine computes.

3. **Honest operation is unchanged.** A client that sends the request, or the computed full form as
   computed, is not affected: its encoding is the computed one.

4. **Tests.**

| Item | Test | Result |
| --- | --- | --- |
| 1: a full form | `tests/test_beacon.py::test_a_full_role_assignment_that_writes_0_for_false_is_refused` (a drawn assignment with `0` for `false` in a grant is refused; the assignment as computed is then applied) | passes; fails on the code before this fix, which applies it |
| 2: a stand-in round | `tests/test_operation_schemas.py::test_a_stand_in_round_whose_round_is_true_and_not_1_is_refused` | passes; fails before this fix |
| 3: the schemas | `tests/test_operation_schemas.py`, and every applied payload and accepted malformed copy checked against its schema (`tests/conftest.py`) | item 5 |

5. **The suite:** 1,364 tests (5 new), all pass, none skipped, the CometBFT tests included. The suite ran once with every applied payload, and every malformed copy the state machine accepted, checked against its schema. One test failed: the self-test of the §37 check, whose made-up payload fits no schema. It now turns the schema check off, and passes. The run took about 35 minutes, against about 30 before. The mock comparison against `main` (b9df948): the experiment is identical, and the evaluation is the same up to hashes. Ruff finds nothing new.

## 39. Fix: a key or a signature has one text

- **Status:** **Accepted** (2026-12-25), by the owner, as written. Proposed 2026-12-25. Found by the owner's review of `keys.py`. Built with this record.

1. **What was found.** Keys and signatures are base64url text, decoded by `keys._unb64` with Python's `base64.urlsafe_b64decode`. That decoder takes several texts for the same bytes:
   - a last character whose unused bits are not zero (a key's last character has 2 unused bits and a signature's has 4, so a key has 4 texts and a signature 16, all in the alphabet);
   - characters outside the alphabet, such as `.` or spaces, which it skips;
   - `+` and `/` for `-` and `_`.

   Every check that a key is new, or of one kind and not another, compares texts:
   - a validator key never used before (§34.3 item 2);
   - a validator key that is no node, operator, checker, requester or supplier key (§34.3 item 2).

   So the holder of a key could pass it as unused under another text, with a valid proof of possession, since it holds the key. A test shows that before this fix, a proposal to admit a genesis validator's key again, respelled, was taken by `check`, and so was a node's or an operator's key as a validator key. Admission still needs more than two thirds of the validators' approval, so it was not an outsider's attack. But one raw key under two registry entries would have broken the set CometBFT is given. That is not tested: the fix refuses the proposal first.

   Signatures could be respelled the same way, by anyone who sees one. That changes an operation's bytes, not what it says. The vote extensions in `inclusionReports` (`consensus._b64`) had the same looseness in the unused bits.

2. **The fix.** Each key and signature has one text, the one the encoder writes:
   - `keys._unb64` takes only the URL-safe alphabet, with no padding, and only a text that encodes back to itself. A key or signature in any other text does not decode: the key is refused, and the signature does not verify.
   - `consensus._b64` takes a vote's extension and signature only in the canonical text of standard base64.
   - The genesis takes a checker operator's or validator operator's key only if it decodes.
   - The schemas state the canonical text exactly: a key's last character is one of `AEIMQUYcgkosw048`, and a signature's one of `AQgw`. `node_registration.schema.json` is applied at registration, so this is a rule there too.

   Two key texts that decode are then equal exactly when the keys are, so the checks that compare texts are sound as written.

3. **Honest operation is unchanged.** The encoder has always written the canonical text, so no key or signature it made is refused. A test signs with 200 keys and checks each key and signature against the new patterns.

4. **Tests.**

| Item | Test | Result |
| --- | --- | --- |
| 1: the decoder | `tests/test_canonical_base64.py::test_python_takes_each_other_spelling_of_a_key_for_the_same_bytes_and_the_decoder_takes_none` | passes; fails on the code before this fix |
| 2: verification | `::test_a_key_or_a_signature_spelled_otherwise_does_not_verify` | passes; fails before this fix |
| 3: validator keys | `tests/test_validators.py::test_a_key_already_used_is_refused_under_another_spelling` (a genesis validator's, a node's and an operator's key, respelled, each refused) | passes; before this fix each of the three was taken |
| 4: votes, genesis, schemas | `tests/test_canonical_base64.py::test_a_vote_in_the_inclusion_reports_is_canonical_base64`, `::test_the_genesis_takes_only_canonical_operator_keys`, `::test_the_schemas_refuse_a_key_or_signature_whose_unused_bits_are_set` | pass; fail before this fix |
| 5: honest keys | `::test_honest_keys_and_signatures_are_canonical_and_fit_the_schemas` | passes, before and after |
| 6: the whole suite | every test | item 5 |

5. **The suite:** 1,373 tests (9 new), the CometBFT tests included. The full run had 1,367 pass and 4 fail: the tests of the genesis's checker operators, which wrote placeholder keys such as `ed25519:a` that the genesis now refuses. They now use real keys, and each also checks that a placeholder is refused; both files then pass in full. Nothing else failed or was skipped. The mock comparison against `main` (a1bcd91): the experiment is identical, and the evaluation is the same up to hashes. Ruff finds nothing new.

## 40. Fix: the ABCI socket is the user's own and bounded

- **Status:** **Accepted** (2026-12-25), by the owner, as written. Proposed 2026-12-25. Found by the owner's review of `cometbft/app.py`. Built with this record. It changes no rule of the state machine and nothing in a block: only how a validator's application and its CometBFT reach each other.

1. **What was found.** The application listened on a TCP port on `127.0.0.1`, which every process on the machine can reach. A connection may send any ABCI request, and the application answers it as it would CometBFT. Reading the code shows that one request out of order stops the node: a `Commit` with no `FinalizeBlock` before it raises in the orderer, and an unexpected error stops the node by design (§10.5). That was found by reading, not run. Two more gaps:
   - **No frame cap.** The server read a frame of any length the sender named. It holds only what has arrived, so a sender had to send the bytes, but nothing stopped it sending gigabytes.
   - **No connection cap.** Each connection got a thread of its own, without limit.

2. **The fix.**
   - **The socket.** The application listens on a Unix socket (`--socket PATH`, in place of `--port`).
     - The socket is mode 0600 from its creation: the umask is set before `bind`.
     - Its directory must be the user's own, mode 0700, and is made so if it is missing. A directory others may enter is refused.
     - CometBFT's `proxy_app` must be `unix://PATH`. A `config.toml` naming anything else is refused at start.
     - A socket file left by a process that has stopped is replaced. One that answers is refused, and so is a file that is not a socket.

     Only the user that runs the node can connect, and that user can stop the process anyway.
   - **The frame cap.** A frame longer than `max_frame_bytes(params)` is closed unread. That is twice the larger of the block size limit and a snapshot chunk (`CHUNK_BYTES`), plus 16 MiB: 58 MiB with the default parameters. The largest honest requests carry a block's operations with the votes and their extensions beside them, or a snapshot chunk.
   - **The connection cap.** At most `MAX_CONNECTIONS` (8) connections are served at once. One past the cap is closed at once, and a closed connection frees its slot. CometBFT opens four connections; the rest is room for a CometBFT restarted before its old connections are seen closed.

3. **Honest operation is unchanged.** The testnet harness puts each validator's socket in a temporary directory of its own, mode 0700, with a short path, because a Unix socket's path is at most 107 bytes. It writes `proxy_app = "unix://…"` into each node's configuration. Every CometBFT test runs on it.

4. **Tests.**

| Item | Test | Result |
| --- | --- | --- |
| 1: socket mode and directory | `tests/test_abci_socket.py::test_the_socket_is_the_users_own_mode_0600_in_a_directory_mode_0700`, `::test_a_directory_others_may_enter_is_refused`, `::test_a_stale_socket_is_replaced_a_live_one_and_a_file_are_not`, `::test_cometbft_must_be_configured_for_the_same_socket` | pass |
| 2: frame cap | `::test_the_frame_cap_is_above_any_honest_request`, `::test_a_frame_longer_than_the_cap_is_closed_unread` (a frame one byte past a cap of 1,000 is closed with its body unread; before this fix the server waited for the body) | pass |
| 3: connection cap | `::test_connections_past_the_cap_are_closed_and_a_freed_slot_is_reused` | passes |
| 4: the whole system | the CometBFT tests, every validator on a Unix socket | item 5 |

The tests import functions this fix adds, so they cannot run on the code before it.

5. **The suite:** 1,381 tests (8 new: 7 here, 1 for ADR 0009 §11.13), all pass, none skipped, the CometBFT tests included, every validator on a Unix socket. The mock comparison against `main` (8f5cb91): the experiment is identical, and the evaluation is the same up to hashes. Ruff finds nothing in the changed files.

## 41. Fix: a malformed payload signed by the right key is refused

- **Status:** **Accepted** (2026-12-25), by the owner, as written. Proposed 2026-12-25. Found by the owner's review of `keys.py` and `validators.py`. Built with this record. It corrects §37, whose tests could not reach these cases. A payload refused here was either one that stopped the node, or one no honest builder writes.

1. **What was found.**
   - **The reported case.** `decode_public_key` refused a key that was not text, but its error message sliced the value, so an integer, a boolean, `None` or an object raised `TypeError` or `KeyError` instead of `ValueError`. `_new_key` called it on any value. An operator could sign a `proposeValidator` body whose `validator_key` was `123`, or a `rotateValidatorKey` body whose `new_key` was. The operator signature passes, the decoder raises, and `check_tx` stops the node (§10.5); in a block, every validator. The genesis check of an operator key (§39) had the same flaw, but only the genesis author can reach it.
   - **Why §37 missed it.** §37's malformed copies change a payload without signing it again, so a change inside a signed body fails the signature check, and nothing behind that check is reached.
   - **What a re-signed pass found.** A pass that signs each such copy again with the key that signed the original (item 3) was run over the whole suite on the code before this fix, and again after each fix, since a test stops at the first case it finds. Beyond the reported case (14 copies, in the two validator operations), it found:
     - **`registerWorkflow` stopped every validator, from any requester.** Its `task_hash` was never checked, and the registration's commit reads it. A requester signs with its own key, so anyone could send a registration with `task_hash: null`: it passed `check_tx` and `process_proposal`, and `finalize_block` raised `AttributeError` on every validator. This was reproduced on the code before this fix. `task_id` and `workflow_type` were not checked either; `task_id` is read when answers are compared.
     - **`revealCalibration` stopped the node** (165 copies). A supplier's signed reveal whose `task_hashes` mixed types, or held a list or object, raised `TypeError` when sorted. A sealed task whose `verifier` or `reference` was not an object raised `AttributeError` in `Task.from_dict`, which the reveal did not catch.
     - **`registerWorkflow` accepted rule objects present as `null`.** `liveness`, `contributor_eligibility`, `paired_contributor_eligibility`, `pair_complementarity`, `pair_rescue` and `reviewer_eligibility` were checked only when not `None`, so a present `null` passed as if absent. The draw reads the rule as present: a paired mode with `paired_contributor_eligibility: null` would read `None["min_operators"]` in a block. That is found by reading, not run. The value of each `fixed_roles` role was not checked to be a node id. Read the same way, `reviewer_eligibility: 0` raised `TypeError` at registration, a stop; the suite's first registration in each module is never in that mode, so the pass did not reach it.
     - **`activateNode` accepted a body with fields other than `network_id` and `node_id`.** That is harmless, as its operator signed them, but it differs from every other operation and from its schema.
     - **`proposeAffiliation`'s schema refused `group: null`,** which the handler takes, and its builder documents, as the operator's own group, as `declareAffiliation`'s schema already allows.

2. **The fix.**
   - `decode_public_key` raises `ValueError` for anything but a canonical key text, and never slices a value that is not text. `_new_key` refuses a key that is not text before decoding it. Either alone closes the reported case.
   - A registration's `task_hash` is a `sha256:` hash, its `task_id` an identifier and its `workflow_type` text, as its schema says.
   - `revealCalibration` takes `task_hashes` only as a list of text, and `Task.from_dict` refuses a `verifier` or `reference` that is not an object with a `ValueError`, which the reveal turns into a refusal.
   - A workflow's rule object, if present, must be an object, so a present `null` is refused; each `fixed_roles` role names a node by text.
   - An activation's body has exactly `network_id` and `node_id`.
   - `proposeAffiliation`'s schema takes `group: null`.

3. **The re-signed pass.** The suite now logs every signature it makes (`tests/malformed.py`, `log_signatures`). Where §37's check runs, at the first application of each operation in each test module, each malformed copy whose change is inside a signed part of the payload is signed again with the same key and purpose, and must be refused, never raise; one the state machine accepts must fit the operation's schema. A signed part is a part of the payload, or a part without its `signatures`, which is what a checkpoint's signers sign (`checkpoint_signing_body`). The summary line names any operation with no re-signed copies. Over the suite these are the nine operations that carry no signature: `assignCorroboration`, `beaconRound`, `missedReveal`, `missedSynthesis`, `publishAnswer`, `recordSynthesis`, `revealChecks`, `roleAssignment` and `scoreCalibration`. Their malformed copies reach every check through §37's pass, since no signature stands in front of those checks.

4. **Honest operation is unchanged.** Every builder writes text keys, a registration's task hash, id and type as its schema says, task hashes as text, rule objects as objects or not at all, and an activation's two fields. The mock comparison is identical (item 6).

5. **Tests.**

| Item | Test | Result |
| --- | --- | --- |
| 1, 2: the decoder and validator keys | `tests/test_signed_malformed.py::test_the_decoder_refuses_anything_but_text_with_a_value_error`, `::test_a_validator_proposal_signed_over_a_key_that_is_not_text_is_refused`, `::test_a_validator_key_rotation_signed_over_a_new_key_that_is_not_text_is_refused`, `::test_the_genesis_refuses_an_operator_key_that_is_not_text` (each signed by the right key: `123`, `True`, `None`, an object, a list, `0`) | pass; fail on the code before this fix |
| 1, 2: calibration | `::test_a_task_whose_verifier_or_reference_is_not_an_object_is_refused_as_a_value_error` | passes; fails before this fix |
| 1, 2: workflow requirements | `::test_a_rule_object_present_as_null_is_refused` (each rule object, from the builder's requirements for its mode, set to `null`, `0`, text or a list), `::test_fixed_roles_name_nodes_by_text` | pass; fail before this fix |
| 1, 2: workflow registration | `::test_a_registration_signed_over_a_task_hash_that_is_not_a_hash_is_refused_in_a_block` (12 signed registrations through `check_tx`, then in one block) | passes; fails before this fix, where `task_hash: null` is applied (code 0) |
| 3: every operation | the re-signed pass, wherever the suite applies an operation (`tests/conftest.py`) | item 6; on the code before this fix it found the cases of item 1 |

6. **The suite:** 1394 passed, none skipped, with CometBFT. §37's pass refused 220,351 malformed copies of all 34 operations; the re-signed pass refused 76,887 copies of the 25 signed operations. On `test_validators.py`, `test_registry.py` and `test_calibration.py` the re-signed pass adds about 1.3 s (9.2 s to 10.5 s). The mock comparison against `main` is identical: the experiment directories match, and so do `progress.jsonl`, `report.md` and `report.json` with hashes masked. Ruff reports nothing new; the two refusals that must stay `ValueError` are marked `TRY004`.

## 42. Fix: a pattern matches a whole text

- **Status:** **Accepted** (2026-12-25), by the owner, as written. Proposed 2026-12-25. Found by the owner's review of `roles.py`, `operations.py` and `calibration.py`. Built with this record. It corrects the claim about collisions in §32.3 item 3 (Amendment 15), on the owner's choice of option (a): the 64-bit key stays.

1. **What was found.**
   - **A final newline passed every pattern.** In Python, `$` matches at the end of a text and also just before a final newline. Every pattern that checked a value ended in `$` and was applied with `match` or `search`: `_TASK_HASH` (§41), `nodes._HASH`, `_IDENTIFIER` (every workflow, requester, checker and supplier id), `validators._GROUP`, `operations._EXPIRY_SUFFIX` (`"w.r5\n"` named `register_by` 5) and `beacon._HEX`. So `"sha256:" + "a" * 64 + "\n"` was taken as a task hash, and `"node-1\n"` as an id distinct from `node-1` that prints the same.
   - **The schemas too.** `jsonschema` applies a schema's `pattern` with Python's `re`, so the identifier and `sha256` patterns took a final newline; JSON Schema means ECMA-262, where `$` does not. Node registrations, provenance updates, checkpoints, capability grants and verification records are validated with their schemas when applied, so for them this was a rule: a node id `"n-1\n"` was registered.
   - **`commitCalibration` checked only that a commitment starts with `sha256:`.** A supplier could commit to a text no reveal can match, which only refuses its own set.
   - **`beacon._HEX` was not reachable.** Both of its uses also check the exact length, which a newline breaks.
   - The answer-parsing patterns (`verification/`, `providers/`) read model output; nothing they match is a value the registry checks, so they are unchanged.

2. **What the newline did not change: who can refuse a calibration reveal.** The owner's scenario holds: a registration whose `task_hash` was the task's hash with a final newline recorded a first registration under that task's 64-bit prefix (§32.3 item 3), so the supplier's reveal was refused. But a registration names any hash, unchecked against any task, and any requester may send one. Anyone who knows a task's hash before the commitment could already refuse its reveal by registering that hash, or any well-formed hash with the same first 16 hexadecimal digits, and still can after this fix. §32.3 item 3's "about 1 in 18 billion" is the chance of an accidental collision; a chosen one costs nothing. Amendment 15's tests built one (§32.2 item 3, "a constructed collision"), to show it refuses the reveal, but its text did not say that anyone could.
   - **What bounds it.** The attacker needs the task's hash, or its prefix, before the commitment. The commitment is salted, so a set's tasks are not learned from it, and a registration after the commitment does not count. A task whose hash can be predicted is in practice public, and the rule exists because "any earlier run makes the task's outcome public" (§33.3 item 2).
   - **Option (a), chosen by the owner: recorded as a limit, the 64-bit key kept.** Keying by the full hash (option b, about 50 more bytes per task) would stop only a refusal by prefix alone; one by the exact hash would remain.

3. **The fix.**
   - Each of the six patterns ends in `\Z`. `_TASK_HASH` becomes `rules._SHA256`, shared with `commitCalibration`, whose commitment is now a full `sha256:` hash.
   - `dgi.schemas.Validator` is Draft 2020-12 with `pattern` read as ECMA-262 means it: each `$` outside a character class becomes `\Z`, and `\d` and `\w` are ASCII. Every schema check, in the state machine and in the conformance check, uses it.
   - §32.3 item 3 carries a note pointing here.

4. **The malformed pass appends a final newline to each text.** For every non-empty text in a payload, §37's pass also makes a copy with `"\n"` appended, and so does §41's re-signed pass. A free-text field may take it; a field with a pattern that took it would fail the schema check, which now reads patterns as the specification does. Run over the suite before the `commitCalibration` fix, with every find logged and the run continued, it found that commitment and nothing else.

5. **Honest operation is unchanged.** No builder writes a final newline. The mock comparison is identical (item 7).

6. **Tests.**

| Item | Test | Result |
| --- | --- | --- |
| 1, 3: the patterns | `tests/test_whole_text_patterns.py::test_each_pattern_refuses_a_final_newline` (the task hash and `nodes._HASH`, identifiers and groups, each with `"\n"`, `"\r\n"`, a leading newline or a final space), `::test_a_workflow_id_with_a_final_newline_names_no_expiry`, `::test_beacon_hex_refuses_a_final_newline` | pass; the first two fail on the code before this fix; the third passed already, by its length check |
| 1, 3: the schemas | `::test_a_schema_pattern_means_what_the_specification_says`, `::test_every_schema_pattern_refuses_a_final_newline` (every `pattern` in every schema) | pass; fail before this fix |
| 1, 3: as applied | `::test_a_node_id_with_a_final_newline_is_refused`, `::test_a_registration_whose_task_hash_ends_in_a_newline_records_no_first_registration` (the owner's case, through `check_tx`) | pass; fail before this fix |
| 4: every operation | the newline copies in §37's and §41's passes, wherever the suite applies an operation | item 7 |

7. **The suite:** 1404 passed, none skipped, with CometBFT. With the newline copies, §37's pass refused 231,767 malformed copies of all 34 operations, and §41's pass 81,665 re-signed copies of the 25 signed operations. The mock comparison against `main` is identical: the experiment directories match, and so do `progress.jsonl`, `report.md` and `report.json` with hashes masked. Ruff reports nothing new.

## 43. Fix: JSON from others nests at most 32 levels

- **Status:** **Accepted** (2026-12-26), by the owner, as written. Proposed 2026-12-26. Built with this record. Found while testing the authorization gateway's network service (ADR 0011), whose parser had the same fault. It adds a rule to the structure check of §10.3 item 3. It changes nothing for a payload an honest client or proposer makes.

1. **What was found.** Python's `json.loads` raises `RecursionError` for JSON nested deeper than its limit. That error is not a `ValueError`, which is what every reader of JSON from others caught, so it was an unexpected error, and an unexpected error stops a node (§10.5).
   - **In `check_tx`**, before any signature is read. One unsigned operation of 40 KB (20,000 nested lists) stopped each validator it was sent to. This was confirmed on a running CometBFT network. Python 3.11 needs only about 1,000 levels, so 2 KB is enough there.
   - **In `process_proposal`.** One Byzantine proposer could put the operation in a block, and every validator that checked the block would stop.
   - **Between Python versions.** The limit is about 995 levels on Python 3.11 and 9,999 on 3.13, less the depth of the caller's stack. An operation between the two decoded on one validator and stopped another.
   - **In a signed answer.** An answer is JSON carried as a text, so the operation around it is not nested. The rules parse it when they compare a revealed answer (at the end of a block), and in `recordSynthesis`, `assignCorroboration` and `scoreCalibration`. A node that signed a nested answer could stop every validator at the comparison.
   - **In state sync.** The snapshot metadata and chunks come from peers and were parsed the same way, so one peer could stop a node that was restoring (§35.3).
   - **In a drand relay's reply**, which is bounded in size but not in nesting.
   - §37's malformed copies never nested more than one level, so its pass could not find this.

2. **The rule.** An operation nests at most `MAX_NESTING` = 32 levels, counted as brackets: `[]` is one level, and the operation's own object is the first. A deeper one is malformed: `check_tx` refuses it, and `process_proposal` refuses a block that holds it. A signed answer nested deeper is not a JSON object: a comparison leaves it to the checkers, and the operations that carry it are refused, as for any text that is not JSON.
   - **Why 32.** The deepest operation the suite makes has 8 levels, and a signed answer 2. 32 leaves room, and is far below every Python version's limit.
   - **It is a constant, not a genesis parameter.** Every validator must use the same one, and no network needs another.

3. **The fix.**
   - `canonical.parse_json` counts the levels of the text before it parses it, and raises a `ValueError` past the limit. The count does not use the stack, so it does not depend on the Python version, on the caller, or on a library that raises the recursion limit. Brackets inside a text are not counted. It reads the text once, and a text with at most 32 opening brackets is not scanned further.
   - It replaces `json.loads` in the structure check, the rules, the CometBFT application, the relay's reader, and where the workflow and a node read another node's artifact.
   - A snapshot may nest 64 levels: the state holds parts of operations a few levels down in its own records, and a state that could not be restored would be worse. The snapshot is still checked against the app hash.
   - The network client (`dgi.cometbft.net`) still parses its own validators' replies with `json.loads`. A validator that lies to its own operator's client is outside this fix.

4. **The malformed pass nests each value.** §37's pass, and so §41's re-signed pass, now also replaces each value with a list nested 32 levels, so the limit itself reaches every handler wherever it still fits in an operation.

5. **All validators must run this fix.** It makes an operation malformed that some validators would have decoded. No operation nested deeper than 32 levels can be in an honest ledger; a ledger that held one could not be replayed.

6. **Tests.**

| Item | Test | Result |
| --- | --- | --- |
| 1, 2: the attack | `tests/test_cometbft_nesting.py::test_nested_operations_stop_no_validator_sent_or_proposed` (four running validators: sent to each, then in a Byzantine proposer's blocks), `::test_a_block_whose_first_operation_is_nested_is_refused_and_logged` | pass; before the fix the first validator stopped with `RecursionError` |
| 2: operations | `tests/test_nesting.py::test_a_deeply_nested_operation_is_malformed_and_never_stops_the_node`, `::test_an_operation_is_one_level_above_its_payload` | pass; fail without the count |
| 2: signed answers | `::test_a_deeply_nested_signed_answer_is_an_answer_no_comparison_covers`, `::test_deeply_nested_contents_are_refused`, `::test_the_rules_parse_no_text_uncounted` | pass; the first two fail without the count |
| 3: the count | `::test_the_limit_is_counted_exactly`, `::test_brackets_in_a_text_are_not_nesting`, `::test_brackets_after_a_text_are_nesting_whatever_the_text_ends_in`, `::test_the_count_agrees_with_the_parser_on_random_json`, `::test_text_that_is_not_json_is_a_value_error_never_another`, `::test_an_operation_the_size_of_a_block_is_counted_in_linear_time`, `::test_the_limit_holds_where_the_recursion_limit_does_not` | pass |
| 3: snapshots and relays | `::test_a_deeply_nested_snapshot_is_refused_and_its_chunk_fetched_again`, `::test_a_state_holding_the_deepest_operation_restores`, `::test_a_relays_deeply_nested_reply_is_no_round` | pass; the first and last fail without the count |
| 4: every operation | the nested copies in §37's and §41's passes, wherever the suite applies an operation | item 7 |

7. **The suite:** 1533 passed and 1 skipped without a CometBFT binary, and 104 passed, none skipped, in the CometBFT test files (the round attack's own, which needs a patched binary, runs in CI). Two mock evaluations (`genesis-mock` on `math-120`, `pool-mock` on `hard-60`) are identical to `main`'s with hashes and times masked. Ruff reports nothing new.

## 44. Fix: an operator over a gate can earn its way back

- **Status:** **Accepted** (2026-12-26), by the owner, as written. Proposed 2026-12-26. Built with this record. Found by the owner in the claim gate of ADR 0005 §6.2 item 7. The missed-reveal gate of §11.4 item 3, whose rule it copied, had the same fault. It changes which registrations are accepted, for operators over a gate only.

1. **The fault.** Each gate refuses an operator's new workflows of one kind while more than 10% of at least 20 counted ones are bad, "until the share falls". Both counts only grow, and only a new workflow of that kind adds a good one. An operator over the gate with nothing outstanding could never add one, so it was shut out for good.
   - **Reproduced on `main`** for both gates. For the claim gate: after 20 claims, 3 of them false, every registration was refused, and still was 3,000 heights later.
   - It fell hardest on honest operators: an outage that leaves three early claims unproved was enough. A dishonest one registers a new operator.
   - ADR 0005's test of the gate opened it again by editing the counts, so it did not show that an operator could.

2. **The rule.** An operator over a gate registers workflows of that kind **one at a time**. The next is accepted once the last one is decided:
   - **a workflow with a real check,** when it is revealed, or its missed reveal is recorded. Anyone can record it, the operator included;
   - **a workflow that may ask for a third solver,** when it ends. A claim made in it is settled by then;
   - **either,** when it has ended for another reason, such as too few participants.

3. **The place is held until the outcome is known, even if the share falls before.** A claim is counted as made when the third solver is drawn, and a reveal as due at its deadline, each before the ledger knows whether it is bad. Otherwise the gate would open on a claim nobody has proved.

4. **A workflow that cannot end holds the place for a limited time.** If a node signs an answer and never hands it over, the requester has no synthesis to send, and nothing ends the workflow. Without a claim it holds the place for 10,000 heights (`GRANT_TTL`) at most. With a claim, the claim's own deadline ends it (ADR 0005 §6.2 item 5). A workflow with a real check needs no such limit: every step to its reveal deadline has a deadline of its own.

5. **What it gives.** The counts are never reset, so the way back is as long as the record is bad: from 3 of 20, ten good ones; from 20 of 20, 180.

6. **Alternatives.** *Counts that decay, or a window of time:* an operator would come back by waiting, having shown nothing. *An appeal to the validators:* a vote for every outage.

7. **What it does not close.**
   - An operator over a gate can still spend one draw at a time on a bad workflow, or leave one unended for 10,000 heights, register another, and claim in both. Each bad one still counts.
   - Workflows registered before the gate closed are not counted against the one.
   - A new operator still starts with 20 free (ADR 0005 §6.4 item 6).

8. **All validators must run this fix.** The state holds, per operator over a gate, the last workflow it registered then. A ledger in which no gate refused a registration replays unchanged.

9. **Tests.**

| Item | Test | Result |
| --- | --- | --- |
| 1, 2, 3, 5: claims, real workflows only | `tests/test_third_solver_blind.py::test_an_operator_shut_out_by_false_claims_earns_its_way_back` | passes; before the fix the 21st registration is refused |
| 1, 2, 3, 5: reveals, real workflows only | `tests/test_commit_reveal.py::test_an_operator_shut_out_by_the_missed_reveal_gate_earns_its_way_back` | passes; before the fix the 21st registration is refused |
| 2: a bad one on probation | `tests/test_third_solver_blind.py::test_a_false_claim_on_probation_leaves_the_operator_further_behind` | passes |
| 2: the threshold, and other policies | `::test_only_policies_that_ask_for_a_third_solver_are_gated`, `tests/test_commit_reveal.py::test_an_operator_over_the_missed_reveal_gate_registers_checked_work_one_at_a_time` | pass |
| 4: a workflow that cannot end | `tests/test_third_solver_blind.py::test_a_workflow_that_cannot_end_does_not_hold_the_place_for_ever` | passes |
| A gate that closes at the start of a block (ADR 0005 §7.3) | `::test_a_validation_kept_before_a_scheduled_change_is_not_used_after_it`, `tests/test_commit_reveal.py::test_the_gate_reads_what_the_block_counted_first` | pass: both validators put the registration on probation |

Seven single changes to the rule, each undoing one part of it, each made a test fail.

10. **The suite:** 1568 passed and 1 skipped without a CometBFT binary, and 105 passed, none skipped, in the CometBFT test files (the round attack's own, which needs a patched binary, runs in CI). `ruff` finds nothing new.

## 45. Fix: a recovery keeps a change of the validators made in the last block

- **Status:** **Accepted** (2026-12-28), by the owner, as a design, with the recommended answer to §45.7. Proposed 2026-12-28. Built, and its build record (§45.8) **Accepted** (2026-12-28). It closes §34.9 item 22, and changes §34.3 item 7 for the first block after a recovery.
- **Depends on:** §16 and §21 (recovery), §34 (the validators in the state), [ADR 0015](0015-validator-admission-and-terms.md) §3.2 (seats and terms)

### 45.1 The fault

A change of the validators made in block H takes effect at H + 2. CometBFT keeps it in its own store until then. A recovery (§16) starts CometBFT with an empty store, and tells it the validators once, in the answer to `InitChain`. CometBFT v0.40.1 takes that answer as the set for both H + 1 and H + 2 (`consensus/replay.go`). The adapter names the set at H + 1. So a change made in block H is lost to CometBFT, and stays in the ledger.

**Reproduced on `main`**, on five real nodes with four seats. The chain was stopped in a chosen block of a seat's change, and recovered with every validator's vote:

| The chain stopped in the block in which | After the recovery |
|---|---|
| the old holder left | **The chain halts for good at H + 3.** CometBFT still counts the old holder and has its votes. The ledger doesn't know it at H + 2, so every validator refuses every proposal: `vote from …, not in the validator set` |
| the new holder got its full power | The chain goes on, but CometBFT gives the new one 1 of power and the ledger 10. Nothing puts that right, except another change of that validator's power |

A second recovery couldn't help a chain halted in this way. The validators have the last extended commit in their stores, so the tool refuses to sign (§16.7).

**It matters more with terms.** Each change of a seat has at least three such blocks. Also, a change of the validators is one of the likelier moments for a chain to stop.

### 45.2 The rule

**After a recovery at H, every change made up to block H is in force from H + 1.**

1. **`InitChain` names the set at H + 2**, not at H + 1. Those are the validators with every change made so far. CometBFT then uses it for H + 1 and H + 2, as it does today with the other one.
2. **The ledger says the same.** Block H + 1 begins with the recovery's certificate. When it is applied, each change that was due at H + 2 becomes due at H + 1. Nothing else in the state changes. A recovery with no such change leaves the state as today.
3. **The votes for the recovery don't change.** They are still counted against the validators at H, and what the certificate forces into block H + 1 too.
4. **From block H + 1 on, a change takes effect two heights later**, as always.

The rule needs no new operation, field or parameter. It is read from the block itself, so anyone who replays the blocks gets the same state, also without knowing the restart configuration.

### 45.3 Why this is safe

- **Every change was already decided.** It is in a block that more than two thirds of the power committed, and the validators at H sign the state that contains it (its app hash is in the certificate).
- **No vote is counted against the wrong set.** The votes on H + 1 are the first ones of the new chain, and they are made and checked with the same set. The certificate is checked against the set at H.
- **A validator that has left isn't needed any more.** It votes for the recovery if it can, and need not come back for the chain to start. With the other way (§45.5), the chain would still wait for its power for two more blocks.
- **A change comes one block earlier than normal.** The set at H + 1 can then differ from the one at H by the changes of two blocks, so by more than a third of the power. Only a light client that follows from H to H + 1 could mind, and it can't cross a restart anyway (§21.5 item 3).

### 45.4 The checks

Fixed before the build:

1. On CometBFT: a stop in each of the three blocks of a seat's change (the trial begins, full power, the old one leaves). After the recovery, the chain runs at least ten more blocks, and at each of them CometBFT and the ledger have the same validators with the same power.
2. The same where the change is an exit and a suspension for a double sign, without terms.
3. Two changes for one validator, made in H - 1 and H: the last one counts.
4. A second recovery right after the first, at H + 1, with a change in that block too.
5. A recovery with no change in block H gives the same app hashes as today.
6. A validator that replays its blocks across the recovery gets the same app hash, and so does a node that joins by state sync after it.
7. A certificate that fails, or that isn't first in its block, moves nothing.
8. Each part of the rule taken out alone makes a test fail.

A prototype of items 1 and 2 of the rule, about ten lines, was run on both cases of §45.1. Both chains went on for more than ten blocks, and CometBFT and the ledger had the same power for everyone. It isn't part of this change.

### 45.5 Alternatives

- **Give CometBFT the change again in block H + 1.** It would then take effect at H + 3, and the ledger would have to move it there. This keeps the normal delay. But block H + 1 may change the same validator itself, and CometBFT refuses two changes for one validator in a block, so they would have to be merged. The two blocks' changes would also still take effect together. It is more to get wrong, and gives nothing a restart needs.
- **Refuse to recover at such a height.** The validators can't choose where the chain stopped, so this would leave it stopped.
- **Go back to block H - 1.** That would undo a committed block, which §16 rules out.
- **Leave it.** The chain can halt for good, at a moment that terms make common.

### 45.6 What it doesn't settle

- **Evidence of a double sign that CometBFT held but no block had included** is lost at a restart, since it is in the store that is cleared. This was so before.
- **All validators must run this fix before a recovery.** A ledger that had already recovered in such a block would replay to another state. No such network is running.

### 45.7 For the owner

*Decided 2026-12-28: at once, as recommended.*

**When does a change made in the last block take effect after a recovery?** Recommended: **at once, from the first block** (§45.2). The alternative is to give it to CometBFT again, one block later than normal (§45.5).

### 45.8 Build record

**Status: Accepted** (2026-12-28), by the owner. Proposed 2026-12-28.

**What is built**

| Item of §45.2 | Where |
|---|---|
| 1. The answer to `InitChain` | `cometbft/app.py`, `init_chain`: the validators at H + 2 |
| 2. The ledger | `registry.py`, `_apply_reports`: a certificate that passed and comes first calls `_bring_changes_forward` in `validators.py` |
| 3, 4. The votes for the recovery, and later changes | as they were |

**Choices made while building**

1. **Checks made before the first block are thrown away.** A validator keeps a check of an operation for the next block. If a change comes into force in between, one that had checked and one that hadn't could disagree. No operation today can cause that, but one added later could. A change that is due by the schedule already does the same.
2. **A trial that begins in the last block is one height shorter in time.** It has the same number of blocks.

**The checks of §45.4**

The tests are in `tests/test_recovery_validators.py`, which models what CometBFT keeps, and in `tests/test_cometbft_recovery_validators.py`, on real nodes.

| Check | Tests |
|---|---|
| 1. Each block of a seat's change | on real nodes: one chain stopped in all three, one after the other. At each height for which CometBFT was asked, its validators and their power are the ledger's. With the model: a stop at each of 20 heights around the change |
| 2. An exit and a double sign, without terms | `test_an_exit_and_a_double_sign…`, with the model. The exit also on real nodes, on the chain with seats. **The double sign isn't tested on real nodes**: its block can't be known before, and the test has to stop the chain in it |
| 3. Two changes for one validator | `test_of_two_changes…` |
| 4. A second recovery right after the first | on real nodes, with the old holder leaving in the only block between them, and with the model at each of the 20 heights |
| 5. No change in the last block | `test_a_recovery_without_a_change…`: the same state, bit for bit |
| 6. Replay and state sync | on real nodes: a replay of all blocks gives each app hash again, and a node joins by state sync after four recoveries |
| 7. A certificate that fails or isn't first | `test_only_a_certificate_that_passes…` |
| 8. Faults put in one at a time | 10, all caught. With the old answer to `InitChain`, the chain on real nodes gets stuck |

**The suite:** 2,202 passed and 1 skipped without a CometBFT binary, and 112 passed, none skipped, in the CometBFT test files. The mock experiments give the same files as before.

**Found on the way, and not changed**

- **A new node can join a chain that has recovered only with the chain's first genesis**, by state sync. Under a restart configuration, a node without the blocks up to the stop refuses to start (§21.2 item 2). This was so before.
- **In tests, stopping all nodes at one height could leave one behind** without the last votes. The test hook can now hold a node there, so it goes on giving its votes to the others, and can do so at the first block that changes the validators. It does nothing unless a test asks for it.
- **A newcomer that comes up late after a recovery can fail its trial**, since the blocks it misses count, as they do after any restart. CI showed this with a trial of 6 blocks, about 3 seconds; the seat then stayed with the old holder and the chain went on. The default trial is 1000 blocks.

## 46. Fix: each block tells CometBFT a validator's change once, and only if it has it

**Status: Accepted** (2026-12-29), by the owner, and built. Proposed 2026-12-29. Found while building [ADR 0017](0017-leaving-and-branching.md) step 1. Fixes the build of Amendment 17 (§34.3 item 7).

### 46.1 The fault

The state machine gave CometBFT one update for each time a block changed a validator's power, whatever it was before. CometBFT v0.40.1 fails to apply a block with either of these, on every node at once:

1. **The removal of a validator that it doesn't have.** A validator suspended for a double sign has been taken out of CometBFT's set. If it then exited, or the others removed it for good, it was taken out a second time. **On real nodes, the three other validators all stopped** (four in all): `CONSENSUS FAILURE!!! … failed to find validator … to remove`. Starting them again runs the same block and stops them again.
2. **Two updates for one key.** An operator that changed its validator's key and then exited with the new key, or changed it again, in the same block. An honest node's mempool doesn't hold the second operation before the first is in a block, but a hostile proposer can put both in its own block.

So one validator could stop the chain for good, at no cost and without holding any other power. No such network is running.

### 46.2 The rule

At the end of a block, each key whose power changed gets one update: its last power. A key that had no power before the block and has none after it gets none.

The state and every app hash are the same as before. Only what CometBFT is told changes, and only in blocks that would have stopped the chain.

### 46.3 The checks

- `Chain.consensus_takes` in `tests/test_validators.py` applies the updates of each block as CometBFT does, with both of its refusals, and compares what it then has with the state. It runs after every block in the tests of validators, admissions, seats, members, rule changes, nodes and leaving, random runs included.
- `test_a_suspended_validator_that_exits…` (exit and removal), `test_a_new_key_that_exits_or_changes_again…`.
- On real nodes: the double-sign test now goes on with the exit of the suspended validator, and `tests/test_cometbft_leaving.py` has a new key and a leaving in one block.

## 47. Fix: nothing that others write stops a validator, by how long it takes to work out or by its shape

**Status: Accepted** (2027-01-02), by the owner, as written and built, the change to §10.5 included. Proposed 2027-01-02. Found while describing the protocol for [ADR 0020](0020-a-public-network.md) item 22. It changes what a synthesis says of some answers, and one decision of §10.5 (47.2 item 5). No network that matters is running.

### 47.1 The faults

1. **Whether two answers agree was worked out with sympy.** §11.5 bounded the comparison that *checks* an answer. The synthesis also compares the two answers with each other, and the reviewer's own answer with the hypothesis, and that still called sympy's parser and `simplify`, which nothing bounds. ADR 0006 has every validator repeat it. A reviewer that signed `9**9**9**9` as its own answer stopped every validator that saw the synthesis, and again each time it was started, once the operation was in a block. It needed one role in one workflow and no one's help.
2. **A number was read at its exact value.** `1e100000000` as the answer to an ordinary question is 11 characters and a hundred million digits. Either solver could do it, without any check in the task.
3. **The requester's checks were read at the end of a block as if they had the right shape.** Revealed checks without an `expression`, or with a number in its place, raised an error there, where no operation can be refused, and stopped every validator. The commitment had hidden them until then.
4. **The schema library compares each item of a list with each other.** An unsigned `recordCheckpoint` of 38 KB took each validator 9 seconds, before any signature was looked at, and the time grew with the square of the size.
5. **A contribution of an odd shape held up its workflow.** If a reviewer's concerns weren't a list of texts, or a solver's text wasn't a JSON object, every synthesis was refused. Without a check, such work never ended. With a third solver, the requester was charged with a claim that it couldn't prove.

The tests of §37 and §41 change the shape of every field, but not what lies in a text that a node signed, and they give it no large values.

Faults 1 and 3 were reproduced in the whole state machine, 2 and 4 in the function that it calls.

### 47.2 The rules

1. **Agreement is worked out in bounded work, without sympy** (`dgi.verification.agreement`):
   - Two texts that are the same, once both are in one notation and without spaces that say nothing, agree.
   - Formulas and integers are compared as §11.5 compares a check, with at most 10^7 steps instead of 10^8, and with the workflow's own round where they have variables. Without a round, that isn't decided.
   - Lists of roots are compared as sets of exact values, at most 32 in each.
   - Two antiderivatives can only be found equal. If they aren't, they may still differ by a constant, so that isn't decided.
   - Everything else isn't decided: a function such as `sin(x)` written in two ways, a decimal in a formula, a root with a square root. The record says `derivation_agrees: null`, as it did for an answer that couldn't be read.
2. **If both answers passed a partial check and whether they agree isn't decided, the status is `inconclusive`** and nothing is accepted. Before, such a pair was `supported` or `reproduced`. Where the check is complete, nothing changes, and programs are never compared, as before.
3. **A number with an exponent above 1,000, either way, can't be read as a number.**
4. **A contribution is read field by field** (`dgi.operations.read_contribution`). A field of another kind than it should be counts as not given, and a text that isn't a JSON object says nothing. An answer that isn't text is then no answer, and fails its check. The rule of §24.1 item 1 and §43 item 2, that it goes to the checkers, no longer holds. A third solver without an answer didn't agree. So every workflow can end.
5. **A rule that fails on a payload refuses it.** If validating an operation raises a `TypeError`, `ValueError`, `LookupError`, `AttributeError` or `ArithmeticError`, the operation is refused with code 1. §10.5 had any such error stop the node, lest validators disagree and nobody notice. But validating changes nothing, these errors follow from the payload and the state alone, and if validators did disagree, the next block's results hash and app hash would show it. What says nothing about the payload still stops the node: too little memory, too deep a recursion, a `RuntimeError` of the rules, and any error while a validated change is made or at the end of a block. This is a net, not a way to write rules: the tests of §37 and §41 fail if an operation is caught in it.
6. **Checks of the wrong shape are left to the checkers,** at the end of the block.
7. **The schemas' `uniqueItems` looks at each item once,** and a schema check stops after 20 errors. `accepted_answers` of a sealed task is a list. (Corrected 2027-01-02, after the owner's review: if present, it is a list of texts and not empty. The first version let `0`, `false`, an empty text, `null` and lists of other things pass, which were then passed over when an answer was scored.)

### 47.3 What it costs

Some answers that agree are now recorded as undecided. On a task with a complete check this changes neither the status nor what is accepted. It does mean that a reviewer who rejects an answer equal to its own isn't always found out (a rejection then stands that was `unclear` before), which counts in its record. On a task with a partial check of roots it can turn an accepted answer into `inconclusive`. Evaluations outside the state machine still compare with sympy.

### 47.4 The checks

- `tests/test_bounded_work.py`: each fault above, with sympy replaced by functions that fail; what is said of 23 pairs of answers; the net, and what passes through it.
- `tests/test_third_solver_blind.py::test_a_third_solver_that_signs_no_answer_disproves_nothing`, and the two tests of signed answers in `tests/test_nesting.py`, which now expect rule 4.
- **A search for more.** Each field of each operation that the tests of 21 modules apply, those inside signed bodies included and signed again, was replaced by 13 large or costly values (lists of 4,000, texts of 200,000 characters, towers of powers), and each validation was timed. Nothing else failed or hung. The slowest took 2.3 seconds, for 200,000 characters as a sealed task's `accepted_answers`, now refused. After that, time grew with the size of the operation. This was done once and isn't in CI, since it measures time.
- It covers what one operation costs to validate. It doesn't cover how many operations someone may send, which only a mempool's size limits, and it isn't an audit.
- **The suite.** In processes: 3,203 passed, 1 skipped, and 2 failed, run four at a time. One failed because this fix had changed a message of the tests' own check; it passes since that was put right. The other is a time budget (252 ms against 250 ms) that passes on its own. With CometBFT: 264 passed.

## 48. Fix: a text that UTF-8 can't hold stops no node, and nobody fills the state for nothing

**Status: Accepted** (2027-01-02), by the owner, as written and built. Proposed 2027-01-02. Found while describing the protocol for [ADR 0020](0020-a-public-network.md) item 22. It changes Amendment 13 (§30.8 item 2): a workflow has one synthesis. No network that matters is running.

### 48.1 The faults

1. **An answer that UTF-8 can't hold stopped every node.** JSON can write half of a surrogate pair, `"\ud800"`, in plain ASCII. So a node could sign such an answer, and the operation that carried it was valid. Read as JSON (§47), the answer became a text that has no UTF-8 encoding. Two checkers had to let it pass, and its requester had to miss the synthesis. `missedSynthesis` then put the answer itself into the state, and no node could work out the block's app hash. In the state machine in processes, the node stopped there. It would stop again each time, since the block holds the operation. Where the genesis names no checker operators, the two checkers can be anyone.
2. **A workflow took any number of syntheses.** `recordSynthesis` needs no signature, and its `checker_environment` could hold anything. Each copy with another environment was recorded, even after the workflow had ended. Twenty copies of 1 MB each were kept in the state until the workflow retired.
3. **A registration took a text of any length.** With guests, a stranger with a new key registered a workflow whose `workflow_type` was 1 MB long, and the state kept it. One of 20 MB passed the check.
4. **So did other places.** A search (48.3) found them: a checkpoint's `format`, `content_location`, `artifact_type`, `nonce`, `agent_id`, `method_reference` and `workflow_type`; a node's infrastructure; a checker's environment; a registration's `comparison` and `fixed_roles`; a synthesis's `method_reference` and `inputs`; and what the envelopes of `activateNode` and `registerWorkflow` said beside what was signed. A node's infrastructure is copied into the pool of every workflow.

### 48.2 The rules

1. **A text with half a surrogate pair counts as not given,** wherever a contribution is read (`dgi.operations.read_contribution`). An answer that has one is no answer, and fails its check. A whole pair is the character that it stands for, as before.
2. **A workflow has one synthesis.** A second is refused, whatever it names. Amendment 13 kept the ids of all syntheses, so that one from another environment could be recorded beside the first (ADR 0001 §8). Since §11.5.2, the state machine recomputes the record itself, so the second could differ in nothing but the environment that it names. The state no longer has `synthesis_ids`. A member that submits the same record later, or at the same time as another, is told that it is there and not that it failed.
3. **Five operations have a largest size,** 8,192 bytes of their payload in canonical JSON: `registerNode`, `updateProvenance`, `registerChecker`, `registerWorkflow` and `recordCheckpoint`. They have the texts that describe something and that no rule reads. The largest registration in any config here has 1,802.
4. **Of these, two are shorter still:** `workflow_type` has at most 128 characters, and a checker's environment, in `registerChecker` and in `recordSynthesis`, at most 4,096 bytes.
5. **Nothing is taken that nobody reads:** a synthesis's `method_reference` is the method's own, each of its `inputs` has exactly its two fields, and `activateNode` and `registerWorkflow` have exactly their fields, `operation` being the operation's name.

What a rule has to read whole has no limit here but the block's: answers and the other contents, the checks of a task, sealed tasks. A node, a requester with an operator or a supplier has to have bound itself to each by its hash.

### 48.3 The checks

- `tests/test_free_text.py`: the answer of fault 1, in the whole state machine; one synthesis, also when two members submit at once; each limit, at its edge and one over it.
- **Every test looks for more.** The copies of §37 and §41, made of the first operation of each kind in each test module, now also have a text of 20,000 characters in the place of each text, behind it, in each list, and as a field and a field's name in each object. No such copy may be accepted. Before this fix, the suite found the places of 48.1 item 4 that way, and nothing else.
- It can't see a text whose hash stands beside it in the same payload, such as a node's model. The size of item 3 covers those, and has its own test.
- **Found on the way:** `tests/test_trial_report.py` took one operator for the newcomer whose node does work. Who is drawn follows from the network's name, and the name from the hash of the source, so a change of the source could fail it by chance, as it did once here. It now takes a node that was drawn.
- **The suite.** In processes: 3,249 passed and 1 skipped. With CometBFT: 264 passed.

### 48.4 What it doesn't cover

How many operations someone may send, which only the mempool and the block limit, and in a network with a coin the price. Nor the reports and tools outside the state machine: 48.5 has those.

### 48.5 What a node signed is read in one way everywhere

**Status: Accepted** (2027-01-02), by the owner, as written and built. Proposed 2027-01-02. The owner found the first fault after §48 was merged, and asked for the fix of all. It changes no rule of the ledger.

**The faults.** §47 and 48.2 say how the state machine reads a contribution. Four places outside it still read one in their own way:

1. **Checks run again** (`reproduce_checks`). An answer that is no text, or that UTF-8 can't hold, was given to the check as it was. The ledger says that there was no answer, so the report had a difference where there was none. A text that is no JSON object stopped the whole report, so one solver could keep everybody from checking a ledger that way.
2. **The audit of sealed answers** (`dgi.calibration.audit`): the same.
3. **The reviewer's node.** It failed on a hypothesis that is no JSON object, or no UTF-8. Behind a gateway it then gave its role up as one without an answer, which counts against its own record, and so would each node that took its place. The solver's record had nothing of it.
4. **A checker's own run** (`dgi.asking`) gave the right result, by its own rules.

**The rule.** `dgi.operations.read_contribution` reads every contribution. A reviewer is shown the answer as the ledger has it, and the rationale if that is a text (`shown_to_reviewer`). If there is no answer, it is shown that there is none. The prompt for an ordinary hypothesis is the same as before, to the letter. The provider behind it is no longer given the task's id, the model that answered and the error, which no provider here read.

**The checks.** `tests/test_reading_contributions.py` has solvers sign eight such texts, and for the reviewer also bytes that are no UTF-8. Checks run again find no difference, the audit passes, and the review is recorded with nobody replaced, through a gateway. Before the fix, each of 1 to 3 failed there. Another test looks through the source for code that parses a contribution itself. It finds the four places as they were, but would miss one that is written differently.

**The suite.** In processes: 3,283 passed, 1 skipped and 1 failed, `test_reviewer_never_sees_reference_answers`, which listed the fields that a provider is no longer given. It passes since it lists the two that are left. With CometBFT: 263 passed and 1 failed in its setup, since validator 0 didn't answer. That test passed twice when run alone. The likely cause is older than this fix: the test network frees the ports it has chosen before its validators take them. A validator whose port is taken ends at once, and `wait_ready` passes over it. The failed run's own log was gone, so this was shown only by taking a port on purpose.

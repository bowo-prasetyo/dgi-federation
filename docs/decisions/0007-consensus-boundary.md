# ADR 0007: The consensus boundary: what is replicated, and what stays local

- **Status:** Proposed (2026-12-16). Nothing is built yet. Its check (§9) is fixed here, before any code is written.
- **Date:** 2026-12-16
- **Amended by:** §10, Amendment 1: application lifecycle and crash recovery (proposed); its §10.6, deadlines and the proposer, revised three times (Revision 1: forced inclusion; Revision 2: verifying the reports, §10.6.6; Revision 3: capacity, §10.6.3 items 2, 6 and 11).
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

- **`context`** is what ordering supplies: the block height, the operation's position in the block, and the network id. Nothing else from outside reaches the state machine.
- **`result`** is either *applied*, with the state changed, or *rejected*, with a fixed error code and the state unchanged.
- **It is deterministic.** Two validators with the same state, operation and context get the same result and the same state. It does no I/O and reads no clock, environment or randomness.
- **It keeps everything the handlers keep today:** nodes, workflows, grants, checkpoints, records, signer sequences, operation ids, beacon rounds and calibration sets.
- **It produces a state hash at the end of each block** (the "app hash" in ABCI terms). It is the hash chain of the operations applied so far, as `head_hash` is today, so it adds nothing a Phase 1 replay does not already compute.

All of the following moves into the state machine unchanged: the handler table, the op_id duplicate check, signer sequences, every `_validate_*` and its commit.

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

- **A duplicate is rejected, not an error.** Unsigned operations may be sent by any validator or client (START_HERE §3 item 5). Two copies can reach the same block; the first is applied and the second is rejected as a duplicate.
- **The first synthesis still counts.** Block order, and the order within a block, decide which synthesis is first. Every validator sees the same order, so every validator counts the same one.

### 3.5 The Phase 1 log stays, as a view

The applied operations, in order, written in the Phase 1 entry format, make a log that `dgi verify-ledger` and the replays read as today. The log is derived from the blocks. It is not a second source of truth.

## 4. Time

1. **The clock is block height.** Every rule that counts ledger heights counts blocks: grant `valid_from` and `expires_at`, `seed_delay`, the ADR 0004 deadlines, and the height at which a contribution was recorded.
2. **Operations in the same block share its height.** Where a rule says "the next height" (`height + 1` in today's code), it means the height of the block being executed.
3. **Empty blocks move time forward.** The engine makes blocks at a set interval even when no operation is waiting. A deadline then passes without anyone submitting anything, and a missed deadline is recorded against a height every validator agrees on (ADR 0004 §5).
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

- **The Python side of ABCI.** The published Python ABCI libraries look thinly maintained. The fallback is to speak ABCI's socket protocol directly from CometBFT's protobuf definitions, which is a small amount of code. The build decides which, after a short spike, and records it here.
- **The CometBFT version** is pinned in the build, after the spike, and recorded here.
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
| **Time and randomness** | blocks; `beaconRound` | its block commits | A draw uses only a final beacon round. The rule "the first round at or after h + k" already ensures that. |
| **Epistemic records** | `recordSynthesis`, `revealChecks` (§7), `attestChecks` (§7), `commitCalibration`, `revealCalibration`, `scoreCalibration` | its block commits | As for coordination. In addition, a synthesis record states how its check outcomes were reached (§6.3). |

### 6.3 Settled outcomes

A synthesis record carries one new field, `outcomes`:

- `derived`: the task has no objective check, and the state machine worked the outcomes out from the answers alone (ADR 0006 §7.2 item 3). Nothing is taken on trust.
- `recomputed`: the state machine ran a comparison check itself against the revealed reference (§7.3). Nothing is taken on trust except the supplier's reference.
- `attested`: an executed check whose outcomes were signed by checkers (§7.4). Final in the ledger, and open to reproduction by anyone, since the tests are public after the reveal.

Acceptance policies (ADR 0003) may require a particular kind. Nothing changes for the default policy in this ADR.

## 7. Where the reference answers live

### 7.1 Decision

**Commit before the run, reveal after the answers.** This extends ADR 0001 §17 and §18, which already do this for calibration sets, to every task with a real check. Validators never hold a reference answer or hidden tests before the answers are fixed.

1. **Commit.** When a workflow is registered for a task with a real check, the registration carries a salted hash of the task's checks: the reference answers, or the hidden tests. The requester, or the supplier of the task, keeps the checks and the salt.
2. **Reveal.** `revealChecks` carries the checks and the salt. The state machine accepts it only if:
   - it matches the commitment;
   - every solving role of the workflow (hypothesis, derivation and, if drawn, the third solver) has either recorded its contribution or reached a liveness event (ADR 0004).

   Nothing can then leak to a node that is still answering. The ledger enforces this, as it does for calibration reveals (§17.2 item 4).
3. **Check.** How the outcomes are reached depends on the kind of check (§7.3, §7.4).
4. **Synthesize.** A synthesis is accepted only after its outcomes are settled. The record is recomputed exactly as today (ADR 0006 §2).

A requester who never reveals leaves the workflow without a synthesis. That is a liveness event for the requester, not an outcome. The reveal gets a deadline, in blocks, set in the workflow's requirements, and a workflow past it ends with no status. The default value is left to the build.

### 7.2 Why not the alternatives

- **Validators hold the checks.** The checks would sit wherever a validator and a solver share an operator. Every validator would need the checker environment, and a checker crash or timeout would split the validators and stop the chain.
- **Checkers hold the checks.** It adds a trusted party for comparison checks, which commit and reveal handle with none. Checkers keep a role, but only for executed checks, and only after the reveal (§7.4).
- **Keep the outcomes recorded, as in Phase 1.** It leaves ADR 0006 §3's last row open: a forged outcome with a consistent record is accepted.

### 7.3 Comparison checks: recomputed in the state machine

Comparison checks compare a typed answer with a reference answer: a number, a choice, an expression compared by sympy. After the reveal, the state machine runs the same comparison the workflow runs today (`check`, with code execution off), and records the outcomes as `recomputed`.

This closes ADR 0006 §3's remaining gap for these tasks: a record built on a forged outcome is refused. What remains trusted is the supplier's reference, as in ADR 0001 §18.3: a supplier who seals a wrong answer harms every node that answered rightly.

Two conditions, because the comparison now runs inside consensus:

- **The libraries are pinned.** sympy is part of the application's version (§5.4).
- **The work is bounded, deterministically.** A comparison has a limit counted in work done, not time taken, and gives the same result on every validator when it reaches the limit (the outcome `inconclusive`). A wall-clock timeout is not allowed in the state machine: validators on machines of different speeds would disagree.

### 7.4 Executed checks: attested by checkers

Executed checks run code: hidden tests in a sandbox. They do not run in the state machine: their results depend on the environment and on timeouts, so validators could disagree.

1. After the reveal the hidden tests are public. Any registered **checker** may run them and sign `attestChecks`: the outcomes and the named checker environment.
2. A synthesis on an executed check needs attestations from at least two checkers, from different operators, that agree. Different outcomes leave the check `inconclusive`. The numbers go in the workflow's requirements; these are the defaults.
3. A checker's operator may not hold a solving role in the same workflow.
4. The record's outcomes are `attested`. Anyone can reproduce them (ADR 0006 §2 item 5), now from the ledger alone, since the tests are in it.

### 7.5 What it does not do

- It does not show that a reference answer is right (§7.3).
- It does not stop a supplier leaking checks outside the ledger before the reveal (ADR 0001 §17.3).
- Revealed checks are public, so a task cannot be used as a hidden task twice. Calibration sets already work this way.

## 8. Not decided here

- **The real beacon** (START_HERE §3 item 4). It needs its own ADR: a threshold beacon run by validators, or an external one such as drand, to disclose under spec §16.2. Until then the stand-in stays, behind an interface, and is known to be predictable by anyone with its seed.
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
2. **Validators agree.** In a test, four copies of the state machine fed the same blocks reach the same state hash after every block. In a test, two copies fed the same operations in different blocks, one with one operation per block and one with several, give the same applied-operations order.
3. **Four CometBFT validators** (step 2 of §5.1). The two replays of item 1, run through four validators:
   - give the same tables as item 1, with one operation per block;
   - every validator reaches the same state hash at every height.
4. **One faulty validator of four.**
   - With one validator stopped, the chain keeps making blocks, and a workflow finishes.
   - With one validator proposing a block that holds a forged synthesis (ADR 0006's forged third-solver agreement), the forgery is rejected in the block and the three honest validators agree on the state hash.
5. **Commit and reveal** (§7). In tests:
   - a reveal before every solving role has contributed or reached a liveness event is refused;
   - a reveal that does not match the commitment is refused;
   - a synthesis on a comparison check built on a forged check outcome is refused. This test fails on the code before this ADR, where ADR 0006 §3 accepts it;
   - a synthesis on an executed check with one attestation, or with two from the same operator, is refused.
6. **Deadlines are kept by blocks alone.** In a test on the single-validator orderer, a role whose holder never answers reaches its deadline through empty blocks alone, with no beacon round submitted, and a missed deadline is then recorded.

7. **Commit and reveal keeps honest results.** Commit and reveal changes registrations and adds operations, so the ledger cannot stay identical. The two replays of item 1, run once commit and reveal is built, must give identical experiment tables and evaluation results to item 1, and checks run again must differ in 0 recorded outcomes.

The build comes in this order, each step in its own pull request:
1. the split and the new clock: items 1, 2 and 6, and §10.8 items 1 to 6;
2. commit and reveal: items 5 and 7;
3. CometBFT: items 3 and 4, and §10.8's repeats with real processes (items 3, 6.1 and 6.8) and item 6.9.

## 10. Amendment 1: application lifecycle and crash recovery

- **Status:** Proposed (2026-12-16), from the owner's review of §3 and §5. To be accepted together with this ADR. Nothing is built yet. Its check (§10.8) is fixed here, before any code is written.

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
   2. every operation those reports force (§10.6);
   3. other deadline-sensitive operations (§10.6), in the order they arrived;
   4. the rest of the mempool, in the order it arrived.

   It may leave out an operation that would be rejected, except a forced one; this saves space and is never needed for safety. It changes no state. (Revised with §10.6 Revision 1.)
3. **`ProcessProposal`** (every validator). Checks the proposal's **structure**:
   - every operation decodes and is in canonical encoding;
   - its `op_id` matches its operation and payload;
   - it names this network;
   - the operations and the block are within the size limits.

   It also checks **forced inclusion** (§10.6): the inclusion reports are valid, and every operation they force is in the block or already committed. That check follows §10.6.6. It reads only the proposal, what committed state records (the operation ids, the block hash for h, the validator set at each height) and the commit round for h, which CometBFT has already checked. (Revised with §10.6 Revision 2.)

   It does **not** check whether operations are valid against state. An operation valid when it reached the mempool can be invalid by its turn in the block, after the operations before it are applied; §3.4 keeps it, marked rejected. Validators must also accept and reject a proposal identically, or the chain can stall. Checks that depend only on the proposal and on committed state guarantee that. It changes no state, and may be called several times for blocks that are never decided.
4. **Vote extensions carry inclusion reports, and nothing else** (§10.6). `ExtendVote` returns the validator's report; `VerifyVoteExtension` checks only its form (a list of operation ids within the size limit). (Revised with §10.6 Revision 1; the first version turned vote extensions off.) The beacon ADR (§8) may add validators' shares of a threshold beacon to them.
5. **`FinalizeBlock`.** Applies each operation of the decided block, in order, to the block draft, and returns a result for each, the validator updates and the app hash (§3.1). The block's time is **not** given to the state machine: its context stays height, position and network id. CometBFT puts the app hash in the next block's header, so a validator whose state differs is found one height later.
6. **`Commit`.** Writes the block draft to disk in one atomic step (§10.4), then makes it the committed state. The mempool is then rechecked (`CheckTx`) against the new committed state.

### 10.4 Persistence and crash recovery

1. **What `Commit` writes.** For each block, in one atomic append: its height, its operations with their results (applied, or rejected with a code), and the app hash. Atomic means a temporary file that is flushed to disk and then renamed into place, or one database transaction. Heights on disk have no gaps and no partial blocks.
2. **The applied operations are the Phase 1 log** (§3.5), so the same file serves `dgi verify-ledger`.
3. **Starting up.** CometBFT calls `Info`, and the application answers with its last committed height and app hash. CometBFT then replays from its own block store any block the application lacks, through `FinalizeBlock` and `Commit`.
4. **Two gaps are allowed.** At start, the application is at CometBFT's height, or one block behind it (it stopped between `FinalizeBlock` and `Commit`, or while writing). In any other case, ahead of CometBFT or behind by more than CometBFT can replay, the node refuses to start. It never guesses.
5. **Replaying a block gives the same result.** Applying block H to committed state H − 1 a second time gives the same results and the same app hash. This follows from determinism; §10.8 tests it directly.
6. **State on restart** is rebuilt by applying the written operations from genesis, as `verify_log` does today. Snapshots and state sync are left for later: a new validator replays from genesis.

### 10.5 A rejection is not a crash

Inside `FinalizeBlock` there are two kinds of failure, and they are handled differently.

- **A `RegistryError`** is a rejection by a protocol rule. It is deterministic, so the operation is recorded as rejected with its code and has no effect (§3.4).
- **Any other exception stops the node.** It is never recorded as a rejection, and nothing from the block is written. An unexpected error (a bug, memory running out, a library difference) need not happen on every validator. Recording it as a rejection would make validators disagree without anyone noticing. Stopping is visible, and the app-hash check (§10.3 item 5) catches anything else.

### 10.6 Deadlines and the proposer (amends ADR 0004 §6)

- **Revision 1** (2026-12-16), after the owner's review. It replaces the first version of this section, which is kept in §10.6.5.
- **Revision 2** (2026-12-16), after the owner's review. It adds §10.6.6: how `ProcessProposal` establishes that the reports belong to the commit for h. Revision 1 checked the extensions' signatures against the validator set at h, which a proposer can satisfy with extensions from a round that did not commit. Items 3 and 4 of §10.6.3 and the guarantee of §10.6.4 now point to §10.6.6.
- **Revision 3** (2026-12-16), after the owner's review: capacity. Revisions 1 and 2 let a validator report "oldest first, up to a size limit", and capped forced operations per block with a quota. So an operation held by every honest validator could still go unreported, and the guarantee was conditional on the quota. Worse, a grant holder could exploit it: checkpoints with different contents have different operation ids, and all pass `CheckTx` until one is committed, so one Byzantine role holder could fill every honest extension with its own operations and crowd out an honest checkpoint. Different arrival orders could also split honest reports below the threshold. Revision 3 makes capacity a protocol rule: at most one reported operation per open role (item 2), a cap on open roles (item 11), every reportable operation reported in one order (item 2), and every forced operation included (item 6). The guarantee of §10.6.4 now requires the operation to be the only one its role's holder submitted, not merely held.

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

1. **Deadline-sensitive operations.** Only these can be forced:
   - a checkpoint for an **open role** (item 11), under its grant;
   - a `no_answer` or `withdrawn` event (ADR 0004 §3 item 1) for an open role.

   A deadline-sensitive operation has a maximum size, a consensus parameter. `CheckTx` refuses a larger one, and `ProcessProposal` rejects a proposal holding one. (Revised with Revision 3.)

   Every other operation is ordered as before.
2. **Validators report what they hold, all of it, one per open role.** Each time a validator precommits for a block at height h, in any round, its vote extension (§10.3 item 4) lists its **reportable** operations:
   - a reportable operation is a deadline-sensitive operation it holds in its mempool that passes `CheckTx` against its committed state;
   - **at most one per open role.** If it holds more than one for the same role, it reports the one with the lowest operation id. Only a role's holder or the holder's operator can sign for a role, so extra operations for a role can crowd out only that role's own report;
   - **all of them**, never a selection. The extension's size limit is at least `G_max` operation ids (item 11), so they always fit;
   - **in one order:** by the role's deadline, then by operation id. Honest validators holding the same operations produce the same list, whatever order the operations arrived in.

   (Revised with Revision 3. Revisions 1 and 2 reported "oldest first, up to a size limit".)
3. **The next proposer must include them.** The proposer at h + 1 receives the extended votes of the commit for h. Its block must start with an `inclusionReports` operation that carries them as **full extended votes** (§10.6.6 item 3). The votes that pass §10.6.6 must come from validators holding **more than two thirds** of the voting power at h. After it comes every operation **forced** by them: an operation is forced if extensions signed by **more than a third** of the voting power report it, unless it is already committed.
4. **`ProcessProposal` enforces it.**
   - It verifies every vote by §10.6.6, which binds each one to the commit for h.
   - It checks that the votes that pass carry more than two thirds of the voting power at h.
   - It checks that every forced operation is in the block.

   A block that fails any of these is rejected, and the height goes to another round and another proposer. Each round's proposal is checked the same way.
5. **Why the thresholds hold.** Honest validators hold more than two thirds of the voting power, and the extensions in a block carry more than two thirds. So the honest validators among them carry more than a third, whichever extensions the proposer chose to leave out. An operation reported by **every** honest validator is therefore always forced. Validators below a third of the power, all Byzantine, cannot force anything by themselves.
6. **Every forced operation is included.** There is no per-block quota. At most one operation per open role can be forced, so at most `G_max` per block. Room for them is guaranteed by an invariant on the consensus parameters:

   > `G_max` × the maximum size of a deadline-sensitive operation + the full extended votes of §10.6.6 + the inclusion reports ≤ the block size limit.

   The state machine refuses a genesis file, or a later change of consensus parameters, that breaks it. (Revision 3. Revisions 1 and 2 had a quota on forced operations per block, and the guarantee held only while it was not exceeded.)
7. **The reports are recorded.** `inclusionReports` is an operation in the block. The state machine checks it as `ProcessProposal` did and changes no other state, so the chain keeps a tamper-evident record of which validators held which operations, and when. It is not part of the applied-operations log of §3.5, which keeps the Phase 1 entry format.
8. **Clients send deadline-sensitive operations to every validator directly**, not to one validator to gossip.
9. **The minimum deadline is 3 blocks.** A workflow's `deadline` below it is refused at registration. Three blocks cover: the grant becomes final; the operation reaches the validators before their next precommit; it is forced into the following block.
10. **One validator** (step 1 of §5.1). A proposer cannot censor itself, so the single-validator orderer runs with vote extensions off and puts no `inclusionReports` in its blocks. Phase 1 replays are unchanged.
11. **The open-role cap** (Revision 3).
    - An **open role** is a role whose grant has been issued and has not expired or been revoked, and for which neither a contribution nor a liveness event is recorded.
    - `G_max`, a consensus parameter in the genesis file, caps the number of open roles.
    - The state machine **refuses a draw that would raise the number of open roles above `G_max`**: a new workflow's `roleAssignment`, or an `assignCorroboration` (third solver). It is rejected with its own error code; the workflow is unchanged and its draw can be submitted again later.
    - A **replacement** after a liveness event (ADR 0004 §3 item 3) closes one role as it opens another, so it is never refused. A role moves on even at the cap.
    - The build sets `G_max` after measuring operation sizes. The cap must not bind in the Phase 1 replays, which §9 item 1 checks.

#### 10.6.4 What it guarantees, and what it does not

> **Guarantee.** Byzantine validators holding less than a third of the voting power cannot cause a missed deadline for the deadline-sensitive operation of an open role, if every honest validator held it in its mempool before its **first** precommit at height *deadline − 1*, and the role's holder and its operator submitted no other deadline-sensitive operation for that role.

Every honest validator then reports it (item 2: one per open role, all of them, room guaranteed by item 11), so it is forced (item 5) and included (item 6). The reports that count are bound to the commit for that height by §10.6.6. An honest node submits exactly one deadline-sensitive operation per role, so the last condition holds for it by construction.

(Revision 2: "before precommitting" became "before its first precommit": a validator can precommit in several rounds of one height, and only the commit round's extension counts. Revision 3: "held" now comes with "the only operation for its role", and the condition "while forced operations stay within the quota" is gone, since there is no quota.)

The guarantee does not cover:

- **An operation that does not reach the honest validators.** The node's own network failed, or a partition cut it off. Its deadline can still be missed. That cannot be told apart from a node outage, so it is a liveness event under ADR 0004, and the gate's tolerance (25% of grants) is there for it.
- **An operation that only some honest validators hold.** It may be forced, depending on which extensions the proposer includes, but nothing guarantees it. Sending to every validator (item 8) is how a client avoids this.
- **Delay below the deadline.** A Byzantine proposer can still order operations within its block and delay unforced ones by a block. ADR 0004 already counts only whether a deadline was met.
- **A role whose holder submitted more than one operation for it.** Different validators may then hold different ones, and their reports may split below the threshold. This affects only that role: a holder that floods its own role gives up the guarantee for itself, and for no one else.
- **New work at the cap.** While `G_max` roles are open, new workflows wait (item 11). Running workflows, and roles moving on, are not affected. Who may use the cap is left open (§8).

This sets a floor (3 blocks) for ADR 0004 §6's open default. It does not choose the default.

ABCI++ gives the proposer the vote extensions of the last commit in `PrepareProposal`. The exact field names, the consensus parameter that turns vote extensions on, and their size limits are confirmed in the build spike (§5.4) and recorded here.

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
5. **Count the power.** The voting power of the votes that pass, taken from the set at h, must be more than two thirds of that set's total. Only then are reports counted against the more-than-a-third threshold of §10.6.3 item 3.
6. **The rest of §10.6.3 applies to these votes only.** Forced operations are those that votes carrying more than a third of the voting power at h report.
7. **`FinalizeBlock` checks again.** It repeats items 4 to 6 on the decided block's `inclusionReports`. Under the assumptions of §5.2 this cannot fail, since validators with more than two thirds of the power accepted the block. If it does fail, the operation is marked rejected (§3.4) and nothing is forced, deterministically on every validator.

##### Why it is enough

In the commit round, every honest validator's non-nil precommit is for the committed block: two blocks cannot both gather prevotes from more than two thirds of the voting power while Byzantine validators hold less than a third. Each honest validator precommits at most once per round, so its extension in the commit round is unique, and it was made at or after its first precommit at h. Item 4.2 also turns away a Byzantine validator's vote for any other block. So the honest votes that pass carry more than a third of the power, and each lists every operation its validator held before its first precommit at h. §10.6.3 item 5's argument then holds as written.

##### Details

- **Sign bytes.** The canonical precommit and vote-extension sign bytes must match CometBFT's encoding byte for byte. The build tests them against votes and extensions produced by a real CometBFT node of the pinned version, not against our own reading of the format.
- **Signature rules.** Ed25519 libraries differ on some edge-case signatures. Every validator runs the same pinned library (§5.4), so validators agree with each other. A difference from CometBFT's own rules can change only which votes count, never whether validators agree.
- **No forcing at the first height**, or at the first height after vote extensions are turned on: there is no extended commit before it. Once the chain is running, the minimum deadline of 3 blocks (§10.6.3 item 9) is unaffected.
- **Size.** Full extended votes add a few hundred bytes per validator to each block, and each extension carries up to `G_max` operation ids of 32 bytes (Revision 3). With `G_max` = 1,000 and four validators, that is about 128 KB per block. Both count in the invariant of §10.6.3 item 6. The spike confirms CometBFT's limit on vote-extension size (§5.4), and `G_max` is chosen within it.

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
4. **Unrecoverable gaps are refused.** A node whose written state is ahead of the engine, or behind by more than one block with nothing to replay from, refuses to start.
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

   (Revised with §10.6 Revision 1; the first version tested n simulated validators in rotation against a deadline of n blocks. Items 8 and 9 added with Revision 2. Item 5 replaced and item 10 added with Revision 3.)

With CometBFT (§5.1 step 2):
- item 3 is repeated by stopping one validator's process at each point, and it must rejoin with the same app hash as the others;
- item 6.1 is repeated with real proposers: a validator modified to leave out a reported checkpoint does not stop it being recorded before the deadline;
- item 6.8's round attack is repeated with real votes, from a height that committed in a later round;
- item 6.9 runs.

These items join step 1 of §9's build order (the split and the new clock). Item 6 uses the simulated network there; the CometBFT step repeats items 3, 6.1 and 6.8 with real processes and runs item 6.9.

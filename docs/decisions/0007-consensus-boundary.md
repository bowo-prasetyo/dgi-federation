# ADR 0007: The consensus boundary: what is replicated, and what stays local

- **Status:** Proposed (2026-12-16). Nothing is built yet. Its check (§9) is fixed here, before any code is written.
- **Date:** 2026-12-16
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
1. the split and the new clock: items 1, 2 and 6;
2. commit and reveal: items 5 and 7;
3. CometBFT: items 3 and 4.

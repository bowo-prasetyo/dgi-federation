# ADR 0009: The randomness beacon

- **Status:** **Accepted** (2026-12-23), by the owner, as a design, as written, with the recommended answers to the five decisions of §8. Proposed 2026-12-23. Not built yet. It is the beacon ADR that ADR 0007 §8 and §11.6 item 1 leave open, and the last open item of Phase 2 (START_HERE §3 item 4).
- **Depends on:** [ADR 0007](0007-consensus-boundary.md): the state machine, CometBFT v0.40.1 and its median block time (§17, §12), forced inclusion (§10.6), and the rule for every use of beacon randomness (§11.6 item 1).
- **Date:** 2026-12-23
- **Spec sections:** §6.5 (randomness that no participant controls), §16.2 items 11 and 14 (explicit trust assumptions, dependency transparency)
- **Related:** [ADR 0001](0001-task-scoped-role-assignment.md) §9 and §13 (the stand-in beacon); ADR 0007 §11.5.1 (the identity test's points), Amendment 15 (§32, beacon rounds pruned) and Amendment 17 (§34, the validator set changes by operations)

## 1. Context

Two things draw on beacon randomness: role draws (ADR 0001) and the identity test's points (ADR 0007 §11.5.1 item 3). Both use the stand-in beacon of ADR 0001 §13, whose round r is `H(beacon_seed ‖ r)`. Anyone who knows the seed can compute every future round. So the draws are not manipulation-resistant, and the identity test is turned off (§11.5.1 item 9): every comparison of expressions with variables falls back to attestation.

ADR 0007 §11.6 item 1 fixed what a real beacon must give, before choosing one:

> A use of beacon randomness names its round **by number**, from committed state, at a height its own rule fixes. That height comes after every choice the round must not influence, and the round is published only after that height is committed.

It also showed that naming a round from what is recorded cannot meet this, since nothing forces rounds onto the ledger, and it left two designs open:

- **(a)** a threshold beacon run by the validators, with shares in vote extensions;
- **(b)** an external beacon, with the round named by the block's time.

This ADR chooses one.

## 2. What was found

1. **Design (a) needs a distributed key generation, run again at every change of the validator set.** A threshold value that does not depend on which shares were combined needs a threshold signature scheme with a unique result, such as BLS, and a shared key that no validator holds. Setting one up takes a distributed key generation among the validators. Under Amendment 17 the set changes by ordinary approved operations: admission, removal, power changes, exits and suspensions for double signing. Each change needs the shares redealt, with the threshold weighted by power. Until a redeal finishes, either the old set keeps producing the beacon or nothing does. This is a cryptographic subsystem of its own, with its own liveness failures. The repository has none of it, and the consensus keys (Ed25519) cannot serve: an Ed25519 signature is not unique, so a hash of the shares can be biased by whoever chooses which shares to include.
2. **Design (b) needs no new protocol among the validators.** drand's networks, run by the League of Entropy, publish a round on a fixed schedule: a BLS threshold signature over the round number, made by a threshold of independent members. Anyone can check a round against the network's public key, in one pairing check. Its `quicknet` network publishes a round every 3 s, with unchained rounds: each round signs only its number, so a round can be checked without the one before it.
3. **The block time is fit for the purpose on the pinned CometBFT.** CometBFT v0.40.1 sets a block's time to the median, weighted by power, of the timestamps on the precommits that committed the block before it. It includes the fix for GHSA-xhmq-g59g-c4cv to that median (ADR 0007 §17 item 5). With fewer than a third of the power faulty, a block's time therefore lies between honest validators' clocks at the moment the previous block was committed. Block h+1's time is when block h was committed, by honest clocks.
4. **Today the state machine reads no time** (ADR 0007 §4; `BlockContext` holds none). Design (b) makes the block time an input in exactly one place, the naming of beacon rounds, as §11.6 item 1 foresaw.
5. **A BLS12-381 library is available for the Python versions CI runs.** `py_arkworks_bls12381` (Rust's arkworks, with binary wheels) and `py_ecc` (pure Python, the Ethereum reference) both install from PyPI. `blspy` has no wheel for Python 3.13.
6. **The container that builds this cannot reach drand.** drand's HTTP relays are not on its network allowlist, so tests cannot fetch live rounds. drand's own repositories on GitHub carry quicknet's chain information and published rounds as test data, and those can be read.

## 3. Decision

1. **The beacon is drand's `quicknet`** (design (b); owner's decisions 1 and 2). The genesis names it by its chain information:
   - the chain hash;
   - the public key;
   - the genesis time;
   - the period (3 s);
   - the scheme, `bls-unchained-g1-rfc9380`.

   The build checks these values against drand's published chain information and records them here.
   - Round r is due at `due(r) = genesis_time + (r − 1) · period`.
   - Its signature is a BLS signature on G1 over SHA-256 of r as 8 big-endian bytes.
   - Its value is SHA-256 of the signature, as drand defines it.

   A network's genesis names either this beacon or the stand-in (item 9), never both. Nothing can change it later, short of a new genesis.

2. **The block time enters the state machine.**
   - `BlockContext` gains `time_ms`: on CometBFT, the header time that `FinalizeBlock` receives; on the in-process orderers, the engine's clock.
   - It is read only by the naming rule of item 3 and by its record. Deadlines, windows and every other rule stay counted in heights.

3. **How a use names its round.** For a use whose choices are fixed in block h:
   - **Naming.** In block h, the use names r_h: the first round due at or after `t_h + beacon_margin`, where t_h is block h's time.
   - **Standing.** The naming stands if `t_{h+1} + beacon_skew ≤ due(r_h)`. In words: block h was committed, by the honest validators' clocks, at least `beacon_skew` before r_h was due.
   - **Renaming.** Otherwise r_h is void. In block h+1 the use names r_{h+1} from t_{h+1} by the same rule, and that naming is checked in block h+2.
   - **Rounds are named by number, never by "the first recorded after".** The record of the use keeps each round it named, with the heights and block times, so anyone can check the naming from the ledger.

   Why it meets §11.6 item 1:
   - **Unknown when the choices are fixed.** drand publishes a round no earlier than its due time, unless a threshold of its members collude (item 8). By §2 item 3, t_{h+1} lies within the honest validators' clocks at the moment block h was committed. A round that stands is due at least `beacon_skew` after t_{h+1}, and `beacon_skew` bounds the difference between honest clocks and drand's. So it was still unpublished when the choices it must not influence became final.
   - **Unchosen by the requester.** No requester, node or proposer chooses the round: it is fixed by the block time, which no coalition below a third of the power can move outside the honest clocks.
   - **The margin.** `beacon_margin` covers the time from a block's time to its commit (one block interval and its consensus) and drand's publication delay. `beacon_skew` bounds the difference between honest clocks and drand's.

4. **The two uses, with their heights** (ADR 0007 §11.6 item 1's table):

   | Use | Choices fixed in | Round named in | Recorded as |
   |---|---|---|---|
   | Role draws | the workflow's registration block h | h; stands or is renamed at h+1 | the assignment's `seed`: round, value, h, t_h and t_{h+1} |
   | Identity-test points | the reveal's block h_rev | h_rev; stands or is renamed at h_rev+1 | the settlement's r\*, with the same fields |

   Under drand the draw no longer uses `seed_delay`. The field stays in the workflow body for the stand-in, and on a drand network it must be 1. The assignment window (Amendment 15) counts from the height at which the round stood.

5. **Rounds reach the ledger by `beaconRound`, from anyone.**
   - **The payload.** It carries the round number and its signature. The state machine verifies the signature against the genesis's public key, and refuses a round that no waiting use names. Rounds therefore cannot be flooded onto the ledger, and each accepted round is needed.
   - **Who submits.** Validators' and runners' nodes fetch rounds from drand's HTTP relays and submit them. A `beaconRound` is forced like any reported operation (ADR 0007 §10.6), so a proposer cannot keep a named round out.
   - **What a use keeps.** Each use copies the value into its own record, as role assignments already do (Amendment 15, §32.3 item 1). A round is removed once no waiting use names it.
   - **Pruning.** Pruning by height (§32.3 item 2) becomes pruning by use. `beacon_head` and `beacon_next` give way to a map from round number to its value, holding at most one entry per waiting use.

6. **What a use does while its round is missing.**
   - A draw waits, as it waits today for its seed. If the round is never recorded, the workflow ends unassigned when its assignment window closes (Amendment 15).
   - A settlement waits in the settlement queue (§11.5.2) until r\* is recorded. Its reveal deadline is unaffected.
   - Neither use falls back to another source of randomness.

7. **The identity test runs under drand** (§11.5.1, the condition of item 9 met):
   - `IDENTITY_TEST_BEACON` names the beacon in the genesis.
   - Comparisons with variables are settled by the test, with method `identity_test` and log₂ ε as before.
   - The record names drand's chain hash and round, and the assumptions of §11.5.1 item 6, with "a threshold of the League of Entropy's members" in place of "a coalition with a third of the voting power".

8. **The trust assumption, stated** (spec §16.2 items 11 and 14). The beacon's unpredictability rests on drand, not on the validators: on its threshold of independent members, and on BLS on BLS12-381. A collusion of that threshold could know rounds early. Such a collusion could then:
   - steer role draws, by timing registrations;
   - make wrong answers pass the identity test, by revealing only when the points miss.

   The validators cannot do either, whatever their power, short of stalling consensus (§4). The dependency is disclosed in the genesis, in every record that uses a round, and in the README's list of external dependencies.

9. **The stand-in stays for local and mock networks.**
   - A genesis that names `local-standin-beacon` works as today: the same rounds, the same draws, no identity test (§11.5.1 item 9).
   - The mock evaluation, the experiments, their replays and CI's mock runs are unchanged, so earlier results stay reproducible.
   - A drand network refuses stand-in rounds, and a stand-in network refuses drand rounds.

10. **Parameters, in the genesis** (as ADR 0007 §34.3 item 10):

    | Parameter | Default | Why |
    |---|---|---|
    | `beacon_margin_ms` | 15,000 | Owner's decision 3. Five quicknet rounds: ten 1 s blocks with consensus, plus drand's publication delay, with room. A draw waits about this long after registration. |
    | `beacon_skew_ms` | 5,000 | Owner's decision 3. The clock difference tolerated between honest validators and drand. NTP keeps it under a second; this is five times that. |

    `check_params` requires `beacon_skew_ms < beacon_margin_ms`, and both below the assignment window's span at the block interval.

11. **The library** (owner's decision 5): `py_arkworks_bls12381`, pinned, for verification in the state machine. `py_ecc` checks the same rounds in tests only, as an independent implementation. Both are listed as dependencies under §16.2 item 14.

12. **What it changes in ADR 0007,** once accepted:
    - **The trust assumption.** §11.5.1 items 3 and 6 and §11.6 item 1 state the assumption as "a coalition with less than a third of the voting power". Under drand it reads "a threshold of drand's members", and for the choice of round, "a coalition with less than a third of the voting power".
    - **Item 9 of §11.5.1** (no identity test under the stand-in) holds only on networks that name the stand-in.
    - **Vote extensions** (§12 item 4) still carry inclusion reports and nothing else.

## 4. What it proves, and what it does not

- **Proved by the ledger:**
  - which round each use named, from which block time, and whether it stood or was renamed;
  - that the round's signature verifies against the genesis's drand key;
  - that the draw and the points follow from that round's value.
- **Proved by the rule:** under the assumptions of item 3, no requester, node, proposer or coalition below a third of the power can know a round's value before the choices it must not influence are final, or choose which round is used.
- **Not proved:**
  - that drand's members did not collude (item 8);
  - that honest clocks were within `beacon_skew_ms` of drand's.
- **Not covered: a stall at the boundary.**
  - **The scenario.** Block h is committed close to `due(r_h) − beacon_skew`, so that the honest precommit times for block h straddle that point. The next proposer then chooses, by the precommits it includes, whether r_h stands.
  - **When it can see r_h.** Only if it proposes block h+1 after r_h is due, that is, more than `beacon_skew` after block h was committed.
  - **What it gains.** A coalition that can delay consensus by about `beacon_margin − beacon_skew` at one height and `beacon_skew` at the next can choose between two rounds for that height's uses: one bit.
  - **Why it is visible.** Both delays show in the block times. The record keeps t_h and t_{h+1}, so a use whose round was renamed, or that stood narrowly, can be found from the ledger.
  - **Why it is not closed.** Closing it would need a further check at h+2, which has the same boundary one block later. The rule rests on partial synchrony: honest validators commit within `beacon_margin − beacon_skew` of a block's time.
- **Unchanged:** a requester can still decline to register, or to reveal, and the deadlines and gates of ADR 0004 and ADR 0007 §11.4 still record it. What it cannot do is decide after seeing the round.

## 5. Checks, fixed before the build

1. **Verification:**
   - quicknet's published rounds, taken from drand's repositories, verify under both libraries;
   - a round with a changed signature, round number or key is refused;
   - a round signed by a test key verifies only on a network whose genesis names that key.
2. **Naming and standing:**
   - a draw names the first round due at or after `t_h + beacon_margin`;
   - it stands when `t_{h+1} + beacon_skew ≤ due(r_h)`;
   - otherwise it is renamed from t_{h+1}, and the record shows both namings;
   - a `beaconRound` that no waiting use names is refused;
   - a draw never uses a round named from what was recorded.
3. **Unpredictability on the simulated network.** Validators get clocks of their own, and a faulty third of the power sets theirs to any value.
   - Block times stay within the honest clocks, so the named round stays in the future of every honest clock at the commit, whatever the faulty validators do.
   - An adversary that controls when rounds are recorded, and which recorded rounds proposers include, cannot change the round any use names.
4. **The boundary case of §4:** with consensus delayed past `beacon_margin − beacon_skew` at one height, the naming is void and renamed, and the record shows it. With no delay, nothing is renamed.
5. **Waiting:**
   - a draw whose round is not yet recorded waits, and is assigned once it is;
   - one whose round never comes ends unassigned when its window closes;
   - a settlement waits in the queue for r\*.
6. **The identity test:**
   - with drand rounds, a comparison of expressions with variables is settled `identity_test`, with log₂ ε;
   - a wrong answer built to agree at the points of a different round is found to differ;
   - under the stand-in, nothing changes from today (§11.7 item 7).
7. **Forced inclusion:** a named `beaconRound` that every proposer leaves out is forced in by the reports, as any operation is.
8. **On CometBFT,** with four validators and a test beacon signing rounds on drand's schedule with its own key:
   - a workflow is registered;
   - its round is named from the header time, recorded and verified;
   - the draw is the same on every validator;
   - a reveal's identity test runs on its r\*;
   - every validator ends with the same app hash.
9. **State sync and restarts:** a snapshot taken while uses wait for their rounds restores the same state (ADR 0007 §35.5 item 1), and a restarted node names the same rounds.
10. **Nothing else changes:** under the stand-in, the whole suite, CI's mock runs and the mock comparison against `main` are unchanged.
11. **Cost:** the time to verify a round in the state machine, measured on the build machine, and the bytes a recorded round adds to the state.

## 6. Considered and not chosen

- **Design (a), a threshold beacon run by the validators** (§2 item 1). It keeps the trust inside the federation, and no outside service can stop it. It needs:
  - a distributed key generation;
  - redealing at every validator-set change, with thresholds weighted by power;
  - share keys apart from the consensus keys;
  - a rule for what happens while a redeal is under way.

  Each is a design of its own, and none exists here. It is the natural next step if the federation will not depend on drand, and it can replace (b) by a later amendment, with the same naming rule for its uses.
- **Both together**, with the value the hash of drand's round and the validators' threshold value. Neither alone could then bias it, but it needs all of (a).
- **drand's default network** (30 s rounds, chained). It has the same trust, but rounds come every 30 s rather than 3 s, so a draw waits ten times as long. Its chained rounds also need the previous signature to check.
- **Naming the round from what is recorded.** ADR 0007 §11.6 item 1 shows it fails: the highest round recorded can lag the rounds published by any amount.
- **Commit and reveal among the validators.** The last to reveal can withhold, and so choose between two values.
- **A value the proposer computes,** such as a VRF over the height. The proposer can withhold its block, and so choose between its value and the next proposer's.
- **The block hash as randomness.** The proposer chooses the block's contents, and so grinds the hash.
- **Proposer-based timestamps** (PBTS), in CometBFT's later versions. They give a block the proposer's time, checked for timeliness, which would shrink the boundary case of §4. They are not in the pinned version, and the median time suffices.

## 7. What it does not settle

1. **Independence from drand.** If drand stops, draws and identity tests wait, and their windows end them. A fallback beacon, or design (a), would need its own decision.
2. **Clock health.** Validators are assumed to keep clocks within `beacon_skew_ms` of drand's. The node software can warn when its clock drifts, but the protocol does not check clocks.
3. **Many rounds a block.** Each use names one round. A future use that needs several (more points, say) derives them from one round's value, as the identity test already does with its points.
4. **Encrypted reveals.** ADR 0007 §11.4 item 4 left to this ADR the threshold keys that could decrypt the checks without the requester. drand brings none the validators hold. drand's timelock encryption, to a round, could serve instead, and needs its own decision.
5. **A change of beacon.** Moving a running network from drand to design (a), or to another drand network, needs a new genesis or an upgrade procedure. Neither exists yet.

## 8. The owner's decisions

The owner took the recommended answer to each, on 2026-12-23.

1. **Which design.** Recommended: **(b), drand, with the round named by the block time** (§3). The alternative is (a), the validators' threshold beacon (§6), which keeps the trust in the federation but needs a key generation redone at every change of the set.
2. **Which drand network.** Recommended: **`quicknet`**, with 3 s unchained rounds. The alternative is the default network, with 30 s chained rounds.
3. **The margins.** Recommended: **`beacon_margin_ms` 15,000 and `beacon_skew_ms` 5,000** (§3 item 10). Larger values narrow the boundary case of §4 and make draws wait longer.
4. **The stand-in.** Recommended: **keep it for local and mock networks**, named in the genesis, with no identity test (§3 item 9), so that earlier results stay reproducible. The alternative is to remove it, which changes every mock run's draws.
5. **The library.** Recommended: **`py_arkworks_bls12381` in the state machine, with `py_ecc` as an independent check in tests** (§3 item 11). The alternative is `py_ecc` alone, which is pure Python and slower; the build measures both (§5 item 11).

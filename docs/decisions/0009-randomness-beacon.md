# ADR 0009: The randomness beacon

- **Status:** **Accepted** (2026-12-23), by the owner, as a design, as written, with the recommended answers to the five decisions of §8. Proposed 2026-12-23. **Built**; its build record (§9) was accepted on 2026-12-23. Fixes to the build, found after acceptance (§9 items 25 to 32), were accepted on 2026-12-23. Further fixes (§9 items 33 to 38) were accepted on 2026-12-23. A further fix (§9 items 39 to 41) was accepted on 2026-12-23. **Amendment 1** (§10: candidate rounds and the identity test's bound) was accepted on 2026-12-23, with option (a) of §10.4 item 6; built on 2026-12-23; its build record (§10.7) was accepted on 2026-12-23. **Amendment 2** (§11: the beacon backlog as a measured trade-off) was accepted on 2026-12-24, with option (a) of §11.7 item 1 and C's default of 64; built on 2026-12-24; its build record (§11.9) was accepted on 2026-12-24. A fix to the build (§11.10: the cap counts signature checks) was accepted on 2026-12-24. Fixes for bounded relayers (§11.11) were accepted on 2026-12-24. A fix to the relay command (§11.12: only accepted rounds count as submitted) was accepted on 2026-12-24. A fix capping abandoned relay requests (§11.13) was accepted on 2026-12-25. It is the beacon ADR that ADR 0007 §8 and §11.6 item 1 leave open, and the last open item of Phase 2 (START_HERE §3 item 4).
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
  - **What the record states about it** (Amendment 1, §10). Each use counts its candidate rounds from the ledger, and an identity test's stated bound is k · ε over its k candidates, so the choice this case gives is covered by the bound rather than assumed away.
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

## 9. Build record

- **Status:** **Accepted** (2026-12-23), by the owner, as written, with the additions and departures of items 14 to 22. Proposed 2026-12-23, with the build.

**What is built**

1. **The beacon module** (`src/dgi/beacon.py`). `DrandChain` holds a drand network's chain information and checks it: the chain hash and public key as lowercase hex, the key a point of G2's subgroup, the scheme `bls-unchained-g1-rfc9380` only. `due_ms(r)` is `genesis_time + (r − 1) · period` in milliseconds; `first_due_at_or_after(t)` is the naming rule's round. `verify(r, signature)` checks drand's scheme with `py_arkworks_bls12381`: the signature decompressed on G1 and in its subgroup, H(m) hashed to G1 by RFC 9380 with drand's tag over m = SHA-256(r as 8 big-endian bytes), and e(S, G2) = e(H(m), PK). Malformed input is refused, never raised. `value(signature)` is SHA-256 of the signature. `quicknet()` gives quicknet's chain information:
   - chain hash `52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971`;
   - public key `83cf0f2896adee7eb8b5f01fcad3912212c437e0073e911fb90022d3e760183c8c4b450b6a0a6c3ac6a5776a2d1064510d1fec758c921cc22b0e17e63aaf4bcb5ed66304de9cf809bd274ca73bab4af5a6e9c76a4bc09e76eae8991ef5ece45a`;
   - genesis time 1692803367, period 3 s, scheme `bls-unchained-g1-rfc9380`.

   These are the values drand's own clients carry (drand-client 1.4.2 and tlock-js 0.9.0, from npm), with the same group hash `f477d5c8…5d3e`. `TestBeacon` signs rounds with a key of its own on the same scheme, for tests and local networks. `HttpRelay` fetches a round from drand's relays and verifies it before returning it.
2. **The genesis names the beacon** (§3 item 1). `Genesis.beacon` is a `DrandChain` or None, the stand-in. It enters `to_dict`, and so the genesis hash, only when set, so every stand-in genesis and its hash are unchanged. The CometBFT genesis carries it as `app_state.dgi.beacon`, with `source: drand`; `load_genesis` checks it.
3. **The block time** (§3 item 2). `Block` and `BlockContext` gain `time_ms`. On a drand network:
   - on CometBFT, the adapter takes it from the header time of PrepareProposal's, ProcessProposal's and FinalizeBlock's requests;
   - the in-process orderer takes it from its clock, kept increasing;
   - the simulated network gives each validator a clock (the true time plus an offset a test sets), and a block's time is the power-weighted median of the clocks of the precommits that committed the block before it, as CometBFT's `weightedMedian`.

   `time_ms` enters the block's header, and so its hash, only when set. A proposal is refused if it carries a time on a stand-in network, or none on a drand network. Only the naming rule reads it.
4. **The naming rule** (§3 item 3), in `BeaconRules`, mixed into the state machine. A use names `[h, t_h, r]` with r the first round due at or after `t_h + beacon_margin_ms`. At the end of each later block, `_check_namings` checks each naming not yet stood: it stands if `t + beacon_skew_ms ≤ due(r)`, with t that block's time, and is renamed from t otherwise. The use keeps every naming, its height and block time, and `stood_at` and `stood_time_ms`.
5. **The two uses** (§3 item 4).
   - **Draws.** On a drand network, `seed_delay` must be 1. Registration names the draw's round. `seed_for` gives the round once its naming stood and it is recorded. The assignment's `seed` holds the source, chain hash, round, value, height recorded, every naming, `stood_at` and `stood_time_ms`. The assignment window is scheduled when the naming stands, at `stood_at + assignment_window`, and `assignment_deadline` reads it.
   - **Identity-test points.** The reveal names r\*. When the workflow reaches the front of the settlement queue, its round goes into its checks as `beacon` and the identity test runs on it (`bounded.Beacon` with r\*'s value).
6. **`beaconRound` on a drand network** (§3 item 5) carries the network id, `source: drand`, the round and the signature. It is refused unless a waiting use names the round, if the round is already recorded, or if the signature does not verify against the genesis's key. Recorded rounds are kept in `drand_rounds` while a use names them. `beacon_wanted` counts the uses naming each round; a round no use names any more is dropped. The stand-in's `beacons`, `beacon_head` and `beacon_next` stay for stand-in networks.
7. **Forced like a role's operation** (§3 item 5). A drand `beaconRound` is reported and forced as deadline-sensitive operations are (ADR 0007 §10.6), under the key `beacon_round_key(r)`. `roles_with_deadline` lists the named rounds not yet recorded after every role, the lowest first, in the room the roles leave under G_max (item 16).
8. **Waiting** (§3 item 6). A draw waits for its round; one whose round never comes ends unassigned when its window closes, and its use and round are dropped. A settlement whose comparisons need the identity test waits at the front of the queue until r\* is recorded, with no other source of randomness; one whose comparisons have no variables does not wait (item 17).
9. **The identity test runs under drand** (§3 item 7). Comparisons with variables settle `identity_test` with log₂ ε as before. `settlement_report` names, when drand rounds were used, the source, the rounds by chain hash, and the assumption, `DRAND_ASSUMPTION`.
10. **Parameters** (§3 item 10): `beacon_margin_ms` 15,000 and `beacon_skew_ms` 5,000. `check_params` requires both positive, skew below margin, and margin below `assignment_window × block_interval_ms`.
11. **Libraries** (§3 item 11): `py-arkworks-bls12381==0.5.0` in the dependencies; `py_ecc==8.0.0` in a new `test` extra, which CI installs.
12. **The runner relays rounds** (§3 item 5). `WorkflowRunner.beacon_source` (an `HttpRelay`, say) gives a named round's signature once drand has published it; the runner relays it and lets blocks pass meanwhile. On a drand network a runner without one, or in replay mode, stops with an error rather than wait for ever.
13. **Disclosure** (§3 items 8 and 12). The README gains a list of external dependencies, with drand's trust assumption. ADR 0007 §11.5.1 items 3, 6 and 9 and §11.6 item 1 gain the notes of §3 item 12.

**Additions and departures, for the owner to decide**

14. **No real quicknet round was verified** (§5 check 1, first point). drand's relays are not reachable from where this was built, drand's repositories are outside this build's access, and no package with published rounds could be fetched. Verification is checked instead by:
    - the RFC 9380 test vector for hashing to G1, in both libraries;
    - a test key's signature, identical in both libraries, and drand's pairing equation checked in each;
    - quicknet's chain information, as two of drand's own clients carry it, and its key, which decodes to a point of G2's subgroup.

    A live check, where drand is reachable:
    ```
    python -c "from dgi.beacon import quicknet, HttpRelay; q = quicknet(); r = q.first_due_at_or_after(__import__('time').time_ns() // 10**6) - 2; print(r, HttpRelay(q)(r) is not None)"
    ```
    It prints the round and `True` if quicknet's published round verifies. The owner may want it run before a drand network is started.
15. **The assignment window waits for the naming to stand.** §3 item 4 counts the window from the height at which the round stood. Until then no window is scheduled. With honest clocks a naming stands at the next block or the one after, so this differs from registration plus one by a block or two.
16. **Forced rounds only in the room G_max leaves.** Forcing every named round could exceed the bounds of ADR 0007 §10.6.3 item 6, which count G_max operations. Rounds are forced, lowest first, only in the room the open and answer-pending roles leave under G_max, and sort after every role. With every role taken, a named round waits for room. It is still included by any honest proposer, as any operation is.
17. **A settlement waits for r\* only when it needs it.** A comparison without variables is exact and uses no points. A workflow whose comparisons need no identity test settles at once, with `beacon` None in its checks. Deciding this runs the comparison without a round (`bounded.NeedsBeacon`, a `NotCovered`), at most once per block while the workflow waits.
18. **`IDENTITY_TEST_BEACON` stays None, the stand-in's value.** On a drand network the state machine uses r\* from the workflow's checks (`_points_beacon`), so there is no constant to name the beacon.
19. **The application does not check that block times increase.** CometBFT does, and the in-process orderer and the simulated network keep them increasing. The state machine reads the time it is given.
20. **The Phase 1 log replay (`verify_log`) is for stand-in networks.** The log holds no block times, so it cannot replay a drand network's namings. A drand network's own blocks carry them, and a restarted orderer replays them (check 9).
21. **On CometBFT the check covers the draw, not a reveal's identity test** (§5 check 8, fourth point). The identity test on r\* is checked in process, where the code is the same.
22. **`/workflow` shows a drand network's beacon uses and seed**, for the CometBFT test.

**Tests**

| Check (§5) | Test | Result |
|---|---|---|
| 1: verification | `tests/test_beacon.py::test_hash_to_g1_matches_rfc9380_in_both_libraries`, `::test_a_test_round_verifies_and_both_libraries_agree_on_it`, `::test_tampered_rounds_are_refused`, `::test_a_test_key_verifies_only_on_its_own_chain`, `::test_quicknet_chain_information_is_as_drand_publishes_it`, `::test_malformed_chain_information_is_refused`, `::test_beacon_rounds_are_refused_unless_named_verified_and_new` | passes; no real quicknet round (item 14) |
| 2: naming and standing | `::test_a_draw_names_its_round_at_registration_and_it_stands_at_the_next_block`, `::test_a_naming_whose_next_block_comes_too_late_is_renamed_and_its_round_refused`, `::test_the_standing_rule_is_exact_at_the_skew`, `::test_seed_delay_must_be_one_on_a_drand_network` | passes |
| 3: clocks with a faulty third | `::test_block_time_is_the_weighted_median_of_honest_clocks_with_a_faulty_third`; rounds named by number, a round no use names refused (check 2) | passes |
| 4: a stall at the boundary | `::test_a_stall_after_the_registration_block_renames_and_the_new_round_is_named_by_the_late_block`, `::test_the_standing_rule_is_exact_at_the_skew` | passes |
| 5: waiting | `::test_a_draw_names_its_round_at_registration_and_it_stands_at_the_next_block`, `::test_a_draw_whose_round_is_never_recorded_ends_unassigned_at_its_window`, `::test_the_identity_test_runs_on_r_star_and_settlement_waits_for_it`, `::test_exact_comparisons_do_not_wait_for_r_star`, `::test_a_runner_without_a_beacon_source_refuses_rather_than_waits` | passes |
| 6: the identity test | `::test_the_identity_test_runs_on_r_star_and_settlement_waits_for_it`, `::test_a_wrong_expression_is_caught_by_the_identity_test_on_r_star`, `::test_an_answer_built_to_pass_at_another_rounds_points_is_found_to_differ_at_r_star`, `::test_the_runner_relays_the_named_rounds_and_settles_by_the_identity_test`, `::test_a_settlement_report_names_drand_rounds_and_the_assumption`; under the stand-in, `tests/test_bounded.py` and `tests/test_settlement.py` unchanged | passes |
| 7: forced inclusion | `::test_a_named_round_left_out_by_a_proposer_is_forced`, `::test_forced_rounds_stay_within_the_room_g_max_leaves` | passes |
| 8: CometBFT | `tests/test_cometbft_beacon.py::test_a_draw_names_its_round_from_header_times_and_uses_the_verified_round` | passes; the draw only (item 21) |
| 9: state sync and restarts | `::test_waiting_uses_survive_a_snapshot`, `::test_a_restarted_orderer_replays_block_times_and_namings`; `tests/test_state_sync.py::test_every_collection_round_trips_with_its_types` with the new fields | passes |
| 10: nothing else changes | the whole suite, the mock comparison against `main`; `::test_a_stand_in_genesis_keeps_its_form_and_hash_and_a_drand_genesis_names_the_beacon`, `::test_a_stand_in_network_refuses_drand_rounds`, `::test_a_stand_in_simulated_network_carries_no_block_time` | item 24 |
| 11: cost | `::test_verifying_a_round_costs_milliseconds`; item 23 | passes |

**Measurements and the whole suite**

23. **Cost**, on the build machine, while the suite ran: verifying a round takes 2.6 ms with `py_arkworks_bls12381` and 0.49 s with `py_ecc`. A recorded round adds about 92 bytes to the state (its value and height), a waiting use about 140 (its namings, with height, time and round each), and a `beaconRound` operation is about 170 bytes.
24. **The suite:** 1,317 tests (37 new), all pass, none skipped, the CometBFT tests included. One existing test changed: `tests/test_state_tree.py`'s populated state fills the new collections, so that the round trip of ADR 0007 §35.5 item 1 covers them. The mock comparison against `main` (1e08866): the experiment is identical; the evaluation differs only in the runtime provenance id, as the software changed, and the ledger's head hash. Ruff finds nothing new in the changed files (`src/dgi/config.py`'s unsorted imports were there before).

**Fixes to the build, found after acceptance (2026-12-23)**

- **Status:** **Accepted** (2026-12-23), by the owner, as written. Proposed 2026-12-23. Three defects in the startup and relaying paths, found by the owner's review of the merged build. None changes the state machine's rules, the genesis's form or any hash.

25. **The runner was given no beacon source** (finding A). `build_federation(beacon=...)` named the chain in the genesis but left `Workflow.beacon_source` unset, so a drand workflow stopped at its draw with "needs … a beacon source". Only the tests set it. Now `build_federation` sets it to `HttpRelay(beacon)` whenever a beacon is given. A new `beacon_source` argument names another source, such as a test beacon. `DGI_DRAND_RELAYS` (comma-separated URLs) replaces drand's own relays, for runners, validators and `dgi beacon-relay` alike.
26. **`DGI_ORDERER=cometbft` dropped the beacon** (finding B). `start_network_orderer` took no beacon, so its validators' genesis named the stand-in. `LocalRegistry` then ran the orderer's state machine and never compared it with the genesis it was given. A federation asked for drand therefore ran as a stand-in network, without saying so. Now:
    - `start_network_orderer(..., beacon=)` passes the chain into `LocalNet`'s genesis;
    - `LocalRegistry` refuses, at startup, an orderer whose genesis differs from the one it was given in network id, checker operators or beacon. Consensus parameters are left out of the comparison: the CometBFT orderer sets its own block interval and vote extensions.
27. **Liveness rested on the requester** (finding C). §3 item 5 says validators' and runners' nodes relay rounds. The build relayed only from the runner, and only for the workflow it was running. A requester that revealed and then stopped therefore left r\* unrecorded. Settlement is in queue order (Amendment 9), so every workflow behind it waited too. The queue's order is unchanged: drand publishes rounds in order, so a missing earlier round means nobody relayed it, not that it does not exist yet. The relaying is fixed instead, so that one relayer is enough and the requester is not needed:
    - **The rounds waited on.** `relayable_rounds(state)` is each stood use's named round not yet recorded, lowest first. Rounds of namings that have not stood are left out: they may yet be renamed.
    - **Validators.** On a drand network each validator's application runs a `RoundRelay`. A background thread fetches each round waited on once it is due, from `HttpRelay`, verifies it and keeps it. A proposer adds the rounds it holds to its block, after the forced operations and within the size limit. Fetching happens outside the state machine, and which operations a proposal carries is the proposer's own choice, within what forcing requires, so nothing deterministic depends on the network. Each round is still verified when its block is applied. A round the state no longer waits on is dropped from the relay. The CometBFT application starts the relay at startup.
    - **The runner** relays every round waited on, not only its own workflow's. A round recorded meanwhile by a validator is skipped.
    - **Anyone else.** `dgi beacon-relay --rpc <node>` asks a node for its chain and the rounds waited on (the new ABCI query `/beacon`), fetches them, verifies them and submits them. With `--every <seconds>` it keeps running.

    One honest validator that can reach a drand relay is now enough for every named round to be recorded, as forcing already made one honest proposer enough to include a submitted round. A drand outage still stalls settlement until drand recovers (§7 item 1).
28. **The single-validator orderer starts no relay thread.** Its only validator is the runner's own process, which relays (item 27). `Application.start_beacon_relay` is there for any orderer that wants one.
29. **A relay's malformed answer is skipped.** `HttpRelay` read a reply that was JSON but not an object as an error and stopped; it now tries the next relay.
30. **The CometBFT tests compare app hashes at a common height.** The original test of check 8 compared each validator's latest app hash, which can differ while a validator is one block behind. A first run of the new test failed this way. The tests now compare the app hash in the next block's header at the lowest height every validator has committed, as `tests/test_cometbft.py` does.
31. **Tests.**

| Finding | Test | Result |
|---|---|---|
| A | `tests/test_beacon.py::test_build_federation_gives_the_runner_a_beacon_source`, `::test_the_relays_can_be_named_by_the_environment`, `::test_a_workflow_runs_on_drand_from_build_federation_alone` | passes |
| B | `::test_a_registry_refuses_an_orderer_whose_genesis_differs_from_the_one_asked_for`; `tests/test_cometbft_beacon.py::test_the_cometbft_orderer_starts_on_the_drand_genesis_asked_for` | passes |
| C | `::test_relayable_rounds_are_the_stood_uses_unrecorded_rounds`, `::test_a_validator_relays_r_star_after_the_requester_stops`, `::test_a_relay_keeps_only_rounds_that_verify`, `::test_one_validator_with_a_relay_is_enough_on_a_network`; on CometBFT, `test_a_draw_names_its_round_from_header_times_and_uses_the_verified_round` (nobody submits the round: the validators fetch it from a local stand-in for drand's relays and record it) and `::test_beacon_relay_relays_for_validators_that_reach_no_relay` | passes |

32. **The suite:** 1,327 tests (10 new), all pass, none skipped, the CometBFT tests included. The mock comparison against `main` (0044227): the experiment is identical; the evaluation differs only in the runtime provenance id and the hashes that follow from it. Ruff finds nothing new in the changed files.

**Further fixes to the build (2026-12-23)**

- **Status:** **Accepted** (2026-12-23), by the owner, as written. Proposed 2026-12-23. Three issues found by the owner's review after Amendment 1 was merged. One adds a state collection (item 33); none changes what the state machine accepts or refuses.

33. **Relaying read every outstanding use** (finding A). `relayable_rounds` walked all beacon uses, up to two per workflow, and validators' relay threads call it every second. A stalled settlement queue can hold thousands of uses. The state now keeps `beacon_relayable`: for each round not yet recorded, how many uses whose naming stood name it. It is updated when a naming stands, when its round is recorded and when a use is released. `check_indexes` checks it against the uses, and it is a state collection, so it is in the app hash and in snapshots. `relayable_rounds` reads it, so its cost follows distinct rounds, not uses. There is at most one distinct round per naming block, so outstanding rounds grow only while rounds go unrecorded: during a drand outage, by at most one per period (3 s).
34. **Forcing sorted every outstanding round** (finding A). `_forceable_rounds` sorted all wanted, unrecorded rounds to take the lowest few, and `role_of` called it for each `beaconRound` in a block, counting the open roles each time. Now `_forceable_rounds` takes the lowest with `heapq.nsmallest`, and `role_of` ranks the round among the wanted, unrecorded rounds and counts the open roles only for a round that could fit under G_max. The rounds forced are unchanged. A cap on outstanding uses (a refusal of new registrations above a limit) was considered and left out by the owner.
35. **A relay's reply had no size or time limit** (finding B). `HttpRelay` read a reply whole, and its timeout bounded each socket read, not the request. It now reads at most 4,096 bytes, as data arrives, and gives up on a request that takes longer than its timeout in all. Either counts as that relay's failure, and the next relay is tried. A round's JSON is about 200 bytes.
36. **The CometBFT beacon tests did not run in CI** (finding C). Tests that need a CometBFT binary skip themselves where `DGI_COMETBFT_BIN` is unset, and only the CometBFT job sets it, running the files it lists by name. `tests/test_cometbft_beacon.py` was not listed, so the tests of items 21 and 27 had run only in local full-suite runs. Neither was `tests/test_cometbft_nodes.py`, from Amendment 19 (ADR 0007 §36). Both are now listed. `tests/test_ci_lists.py` fails if any test that names the binary is missing from the job's list; on the old `ci.yml` it fails naming exactly these two files.
37. **Tests.**

| Finding | Test | Result |
|---|---|---|
| A | `tests/test_beacon.py::test_the_relay_index_follows_standing_recording_and_release`, `::test_the_relay_index_drops_a_released_use`, `::test_forcing_takes_the_lowest_rounds_and_role_of_agrees`; `tests/test_state_tree.py` and `tests/test_state_sync.py` with the new collection filled | passes |
| B | `tests/test_beacon.py::test_a_relay_reply_that_is_too_long_or_too_slow_is_a_failure` | passes |
| C | `tests/test_ci_lists.py::test_the_cometbft_job_runs_every_test_that_needs_the_binary`; CI on this change runs both files | passes locally; CI below |

38. **The suite:** 1,338 tests (4 new), all pass, none skipped, the CometBFT tests included. The mock comparison against `main` (a2eb7a0): the experiment is identical; the evaluation is the same up to the runtime provenance id and the hashes that follow from it. Ruff finds nothing in the changed files.

**A further fix to the build (2026-12-23)**

- **Status:** **Accepted** (2026-12-23), by the owner, as written. Proposed 2026-12-23. Found by the owner's review after items 33 to 38 were merged. It changes no state and no rule of the state machine.

39. **The relay's total timeout was not strict** (correcting item 35). Item 35 says a request that takes longer than its timeout T in all is given up on. That held only between reads. The deadline was checked before each read, but each read could block for a full T, and opening the request (connecting, TLS, and reading the status line and headers) used T for each step before the first check. DNS resolution was not bounded at all. A request could therefore last about 2T or more. Validators' proposals were never delayed by it, since they read only the rounds their relay already holds; the runner and `dgi beacon-relay` wait on it. Now:
    - **The caller's wait is strict.** Each request runs in a daemon thread, and the caller waits for it no longer than T from the start of the call, connecting, TLS and DNS included. A request not finished by then is that relay's failure, and the next relay is tried.
    - **An abandoned request ends soon.** In the thread, `urlopen` and every read are given only the time left as their socket timeout, so a request past its deadline stops at its next socket step. A DNS lookup that hangs is the only step this does not bound; the thread is a daemon and holds nothing the relay waits for.
    - **The 4,096-byte limit is unchanged.**
40. **Test.** `tests/test_beacon.py::test_a_relay_reply_that_is_too_long_or_too_slow_is_a_failure` gains a relay that waits 0.8 s before its headers and 0.8 s again in its body, each step within a 1 s timeout. The call now returns within 1.3 s and moves on to the next relay; on the code before this fix it took 1.6 s and the test fails. With a 10 s timeout the same relay's round is returned.
41. **The suite:** 1,338 tests, all pass, none skipped, the CometBFT tests included. No test is new: the relay test gains the stalling relay. The change touches only the relay's HTTP fetch, outside the state machine and the mock runs. Ruff finds nothing in the changed files.

## 10. Amendment 1: candidate rounds and the identity test's bound

- **Status:** **Accepted** (2026-12-23), by the owner, as written, with **option (a)** of item 6: a use with k > 1 settles as now, and its record and the report carry the bound k · ε. Proposed 2026-12-23. **Built** 2026-12-23; its build record (§10.7) was accepted on 2026-12-23.
- **Changes:** §3 items 3, 4 and 10, §4, §5; ADR 0007 §11.5.1 items 6 and 8 (notes only); `DRAND_ASSUMPTION`.

### 10.1 What was found

The owner's review of the merged build (finding D). §4 leaves one case open: a coalition that can stall consensus at a boundary can choose between two rounds. The bound the record states does not account for that choice:

- ADR 0007 §11.5.1 item 5's bound, ε = (D / 2⁶⁴)ᵗ, holds if the points are independent of the answer (item 6 there).
- In §4's boundary case, a coalition sees r_h's value and then decides whether r_h stands or a new round is named. The points are then chosen *after* a candidate's value is known, which item 6 does not allow for.
- `DRAND_ASSUMPTION`, which every settlement report carries, names drand's threshold, a third of the voting power and BLS. It does not name this choice, or the partial synchrony that §4 rests on.

The same choice applies to role draws, which name their round by the same rule.

### 10.2 The bound with candidates

**Candidate rounds.** Call a use's *candidates* the rounds its final round could have been chosen from. Every round it named is one. Each was named after the use's choices were fixed (the reveal, or the registration), so each was unpublished when the answer, the reference and the decision to reveal became final (§3 item 3).

**Claim.** If a use had k candidates, the probability that a wrong answer passes its identity test is at most **k · ε**, whatever rule picks the final round from among them, the coalition's included.

**Why.** The answer f and the reference g are fixed before any candidate is published. For each candidate c, let E_c be the event that f − g vanishes at c's points. Each E_c has probability at most ε over c's value (ADR 0007 §11.5.1 item 5). Whatever round is chosen, a wrong answer passes only if E_c holds for the chosen c, so only if some E_c holds. By the union bound, P(some E_c) ≤ k · ε. This needs no independence between candidates, and no limit on how the coalition chooses.

With k = 1 the bound is ε, as now. With k = 2, D = 4 and t = 2, it is 2 · 2⁻¹²⁴ = 2⁻¹²³. A coalition gains one candidate per stall, and each stall shows in the block times, so k grows only as the ledger shows misbehaviour, about `beacon_margin − beacon_skew` (10 s) of delay each time. For draws the same holds: the probability of any event over the draw is at most k times its probability for one uniform draw.

### 10.3 Counting candidates

k is counted from the ledger, conservatively, so that a choice that could have been made is never left out:

- **Each naming is a candidate.** A naming that did not stand was replaced, and a coalition may have caused that after seeing its round.
- **A narrow standing adds one.** Under §3 item 3, a naming stands at h+1 if t_{h+1} + `beacon_skew` ≤ due(r_h). But t_{h+1} is set from block h's precommits, which come before h+1 is proposed. If block h+1 was committed only after r_h was due, the proposer of h+1 could see r_h and still choose the precommits that made it stand, or make it fail. Block h+2's time, t_{h+2}, marks when h+1 was committed, by the same honest clocks. So the standing is **narrow** if t_{h+2} + `beacon_skew` > due(r_h): the ledger cannot show that h+1 was committed `beacon_skew` before r_h was due. A narrow standing counts r_h's replacement, which the coalition could have forced instead, as one more candidate.
- **So k = (number of namings) + (1 if the naming stood narrowly).** Honest operation gives k = 1 (item 5).

Renamings caused by honest slowness count too. The count is an upper bound on the coalition's choices, not evidence of misbehaviour.

### 10.4 Decision

1. **The use records t_{h+2}.** At the end of the block after the one where its naming stood, a use records that block's time as `confirmed_time_ms` and its count of candidates as `candidates`. Until then the use is not ready (§3 item 6): a round recorded early waits one block more. Neither the draw's assignment window nor any deadline changes, since both count from the height at which the naming stood.
2. **Records carry k.** The assignment's `seed` and the settlement's r\* record add `confirmed_time_ms` and `candidates`. Each `identity_test` outcome records `candidates`, and its stored bound becomes log₂(k · ε) = log₂ k + t · (log₂ D − 64).
3. **Reports sum k · ε.** The settlement report's `sum_epsilon_log2` (ADR 0007 §11.5.1 item 8) becomes log₂ Σ kᵢ · εᵢ. The report also gives the number of identity tests with k > 1 and of draws with k > 1, so a reader can find them.
4. **The stated assumption.** `DRAND_ASSUMPTION` becomes: "the points were unknown when the answers were fixed unless a threshold of drand's members colluded to know a round early; a coalition able to stall consensus could choose among the candidate rounds each record counts, and the stated bound covers that choice; honest validators commit within beacon_margin_ms − beacon_skew_ms of a block's time (partial synchrony); a coalition with a third or more of the voting power is not covered; BLS on BLS12-381 is assumed secure". §4 and ADR 0007 §11.5.1 items 6 and 8 gain notes pointing here.
5. **A parameter check, so that honest operation gives k = 1.** A standing is narrow only if two blocks take more than `beacon_margin − beacon_skew`. `check_params` refuses a drand genesis with **2 · `block_interval_ms` + `beacon_skew_ms` ≥ `beacon_margin_ms`**. At the defaults (1,000, 5,000 and 15,000) this holds with 8 s to spare; it refuses a block interval of 5 s or more unless the margin grows with it.
6. **For the owner: what a use with k > 1 does.**
   - **(a) Report k · ε (recommended; chosen by the owner).** The test settles as now; its record and the report carry the larger bound. The bound stays rigorous, and for any realistic k it is still far below any other risk in the system. Honest operation never produces k > 1, and attestation would spend checkers' work on a case that only misbehaviour causes.
   - **(b) Leave it to attestation.** An equality found by the identity test with k > 1 does not settle; it falls back to attestation, as `high_stakes` workflows do (ADR 0007 §11.5 item 2). A difference still settles, since a point where the answers differ is a proof. Draws are unaffected: a draw with k > 1 is still used, with k recorded. This makes the identity test's guarantee exactly ε wherever it settles, at the cost of checkers' work whenever a stall happens near a boundary.

### 10.5 Checks, fixed before the build

1. **Counting.** A use that stands at once, with t_{h+2} well before due(r_h), records k = 1. A use renamed once and then standing records k = 2. A narrow standing (t_{h+2} + skew > due(r_h)) adds one. The boundary is exact.
2. **Waiting one block.** A use whose round is recorded before t_{h+2} is known is not ready; it is ready at the end of block h+2.
3. **The bound.** An identity test with k candidates records log₂ k + t · (log₂ D − 64); the report's sum and its counts of k > 1 match the records. Under option (b), an equality with k > 1 falls back to attestation and a difference settles.
4. **The parameter check** refuses 2 · interval + skew ≥ margin on a drand genesis only; stand-in genesis files are unchanged.
5. **Nothing else changes.** Stand-in networks, their hashes and the mock runs are unchanged; the whole suite passes.

### 10.6 What it does not settle

- **A coalition with a third or more of the voting power** can stall without limit and so make k as large as it likes; each stall shows on the ledger and the bound grows with it, but nothing else stops it. That is the same limit as every other liveness and fairness property of ADR 0007.
- **Clock drift beyond `beacon_skew`** among honest validators, or between them and drand, is still assumed away (§4).
- **drand's members colluding** is unchanged (§3 item 8).

### 10.7 Build record

- **Status:** **Accepted** (2026-12-23), by the owner, as written. Proposed 2026-12-23, with the build.

1. **Confirmation** (§10.4 item 1). A use now holds `confirmed_time_ms` and `candidates`, both None until it is confirmed. `beacon_unchecked` keeps a use until it is confirmed, with its last naming's height while it has not stood and the height at which it stood afterwards. At the end of the block after the standing, `_check_namings` records that block's time and k = the number of namings, plus one if that time + `beacon_skew` > due(r). `ready_round` returns a round only once its use is confirmed. `check_beacon` checks the new invariant: a use is unchecked exactly when it is not confirmed, and it is confirmed only after it stood. The assignment window and every deadline still count from the height at which the naming stood.
2. **Records** (§10.4 item 2). The assignment's `seed` and the workflow's r\* record carry `confirmed_time_ms` and `candidates`. An `identity_test` outcome on a drand round carries `candidates`. The state stores D, t and k; `bounded.log2_epsilon(D, t, candidates=k)` gives log₂ k + t · (log₂ D − 64) for reports.
3. **Reports** (§10.4 item 3). `settlement_report`'s `sum_epsilon_log2` sums kᵢ · εᵢ. Its `beacon` part adds `identity_tests_with_candidates_over_1` and `draws_with_candidates_over_1`.
4. **The assumption** (§10.4 item 4). `DRAND_ASSUMPTION` has the text of §10.4 item 4. §4 and ADR 0007 §11.5.1 items 6 and 8 carry notes pointing here.
5. **The parameter check** (§10.4 item 5). `Genesis` refuses a drand genesis with 2 · `block_interval_ms` + `beacon_skew_ms` ≥ `beacon_margin_ms`. A stand-in genesis is not checked, and `check_params` is unchanged, so changes of parameters on stand-in networks are unaffected.
6. **One existing test changed:** the settlement report's `beacon` part has the two new counts.

| Check (§10.5) | Test (`tests/test_beacon.py`) | Result |
|---|---|---|
| 1: counting | `::test_a_use_that_stands_at_once_has_one_candidate`, `::test_a_renamed_use_has_a_candidate_per_naming`, `::test_a_narrow_standing_adds_a_candidate_and_the_boundary_is_exact` | passes |
| 2: waiting one block | `::test_a_round_recorded_before_its_use_is_confirmed_waits_one_block` | passes |
| 3: the bound | `::test_an_identity_test_with_two_candidates_records_and_reports_k_epsilon`, `::test_a_draw_with_two_candidates_is_counted_in_the_report`, `::test_a_settlement_report_names_drand_rounds_and_the_assumption` | passes |
| 4: the parameter check | `::test_a_drand_genesis_needs_two_blocks_and_the_skew_within_the_margin` | passes |
| 5: nothing else changes | the whole suite; the mock comparison against `main` | item 7 |

7. **The suite:** 1,334 tests (7 new), all pass, none skipped, the CometBFT tests included. The mock comparison against `main` (56095cd): the experiment is identical; the evaluation is the same up to the runtime provenance id and the hashes that follow from it. Ruff finds nothing in the changed files.

## 11. Amendment 2: the beacon backlog as a measured trade-off

- **Status:** **Accepted** (2026-12-24), by the owner, as written, with **option (a)** of §11.7 item 1 (a round past the cap is refused) and C's default of **64** (§11.7 item 2). Proposed 2026-12-24. **Built** 2026-12-24; its build record (§11.9) was accepted on 2026-12-24. A fix to the build (§11.10) was accepted on 2026-12-24. Fixes for bounded relayers (§11.11) were accepted on 2026-12-24. A fix to the relay command (§11.12: only accepted rounds count as submitted) was accepted on 2026-12-24. A fix capping abandoned relay requests (§11.13) was accepted on 2026-12-25.
- **Changes:** §3 item 5 (relaying and recording rounds); §9 items 33 and 34 (the forcing rule and its index); `ConsensusParams`; the ABCI `/beacon` query and the settlement report's beacon part.

### 11.1 What was found

The owner's review after §9 items 33 to 41. A cap on waiting uses, which would refuse new registrations above a limit, was considered and declined (§9 item 34). The backlog of waiting rounds and uses is therefore unbounded by design, and should be a stated, measured trade-off rather than an open risk. The owner asked that two properties be kept apart:

- **Protocol safety.** Validators agree, deterministically, on which rounds may be recorded and which are forced.
- **Operational safety.** A node can carry a large backlog without exhausting its memory, its CPU, or the capacity of a block.

The first does not need every node to do all of the backlog's work at once.

### 11.2 What a backlog costs, measured

A backlog builds while drand is unreachable: uses keep being named, and no round can be recorded. Its size has two parts:

- **Waiting rounds** (W). At most one distinct round is named per block, and a naming takes the first round due at or after the block's time plus 15 s, so W grows by at most one per drand period: about **28,800 for a day's outage**.
- **Waiting uses** (U). Up to two per workflow, one for each registration or reveal during the outage, so U grows with the registration rate times the outage's length.

`spikes/beacon_backlog/measure.py` measures each step on the code as it stands (2026-12-24, on `main` at b955144), with the test beacon. Times are medians on one machine; their growth matters, not their exact values.

| Step | Cost | At W = 10³ | At W = 10⁴ | At W = 10⁵ |
|---|---|---|---|---|
| Verifying one round's signature | 3.1 ms, whatever W | | | |
| Recording one round (the state machine's work, verification included) | 3.3 ms, whatever W | | | |
| `role_of` for one `beaconRound` (its rank among waiting rounds) | grows with W | 0.08 ms | 0.77 ms | 8.1 ms |
| `role_of` for G_max = 1,000 such operations | grows with W | 81 ms | 771 ms | 8.1 s |
| `_forceable_rounds` | grows with W | 0.3 ms | 1.1 ms | 8.9 ms |
| `relayable_rounds` | grows with W | 0.01 ms | 0.13 ms | 1.9 ms |

And, whatever W:

- **A `beaconRound` operation** is 335 bytes, so a block of 21 MiB holds about 65,700. **Recording a full block of them costs about 200 s of verification on every validator.** Nothing but the block size limits how many a block records: a proposer adds every round its relay holds, before ordinary operations (`Application.prepare_proposal`).
- **Forcing** may oblige up to G_max = 1,000 rounds in a block, about 3 s of verification, against a 1 s block interval.
- **The relay** fetches every due round it does not hold, in order, in one pass: 100 rounds at 10 ms each took 1.0 s. After a day's outage, a pass would make about 28,800 fetches, each with a timeout of up to 5 s at each of three relays.
- **A waiting use** takes about 520 bytes in memory (174 bytes as JSON). So the state grows by about **45 MB per day of outage for each use named per second** (a registration names one use, and a reveal another).

The block-processing cost is the serious one. When drand comes back after a long outage, the first blocks can carry enough rounds to take minutes each to execute, far past CometBFT's timeouts. Validators still agree on the result, since every node verifies the same rounds, but the network stalls exactly when it should recover. The other costs grow slowly, or are paid by one node's background thread.

### 11.3 The split

- **Protocol (the same on every node):** which rounds may be recorded (unchanged: a waiting, named round with a valid signature), how many a block may record, and which are forced.
- **Operational (each node's own):** how many rounds a node fetches, holds and proposes, and when it does so. These may differ between nodes without changing anything they agree on, since a round is recorded only through a block, and every node checks it the same way.

### 11.4 Decision

*Protocol.*

1. **A cap on rounds recorded per block.** A new consensus parameter, `max_beacon_rounds_per_block` (C, default **64**), with 1 ≤ C ≤ G_max, checked by `check_params`. In a block, a `beaconRound` that would be recorded after C others in the same block is **refused before its signature is verified**, as an unnamed or already recorded round is now. The count is kept by the state machine for the block it is executing, not in state. A block then spends at most C verifications on rounds: at the default, about 0.2 s. A refused round costs a decode and a few lookups.
2. **Forcing within the cap.** The rounds that may be forced are the lowest **min(room, C)** waiting rounds, where room is what G_max leaves after the roles with deadlines (§9 item 34). Forced operations come first in a block, so forced rounds always fit under the cap. Before, up to G_max = 1,000 rounds could be forced.
3. **A derived, sorted index of waiting rounds.** The state machine keeps the waiting, unrecorded rounds in a sorted list, updated as rounds are wanted, recorded and released. It is derived: it is not in state or the app hash, and it is rebuilt when state is loaded, restored from a snapshot or replaced. `role_of` ranks a round in it by bisection, and `_forceable_rounds` reads its first min(room, C) entries. `check_indexes` checks it. This removes the cost that grows with W from every block; what each node agrees on is unchanged.

*Operational.*

4. **Proposals.** A proposer adds at most C held rounds, lowest first, counting the forced ones, so an honest proposer never has a round refused by item 1.
5. **The relay.** `RoundRelay` fetches, in each pass, only the lowest due rounds it does not hold, at most 2C of them, and stops a pass once its time budget (five times its interval) is spent. It holds only rounds the state still waits on, at most 2C. Both limits are the node's own settings, with these defaults. A validator's relay thread then makes at most 2C fetches per pass, whatever the backlog.

*Measured.*

6. **Backlog figures.** The ABCI `/beacon` query and the settlement report's beacon part give, from state: the number of waiting uses, the number of waiting rounds, the oldest waiting round, and how long it has been due at the last block's time. Each is read without walking the backlog (the uses are counted by the collection's size, and the oldest round is the index's first entry).
7. **A local warning.** A node logs a warning when the waiting rounds pass a threshold it sets for itself (`DGI_BEACON_BACKLOG_WARN`, default 3,600, about three hours of outage), and again when they fall back below it. It is not part of consensus.
8. **The measurement, again, after the build.** `spikes/beacon_backlog/measure.py` gains the cap and the index, and the build record gives its numbers beside §11.2's. Timing is measured and recorded, not asserted in CI.

### 11.5 What stays unbounded, and why that is accepted

**The beacon state.** Every waiting use is consensus state, so every node holds all of it: the split cannot shed it. It grows by about 520 bytes per use, so by about 45 MB per day of outage for each use named per second. Only an admission bound, which the owner declined, or moving state to disk, would bound it. At the rates this system expects it stays small, and the figures of item 6 show it growing well before it matters. **The time to recover** grows with the backlog too, but linearly and slowly: a block records C rounds while at most one new round is named per drand period, so a backlog of W rounds clears in about W / (C − 1/3) blocks. A day's outage clears in about 450 blocks, under 8 minutes at the defaults.

### 11.6 Checks, fixed before the build

1. **The cap.** A block with C + 1 valid, waiting rounds records C and refuses the last, without verifying it (the test counts verifications). A block's count starts at zero; `check_tx` counts a round as the first of the next block.
2. **Forcing.** With more than C rounds waiting, exactly the lowest min(room, C) may be forced, and `role_of` agrees with `_forceable_rounds` for every round.
3. **The index.** It equals the waiting, unrecorded rounds, in order, after rounds are named, recorded and released, after a restart, and after a snapshot is restored. `check_indexes` fails if it does not.
4. **Proposals and the relay.** A proposer with more than C held rounds adds C, lowest first. The relay makes at most 2C fetches in a pass, and stops a pass at its time budget.
5. **Recovery.** On the in-process orderer, with a test clock: drand stops, uses keep being named, drand resumes; every block records at most C rounds, and the backlog clears in the number of blocks §11.5 gives.
6. **The figures.** The `/beacon` query and the report give the four figures, and they match the state.
7. **The parameter.** `check_params` refuses C < 1 and C > G_max. Stand-in networks, which name no drand chain, are unaffected: the experiment in the mock comparison is unchanged, and the whole suite passes.

### 11.7 For the owner to decide

1. **What happens to a round past the cap.**
   - **(a) It is refused (recommended; chosen by the owner).** The block is valid, and the extra round is refused before verification, as an unnamed round is. This matches how ADR 0007 treats an operation that cannot apply: the operation fails, not the block. Its cost to a validator is a decode and a few lookups per extra round.
   - **(b) The proposal is rejected.** `process_proposal` rejects a block with more than C `beaconRound` operations, so the round fails and the next proposer proposes. It also saves the extra bytes, but it makes a block's validity depend on an operation count for the first time, and an honest proposer's slip costs a round of consensus.
2. **C's default.** 64 keeps a block's verification near 0.2 s at a 1 s block interval and clears a day's backlog in under 8 minutes. A smaller C protects slower validators further and recovers more slowly; a larger one does the reverse. As a guide, C times a round's verification on the slowest validator should stay well under a quarter of the block interval.

### 11.8 What it does not settle

- **The state's size** (§11.5): it is bounded only by the rate of registrations and the outage's length.
- **Ordinary operations during recovery** share each block with up to C rounds; at 335 bytes each, 64 rounds take about 21 KB of a 21 MiB block.
- **drand's availability** itself: the amendment changes what an outage costs, not whether one happens.

### 11.9 Build record

- **Status:** **Accepted** (2026-12-24), by the owner, as written. Proposed 2026-12-24, with the build.

1. **The cap** (§11.4 item 1). `ConsensusParams.max_beacon_rounds_per_block`, default 64; `check_params` refuses a value below 1 or above G_max. The state machine counts the rounds the open block has recorded (`_block_rounds`, reset when a block opens and when it ends; not state). `_validate_drand_round` refuses a round once the count has reached the cap, after the cheap checks (named, not yet recorded) and **before the signature is verified**. A round checked by `check` is checked as the first of the next block, so its count is zero; a validation that `check` kept is reused only while nothing has been applied since, so only for a block's first operation, whose count is zero too.
2. **Forcing** (§11.4 item 2). `_forceable_rounds` takes the first min(room, C) waiting rounds. `role_of` gives a round a role only if its rank is below both C and the room the roles with a deadline leave under G_max, and counts those roles only for a round that passes the first test.
3. **The derived list** (§11.4 item 3). `waiting_rounds()` is the waiting, unrecorded rounds, sorted. `_want` inserts or removes a round by bisection as its count of uses goes from or to zero, and recording a round removes it. The list remembers the state object it was built from and is rebuilt when `self.state` is replaced (at start, on `restore`). Code that writes the state directly, as a few tests and the measurement script do, calls `rebuild_waiting_rounds()`. `check_beacon`, run by `check_indexes` in every block under the tests, compares it with the state. `heapq` is no longer used.
4. **Proposals** (§11.4 item 4). `Application.prepare_proposal` counts the forced rounds it placed, adds at most the rest of C from its relay, lowest first, and leaves out further `beaconRound` operations from the mempool, so an honest proposer never has a round refused at the cap.
5. **The relay** (§11.4 item 5). `RoundRelay` takes `max_fetch` and `max_held` (128 each when built directly). A pass goes through the rounds lowest first, stops at the first that is not yet due, and makes at most `max_fetch` fetches, holds at most `max_held` rounds, and stops once its budget is spent; `start` gives each pass five times its interval. `refresh` returns the number of fetches. `Application.start_beacon_relay` sets both limits to 2C.
6. **The figures** (§11.4 item 6). `beacon.backlog_figures(machine)` gives `uses`, `waiting_rounds`, `oldest_waiting_round` and `oldest_waited_ms`: how long that round had been due at the time of the last block the machine executed (`last_block_time_ms`, not state; None before a block, as after a restart). The ABCI `/beacon` query adds them as `backlog`. The settlement report's beacon part adds them as `backlog` when the report is read from a registry or a state machine, and now appears on a drand network even before any identity test has settled.
7. **The warning** (§11.4 item 7). After each commit, the application compares the waiting rounds with `DGI_BEACON_BACKLOG_WARN` (default 3,600) and logs a warning on the `dgi.beacon` logger when they pass it, and again when they fall back within it.
8. **The measurement** (§11.4 item 8). `spikes/beacon_backlog/measure.py` on the built code (2026-12-24). Times are medians on one machine; signature verification measured 3.1 to 4.5 ms between runs.

| Step | Before (§11.2) | After |
|---|---|---|
| Signature checks a block may need for rounds | up to about 65,700 (a full block): about 200 s | at most C = 64: about 0.2 to 0.3 s |
| Signature checks forcing may require | up to G_max = 1,000: about 3 s | at most 64 |
| `role_of` for one `beaconRound`, at W = 10³ / 10⁴ / 10⁵ | 0.08 / 0.77 / 8.1 ms | 0.003 / 0.002 / 0.002 ms |
| `_forceable_rounds`, at W = 10⁵ | 8.9 ms | under 0.01 ms |
| `relayable_rounds`, at W = 10⁵ | 1.9 ms | 1.6 ms (unchanged: a sort of the relayable rounds, read by the relay thread and the proposer) |
| Fetches in one relay pass | every due round | at most 2C = 128: a pass over 1,000 due rounds at 10 ms each made 128 fetches in 1.3 s |
| Memory per waiting use | about 520 bytes | unchanged (§11.5) |

9. **Tests** (§11.6).

| Check | Test | Result |
|---|---|---|
| 1: the cap | `tests/test_beacon.py::test_a_block_records_at_most_the_cap_and_refuses_the_rest_before_verifying` | passes |
| 2: forcing | `::test_forcing_takes_at_most_the_cap_and_role_of_agrees`; `::test_forcing_takes_the_lowest_rounds_and_role_of_agrees` and `::test_forced_rounds_stay_within_the_room_g_max_leaves` (updated) | passes |
| 3: the list | `::test_the_waiting_list_follows_recording_release_and_a_restore`; `check_indexes` in every block of the suite | passes |
| 4 and 5: proposals, the relay, recovery | `::test_a_backlog_clears_at_the_cap_per_block_with_the_lowest_rounds_first` (seven rounds named while no round was relayed, C = 3: the proposer adds three of the six its relay holds, leaves a seventh from the mempool out, and the backlog clears in three blocks, lowest first), `::test_a_relay_pass_stops_at_its_time_budget` | passes |
| 6: the figures and the warning | `::test_the_backlog_figures_and_the_local_warning`; `::test_a_settlement_report_names_drand_rounds_and_the_assumption` (updated) | passes |
| 7: the parameter | `::test_beacon_parameters_are_checked` (two new cases); the tests that set a small G_max now set C no larger | passes |

10. **The suite:** 1,346 tests (8 new), all pass, none skipped, the CometBFT tests included. Three existing tests that set G_max below 64 now set the cap no larger (§11.6 check 7). The mock comparison against `main` (03f0be8): the experiment is identical, and the evaluation is the same up to the runtime provenance id and the hashes that follow from it. A genesis's hash changes, since it carries the new parameter. Ruff finds nothing in the changed files.

### 11.10 Fixes to the build: the cap counts signature checks

- **Status:** **Accepted** (2026-12-24), by the owner, as written. Proposed 2026-12-24. Found by the owner's review after the build (§11.9) was merged. It changes a rule of the state machine; it changes nothing in a block an honest proposer makes.

1. **The cap could be bypassed** (correcting §11.4 item 1 and §11.9 items 1 and 8). The cap counted the rounds a block *recorded*. A round with a bad signature passed the cheap checks, had its signature verified, failed, and left the count unchanged. A proposer could therefore fill its block with bad signatures for one waiting round, each a full check: about 65,700 in a 21 MiB block, about 200 s of verification on every validator, as before the amendment. Mempool checks refuse a bad signature, so only a proposer could do it, by putting the operations in its own block; any one Byzantine validator could stall the network each time it proposed. The claim that "a block then spends at most C verifications on rounds" did not hold. Now the cap counts **signature checks**: in a block, a `beaconRound` that passes the cheap checks (well formed, for this network and drand, named, not yet recorded) counts against the cap whether or not its signature then verifies, and once C have been counted, such a round is refused without being checked. A block now spends at most C signature checks on rounds, valid or not.
2. **Where it is counted.** `StateMachine.apply` calls `round_check_allowed` for every `beaconRound`, after the duplicate check and **before it decides whether to reuse a validation that `check` kept**. Whether a node holds such a validation depends on what its own mempool saw, so a count made inside validation could differ between validators, who would then disagree on a later round. Counted here, every validator counts the same operations. `_validate_drand_round` no longer applies the cap, and recording a round no longer counts it.
3. **Forced rounds are not affected.** Forced operations come first in a block (ADR 0007 §10.6.3 item 12), and forcing takes at most C rounds (§11.4 item 2), so forced rounds are counted before anything a proposer adds after them.
4. **Honest operation is unchanged.** An honest block holds no bad signatures, since mempool checks refuse them: it records the same rounds as before, and ledgers, app hashes and the mock runs are unchanged.
5. **What it does not cover.** A mempool check verifies each submitted round once per node, so flooding a node's mempool with bad signatures costs about 3 ms each. That is the cost of any operation that carries a signature, bounded by CometBFT's mempool limits, not by this cap.
6. **Tests.**

| Check | Test | Result |
|---|---|---|
| 1: bad signatures count | `tests/test_beacon.py::test_bad_signatures_count_against_the_cap` (C = 3: three bad signatures for one waiting round, each another round's real signature, then its valid one: three checks, and the valid one is refused at the cap; the next block records it) | passes; fails on the code before this fix, which records the round after the three bad checks |
| 2: rounds placed first | `::test_valid_rounds_first_still_record_when_junk_follows` | passes; fails before this fix |
| 3: a reused validation | `::test_a_reused_mempool_validation_counts_the_same` (one machine kept the first round's validation from `check`, one did not: the same results, with one signature check fewer on the first) | passes; fails before this fix |

7. **The suite:** 1,349 tests (3 new), all pass, none skipped, the CometBFT tests included. The mock comparison against `main` (b65dd01): the experiment is identical, and the evaluation is the same up to the runtime provenance id and the hashes that follow from it. Ruff finds nothing in the changed files.

### 11.11 Fixes to the build: bounded relayers

- **Status:** **Accepted** (2026-12-24), by the owner, as written. Proposed 2026-12-24. Found by the owner's review after §11.10 was merged. It changes no rule of the state machine and nothing in a block: only what a relayer, or a node answering one, spends.

1. **`/beacon` names at most 2C rounds** (correcting §11.4 item 6, which left the reply's size to the backlog). It named every relayable round, so its reply grew with the backlog: about 28,800 rounds after a day's outage. It now names the lowest 2C (128), with `rounds_total`, the number of rounds relayable, and `max_beacon_rounds_per_block`, the cap C, beside the backlog figures. A relayer that has submitted the lowest rounds sees later ones once those are recorded.
2. **`dgi beacon-relay` is bounded as a validator's relay is** (correcting §11.9 item 5, which covered only validators, and §11.4 item 5, which did not say so). It fetched and submitted every round `/beacon` named, each fetch taking up to three relays' timeouts, and with `--every` fetched them all again each pass. It now uses `RoundRelay`, with the limits from the node's reply: a pass fetches at most 2C rounds, holds at most 2C, refetches none it holds, and stops by its budget (`--budget`, 15 s by default). It submits each held round once, lowest first, at most C per pass, so mempools hold no more than the next blocks take; it drops a round once `/beacon` no longer names it.
3. **A pass ends within its budget** (correcting §11.4 item 5's "stops a pass once its time budget is spent"). The budget was checked only before a fetch, and one fetch could take a relay timeout per relay, 15 s with three relays and 5 s each, so a 5 s pass could take about 20 s. `RoundRelay` now gives its source the pass's deadline, when the source takes one, as `HttpRelay` does: each relay gets only the time left, and none is tried once it has passed. A pass then ends within its budget and one signature check. A source that takes no deadline, such as a test's function, is called as before.
4. **No pass sorts the backlog.** A validator's pass read every relayable round and sorted them, then sorted them again: about 2 ms at 100,000 rounds, growing with the backlog. It now reads the lowest 2C from the machine's sorted list of waiting rounds (`lowest_relayable`), skipping those not yet stood, and `refresh` takes its rounds lowest first without sorting them. Dropping held rounds no longer waited on is a lookup per held round. The in-process runner still relays every relayable round each block (§3 item 5), as a test harness.
5. **Tests.**

| Check | Test | Result |
|---|---|---|
| 1: `/beacon` bounded | `tests/test_beacon.py::test_the_beacon_view_names_at_most_2c_rounds_whatever_the_backlog` (C = 2, 7 rounds waiting: the lowest 4, a total of 7; after two are recorded, the next lowest 4, a total of 5) | passes; fails before this fix |
| 2: the command bounded | `::test_the_relay_command_is_bounded_and_fetches_no_round_twice` (`dgi beacon-relay --every` against a local fake node naming 12 rounds with C = 2, and a local fake relay, for four passes: 4 fetched and 2 submitted in the first; nothing fetched and the next 2 submitted in the second; after the node drops the lowest 4, the next 4 fetched; no round fetched or submitted twice) | passes; fails before this fix |
| 3: a pass's deadline | `::test_a_relay_pass_ends_within_its_budget_when_relays_stall` (three relays that stall 2 s, each with a 1 s timeout: a 0.4 s pass ends within 0.8 s, after one fetch; a call past its deadline tries no relay) | passes; fails before this fix, taking about 3 s |

The CometBFT beacon tests, which read `/beacon` and run `dgi beacon-relay` against a real network, pass unchanged.

6. **The suite:** 1,352 tests (3 new), all pass, none skipped, the CometBFT tests included. The mock comparison against `main` (34af625): the experiment is identical, and the evaluation is the same up to the runtime provenance id and the hashes that follow from it. Ruff finds nothing in the changed files.

### 11.12 Fixes to the build: the relay command counts only accepted rounds

- **Status:** **Accepted** (2026-12-24), by the owner, as written. Proposed 2026-12-24. Found by the owner's review after §11.11 was merged. It changes no rule of the state machine and nothing in a block: only when `dgi beacon-relay` tries a round again.

1. **A refused round counted as submitted** (correcting §11.11 item 2). The command added a round to the rounds it had submitted whatever the node answered, and submits each round once. A round CheckTx refused was then never sent again while `/beacon` still named it, and a network with no other relayer could wait on it indefinitely. A round now counts as submitted only when the node accepted it: CheckTx code 0, or the node's answer that the transaction is already in its mempool's cache. A refusal (a nonzero code), an RPC error or a failed connection leaves the round to a later pass. Each is printed with its reason.
2. **An RPC error no longer ends the command.** CometBFT answers some refusals, a full mempool among them, with a JSON-RPC error rather than a result, sometimes with an HTTP error status. The command read only `result`, so such an answer, or a dropped connection, raised and ended it, `--every` included. Now a submission's error is that round's refusal, and with `--every` a failed `/beacon` read is printed and tried again at the next pass. Without `--every` a failed read still ends the command with the error.
3. **A full mempool ends the pass's submissions.** The node is not taking more, so the pass sends none of its other rounds; they are tried at the next pass. A pass still sends at most C rounds, retries included.
4. **Tests.**

| Check | Test | Result |
|---|---|---|
| refusals are retried | `tests/test_beacon.py::test_the_relay_command_resubmits_a_round_the_node_did_not_accept` (`dgi beacon-relay --every` for four passes against a local fake node, C = 2: CheckTx refuses round 100 and the mempool is full for 101, which ends the pass; the next pass sends both again, 100 is accepted and 101 is already in the cache, and both count; a failed `/beacon` read sends nothing and the command goes on; the next pass sends 102 and 103, not 100 or 101) | passes; fails before this fix, which ends at the full mempool's error |

The bounds test of §11.11 and the CometBFT beacon tests pass unchanged.

5. **The suite:** 1,353 tests (1 new), all pass, none skipped, the CometBFT tests included. The mock comparison against `main` (70e2e6d): the experiment is identical, and the evaluation is the same up to the runtime provenance id and the hashes that follow from it. Ruff finds nothing in the changed files.

### 11.13 Fixes to the build: abandoned relay requests are capped

- **Status:** **Accepted** (2026-12-25), by the owner, as written. Proposed 2026-12-25. Found by the owner's review of `HttpRelay._fetch`. Built with this record. It changes no rule of the state machine and nothing in a block: only how many requests a node's relay has in flight.

1. **What was found** (correcting §9 item 39). §9 item 39 made the relay's timeout strict for its caller. Each request runs in a daemon thread, and the caller stops waiting at its deadline. Socket steps then end by their own timeouts, but DNS resolution has none: a request abandoned while DNS hangs keeps its thread until DNS answers. A validator's relay passes run every second, and nothing capped those threads. A test with DNS that never answers shows the code before this fix leaving one thread per call: 10 after 10 calls.

2. **The fix.** At most `max_in_flight` requests run at once, abandoned ones included, per `HttpRelay`. The default is 2: one can be stuck on a relay whose name does not resolve while the next relay is tried. A call past the cap waits for a slot within its own time, and fails as a relay's failure would if none frees. A request's slot is freed when its thread ends, whether it succeeded, failed or was abandoned.

3. **Honest operation is unchanged.** A request that answers in time holds its slot only while it runs. The tests of §9 items 35 and 39 (a reply too long, too slow, or stalling) pass unchanged.

4. **Test.** `tests/test_beacon.py::test_requests_abandoned_while_dns_hangs_are_capped`: DNS for the relay never answers, and a relay with a 0.1 s timeout is called ten times. Each call ends within its timeout, no more than 2 fetch threads are alive, and all of them end, freeing their slots, once DNS answers. It passes; on the code before this fix, 10 threads were left.

5. **The suite:** see ADR 0007 §40 item 5, which was built with this fix.

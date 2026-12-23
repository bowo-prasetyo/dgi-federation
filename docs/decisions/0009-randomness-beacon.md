# ADR 0009: The randomness beacon

- **Status:** **Accepted** (2026-12-23), by the owner, as a design, as written, with the recommended answers to the five decisions of §8. Proposed 2026-12-23. **Built**; its build record (§9) was accepted on 2026-12-23. It is the beacon ADR that ADR 0007 §8 and §11.6 item 1 leave open, and the last open item of Phase 2 (START_HERE §3 item 4).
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

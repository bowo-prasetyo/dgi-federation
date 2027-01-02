# 7. The beacon

Draws need a number that nobody knew when their conditions were fixed. It comes from drand, a public network that signs a new round
every few seconds. Nobody knows a round's signature before it is due, and everybody can check it after.

A network whose genesis names no beacon has a **stand-in** (§7.6). Whoever starts it can compute every round in advance, so it is
for tests only.

## 7.1 drand's rounds

The genesis names a drand network by `chain_hash` (64 hex digits), `public_key` (96 bytes as hex, a compressed point of G2),
`genesis_time` (seconds), `period` (seconds) and `scheme`, which is always `bls-unchained-g1-rfc9380`. Hex is in small letters.

Round *r* is **due** at `genesis_time` + (*r* − 1) · `period` seconds.

Its **signature** is a compressed point of G1, 48 bytes as 96 hex digits. It is right if

```
e(signature, G2 generator) = e(HashToCurve(m), public_key),     m = SHA-256(r as 8 bytes, big-endian)
```

on BLS12-381, with the hash to G1 of RFC 9380 under the tag `BLS_SIG_BLS12381G1_XMD:SHA-256_SSWU_RO_NUL_`. Signature and public
key both have to be in the subgroup of prime order, and *r* between 1 and 2^64 − 1. Its **value** is SHA-256 of the signature's 48
bytes, as 64 hex digits without a prefix.

**Quicknet,** the one that public networks use:

```
chain_hash    52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971
public_key    83cf0f2896adee7eb8b5f01fcad3912212c437e0073e911fb90022d3e760183c8c4b450b6a0a6c3ac6a5776a2d106451
              0d1fec758c921cc22b0e17e63aaf4bcb5ed66304de9cf809bd274ca73bab4af5a6e9c76a4bc09e76eae8991ef5ece45a
genesis_time  1692803367
period        3
```

## 7.2 Naming a round

A *use* of the beacon names its round at the moment from which nothing about it can be chosen any more. Work has two uses, with these
keys in `beacon_uses`:

| Use | Named | For |
| --- | --- | --- |
| `draw:<workflow_id>` | when the workflow is registered | its draw (§8.2) |
| `points:<workflow_id>` | when its checks are revealed | its comparisons (§8.8) |

Validators' and offices' draws name rounds by the same arithmetic, and keep them in their own records (pages 9 and 12).

**Naming in block *h* with time *t*** chooses the first round that is due at or after *t* + `beacon_margin_ms`. (Round 1, if
*t* + margin isn't after `genesis_time`.) A naming is `[h, t, round]`.

**Whether it stands.** The time in a block can be wrong, and a proposer may hold a block back. So a naming counts only if the next
block shows that it was made in time. At the end of every block *h* with time *t*, for each use that isn't confirmed and whose last
step was in an earlier block, in order of the keys:

1. **It has stood** (`stood_at` is set). Now it is *confirmed*: `confirmed_time_ms` = *t*, and `candidates` = the number of its namings, plus 1 if
   *t* + `beacon_skew_ms` is after the round was due. `candidates` says among how many rounds somebody could have chosen at the
   worst.
2. **It hasn't, and *t* + `beacon_skew_ms` isn't after the round is due.** It stands: `stood_at` = *h*, `stood_time_ms` = *t*.
3. **Else** it names again, in this block.

So a use that is named in block *h* stands in *h* + 1 and is confirmed in *h* + 2, unless blocks are slow. When a draw stands in block *h*,
the schedule gets `["assignment", workflow_id]` at *h* + `assignment_window`.

A use is `{"kind", "workflow_id", "namings", "stood_at", "stood_time_ms", "confirmed_time_ms", "candidates"}`, what isn't known yet null.
`beacon_unchecked` has each use until it is confirmed, with the height of its last naming, or of its standing.

**It is ready** when it is confirmed and its round is recorded.

## 7.3 Which rounds are waited for

| Collection | round → |
| --- | --- |
| `beacon_wanted` | how many uses name it as their last naming |
| `beacon_relayable` | how many of those have stood, while it isn't recorded |
| `drand_rounds` | `{"value", "height"}`, once recorded |

A use ends when what it was for is done, or its workflow is over. When no use wants a round any more, it leaves all three. The
rounds that are wanted and not recorded are *waiting*. They are forced as in §3.4.

## 7.4 `beaconRound`

**Who:** anybody. No signature but drand's.

```
{"network_id": ..., "source": "drand", "round": r, "signature": ...}
```

**Refused** unless exactly these fields are there, *r* is waiting, and the signature is right.

**At most `max_beacon_rounds_per_block` signatures are checked in a block.** An operation whose other fields are in order counts, whether
its signature is right or not. Beyond the cap it is refused, with code 1, unchecked.

**Effect:** `drand_rounds[r] = {"value", "height": h}`, and *r* leaves `beacon_relayable`.

## 7.5 What a use gives

The *seed* of a draw, and what a workflow keeps as its `beacon`, is the object

```
{"source": "drand", "chain_hash", "round", "height": where it was recorded, "value",
 "namings", "stood_at", "stood_time_ms", "confirmed_time_ms", "candidates"}
```

## 7.6 The stand-in

Payload of `beaconRound` in a network without a beacon:

```
{"beacon_seed": S, "network_id": ..., "round": n, "source": "local-standin-beacon", "value": V}
V = hash_value({"beacon": "local-standin-beacon", "beacon_seed": S, "network_id": ..., "round": n})
```

with *n* = `beacon_next`. *S* is any text that isn't empty, and the first round's stays. **Effect:** `beacon_seed` = *S*, `beacons[n]` =
`{"round", "height", "value"}`, and `beacon_next` rises by one.

A draw uses the first round that is recorded at or after the height of the registration + `seed_delay`. The seed is
`{"source", "round", "height", "value"}` of it. Nothing else uses the stand-in: comparisons that need random points are left to
checkers.

**Old rounds go.** At the end of block *h*, rounds with a height below *h* − *w* − 16 are dropped, the oldest first, at most
`max_retirements_per_block`. *w* is the largest of the `assignment_window` now and every earlier value *v*
of it that stopped applying at a height *e* with *e* + *v* + 16 ≥ *h*. `beacon_head` is then the lowest round that is kept, and `beacon_pruned_height` the height of the last one dropped.

`inclusionReports` don't force these rounds.

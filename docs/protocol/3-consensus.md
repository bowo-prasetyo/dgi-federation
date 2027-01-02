# 3. Consensus

Blocks are ordered by CometBFT v0.40.1, unchanged. The state machine is its application, over ABCI 2. This page says what a
validator's application answers. Everything that isn't said here is CometBFT's own protocol.

## 3.1 What the application takes from a block

| What §2.3 calls | is |
| --- | --- |
| the block's height | CometBFT's |
| its hash | CometBFT's block hash, as `sha256:` and hex |
| its time | the header's time in whole milliseconds, rounded down. Only networks with a drand beacon have one (page 7) |
| its operations | its transactions, in order |
| the round of the block before | `decided_last_commit.round` |
| those who signed the block before | the validators in `decided_last_commit` whose flag is *commit*. If the list is empty, it isn't known who signed |
| those with evidence | the addresses in `misbehavior` of type *duplicate vote* |

## 3.2 A proposer's block

Only the order of the forced part is prescribed (§3.3). A proposer puts first the inclusion reports (§3.4), then the operations
that they force (§3.5), then beacon rounds that somebody waits for, at most `max_beacon_rounds_per_block`, then the rest of its
mempool as far as it fits.

## 3.3 Which proposals are rejected

A validator rejects a proposal, and votes nil, if

1. its parent isn't the block that the validator applied last,
2. a transaction is malformed (§2.1),
3. the transactions are together longer than `max_block_bytes`, or
4. it breaks the rules of §3.4 and §3.5: a report is missing, in the wrong place, one too many, or not valid, or a forced operation
   isn't where it belongs.

An operation that will be *refused* is no reason to reject a proposal.

CheckTx takes an operation into the mempool if it would be applied to the state after the last block. It is advice: no rule of
consensus rests on it. It always refuses `inclusionReports`.

## 3.4 Inclusion reports

This section and the next apply where `vote_extensions` is on. Otherwise no block has reports, and nothing is forced.

**Every precommit says what its validator holds.** Roles with a deadline have to reach a block in time, and a proposer alone could
leave them out. So each validator's vote extension names, for each such role, one operation that it has in its mempool.

An **extension** is 32 bytes, the hash of the block it votes for, and then any number of entries of 64 bytes:

```
role key (32 bytes) | digest of the op_id (32 bytes)
```

| A role with a deadline | its role key | its deadline |
| --- | --- | --- |
| a grant in `open_grants` (§8.4) | `H(grant_id)` | the last height at which its holder may still deliver (§8.4) |
| an answer that is still awaited (§8.7) | `H("answer:" + grant_id)` | `answer_deadline` − 1 |
| a drand round that somebody waits for (§7.3) | `H("beacon-round:" + round)`, the round in decimal | 2^62 |

Of the waiting drand rounds, only the lowest count: as many as `g_max` has room for beside the other roles, and at most
`max_beacon_rounds_per_block`.

A validator builds its extension after the state of block *h* − 1, for its precommit at *h*. For each role it names the lowest
`op_id` among the operations it holds that belong to the role (§3.5) and would be applied to that state. Entries are in order of
(deadline, role key), at most `g_max`.

**An extension is accepted** (VerifyVoteExtension) if its length is 32 + 64·*n* for a whole *n* ≤ `g_max`, no role key is in it
twice, and it names the block. Nothing else may be a reason to refuse it: neither the order of its entries nor what they say.
Without `vote_extensions`, only the empty extension is accepted.

**The report.** Block *h* begins with an `inclusionReports` operation that holds the precommits for block *h* − 1, from the second
block on that the chain has after its genesis (§4.5). The first block has none, as no precommit came before it. Its payload:

```
{"height": h - 1, "round": r, "votes": [{"validator": ..., "extension": ..., "signature": ...}]}
```

`round` is that of the commit. `validator` is an address (§1.3). `extension` and `signature` (of the extension, CometBFT's
`extension_signature`) are in standard base64 with padding, in the canonical spelling.

It is **valid** if it has exactly these fields; `height` and `round` are right; each vote is by a validator of the set at height
*h* − 1, none twice; each extension is well formed and names block *h* − 1; each signature verifies; and the voters have more than
two thirds of the set's power. One bad vote makes the whole report invalid.

The signature is CometBFT's, over `uvarint(length) | message`, with the message the protobuf encoding of `CanonicalVoteExtension`:
field 1 the extension (bytes), 2 the height and 3 the round (sfixed64), 4 the chain id (string). Fields that are zero or empty are
left out.

The report is checked again when the block is applied. Its result is 0 if it is valid, else 1. It makes no entry, and the other
operations of the block are applied either way.

## 3.5 Forced operations

For each role key, take the reporters that name one of its operations, and the lowest `op_id` among those that validators with more
than **one third** of the power named, each `op_id` counted by itself. That operation is *forced*, if the role still has a deadline
at or after height *h* in the state after block *h* − 1.

A block has its forced operations directly after the report, in order of (deadline, role key, `op_id`), and each has to

- have exactly that `op_id`, and
- belong to the role. It has to be deadline-sensitive (§2.1). `recordCheckpoint` then belongs to the grant that its
  `authorization` names, if its `workflow` is the grant's; `recordWithdrawal` to the active grant of its workflow, role and node;
  `publishAnswer` to the answer that it publishes; `beaconRound` to its round.

So a third of the power can bring an operation into the next block, and no proposer can keep it out. What is forced is applied like
any other operation, and may be refused.

`g_max` roles, each with an operation of `max_deadline_operation_bytes`, and the report fit into one block: the genesis is
checked for that (§4.2).

## 3.6 What the application returns

FinalizeBlock returns for each transaction its code (§2.4); the changes of the validator set; the app hash (§2.7); and, in a block
after which another version of the rules applies, `version.app` with its number (page 10). Info gives as `app_version` the version
that the next block is under.

**A change of the set in block *h* applies from height *h* + 2 on,** which is CometBFT's rule. The state keeps with each power the height
from which it holds (page 9).

InitChain returns the app hash of the first state (§4.5), and no change of the set, except after a restart where changes that
were under way have to be given to CometBFT again (§3.7).

CometBFT's `timeout_commit` is `block_interval_ms`, and it doesn't skip it. Time between blocks is a matter of each validator and
not checked by the others.

## 3.7 A restart after the network stood still

If more than a third of the power is lost for good, or a fault stops everybody at the same height, no block can be made. The
validators then restart the chain from its last block *H*. They do so by a **restart configuration**: the genesis as it was, with
one more entry in `recoveries`:

```
{"number": n, "height": H, "block_hash": ..., "app_hash": ...}
```

`number` counts from 1, and heights rise. `app_hash` is the one after block *H*. CometBFT's genesis file then has `initial_height`
*H* + 1 and that `app_hash`, and its data starts empty. Nothing else of it changes.

**The certificate.** The first block after that begins, in the place of the report, with an `inclusionReports` operation with this
payload:

```
{"recovery": n, "height": H, "block_hash": ..., "app_hash": ..., "config_hash": ..., "votes": [...]}
```

`config_hash` is the genesis hash (§4.3) of the restart configuration with its first *n* recoveries. The votes have the form of §3.4, and
each signature, with the validator's consensus key, is over

```
00 "DGI recovery vote v1" 00 | uvarint(len) chain_id | n (8 bytes) | H (8 bytes) | block hash | app hash | config hash |
uvarint(len) extension
```

numbers big-endian, hashes as 32 bytes. The set is that of height *H*, and more than two thirds of its power have to have signed. So
validators agree on where the chain goes on by the same majority that makes a block. The extensions force operations as in
§3.5. A certificate anywhere else is invalid. Only a network with `vote_extensions`
can have recoveries.

Changes of the set that were to apply from *H* + 2 apply from *H* + 1 once the certificate is accepted.

A validator that has a commit for a block after *H* must not sign: that block is final.

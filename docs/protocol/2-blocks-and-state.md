# 2. Operations, blocks and the state

The network is one state machine. Blocks change its state, and each block's header carries the hash of the state after the
block before it. Two implementations agree if, and only if, they reach the same hash after every block.

## 2.1 An operation as it travels

An operation is the canonical encoding of an object with exactly four fields:

| Field | |
| --- | --- |
| `network_id` | the network's name |
| `op_id` | `hash_value({"operation": operation, "payload": payload})` |
| `operation` | the operation's name |
| `payload` | an object; each operation's page says which |

These bytes are CometBFT's transaction. An operation is **malformed** if it isn't valid UTF-8, is longer than 22,020,096 bytes,
breaks a rule of §1.1, has other fields, has an `op_id` that isn't that hash, or names another network. Malformed operations
aren't "refused": **a proposal that holds one is rejected as a whole** (§3.3), so none is ever in a block.

An operation is **deadline-sensitive** by its form alone if it is

- a `beaconRound` whose `source` is `drand` and whose `round` is a whole number,
- a `publishAnswer` whose `workflow_id` and `role` are strings,
- a `recordCheckpoint` whose `authorization` is an object with a string `capability_grant_id`, or
- a `recordWithdrawal` whose `body` is an object with `reason` `no_answer`, `unavailable` or `withdrawn`.

One that is, and is longer than `max_deadline_operation_bytes`, is malformed too.

## 2.2 Requests

`roleAssignment`, `recordWithdrawal` and `assignCorroboration` have results that the state machine works out itself. A client
sends the **request**, and may send the **full payload** with the results, which then must equal what the state machine
computes. The request's fields are:

| Operation | Fields of the request |
| --- | --- |
| `roleAssignment` | `network_id`, `workflow_id` |
| `recordWithdrawal` | `body`, `signature` |
| `assignCorroboration` | `network_id`, `workflow_id`, `signature` |

The *request id* of an operation is its `op_id` computed from the request alone: of the payload without its other fields if it
has all of these, else of the payload as it is. For every other operation it is the `op_id`.

## 2.3 What a block does

A block has a height, a hash, a time, a list of operations, the round in which the block before it was committed, and two
things from consensus: the validators that signed the block before it, and those for whom it carries evidence of double signing.

Block *h* is applied to the state after block *h* − 1 in this order:

1. **What is due at height *h*** is done, in the order in which it was scheduled (§8.9).
2. **Each operation** is applied in the order of the block. Its result is a code (§2.4).
3. **The end of the block,** each step over the whole state, in this order:
   1. the signers of the last block are counted for the treasury's shares (page 11);
   2. validators: double signers and absent ones, proposals, applications, trials, seats, updates to consensus (page 9);
   3. members (page 10);
   4. changes of the rules (page 10);
   5. offices, their draws and reports (page 12);
   6. treasury grants and the treasury's period (page 11);
   7. guests (page 6);
   8. namings of beacon rounds (page 7);
   9. settlement of checks (page 8);
   10. workflows that an operation of this block ended, end (page 8);
   11. workflows whose roles are all closed, close (page 8);
   12. grants that expire at *h* leave `open_grants` (page 8);
   13. finished workflows retire (page 8);
   14. beacon rounds that nobody can read again are dropped (page 7).
4. `height` becomes *h*.

An operation sees the effects of everything before it in the same block, with three exceptions that the pages mark. Where a
rule says *the head before the block*, it means `head_hash` after block *h* − 1, whatever the block has applied since.

**Height:** inside block *h*, "now" is *h*. A limit such as `valid_until` names the last block in which something may happen,
unless its page says otherwise.

## 2.4 Results

| Code | | Effect |
| --- | --- | --- |
| 0 | applied | the effects that the operation's page lists |
| 1 | refused: a rule forbids it | none |
| 2 | duplicate: an operation with the same request id was applied earlier in this block | none |
| 4 | the cap on roles with a deadline is reached (§8.4) | none |

Code 3, a full mempool, is never in a block. A log text may go with a code. It is for people: no hash covers it.

**The codes are part of consensus.** CometBFT's next header holds a hash of every result's code, so an implementation that
refuses with 1 what others refuse with 2 or 4 leaves the network. Within code 1 the reason makes no difference, so the order of
checks doesn't either. The order between the codes is:

1. a duplicate: 2;
2. for a `beaconRound`, the cap of §7.4: 1;
3. the operation's own rules: 1;
4. the cap on roles with a deadline, and the guests' share of it (§8.4): 4;
5. the sender has left the network (§6.6): 1.

**An operation is applied completely or not at all.** An unknown operation name and a payload that isn't an object are refused
with 1. `inclusionReports` is no operation that anybody sends (§3.4): it has code 0 if it is the first of a block that carries
reports and they are valid, else 1, and no entry.

A rule that can't be applied to a payload, as a field has another type than it should, refuses it with 1. No payload
may stop an implementation.

**Signed by somebody who has left:** §6.6 says which operations an absent operator may still send. It is checked last, so an
operator that has left gets 4, not 1, for work above the cap.

**Nothing is applied twice.** Each operation uses up something that the state keeps: a number that must be the next, an id, a
status that changes one way. §14 names it for each. So no list of old operation ids is needed, and there is none.

## 2.5 Entries and the chain head

Every applied operation makes an entry:

```
body  = {"height": h, "network_id": ..., "op_id": ..., "operation": ..., "payload": ..., "prev_hash": head_hash}
entry = {"entry": body, "entry_hash": hash_value(body)}
```

`payload` is the **full** payload, with the results of a request, and `op_id` is that payload's. Then `head_hash` becomes
`entry_hash`. Before the first entry it is the zero hash. Refused operations and `inclusionReports` make no entry.

## 2.6 The state

The state has 81 **collections** and 16 **scalars**. Page 13 lists them all, with the exact form of every value.

A collection is a map, and gives one *leaf* for each of its entries: `(path, key, value)`, with `path` the collection's name.
Keys are strings, or whole numbers where page 13 says so.

`records` is the one collection with two levels, kind → node → value. It gives a leaf `("records", kind, true)` for each kind
that it has, and for each entry of a kind a leaf `("records/" + kind, node, value)`.

Values are written as canonical JSON (§1.1), without its limit on depth. A record with named fields is the object of its
fields; fields that page 13 marks *sparse* are left out while they are empty (null, `false`, 0, `""`, `[]` or `{}`). A set is the
list of its members in order.

A value holds exactly the fields that the pages say. **An empty field is not the same as none,** except for sparse ones.

## 2.7 The hash of the state

1. A leaf's id is `H(canonical([path, key]))`, and its digest is `H(canonical(value))`. Both are 32 bytes.
2. Leaves fall into 65,536 buckets, by the first two bytes of their id, as a big-endian number.
3. A bucket's digest is `H` of all its leaves, in order of their ids, each as its id followed by its digest. An empty bucket's is
   `H("")`.
4. A level-one node *i*, 0 to 255, is `H` of the digests of buckets 256·*i* to 256·*i* + 255, one after the other: 8,192 bytes.
5. The **root** is `H` of the 256 level-one digests, one after the other, written as `sha256:` and hex.

**The app hash** after block *h* is

```
hash_value({"block_hash": ..., "chain_head": head_hash, "root": root, "scalars": scalars})
```

with `block_hash` the hash of block *h*, and `scalars` the object of the 16 scalar fields. Before the first block, `block_hash` is the
zero hash and the state is the one that the genesis makes (§4.5). `head_hash` is a scalar too, so it is covered twice.

Only the buckets of leaves that changed need to be hashed again after a block.

## 2.8 Snapshots

A node that joins late can take the state from others instead of every block. A snapshot of height *h* is the state after block
*h*, as metadata and chunks.

**Metadata** is the canonical encoding of an object with exactly these fields:

| Field | |
| --- | --- |
| `format` | 1 |
| `chain_id`, `genesis_hash` | the network and its genesis's hash (§4.3) |
| `height`, `block_hash` | *h* and the hash of block *h* |
| `chain_head` | `head_hash` |
| `scalars` | the scalar fields |
| `l1` | the 256 level-one digests, each as 64 hex digits |
| `chunks` | for each level-one node, how many chunks it takes: 1 to 64 |

CometBFT compares snapshots by `H(metadata)`, as 32 bytes. Its `format` is 1 too.

**A chunk** is the canonical encoding of a list of leaves, each `[path, key, value]`, in order of their ids. Level-one node 0's
chunks come first, then node 1's, and so on. A node without leaves has one chunk, `[]`. A node is cut into more than one only
if its leaves, each counted with one byte more, come to over 8,000,000 bytes: a new chunk then begins at the first bucket that
no longer fits. Every node cuts alike, or its metadata differs from the others'.

**Whoever takes one** checks the metadata's form, that it is for this network, genesis and height, and that it seals to the app
hash of block *h*: the root is made of `l1`. The app hash is in the header of block *h* + 1, which CometBFT's light client has
verified. Then each chunk is checked: its leaves are in order and belong to their node, and after the node's last chunk, they
hash to its digest in `l1`. Metadata is at most 1,000,000 bytes, a chunk at most 15,000,000, and both nest at most 64 levels.

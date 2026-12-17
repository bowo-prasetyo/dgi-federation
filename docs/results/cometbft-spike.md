# CometBFT spike (ADR 0007 §5.4)

Run 2026-12-17, before any of ADR 0007 is built. The questions are the ones ADR 0007 leaves to the spike: §5.4, §10.3 item 4, §10.6.6 items 2 and 4, the size note of §10.6.6, §10.6.7, §11.6 item 4 and §11.7 item 10. Code and instructions: [spikes/cometbft](../../spikes/cometbft/README.md).

## Setup

- **CometBFT v0.40.1**, the latest release (2026-12-03), built from the module source with Go 1.25. CometBFT now maintains the 0.38 and 0.40 lines; the 1.0 line has had no release since 1.0.1 (2025-02). The binary reports `0.39.0` as its version (`version.TMCoreSemVer` was not bumped); ABCI is 2.0.0.
- **Four validators** of equal power on one machine, each with its own copy of `spike_app.py`, vote extensions on from height 1, `timeout_commit` 500 ms.
- **The application** speaks ABCI's socket protocol directly, from protobuf classes generated from CometBFT's own `.proto` files: about 250 lines of Python, with no ABCI library.
- Each method was checked two ways: in CometBFT's source, and on the running network.

## Findings

| # | Question | Finding | How |
|---|---|---|---|
| 1 | Python side of ABCI (§5.4) | **Speak the socket protocol directly.** A uvarint length prefix, then a `Request` or `Response` protobuf; CometBFT opens four connections. It worked first time with generated classes, so no library is needed. | network |
| 2 | Version to pin (§5.4) | **v0.40.1**, needing Go 1.25. It includes the fix for GHSA-xhmq-g59g-c4cv, which stops a validator below a third of the power from setting a commit's median time; that matters to §11.6 item 1 design (b). | source |
| 3 | The parameter that turns vote extensions on (§10.6.6) | `consensus_params.abci.vote_extensions_enable_height` in the genesis file. | network |
| 4 | What the extension signature covers (§10.6.6) | **Not the block id.** The sign bytes are a length-delimited `CanonicalVoteExtension {extension, height, round, chain_id}`. The application verified **757 of 757** extension signatures over those bytes, and none failed. | source, network |
| 5 | What `PrepareProposal` gives per vote (§10.6.6 item 4, §11.6 item 4) | Only `validator` (address and power), `vote_extension`, `extension_signature` and `block_id_flag`. **No precommit signature, timestamp or block id.** `ProcessProposal` and `FinalizeBlock` get `round` and, per vote, `validator` and `block_id_flag`. The validator's public key is not given: the application keeps the keys from `InitChain`, as §10.6.6 item 1 already says. | source, network |
| 6 | What `ExtendVote` gives | The **hash of the block being precommitted**, the height, the block's transactions and its proposer; **not the round**. | source, network |
| 7 | The commit round (§10.6.6 item 2) | `proposed_last_commit.round` in `ProcessProposal` and `decided_last_commit.round` in `FinalizeBlock`. It matched the round of the reports in every block. | network |
| 8 | A full restart between h and h + 1 (§10.6.7 item 3) | **The extended commit survives.** All four validators and applications were killed with SIGKILL right after height 41 was committed, and restarted. The first block, 42, carried all four extended votes of height 41, each verified, and the chain went on. | network |
| 9 | A validator without the extended commit (§10.6.7 item 2) | **It does not start.** On start, consensus rebuilds the last commit from the stored extended commit, and panics if it is missing (`reconstructLastCommit`). The one exception is a state sync done offline, which rebuilds from the commit without extensions; such a node's proposal would carry no extensions and fail §10.6.6 item 5. | source |
| 10 | A validator whose data is wiped | It **rejoins and proposes valid blocks.** Its block store and application state were wiped at height 84. It switched to consensus at height 1, caught up through consensus gossip, and gathered the extended commits as it went; its later proposals verified 4 of 4. While catching up, CometBFT calls its `PrepareProposal` for heights the network has long passed; those proposals go nowhere. | network |
| 11 | Size limit of an extension (§10.6.6, size note) | CometBFT advertises **1 MiB** (`MaxVoteExtensionSize`), but the whole precommit must fit the consensus WAL's limit of **1,048,600 bytes**. With 64-byte and 1,000,000-byte extensions the chain ran (34 and 16 blocks in 30 s). With a 1,048,576-byte extension, every validator stopped with `CONSENSUS FAILURE` (WAL: "msg is too big: 1048862 bytes") and the chain made no block. | network |

## What it means for ADR 0007

- **§10.6.6 items 4.2 and 4.4 are dropped**, as §10.6.6 item 4 already provides when ABCI does not pass the precommit's fields (finding 5). The binding to the commit round still rests on items 4.1 and 4.5, which the spike confirms (findings 4 and 7).
- **Finding 6 lets the binding to the committed block come back, through the extension itself.** An honest validator puts the hash it is precommitting in its extension, which its extension signature then covers. This is proposed as Amendment 3 (§12 of the ADR), with the other changes below.
- **§10.6.7 item 2 is wrong about how a validator without the extended commit behaves** (finding 9): it does not vote and wait, it does not start. The conclusion stands: such a validator makes no valid proposal, and forcing is never skipped.
- **The application must bound its extensions itself** (finding 11), well below CometBFT's advertised limit, or one large extension halts every validator. With 64-byte entries, a bound of 1,000,000 bytes allows `G_max` up to about 15,600.

## Not tested here

- The round attack with real votes, which needs a height that commits in a later round (§10.8, CometBFT step).
- Validator-set changes and the H + 2 lag of §10.6.6 item 1.
- Online state sync, and a Byzantine proposer.

These remain in the build's CometBFT step.

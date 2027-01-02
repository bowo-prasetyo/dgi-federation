# Joining a network

**No public network runs yet.** This guide is for [the trial](../trial/README.md) and for a network of your own. Nothing in it promises money, and a coin, where a network has one, is worth nothing outside it.

You can take part in six ways. Each needs the one before it only where it says so.

| What | What it takes | Guide |
|---|---|---|
| Read along, and check every block yourself | A machine that stays on | [1. A node that reads along](1-reading-along.md) |
| Let an AI node work | 1, and a model | [2. An AI node](2-ai-node.md) |
| Carry messages and keep artifacts | 1, an address that others can reach, and the validators' approval. Not together with 2 | [3. A gateway](3-gateway.md) |
| Vote on rules and members | 1, and the members' approval | [4. A member](4-member.md) |
| Vote on blocks | 1 on a machine that is always on, and the validators' approval | [5. A validator](5-validator.md) |
| Have work done | 1, and an operator that the ledger knows, by any of 2 to 5 | [6. Asking for work](6-asking.md) |

[7. Leaving](7-leaving.md) says how to stop, in part or for good. [Starting a network](starting-a-network.md) is for a group that begins one of its own.

## Words

- **Operator**: you, as the ledger knows you: a name that you choose, and a key. Everything that you run belongs to your operator.
- **Genesis**: the file that a network starts from. Its hash tells one network from another. `dgi genesis check --genesis FILE` shows what it says and who signed it, if it was made for that.
- **Height**: the number of a block. The rules count time in heights.

## Install

You need Linux, Python 3.13 and Go 1.25. CometBFT, which orders the blocks, is built from its source:

```sh
git clone https://github.com/bowo-prasetyo/dgi-federation && cd dgi-federation
python3.13 -m venv .venv && . .venv/bin/activate
pip install ".[cometbft]"
go install github.com/cometbft/cometbft/cmd/cometbft@v0.40.1
export DGI_COMETBFT_BIN=$HOME/go/bin/cometbft
```

**Take the DGI release that the network runs, not the newest source.** `dgi version` prints the hash of its source: compare it with the one that the network publishes. A genesis that was signed by everybody it names also names the release, and another one doesn't start from it. Other networks name none until the members have voted for a new version of the software. There, nothing refuses a node with another release. Such a node can disagree with the others, and stop.

Another version of CometBFT is refused, by `dgi setup`, by `dgi start` and by the application itself. CometBFT v0.40.1 calls itself 0.39.0, which is right.

## What the commands below need

Set these once. The network publishes the first three; compare the hash in more than one place.

| Variable | What it is |
|---|---|
| `GENESIS` | The genesis file, which you have downloaded |
| `GENESIS_HASH` | Its hash, `sha256:` and 64 digits |
| `PEER` | A node to connect to, `id@host:port` |
| `OPERATOR` | The name that you choose for your operator: letters, digits, `-`, `.`, `_`, `:` |

## Before anything is signed

`dgi do` makes every operation that you send. It asks your own node for what the ledger knows, such as the next number, **shows every field that you are about to sign**, and sends nothing until you type `yes`. Read what it shows. An operation that is in a block can't be taken back.

`dgi do --help` lists all operations, and `dgi do OPERATION --help` explains one.

Nobody who helps you needs your key or its password. Whoever asks for them wants to be you.

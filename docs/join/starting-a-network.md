# Starting a network

This is for a group of people who start a network together. [Joining one](README.md) needs none of it. Install everything as [there](README.md#install), all with the same release: `dgi version` prints its hash, and the genesis will name it.

**A network that calls itself public needs at least:** four people with a validator each, five members who have none, and two operators of checkers. They should not work for each other. No program can check that; each of you signs for it.

It also keeps at least the usual times for looking, objecting, voting and waiting. Longer is allowed. `public` says how a network starts: later, votes can change most of this, in the open and under those same rules. A short trial isn't a public network, so leave `public` out there.

Decide on [the texts](../texts/README.md) first. You also need a document that says who you are and why you start this.

## 1. Everybody makes their own keys

Nobody makes a key for somebody else. Every one of you, on your own machine:

```bash
dgi key new operator.key
```

Whoever will run a validator makes its key too. It has no password, because CometBFT reads it:

```bash
dgi key new --validator validator.json
```

Keep copies of `operator.key` and its password. Each command prints the public part, `ed25519:...`. Give that, and the name of your operator, to the one who writes the choices, in a way that the others can confirm.

## 2. One of you writes the choices

Take [`genesis-choices.example.json`](genesis-choices.example.json) as `choices.json`, and put the four texts beside it. A file is named with `@`; what goes into the genesis is its hash. `params` holds only what differs from the usual. Then:

```bash
dgi genesis plan --choices choices.json --out genesis.json
```

It shows the whole genesis, and refuses one that says it is public and isn't fit for it. The network's name gets the hash of all that is in it, so the same name always means the same network. Send `genesis.json` and the four texts to everybody.

`genesis_time` is when the first block may come. Leave enough time for all signatures, and for the validators to start.

## 3. Everybody reads it and signs

Set `BLOCK_MS` to the milliseconds that a block takes between your machines, as you have measured it. Then you see how long each period really is.

```bash
dgi genesis sign --genesis genesis.json --operator-id "$OPERATOR" --key operator.key --block-ms "$BLOCK_MS" --text document.md --text constitution.md --text member-criteria.md --text validator-criteria.md
```

It shows everything, compares the texts with the hashes, and asks. Look at who is named, with which key, and at "Worth knowing". **Signing says that you agree with all of it, and that the people it names are who they say, as far as you know.** Send your signed `genesis.json` back.

If anything changes, it is another network with another name, and everybody signs again.

## 4. One of you collects

With all signed copies in the directory `signed`:

```bash
dgi genesis collect --genesis genesis.json signed/*.json
```

It says who is missing. Once nobody is, it prints the hash of the file. Publish the file, the texts and the hash in more than one place.

Everybody, and whoever joins later, can check it:

```bash
dgi genesis check --genesis genesis.json --block-ms "$BLOCK_MS"
```

No node starts from it while a signature is missing or wrong.

## 5. The validators start

With the published hash in `GENESIS_HASH`, each of you who runs a validator makes its node with the key that the genesis names:

```bash
dgi setup --home node --genesis genesis.json --genesis-hash "$GENESIS_HASH" --validator-key validator.json
```

**Then delete `validator.json`,** once you have a copy in a safe place. Two machines must never sign with it.

`dgi setup` prints the node's id. Exchange the ids and your addresses. Then start, with one `--peer` for each of the others, here with one in `PEER`:

```bash
dgi start --home node --peer "$PEER"
```

The node keeps the peers, so the next time `dgi start --home node` is enough. The first block comes at `genesis_time`, when validators with more than two thirds of the power are there. In another window, `dgi status --home node` says how it goes.

## 6. The checkers start

Some tasks have a check that the ledger can't do by itself. The operators of checkers do those, each on a machine of its own, with [a node that reads along](1-reading-along.md). At least two are needed: **while fewer than two run, such work waits, and nothing on the ledger says why.**

Take [`checker.example.toml`](checker.example.toml) as `checker.toml`. It says whether this checker runs code that models have written, which needs [bubblewrap](https://github.com/containers/bubblewrap). The ledger keeps which versions are installed here. After an update, register a new checker with another name.

```bash
dgi key new checker.key
dgi do registerChecker --config checker.toml --checker-id "$OPERATOR-checks" --checker-key checker.key --operator-id "$OPERATOR" --key operator.key
```

Run it. Like an AI node, it takes the password from a file that only you can read:

```bash
DGI_KEY_PASSWORD_FILE=checker.password dgi checker serve --checker-id "$OPERATOR-checks" --config checker.toml --genesis genesis.json --key checker.key --ledger checker-blocks.sqlite
```

**The tasks come from strangers.** A formula is worked out in a process of its own, with a limit on time and memory; code runs in a sandbox. Still, run a checker on a machine, or as a user, that holds nothing else of value.

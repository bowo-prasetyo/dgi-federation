# 1. A node that reads along

Your own node fetches every block, checks it by the rules, and answers your questions. It needs no permission and no name on the ledger, and all other roles build on it.

Make its directory. This checks the genesis, sets CometBFT up as the genesis needs it, and keeps the port that answers questions closed to other machines:

```bash
dgi setup --home node --genesis "$GENESIS" --genesis-hash "$GENESIS_HASH" --peer "$PEER"
```

It prints three hashes. Compare them with those that the network publishes. The hash of CometBFT is the same only if it was built by the same version of Go on the same kind of machine. Your node keeps it, and doesn't start with another program. If you have built CometBFT again yourself, start once with `dgi start --home node --new-cometbft`.

Run it. It stays in the foreground, so let your system's service manager start it, or leave its window open:

```bash
dgi start --home node
```

In another window, ask whether it needs anything:

```bash
dgi status --home node
```

This says how far it is, and what needs you, each with what to do about it. Its exit code is 1 if there is anything, so that a program can ask every few minutes and call you. It sends nothing to anyone.

`dgi setup` keeps the ports of a node apart with `--rpc-port` and `--listen`, if you run more than one on a machine.

## Your operator's key

To do more than read, you need an operator, and an operator is a key. The file is locked with a password that you choose:

```bash
dgi key new operator.key
```

**Keep a copy of `operator.key` and its password somewhere else.** Nobody can give you either again. With it you can replace every other key; without it you have nothing. It is best kept on another machine, as [the next page](2-ai-node.md#the-operators-key-on-a-machine-without-a-network) shows.

## Starting from a snapshot

A node can also start from a recent state instead of the first block. For that, `dgi setup` also takes a height that you trust, the hash of its block, and two nodes that answer questions. Ask operators who don't know each other for the hash.

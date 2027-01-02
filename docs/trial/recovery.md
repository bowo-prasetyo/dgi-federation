# All stop, and recover

A network can normally just start again, because CometBFT keeps its blocks. This is for when it can't: no validator has CometBFT's own store of the last block any more. Each still has the ledger, in `node/app`. In the trial it is done once on purpose, and announced before.

**Never do this with a validator whose network still runs without it.** It clears what keeps a validator from signing two blocks at one height.

Everybody works in the directory that holds `node`, with the operator's name in `OPERATOR`.

## 1. Everybody stops, and says where

All stop `dgi start`, and everything else that follows the network: AI nodes, gateways, checkers. Then each validator's operator writes down the last block of its ledger:

```bash
python -m dgi.cometbft.recovery stop-point --app-home node/app --genesis node/config/genesis.json > stop-point.json
```

Compare these files. Validators with more than two thirds of the power need the same one, and the others can't take part in this. If too few have the same, start all again as usual for a minute, and stop again.

## 2. One of you writes the genesis to go on from

```bash
python -m dgi.cometbft.recovery restart --genesis node/config/genesis.json --stop-point stop-point.json --out restart.json
```

It is the same genesis with the place where the network goes on. Its name and signatures stay. Send `restart.json` to everybody, and compare the hash that is printed.

## 3. Each validator votes

This clears CometBFT's store. The ledger in `node/app` stays:

```bash
"$DGI_COMETBFT_BIN" unsafe-reset-all --home node --keep-addr-book
```

With `restart.json` beside `node`:

```bash
python -m dgi.cometbft.recovery vote --home node --app-home node/app --restart restart.json > "$OPERATOR.vote.json"
```

Look into the file before you send it: a refusal is no vote.

## 4. One of you makes the package

With the votes in the directory `votes`:

```bash
python -m dgi.cometbft.recovery certificate --restart restart.json --stop-point stop-point.json votes/*.json > recovery.json
```

Send `recovery.json` to everybody.

## 5. Everybody goes on

Validators, and everybody else with a node. **Those without a validator clear CometBFT's store now, with the first command of step 3.**

```bash
cp restart.json node/config/genesis.json
cp recovery.json node/app/recovery.json
```

Start as always:

```bash
dgi start --home node
```

Give `restart.json` as `--genesis` to AI nodes, gateways, checkers and `dgi ask` from now on, and start them again. **Whoever joins later can't start from the first block any more.** It takes the network's first genesis, and [starts from a snapshot](../join/1-reading-along.md#starting-from-a-snapshot) that was made after this.

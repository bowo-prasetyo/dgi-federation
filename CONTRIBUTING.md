# Contributing

To run a part of a network, see [the guide for joining](docs/join/README.md). This page is about changing the code. Problems of security go [another way](SECURITY.md).

## Set up

```sh
git clone https://github.com/bowo-prasetyo/dgi-federation && cd dgi-federation
python3.13 -m venv .venv && . .venv/bin/activate
pip install -e ".[test,cometbft]"
pytest -q tests/test_do.py
```

The whole suite takes about 12 minutes on four cores if you run its files in four parts at once. Tests that start real validators are skipped unless `DGI_COMETBFT_BIN` names a CometBFT program of the version in the guide.

## How a change is made

1. **A change of the rules starts with a decision record** in [`docs/decisions`](docs/decisions/README.md): what was found, what is decided, its limits and the way out of each, what it doesn't prove, and the checks, written down before the build. The maintainer accepts or refuses it. A repair of a rule is written down in the record that it belongs to.
2. **The state machine stays deterministic.** Nothing in it reads a clock, a file, the network or the order of a set, and it uses no floating point. All nodes must get the same result from the same blocks.
3. **Each change has a test that fails without it.** For rules we also put faults in on purpose, and see that a test finds each.
4. **No test is skipped or weakened to get a green run.**
5. **A new operation** needs a schema, a line on what it does, and a place in the lists of `src/dgi/do.py`. Tests say what is missing.
6. **A change to `docs/join` or `docs/trial`** is run by a test, command by command. Blocks marked `bash` are run as they stand.

Write plainly: short sentences, common words, and numbers that were measured. Say what isn't known.

By contributing you agree that your work is under the [license](LICENSE) of this repository.

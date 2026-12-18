"""The block interval is a consensus parameter (ADR 0007 §18, Amendment 6).

A deadline is a number of blocks; the genesis fixes how long a block takes, as
``block_interval_ms``, and the adapter refuses to run a node whose ``timeout_commit`` differs
or that skips it. The checks of CometBFT's configuration need the protobuf runtime (the extra
``cometbft``) and are skipped without it.
"""

from __future__ import annotations

import json
from dataclasses import asdict, replace

import pytest

from dgi.consensus import (
    ConsensusParams,
    Genesis,
    GenesisError,
    Validator,
    genesis_hash,
)


def _adapter():
    pytest.importorskip("google.protobuf")
    from dgi.cometbft import app
    return app


def test_the_block_interval_is_a_non_negative_integer_of_the_genesis():
    assert ConsensusParams().block_interval_ms == 1000  # CometBFT's own default
    Genesis("c", params=ConsensusParams(block_interval_ms=0))  # no pause: allowed, as in CometBFT
    for bad in (-1, 1.5, True, "300", None):
        with pytest.raises(GenesisError, match="block_interval_ms"):
            Genesis("c", params=ConsensusParams(block_interval_ms=bad))


def test_the_block_interval_is_part_of_the_genesis_hash():
    key = Validator(bytes(32), 1)
    a = Genesis("c", (key,), ConsensusParams(vote_extensions=True, block_interval_ms=300))
    b = replace(a, params=replace(a.params, block_interval_ms=301))
    assert genesis_hash(a) != genesis_hash(b)


@pytest.mark.parametrize(("text", "ns"), [
    ("0", 0), ("0s", 0), ("300ms", 300_000_000), ("1s", 10**9), ("1.5s", 1_500_000_000),
    ("1m0.5s", 60_500_000_000), ("2h", 7200 * 10**9), ("10us", 10_000), ("10µs", 10_000), ("7ns", 7),
])
def test_go_durations_are_read_as_cometbft_reads_them(text, ns):
    assert _adapter().parse_duration(text) == ns


@pytest.mark.parametrize("text", ["", "300", "-1s", "1 s", "s", "1sec", "1.s.", "ms300"])
def test_a_malformed_duration_is_refused(text):
    with pytest.raises(ValueError):
        _adapter().parse_duration(text)


def _config(tmp_path, consensus: str):
    path = tmp_path / "config.toml"
    path.write_text('proxy_app = "tcp://127.0.0.1:1"\n\n[consensus]\n' + consensus)
    return path


def test_a_node_whose_timeout_commit_is_the_genesis_interval_may_run(tmp_path):
    app = _adapter()
    params = ConsensusParams(block_interval_ms=300)
    app.check_node_config(_config(tmp_path, 'timeout_commit = "300ms"\nskip_timeout_commit = false\n'), params)
    app.check_node_config(_config(tmp_path, 'timeout_commit = "0.3s"\n'), params)  # the same span, written another way


@pytest.mark.parametrize("consensus", [
    'timeout_commit = "1s"\n',                                 # CometBFT's default, not the genesis interval
    'timeout_commit = "299ms"\n',
    'timeout_commit = "300"\n',                                # not a duration
    'timeout_commit = 300\n',
    '',                                                        # not set: CometBFT would use its default
    'timeout_commit = "300ms"\nskip_timeout_commit = true\n',  # would not wait when all precommits are in
])
def test_a_node_configured_otherwise_is_refused(tmp_path, consensus):
    app = _adapter()
    with pytest.raises(app.GenesisMismatch, match="timeout_commit"):
        app.check_node_config(_config(tmp_path, consensus), ConsensusParams(block_interval_ms=300))


def test_the_genesis_file_carries_the_interval(tmp_path):
    app = _adapter()
    params = ConsensusParams(block_interval_ms=250)
    doc = {"chain_id": "c", "validators": [],
           "consensus_params": {"abci": {"vote_extensions_enable_height": "0"}},
           "app_state": {"dgi": {"params": asdict(params)}}}
    path = tmp_path / "genesis.json"
    path.write_text(json.dumps(doc))
    assert app.load_genesis(path).params.block_interval_ms == 250

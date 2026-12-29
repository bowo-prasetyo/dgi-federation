"""The restart configuration as CometBFT's ``genesis.json``, and the recovery package (ADR 0007
§21, Amendment 7). The tests on four validators are in ``test_cometbft_recovery.py``; these need
only the protobuf runtime (the extra ``cometbft``).
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("google.protobuf")

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
)

from dgi import environment
from dgi.cometbft import app as abci_app
from dgi.cometbft.app import AbciApplication, GenesisMismatch, load_genesis
from dgi.cometbft.proto.tendermint.abci import types_pb2 as abci
from dgi.cometbft.recovery import (
    PACKAGE,
    load_package,
    package,
    restart_genesis,
    set_at,
)
from dgi.consensus import (
    ConsensusParams,
    GenesisError,
    ReportsError,
    encode_extension,
    genesis_hash,
    make_recovery_vote,
    public_bytes,
)
from dgi.keys import KeyPair
from dgi.versions import EXIT_UNKNOWN

KEYS = [Ed25519PrivateKey.from_private_bytes(bytes([i + 1]) * 32) for i in range(4)]
POINT = {"height": 41, "block_hash": "sha256:" + "ab" * 32, "app_hash": "sha256:" + "cd" * 32}


def _doc():
    params = ConsensusParams(vote_extensions=True)
    return {"chain_id": "dgi-test", "initial_height": "0", "app_hash": "",
            "validators": [{"pub_key": {"type": "tendermint/PubKeyEd25519",
                                        "value": base64.b64encode(public_bytes(k)).decode()}, "power": "1"}
                           for k in KEYS],
            "consensus_params": {"abci": {"vote_extensions_enable_height": "1"}},
            "app_state": {"dgi": {"params": {"vote_extensions": params.vote_extensions,
                                             "block_interval_ms": params.block_interval_ms}}}}


def _load(tmp_path, doc, name="genesis.json"):
    path = tmp_path / name
    path.write_text(json.dumps(doc))
    return load_genesis(path)


def test_the_restart_configuration_keeps_the_chain_and_starts_after_the_stop_point(tmp_path):
    first = _load(tmp_path, _doc())
    doc = restart_genesis(_doc(), POINT)
    restart = _load(tmp_path, doc, "restart.json")
    assert doc["initial_height"] == "42" and doc["app_hash"] == "CD" * 32
    assert (restart.chain_id, restart.validators, restart.params) == (first.chain_id, first.validators, first.params)
    assert restart.recovery.number == 1 and restart.recovery.height == 41
    assert restart.restart(0) == first
    second = _load(tmp_path, restart_genesis(doc, {**POINT, "height": 90}), "second.json")
    assert [r.number for r in second.recoveries] == [1, 2]
    assert genesis_hash(second.restart(1)) == genesis_hash(restart)  # recovery 1's certificate still checks


@pytest.mark.parametrize("change", [
    {"initial_height": "41"},  # CometBFT would start at the stop point, not after it
    {"initial_height": "0"},
    {"app_hash": "00" * 32},  # CometBFT would accept an application at another state
    {"app_hash": ""},
])
def test_a_restart_configuration_whose_start_disagrees_with_its_recovery_is_refused(tmp_path, change):
    with pytest.raises(GenesisMismatch, match="last recovery"):
        _load(tmp_path, {**restart_genesis(_doc(), POINT), **change})


@pytest.mark.parametrize("change", [{"initial_height": "5"}, {"app_hash": "CD" * 32}])
def test_a_genesis_without_a_recovery_starts_at_height_one_on_no_state(tmp_path, change):
    with pytest.raises(GenesisMismatch, match="last recovery"):
        _load(tmp_path, {**_doc(), **change})


def test_unknown_fields_of_the_application_state_are_refused(tmp_path):
    doc = _doc()
    doc["app_state"]["dgi"]["checkpoint"] = {}
    with pytest.raises(GenesisMismatch, match="unknown fields"):
        _load(tmp_path, doc)


def test_a_package_is_installed_only_for_its_configuration(tmp_path):
    restart = _load(tmp_path, restart_genesis(_doc(), POINT), "restart.json")
    other = _load(tmp_path, restart_genesis(_doc(), {**POINT, "block_hash": "sha256:" + "ee" * 32}), "other.json")
    ext = encode_extension(POINT["block_hash"], [])
    pkg = package(restart, [make_recovery_vote(k, restart, ext) for k in KEYS[:3]])
    assert pkg["config_hash"] == genesis_hash(restart)
    home = tmp_path / "app"
    home.mkdir()
    assert load_package(home, restart) is None
    (home / PACKAGE).write_text(json.dumps(pkg))
    assert load_package(home, restart) == pkg["certificate"]
    with pytest.raises(ReportsError, match="another restart configuration"):
        load_package(home, other)
    with pytest.raises(ReportsError):  # two thirds of the power is not more than two thirds
        package(restart, [make_recovery_vote(k, restart, ext) for k in KEYS[:2]])


def test_a_validator_in_another_environment_refuses_to_start(tmp_path):
    """ADR 0007 §11.7 item 7 (§24.1 item 9): the application refuses to start in an environment other
    than the one its genesis names. One that will start from a snapshot is asked once it has it (ADR 0016 §3.3)."""
    def start(named, seed: str = "0", sync: bool = False) -> str | None:
        """Why the application doesn't start; None if it listens."""
        home = Path(tempfile.mkdtemp(dir=tmp_path))
        doc = _doc()
        if named is not None:
            doc["app_state"]["dgi"]["environment"] = named
        (home / "genesis.json").write_text(json.dumps(doc))
        with tempfile.TemporaryDirectory() as at:  # a short path, for a socket
            (home / "config.toml").write_text(f'proxy_app = "unix://{at}/s"\n[consensus]\ntimeout_commit = '
                                              f'"{ConsensusParams().block_interval_ms}ms"\n[statesync]\nenable = {str(sync).lower()}\n')
            proc = subprocess.Popen(
                [sys.executable, "-m", "dgi.cometbft.app", "--home", str(home), "--genesis", str(home / "genesis.json"),
                 "--socket", f"{at}/s", "--config", str(home / "config.toml")],
                stderr=subprocess.PIPE, text=True, env={**os.environ, "PYTHONHASHSEED": seed})
            try:
                while proc.poll() is None:
                    if os.path.exists(f"{at}/s"):
                        return None
                    time.sleep(0.05)
                assert proc.returncode == EXIT_UNKNOWN
                return proc.stderr.read()
            finally:
                proc.kill()
                proc.communicate()

    named = environment.pinned()
    other = {**named, "libraries": {**named["libraries"], "cryptography": "42.0.0"}}
    assert start(named) is None
    assert "not the one the genesis names" in (why := start(named, seed="1")) and "pythonhashseed" in why
    assert "this release is made for cryptography" in start(other)
    assert start(other, sync=True) is None
    assert "must name the environment" in start(None)


def test_a_query_never_shows_a_block_before_it_is_committed(tmp_path, monkeypatch):
    """CometBFT may ask between ``FinalizeBlock`` and ``Commit``, when the state is already that of the new block."""
    app = AbciApplication(tmp_path / "app", _load(tmp_path, _doc()))
    asked = threading.Event()

    def ask() -> dict:
        asked.set()
        r = app.handle(abci.Request(query=abci.RequestQuery(path="/state"))).query
        return {"code": r.code, "log": r.log, **(json.loads(r.value) if r.value else {})}

    before = ask()
    block = abci.RequestFinalizeBlock(height=1, hash=b"h" * 32, proposer_address=b"p" * 20)
    block.time.seconds = 1_700_000_000
    app.handle(abci.Request(finalize_block=block))
    monkeypatch.setattr(abci_app, "COMMIT_WAIT_S", 0.05)
    assert ask() == {"code": 1, "log": "a block is being committed: ask again"}  # no commit comes: it doesn't wait for ever
    monkeypatch.setattr(abci_app, "COMMIT_WAIT_S", 30)
    got, asked = [], threading.Event()
    waiting = threading.Thread(target=lambda: got.append(ask()))
    waiting.start()
    assert asked.wait(10)
    time.sleep(0.2)
    assert not got
    app.handle(abci.Request(commit=abci.RequestCommit()))
    waiting.join(10)
    assert before["height"] == 0 and got[0]["height"] == 1 and got == [ask()]


# Real keys: the genesis takes an operator key only in its canonical text (ADR 0007 §39).
KA, KB = (KeyPair.from_seed(bytes([i]) * 32).public for i in (1, 2))
OPERATORS = [{"operator_id": "checker-operator-1", "public_key": KA},
             {"operator_id": "checker-operator-2", "public_key": KB}]


def test_the_checker_operators_are_read_from_the_genesis_and_kept_by_a_restart(tmp_path):
    """Amendment 10 item 1: ``app_state.dgi.checker_operators`` names the operators whose checkers
    may attest. It is in the genesis hash, and a restart configuration keeps it."""
    doc = _doc()
    doc["app_state"]["dgi"]["checker_operators"] = OPERATORS
    genesis = _load(tmp_path, doc)
    assert genesis.checker_operators == (("checker-operator-1", KA), ("checker-operator-2", KB))
    assert genesis_hash(genesis) != genesis_hash(_load(tmp_path, _doc(), "open.json"))
    restart = _load(tmp_path, restart_genesis(doc, POINT), "restart.json")
    assert restart.checker_operators == genesis.checker_operators
    assert genesis_hash(restart.restart(0)) == genesis_hash(genesis)


@pytest.mark.parametrize("listed, error", [
    ({"checker-operator-1": KA}, GenesisMismatch),
    ([{"operator_id": "checker-operator-1"}], GenesisMismatch),
    (OPERATORS[:1], GenesisError),
    ([OPERATORS[0], OPERATORS[0]], GenesisError),
    ([OPERATORS[0], {"operator_id": "checker-operator-2", "public_key": "ed25519:b"}], GenesisError),
])
def test_a_malformed_list_of_checker_operators_is_refused(tmp_path, listed, error):
    doc = _doc()
    doc["app_state"]["dgi"]["checker_operators"] = listed
    with pytest.raises(error):
        _load(tmp_path, doc)


def test_a_recovery_counts_the_votes_of_the_validators_at_the_stop_point(tmp_path):
    """Not the genesis's: with terms, those may all be gone (ADR 0015 §3.2, check 16)."""
    restart = _load(tmp_path, restart_genesis(_doc(), POINT), "restart.json")
    ext = encode_extension(POINT["block_hash"], [])
    now = [Ed25519PrivateKey.from_private_bytes(bytes([i + 50]) * 32) for i in range(4)]
    point = {**POINT, "validators": [{"public_key": public_bytes(k).hex(), "power": 10} for k in now]}
    assert restart_genesis(_doc(), point) == restart_genesis(_doc(), POINT)  # the configuration doesn't name them
    votes = [make_recovery_vote(k, restart, ext) for k in now[:3]]
    pkg = package(restart, votes, set_at(point))
    (tmp_path / PACKAGE).write_text(json.dumps(pkg))
    assert load_package(tmp_path, restart, set_at(point)) == pkg["certificate"]
    for refused in (lambda: package(restart, votes), lambda: load_package(tmp_path, restart),
                    lambda: package(restart, votes[:2], set_at(point)),
                    lambda: package(restart, [make_recovery_vote(k, restart, ext) for k in KEYS], set_at(point))):
        with pytest.raises(ReportsError):
            refused()

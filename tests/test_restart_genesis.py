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

import pytest

pytest.importorskip("google.protobuf")

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
)

from dgi import environment
from dgi.cometbft.app import GenesisMismatch, load_genesis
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


def test_a_validator_with_another_hash_seed_refuses_to_start(tmp_path):
    """ADR 0007 §11.7 item 7 (§24.1 item 9): the application refuses to start in an environment other
    than the one its genesis names."""
    genesis = tmp_path / "genesis.json"
    genesis.write_text(json.dumps({"app_state": {"dgi": {"environment": environment.pinned()}}}))
    code = "import sys; from pathlib import Path; from dgi.cometbft.app import check_environment; " \
           "check_environment(Path(sys.argv[1]))"
    run = lambda seed: subprocess.run([sys.executable, "-c", code, str(genesis)], capture_output=True, text=True, check=False,
                                      env={**os.environ, "PYTHONHASHSEED": seed})
    assert run("0").returncode == 0
    refused = run("1")
    assert refused.returncode != 0 and "GenesisMismatch" in refused.stderr and "pythonhashseed" in refused.stderr
    other = {**environment.pinned(), "sympy": "0.0.1"}
    genesis.write_text(json.dumps({"app_state": {"dgi": {"environment": other}}}))
    assert "sympy" in run("0").stderr
    genesis.write_text(json.dumps({"app_state": {"dgi": {}}}))
    assert run("0").returncode != 0  # a genesis that names no environment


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

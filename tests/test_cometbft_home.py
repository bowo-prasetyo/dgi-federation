"""``dgi setup`` and ``dgi start`` (ADR 0020 §3.1 items 3 and 5, check 4 of §6): what they refuse, and that nothing in a node's
directory makes a released node misbehave. The rest of them is run by the guide (``test_cometbft_guide.py``).

Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version."""

from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from faulty import BYZANTINE, CRASH, FaultyNet

from dgi.canonical import hash_value
from dgi.cli import main
from dgi.cometbft.app import load_genesis
from dgi.cometbft.net import LocalNet, write_settings
from dgi.do import file_hash
from dgi.keys import KeyPair
from dgi.orderer import encode_operation
from dgi.validators import build_affiliation

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def genesis(tmp_path_factory):
    net = LocalNet(tmp_path_factory.mktemp("net") / "net", "a-network", n=1).init()
    path = tmp_path_factory.mktemp("published") / "genesis.json"
    path.write_bytes((net.nodes[0].home / "config" / "genesis.json").read_bytes())
    return path


def setup(home: Path, genesis: Path, *more: str) -> int:
    return main(["setup", "--home", str(home), "--genesis", str(genesis), *more])


def test_a_directory_is_made_as_the_genesis_needs_it(genesis, tmp_path, capsys):
    home = tmp_path / "node"
    hash_ = "AB" * 32
    assert setup(home, genesis, "--genesis-hash", file_hash(str(genesis)), "--peer", "a@h:1", "--peer", "b@h:2", "--rpc-port", "9001",
                 "--external-address", "me.example:26656", "--trust-height", "500", "--trust-hash", hash_, "--snapshot-server", "x:1",
                 "--snapshot-server", "y:2") == 0
    said = capsys.readouterr().out
    for shown in (file_hash(str(genesis)), file_hash(os.environ["DGI_COMETBFT_BIN"]), "a-network"):
        assert shown in said
    made = tomllib.loads((home / "config" / "config.toml").read_text())
    assert made["rpc"]["laddr"] == "tcp://127.0.0.1:9001" and made["proxy_app"] == f"unix://{home}/run/app.sock"
    assert made["p2p"]["persistent_peers"] == "a@h:1,b@h:2" and made["p2p"]["external_address"] == "me.example:26656"
    assert made["consensus"]["timeout_commit"] == f"{load_genesis(genesis).params.block_interval_ms}ms"
    assert made["statesync"] | {"enable": True, "trust_height": 500, "trust_hash": hash_, "rpc_servers": "x:1,y:2"} == made["statesync"]
    assert home.stat().st_mode & 0o777 == 0o700
    key = (home / "config" / "priv_validator_key.json").read_bytes()
    assert setup(home, genesis) == 1 and "isn't empty" in capsys.readouterr().err  # no key is lost by a second time
    assert (home / "config" / "priv_validator_key.json").read_bytes() == key


def test_what_setup_and_start_refuse(genesis, tmp_path, capsys):
    def refused(*args, words: str) -> None:
        assert main([str(a) for a in args]) == 1
        said = capsys.readouterr().err
        assert words in said and said.startswith("error: "), said

    new = tmp_path / "new"
    at = ("setup", "--home", new, "--genesis", genesis)
    refused(*at, "--genesis-hash", hash_value("another"), words="it isn't the genesis you mean")
    refused(*at, "--trust-height", "5", words="come together")
    refused(*at, "--trust-height", "5", "--trust-hash", "AB", "--snapshot-server", "x:1", words="two servers")
    refused(*at, "--cometbft", tmp_path / "none", words="CometBFT isn't here")
    refused("setup", "--home", tmp_path / ("long" * 30), "--genesis", genesis, words="too long a path")
    refused("start", "--home", new, words="holds no node")
    refused("status", "--home", new, words="holds no node")
    assert not new.exists()
    # A genesis that needs another Python: the directory is made, and the node doesn't start before that is changed.
    doc = json.loads(genesis.read_text())
    doc["app_state"]["dgi"]["environment"]["python"] = "3.9"
    other = tmp_path / "other.json"
    other.write_text(json.dumps(doc))
    assert setup(new, other) == 1 and "'3.9'" in capsys.readouterr().err
    refused("start", "--home", new, words="'3.9'")
    with pytest.raises(ValueError, match="another CometBFT's"):
        write_settings(new / "config" / "config.toml", {("p2p", "no_such_setting"): "1"})


@pytest.mark.parametrize("net_class", [LocalNet, FaultyNet])
def test_a_released_node_has_no_switch_that_makes_it_misbehave(net_class, tmp_path):
    """The files that the tests' own application reads are in its home. Only that one follows them."""
    net = net_class(tmp_path / "net", "a-network", n=1).init()
    home = net.nodes[0].app_home
    home.mkdir(parents=True)
    key = KeyPair.from_seed(b"k" * 32)
    never = encode_operation("a-network", "declareAffiliation", build_affiliation(
        "a-network", operator_id="nobody", operator_key=key, group=None, version=7))  # refused by every honest validator
    (home / BYZANTINE).write_text(json.dumps({"insert": [never]}))
    (home / CRASH).write_text(json.dumps({"point": "before_commit", "height": 6}))
    try:
        net.start()
        if net_class is FaultyNet:
            net.wait(lambda: net.nodes[0].app.poll() == 137, what="its death at block 6")
            return
        net.wait_ready()
        net.wait_height(9)
        assert net.nodes[0].app.poll() is None and not any(never in net.block(h)["txs"] for h in range(1, 9))
    finally:
        net.stop()


def test_no_source_names_such_a_switch():
    for path in (ROOT / "src").rglob("*.py"):
        text = path.read_text()
        assert "byzantine.json" not in text and "crash.json" not in text, path

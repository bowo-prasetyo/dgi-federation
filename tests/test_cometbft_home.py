"""``dgi setup`` and ``dgi start`` (ADR 0020 §3.1 items 3 and 5, check 4 of §6): what they refuse, and that nothing in a node's
directory makes a released node misbehave. The rest of them is run by the guide (``test_cometbft_guide.py``).

Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version."""

from __future__ import annotations

import base64
import json
import os
import signal
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

import test_founding as founders
from faulty import BYZANTINE, CRASH, FaultyNet

from dgi import founding
from dgi.canonical import hash_value
from dgi.cli import main
from dgi.cometbft.app import load_genesis
from dgi.cometbft.net import LocalNet, write_settings
from dgi.do import file_hash
from dgi.keys import KeyPair, public_of
from dgi.orderer import encode_operation
from dgi.validators import build_affiliation, consensus_key_bytes
from dgi.versions import EXIT_UNKNOWN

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
    assert made["p2p"]["persistent_peers_max_dial_period"] == "10s" and made["p2p"]["pex"] is True  # which is what heeds it
    assert made["consensus"]["timeout_commit"] == f"{load_genesis(genesis).params.block_interval_ms}ms"
    assert made["statesync"] | {"enable": True, "trust_height": 500, "trust_hash": hash_, "rpc_servers": "x:1,y:2"} == made["statesync"]
    assert home.stat().st_mode & 0o777 == 0o700
    key = (home / "config" / "priv_validator_key.json").read_bytes()
    public, locked = public_of(home / "config" / "priv_validator_key.json")  # CometBFT's own file, as it writes it
    assert not locked and base64.b64encode(consensus_key_bytes(public)).decode() == json.loads(key)["pub_key"]["value"]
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
    # Once there is a ledger, the version that it has got to says what is needed, and the application knows that alone: this
    # ledger is at its beginning, so it stops with the code for another release or environment.
    (new / "app").mkdir(mode=0o700)
    (new / "app" / "application.sqlite").touch()
    write_settings(new / "config" / "config.toml", {("rpc", "laddr"): '"tcp://127.0.0.1:0"', ("p2p", "laddr"): '"tcp://127.0.0.1:0"'})
    done = subprocess.run([sys.executable, "-m", "dgi.cli", "start", "--home", str(new)], capture_output=True, text=True, timeout=60, check=False)
    assert done.returncode == EXIT_UNKNOWN and "3.9" in done.stderr and "this Python isn't as" not in done.stderr, done.stderr
    with pytest.raises(ValueError, match="another CometBFT's"):
        write_settings(new / "config" / "config.toml", {("p2p", "no_such_setting"): "1"})


def test_setup_takes_a_validators_key_that_a_genesis_names(genesis, tmp_path, capsys, monkeypatch):
    """ADR 0020 §3.3: the key is there before the node is."""
    key, home = tmp_path / "validator.json", tmp_path / "node"
    assert main(["key", "new", "--validator", str(key)]) == 0
    KeyPair.generate().save(tmp_path / "operator.key")
    assert setup(home, genesis, "--validator-key", str(tmp_path / "operator.key")) == 1
    assert "isn't a validator's key as CometBFT keeps it" in capsys.readouterr().err and not home.exists()
    assert setup(home, genesis, "--validator-key", str(key)) == 0
    made = home / "config" / "priv_validator_key.json"
    assert made.read_bytes() == key.read_bytes() and made.stat().st_mode & 0o777 == 0o600
    said = capsys.readouterr().out
    assert "nothing about being public, and nobody signed it" in said
    shown = subprocess.run([os.environ["DGI_COMETBFT_BIN"], "show-validator", "--home", str(home)], capture_output=True, text=True, check=True)
    assert json.loads(shown.stdout)["value"] == json.loads(key.read_text())["pub_key"]["value"]  # CometBFT reads the same key
    # From a snapshot, the version of that time says which Python it needs, and the genesis's isn't asked for.
    doc = json.loads(genesis.read_text())
    doc["app_state"]["dgi"]["environment"]["python"] = "3.9"
    (tmp_path / "other.json").write_text(json.dumps(doc))
    assert setup(tmp_path / "late", tmp_path / "other.json", "--trust-height", "500", "--trust-hash", "AB" * 32, "--snapshot-server", "x:1",
                 "--snapshot-server", "y:2") == 0

    def next_step(_binary):
        raise RuntimeError("the environment was passed")
    monkeypatch.setattr("dgi.cometbft.home.engine", next_step)
    capsys.readouterr()
    assert main(["start", "--home", str(tmp_path / "late")]) == 1 and capsys.readouterr().err == "error: the environment was passed\n"


def _without_record(dgi: dict, *and_: str) -> None:
    """As a genesis that nobody signs."""
    dgi["environment"] = dgi.pop("founding")["version"]["environment"]
    for name in and_:
        del dgi[name]


CHANGES = {
    "operator v3 hasn't signed the genesis (1 of 11 missing": lambda dgi: dgi["founding"]["signatures"].pop(),
    "operator c0 hasn't signed the genesis (11 of 11 missing": lambda dgi: dgi["founding"]["signatures"].clear(),
    "operator c0's signature of the genesis is wrong": lambda dgi: dgi["founding"]["signatures"][0].update(
        signature=dgi["founding"]["signatures"][1]["signature"]),
    "operator m1's signature of the genesis is wrong": lambda dgi: dgi["founding"]["signatures"][3].update(signature="AAAA"),
    "nobody that it names has signed it": _without_record,
    "isn't this genesis's": lambda dgi: _without_record(dgi, "public"),
}


def test_a_genesis_that_was_changed_after_setup_stops_every_start(tmp_path):
    """ADR 0020 §12.2: with a ledger and without one, in one line, and before anything is made."""
    for t in founders.TEXTS:
        (tmp_path / t).write_text(t)
    choices = {**json.loads((ROOT / "docs" / "join" / "genesis-choices.example.json").read_text()), **founders.people(), "genesis_time": "2026-06-01T12:00:00Z"}
    genesis, home = tmp_path / "genesis.json", tmp_path / "n"
    founding.write(genesis, founders.signed(founding.plan(choices, tmp_path)))
    assert setup(home, genesis, "--listen", "127.0.0.1:0", "--rpc-port", "0") == 0
    file, ledger = home / "config" / "genesis.json", home / "app" / "application.sqlite"
    command = [sys.executable, "-m", "dgi.cli", "start", "--home", str(home)]

    def refused(words: str) -> None:
        doc = json.loads(genesis.read_text())
        CHANGES[words](doc["app_state"]["dgi"])
        file.write_text(json.dumps(doc))
        done = subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)
        why = [line for line in done.stderr.splitlines() if line.startswith("this node doesn't start: ")]
        assert done.returncode == 1 and len(why) == 1 and words in why[0] and "Traceback" not in done.stderr, done.stderr
    for words in CHANGES:
        refused(words)
        assert not ledger.exists()
    file.write_bytes(genesis.read_bytes())
    with (tmp_path / "log").open("w") as out:
        node = subprocess.Popen(command, stdout=out, stderr=out)
        try:
            end = time.monotonic() + 60
            while "Completed ABCI Handshake" not in (tmp_path / "log").read_text():
                assert node.poll() is None and time.monotonic() < end, (tmp_path / "log").read_text()
                time.sleep(0.1)
        finally:
            node.send_signal(signal.SIGTERM)
            node.wait(45)
    assert ledger.exists()
    for words in CHANGES:
        refused(words)


def other_program(path: Path, says: str) -> Path:
    """The real CometBFT behind another name, which says that it is version ``says``."""
    path.write_text(f'#!/bin/sh\n[ "$1" = version ] && echo "{says}" && exit 0\nexec "{os.environ["DGI_COMETBFT_BIN"]}" "$@"\n')
    path.chmod(0o755)
    return path


def test_a_node_runs_with_the_cometbft_of_its_release_and_of_its_setup(genesis, tmp_path, capsys):
    """ADR 0020 §10.1: by mistake no node starts with another version, or with another program than the one before."""
    home, old = tmp_path / "node", other_program(tmp_path / "old", "0.38.19")
    assert setup(home, genesis, "--cometbft", str(old)) == 1
    assert "calls itself '0.38.19'" in capsys.readouterr().err and not home.exists()
    assert setup(home, genesis, "--rpc-port", "0", "--listen", "127.0.0.1:0") == 0

    def start(*more: str) -> tuple[int | None, str]:
        """Its exit code and what it said; None: it ran until it was stopped."""
        log = tmp_path / "log"
        with log.open("w") as out:
            p = subprocess.Popen([sys.executable, "-m", "dgi.cli", "start", "--home", str(home), *more], stdout=out, stderr=out)
            try:
                end = time.monotonic() + 40
                while p.poll() is None and "Completed ABCI Handshake" not in log.read_text() and time.monotonic() < end:
                    time.sleep(0.1)
                ended = p.poll()
            finally:
                p.send_signal(signal.SIGTERM)
                p.wait(45)
        return ended, log.read_text()

    def refused(words: str, *more: str) -> None:
        before = (home / "engine.json").read_bytes() if (home / "engine.json").exists() else None
        code, said = start(*more)
        assert code == 1 and words in said and "ABCI" not in said, said
        assert before == ((home / "engine.json").read_bytes() if before is not None else None)

    rebuilt = other_program(tmp_path / "rebuilt", "0.39.0+abc1234")  # the same version, from a build that adds its commit
    refused("calls itself '0.38.19'", "--cometbft", str(old))
    refused("calls itself '0.38.19'", "--cometbft", str(old), "--new-cometbft")  # the option is for a rebuild, and no other version
    refused("start once with --new-cometbft", "--cometbft", str(rebuilt))
    assert start()[0] is None
    assert start("--cometbft", str(rebuilt), "--new-cometbft")[0] is None
    assert start("--cometbft", str(rebuilt))[0] is None  # once was enough
    refused("start once with --new-cometbft")  # and the one before is the other one now
    (home / "engine.json").unlink()
    refused("doesn't name")


def test_the_application_refuses_another_cometbft_however_it_was_started(tmp_path):
    from dgi.cometbft.app import AbciApplication, EngineMismatch, abci

    net = LocalNet(tmp_path / "net", "a-network", n=1).init()
    app = AbciApplication(tmp_path / "app", load_genesis(net.nodes[0].home / "config" / "genesis.json"))
    assert app.handle(abci.Request(info=abci.RequestInfo(version="0.39.0"))).info.data == "dgi"
    for says in ("0.38.19", "0.40.1", "0.39.01", ""):
        with pytest.raises(EngineMismatch, match="this release is made for v0.40.1"):
            app.handle(abci.Request(info=abci.RequestInfo(version=says)))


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

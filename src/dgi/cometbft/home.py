"""One node of one's own (ADR 0020 §3.1 item 3): ``dgi setup`` makes its directory from a genesis, and ``dgi start`` runs it.

The directory is CometBFT's home, with the application's own state in ``app/`` and the socket between the two in ``run/``."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from typing import Any

from .. import environment, versions
from ..consensus import Genesis, check_identity, signers
from ..do import file_hash
from ..keys import is_validator_key
from . import engine_problem
from .app import ANCESTOR_SNAPSHOT, load_genesis, named_environment, state_sync
from .net import BINARY_ENV, write_settings

ENGINE_FILE = "engine.json"  # which CometBFT program this node runs with
MAX_SOCKET = 107  # bytes of a Unix socket's path
# The longest pause between two tries to reach a peer again. CometBFT doubles it each time, without a limit of its own, and then
# nodes stay apart after a cut for up to as long as it took (ADR 0020 §14). It looks every 30 seconds, so that is the real limit.
REDIAL = "10s"


class HomeError(ValueError):
    """Why a node isn't set up or started."""


def find_binary(named: str | None) -> Path:
    found = shutil.which(named or os.environ.get(BINARY_ENV, "cometbft"))
    if found is None:
        raise HomeError(f"CometBFT isn't here: install it, and name the program with --cometbft or {BINARY_ENV}")
    return Path(found).resolve()


def _run(binary: Path, *args: str) -> str:
    done = subprocess.run([str(binary), *args], capture_output=True, text=True, check=False)
    if done.returncode:
        raise HomeError(f"{binary} {args[0]} failed: {done.stderr.strip() or done.stdout.strip()}")
    return done.stdout.strip()


def engine(binary: Path) -> dict[str, str]:
    """The version and the hash of a CometBFT program, if this release runs with it. It says its version itself: this finds a
    mistake, and no program that lies."""
    says = _run(binary, "version")
    if wrong := engine_problem(says):
        raise HomeError(f"{binary}: {wrong}")
    return {"version": says, "hash": file_hash(str(binary))}


def _record_engine(home: Path, found: dict[str, str]) -> None:
    new = home / (ENGINE_FILE + ".new")
    new.write_text(json.dumps({"cometbft": found}, indent=2) + "\n", encoding="utf-8")
    new.replace(home / ENGINE_FILE)


def _recorded_engine(home: Path) -> str | None:
    """The hash of the program that this node runs with; None: nothing readable is recorded."""
    try:
        return json.loads((home / ENGINE_FILE).read_text(encoding="utf-8"))["cometbft"]["hash"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def socket_of(home: Path) -> Path:
    path = home.absolute() / "run" / "app.sock"
    if len(os.fsencode(path)) > MAX_SOCKET:
        raise HomeError(f"{home.absolute()} is too long a path: the socket in it would pass {MAX_SOCKET} bytes. Take a shorter one")
    return path


def environment_problems(genesis: Path) -> list[str]:
    """What in this Python isn't as the genesis needs it; ``dgi start`` sets the hash seed itself."""
    named = named_environment(genesis)
    if named is None:
        return ["the genesis names no environment: no node starts from it"]
    return environment.differences(named, seed=False)


def setup(home: Path, genesis: Path, *, binary: Path, genesis_hash: str | None = None, peers: tuple[str, ...] = (),
          listen: str = "0.0.0.0:26656", external: str | None = None, rpc_port: int = 26657,
          trust: tuple[int, str] | None = None, servers: tuple[str, ...] = (), validator_key: Path | None = None) -> dict[str, Any]:
    """A new directory for a node, with a node key of its own, and a new validator's key or the one in the file
    ``validator_key``, that a genesis names already. What it found and made."""
    if home.exists() and any(home.iterdir()):
        raise HomeError(f"{home} isn't empty: a node that is there already keeps its keys and its ledger")
    got = file_hash(str(genesis))
    if genesis_hash is not None and got != genesis_hash:
        raise HomeError(f"{genesis} has hash {got}, not {genesis_hash}: it isn't the genesis you mean to join")
    if (trust is None) != (not servers) or servers and len(servers) < 2:
        raise HomeError("to start from a snapshot, name a trusted height, its block's hash, and two servers or more")
    parsed: Genesis = load_genesis(genesis)
    check_identity(parsed)  # a name that is its own, and every signature, where it is a genesis that is signed
    sock, cometbft = socket_of(home), engine(binary)
    if validator_key is not None and not is_validator_key(validator_key):
        raise HomeError(f"{validator_key} isn't a validator's key as CometBFT keeps it: dgi key new --validator makes one")
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    home.chmod(0o700)
    _run(binary, "init", "--home", str(home))
    config = home / "config"
    if validator_key is not None:
        shutil.copyfile(validator_key, config / "priv_validator_key.json")
    shutil.copyfile(genesis, config / "genesis.json")
    if (genesis.parent / ANCESTOR_SNAPSHOT).exists():  # a branch's (ADR 0017 §3.2)
        shutil.copyfile(genesis.parent / ANCESTOR_SNAPSHOT, config / ANCESTOR_SNAPSHOT)
    settings = {
        ("", "proxy_app"): json.dumps(f"unix://{sock}"),
        ("rpc", "laddr"): json.dumps(f"tcp://127.0.0.1:{rpc_port}"),  # its questions and answers are its operator's alone
        ("p2p", "laddr"): json.dumps(f"tcp://{listen}"),
        ("p2p", "persistent_peers"): json.dumps(",".join(peers)),
        ("p2p", "persistent_peers_max_dial_period"): json.dumps(REDIAL),
        ("consensus", "timeout_commit"): json.dumps(f"{parsed.params.block_interval_ms}ms")}
    if external:
        settings["p2p", "external_address"] = json.dumps(external)
    if trust is not None:
        settings |= {("statesync", "enable"): "true", ("statesync", "rpc_servers"): json.dumps(",".join(servers)),
                     ("statesync", "trust_height"): str(trust[0]), ("statesync", "trust_hash"): json.dumps(trust[1])}
    write_settings(config / "config.toml", settings)
    _record_engine(home, cometbft)
    return {"home": str(home.absolute()), "network_id": parsed.chain_id, "genesis_hash": got, "node_id": _run(binary, "show-node-id", "--home", str(home)),
            "validator_key_file": str((config / "priv_validator_key.json").absolute()),
            "cometbft": str(binary), "cometbft_hash": cometbft["hash"], "cometbft_version": cometbft["version"],
            "source_hash": versions.RUNNING, "public": parsed.public, "signed_by": len(signers(parsed)) if parsed.founding or parsed.branch else 0,
            # From a snapshot it begins under the version of that time, which the application asks for itself.
            "environment_problems": environment_problems(genesis) if trust is None else []}


def start(home: Path, *, binary: Path, snapshot_interval: int | None = None, snapshot_keep: int | None = None,
          new_cometbft: bool = False, peers: tuple[str, ...] = ()) -> int:
    """Run the application and CometBFT, until one ends or the process is told to stop; then both are stopped. The code of the
    one that ended. ``new_cometbft``: from now on this node runs with this program, and no longer with the one before.
    ``peers``: from now on it connects to these, in place of those before."""
    config = home / "config"
    if not (config / "config.toml").exists():
        raise HomeError(f"{home} holds no node: dgi setup makes one")
    # A node with a ledger runs in the environment of the version that it has got to, which a vote may have changed: the
    # application knows it, and says so if this isn't it (ADR 0016 §3.3 item 20).
    begins = not (home / "app" / "application.sqlite").exists() and not state_sync(config / "config.toml")
    if begins and (wrong := environment_problems(config / "genesis.json")):
        raise HomeError("this Python isn't as the network's rules need it: " + "; ".join(wrong))
    found, before = engine(binary), _recorded_engine(home)
    if found["hash"] != before:
        if not new_cometbft:
            raise HomeError(f"{binary} has hash {found['hash']}, and this node runs with " +
                            (f"the CometBFT with hash {before}" if before else f"one that {home / ENGINE_FILE} doesn't name") +
                            ". If you changed it yourself, start once with --new-cometbft")
        _record_engine(home, found)
    if peers:
        write_settings(config / "config.toml", {("p2p", "persistent_peers"): json.dumps(",".join(peers))})
    sock, running = socket_of(home), []
    stopping = False

    def stop(*_: Any) -> None:
        nonlocal stopping
        stopping = True

    for s in (signal.SIGINT, signal.SIGTERM):
        signal.signal(s, stop)
    (home / "app").mkdir(mode=0o700, exist_ok=True)
    command = [sys.executable, "-m", "dgi.cometbft.app", "--home", str(home / "app"), "--genesis", str(config / "genesis.json"),
               "--socket", str(sock), "--config", str(config / "config.toml")]
    for flag, value in (("--snapshot-interval", snapshot_interval), ("--snapshot-keep", snapshot_keep)):
        command += [] if value is None else [flag, str(value)]
    try:
        # Each in a session of its own: a Ctrl-C reaches this process alone, which stops them in order.
        running.append(subprocess.Popen(command, env={**os.environ, "PYTHONHASHSEED": environment.HASH_SEED}, start_new_session=True))
        # CometBFT waits for its application by itself, and for as long as it takes to read its state.
        running.append(subprocess.Popen([str(binary), "start", "--home", str(home)], start_new_session=True))
        while not stopping and all(p.poll() is None for p in running):
            time.sleep(0.2)
        return 0 if stopping else next((p.returncode or 1) for p in running if p.returncode is not None)
    finally:
        for p in reversed(running):  # CometBFT first: it hands nothing more to an application that stops
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(30)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()


def home_of(home: Path) -> str:
    """The RPC address of the node in this directory."""
    try:
        laddr = tomllib.loads((home / "config" / "config.toml").read_text())["rpc"]["laddr"]
    except (OSError, KeyError, ValueError) as e:
        raise HomeError(f"{home} holds no node ({e})") from None
    return "http://" + laddr.removeprefix("tcp://")

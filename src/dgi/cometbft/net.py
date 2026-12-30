"""Validators of the application on CometBFT, as local processes (ADR 0007 §5.1 step 2, §17).

Each validator ``i`` is two processes: CometBFT (``cometbft start``) and the application
(``python -m dgi.cometbft.app``), with its directory ``<dir>/node<i>``: CometBFT's home, and
the application's store in ``app/``. Ports are taken free from the operating system.

Heights advance with CometBFT's timeouts, not with the work: the state's height is part of
the state, so every block changes the app hash, and CometBFT makes another block after each
one, operations or none (ADR 0007 §17.2). A deadline in blocks is therefore a span of time:
at least about that many times the block interval. The interval is a consensus parameter,
``block_interval_ms`` (Amendment 6, §18): every node's ``timeout_commit`` is set from it,
and each application refuses to start if its node's differs. CometBFT's
``create_empty_blocks`` is left at its default; turning it off would change nothing here
after the first block.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import weakref
from dataclasses import asdict, dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from .. import environment
from ..beacon import DrandChain
from ..consensus import ConsensusParams, Governance
from ..keys import KeyPair

BINARY_ENV = "DGI_COMETBFT_BIN"
CMT_BLOCK_OVERHEAD = 1024 * 1024  # room in CometBFT's block for the header, the last commit and evidence


class Unsure(str):
    """An RPC failure after which the operation may have reached the validator, and been
    admitted: a timeout, or a connection cut off after the request was sent. Not a refusal. A
    plain error string is a failure where it cannot have arrived (the connection was refused),
    or an error the validator answered with."""


def _never_arrived(e: OSError) -> bool:
    """Whether the call failed before the request could reach the validator."""
    return isinstance(getattr(e, "reason", e), ConnectionRefusedError)


def _get(url: str, timeout: float = 10) -> dict[str, Any]:
    """A CometBFT RPC call. An error comes back as HTTP 500 with a JSON body: both are returned."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        body = e.read()
        try:
            return json.loads(body)
        except ValueError:
            raise RuntimeError(f"{url}: HTTP {e.code}") from e


def _free_ports(n: int) -> list[int]:
    socks = [socket.socket() for _ in range(n)]
    for s in socks:
        s.bind(("127.0.0.1", 0))
    ports = [s.getsockname()[1] for s in socks]
    for s in socks:
        s.close()
    return ports


@dataclass
class Node:
    index: int
    home: Path
    p2p: int
    rpc: int
    abci: Path  # the application's Unix socket (ADR 0007 §40)
    cmt: subprocess.Popen | None = None
    app: subprocess.Popen | None = None

    @property
    def app_home(self) -> Path:
        return self.home / "app"

    @property
    def running(self) -> bool:
        return self.cmt is not None and self.cmt.poll() is None


class Rpc:
    """Calls to CometBFT nodes, by index: ``url`` gives each one's RPC address."""

    rpc_timeout = 10.0

    def url(self, i: int) -> str:
        raise NotImplementedError

    def rpc(self, i: int, method: str, **params: Any) -> Any:
        query = urllib.parse.urlencode({k: json.dumps(v) if isinstance(v, str) and not v.startswith("0x") else v
                                       for k, v in params.items()})
        body = _get(f"{self.url(i)}/{method}" + (f"?{query}" if query else ""), self.rpc_timeout)
        if "error" in body:
            raise RuntimeError(f"{method} on validator {i}: {body['error']}")
        return body["result"]

    def height(self, i: int = 0) -> int:
        return int(self.rpc(i, "status")["sync_info"]["latest_block_height"])

    def broadcast(self, tx: str, i: int) -> tuple[int, str] | str:
        """CheckTx of ``tx`` on validator ``i``: (code, log), or the error if the call failed.
        An operation already in the validator's cache counts as admitted. An error after which
        the operation may have arrived (a timeout, a connection cut off, an answer that is not
        an RPC answer) is :class:`Unsure`: the validator may have admitted it."""
        raw = "0x" + tx.encode("utf-8").hex()
        try:
            body = _get(f"{self.url(i)}/broadcast_tx_sync?tx={raw}", self.rpc_timeout)
        except OSError as e:
            return f"validator {i}: {e}" if _never_arrived(e) else Unsure(f"validator {i}: {e}")
        except (RuntimeError, ValueError) as e:  # not an RPC answer
            return Unsure(f"validator {i}: {e}")
        if "error" in body:
            if "tx already exists in cache" in json.dumps(body["error"]):
                return 0, ""
            return f"validator {i}: {body['error']}"
        return int(body["result"]["code"]), body["result"].get("log", "")

    def block(self, height: int, i: int = 0) -> dict[str, Any]:
        """The block at ``height``: its hash, proposer, last commit round and operations."""
        b = self.rpc(i, "block", height=height)
        txs = [base64.b64decode(tx).decode("utf-8") for tx in b["block"]["data"]["txs"] or []]
        last_commit = b["block"]["last_commit"]
        # The last commit's signers and the double-sign evidence, as FinalizeBlock gives them to the
        # application (Amendment 17): from the block itself, so every reader gets the same.
        signers = sorted(s["validator_address"].upper() for s in last_commit.get("signatures") or []
                         if int(s["block_id_flag"]) == 2)
        evidence = sorted({e["value"]["vote_a"]["validator_address"].upper()
                           for e in (b["block"].get("evidence") or {}).get("evidence") or []
                           if e.get("type") == "tendermint/DuplicateVoteEvidence"})
        return {"hash": b["block_id"]["hash"], "proposer": b["block"]["header"]["proposer_address"],
                "app_hash": b["block"]["header"]["app_hash"], "last_commit_round": last_commit["round"],
                "txs": txs, "signers": signers if last_commit.get("signatures") else None, "misbehaviour": evidence,
                "time_ms": rfc3339_ms(b["block"]["header"]["time"])}

    def results(self, height: int, i: int = 0) -> list[int]:
        r = self.rpc(i, "block_results", height=height)
        return [int(t.get("code", 0)) for t in r.get("txs_results") or []]

    def state(self, i: int) -> dict[str, Any]:
        """The application's committed height, app hash and registry head (ABCI query ``/state``)."""
        r = self.rpc(i, "abci_query", path="/state")
        return json.loads(base64.b64decode(r["response"]["value"]))

    def committed(self, i: int = 0) -> int:
        """The height validator ``i``'s application has committed. CometBFT saves a block, and
        reports its height, before the application commits it, so this can be one below
        ``height``: until it is not, the validator's CheckTx runs on the state before that block."""
        return int(self.state(i)["height"])


class FullNode(Rpc):
    """One node that runs already, by its RPC address, for :class:`dgi.cometbft.orderer.NetworkOrderer`. It is
    trusted: a gateway's own full node, which checks the validators' signatures (ADR 0011 §3.2 item 15)."""

    n = 1

    def __init__(self, address: str, timeout: float = 10.0) -> None:
        self.address, self.rpc_timeout = address.rstrip("/"), timeout
        self.nodes = [SimpleNamespace(running=True)]  # whether it answers is seen when it is asked

    def url(self, i: int) -> str:
        return self.address


@dataclass
class LocalNet(Rpc):
    directory: Path
    chain_id: str
    binary: str = field(default_factory=lambda: os.environ.get(BINARY_ENV, "cometbft"))
    n: int = 4
    powers: list[int] | None = None
    # The block interval, 300 ms here, is a parameter of the genesis (see above).
    params: ConsensusParams = field(default_factory=lambda: ConsensusParams(vote_extensions=True,
                                                                            block_interval_ms=300))
    nodes: list[Node] = field(default_factory=list)
    # The genesis's checker operators, (operator_id, public key) (Amendment 10); none: the open mode.
    checker_operators: tuple[tuple[str, str], ...] = ()
    # A validator run from another CometBFT binary, with environment variables of its own: a test
    # binary with a Byzantine behaviour (ADR 0007 §20).
    node_binary: dict[int, str] = field(default_factory=dict)
    node_env: dict[int, dict[str, str]] = field(default_factory=dict)
    # Environment variables for a validator's application process, over PYTHONHASHSEED=0 (a test).
    app_env: dict[int, dict[str, str]] = field(default_factory=dict)
    # Nodes that are not validators at the genesis, after the n validators: started only when named
    # (Amendment 17, §34.5 item 8: one is admitted).
    extra: int = 0
    # Each application offers a snapshot every this many heights (Amendment 18, §35.3 item 1); 0: none.
    snapshot_interval: int = 0
    snapshot_keep: int = 2
    # The genesis's drand beacon (ADR 0009 §3 item 1); None: the stand-in.
    beacon: DrandChain | None = None
    # The genesis's hash of what is asked of a validator (ADR 0015 §12); None: nobody can apply.
    validator_criteria: str | None = None
    # The genesis's members (ADR 0016 §3.1); None: its rules are fixed.
    governance: Governance | None = None

    def url(self, i: int) -> str:
        return f"http://127.0.0.1:{self.nodes[i].rpc}"

    # -- set up --------------------------------------------------------------------------
    def init(self) -> LocalNet:
        if self.directory.exists():
            shutil.rmtree(self.directory)
        subprocess.run([self.binary, "testnet", "--v", str(self.n), "--n", str(self.extra), "--o",
                        str(self.directory), "--populate-persistent-peers=false"], check=True, capture_output=True)
        total = self.n + self.extra
        ports = _free_ports(2 * total)
        # The sockets in a directory of their own, mode 0700 (mkdtemp's), with a short path: a Unix
        # socket's path is at most 107 bytes, which a test's directory can pass (ADR 0007 §40 item 1).
        sockets = Path(tempfile.mkdtemp(prefix="dgi-abci-"))
        weakref.finalize(self, shutil.rmtree, sockets, True)
        self.nodes = [Node(i, self.directory / f"node{i}", *ports[2 * i:2 * i + 2], sockets / f"node{i}.sock")
                      for i in range(total)]
        genesis = json.loads((self.nodes[0].home / "config" / "genesis.json").read_text())
        genesis["chain_id"] = self.chain_id
        genesis["consensus_params"]["abci"]["vote_extensions_enable_height"] = "1" if self.params.vote_extensions \
            else "0"
        genesis["consensus_params"]["block"]["max_bytes"] = str(self.params.max_block_bytes + CMT_BLOCK_OVERHEAD)
        genesis["app_state"] = {"dgi": {"params": asdict(self.params), "environment": environment.pinned()}}
        if self.beacon is not None:
            genesis["app_state"]["dgi"]["beacon"] = {"source": "drand", **self.beacon.to_dict()}
        if self.validator_criteria is not None:
            genesis["app_state"]["dgi"]["validator_criteria"] = self.validator_criteria
        if self.governance is not None:
            genesis["app_state"]["dgi"]["governance"] = self.governance.to_dict()
        if self.checker_operators:
            genesis["app_state"]["dgi"]["checker_operators"] = [
                {"operator_id": o, "public_key": k} for o, k in self.checker_operators]
        for v, power in zip(genesis["validators"], self.powers or [1] * self.n):
            v["power"] = str(power)
        # Each validator on an operator of its own (Amendment 17, §34.3 item 1; §34.5 item 10).
        genesis["app_state"]["dgi"]["validator_operators"] = [
            {"public_key": base64.b64decode(v["pub_key"]["value"]).hex(), "operator_id": self.validator_operator(i),
             "operator_public_key": self.operator_key(i).public} for i, v in enumerate(genesis["validators"])]
        peers = ",".join(f"{self._node_id(node)}@127.0.0.1:{node.p2p}" for node in self.nodes)
        for node in self.nodes:
            (node.home / "config" / "genesis.json").write_text(json.dumps(genesis, indent=2))
            self._configure(node, peers)
        return self

    def install(self, directory: Path, *without: int) -> LocalNet:
        """Give each node the genesis in ``directory`` in place of its own, such as the one that ``dgi branch plan`` made for
        these validators' keys, with the ancestor's snapshot beside it: all but the nodes ``without`` that. Before they start."""
        from .app import ANCESTOR_SNAPSHOT

        self.chain_id = json.loads((directory / "genesis.json").read_text())["chain_id"]
        for node in self.nodes:
            shutil.copy(directory / "genesis.json", node.home / "config" / "genesis.json")
            if node.index not in without:
                shutil.copy(directory / ANCESTOR_SNAPSHOT, node.home / "config" / ANCESTOR_SNAPSHOT)
        return self

    def _node_id(self, node: Node) -> str:
        out = subprocess.run([self.binary, "show-node-id", "--home", str(node.home)], check=True,
                             capture_output=True, text=True)
        return out.stdout.strip()

    def _configure(self, node: Node, peers: str, extra: dict[tuple[str, str], str] | None = None) -> None:
        path = node.home / "config" / "config.toml"
        section, lines = "", []
        # ``extra``: change only these settings of a node already configured.
        settings = extra if extra is not None else {
            ("", "proxy_app"): f'"unix://{node.abci}"',
            ("rpc", "laddr"): f'"tcp://127.0.0.1:{node.rpc}"',
            ("p2p", "laddr"): f'"tcp://127.0.0.1:{node.p2p}"',
            ("p2p", "persistent_peers"): f'"{peers}"',
            ("p2p", "allow_duplicate_ip"): "true",
            ("p2p", "addr_book_strict"): "false",
            ("consensus", "timeout_commit"): f'"{self.params.block_interval_ms}ms"',
            # Validators on one machine: gossip votes and block parts every 10 ms, not 100 ms. A
            # local setting, which changes how fast a block is agreed, not what is agreed.
            ("consensus", "peer_gossip_sleep_duration"): '"10ms"',
        }
        for line in path.read_text().splitlines():
            stripped = line.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                section = stripped[1:-1]
            key = stripped.split("=", 1)[0].strip() if "=" in stripped and not stripped.startswith("#") else None
            if key is not None and (section, key) in settings:
                line = f"{key} = {settings[(section, key)]}"
            lines.append(line)
        path.write_text("\n".join(lines) + "\n")

    # -- processes -----------------------------------------------------------------------
    def start(self, *indices: int) -> None:
        for i in indices or range(self.n):
            node = self.nodes[i]
            node.app_home.mkdir(parents=True, exist_ok=True)
            env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONHASHSEED": environment.HASH_SEED,
                   **self.app_env.get(i, {})}
            with (node.home / "app.out").open("ab") as out:
                node.app = subprocess.Popen(
                    [sys.executable, "-m", "dgi.cometbft.app", "--home", str(node.app_home),
                     "--genesis", str(node.home / "config" / "genesis.json"), "--socket", str(node.abci),
                     "--config", str(node.home / "config" / "config.toml"),
                     "--snapshot-interval", str(self.snapshot_interval), "--snapshot-keep", str(self.snapshot_keep)],
                    stdout=out, stderr=subprocess.STDOUT, env=env)
            self._wait_socket(node.abci, node.app)
            with (node.home / "node.out").open("ab") as out:
                node.cmt = subprocess.Popen([self.node_binary.get(i, self.binary), "start", "--home", str(node.home)],
                                            stdout=out, stderr=subprocess.STDOUT,
                                            env={**os.environ, **self.node_env.get(i, {})})

    def _wait_socket(self, path: Path, proc: subprocess.Popen, timeout: float = 20) -> None:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if proc.poll() is not None:
                raise RuntimeError(f"process exited with {proc.returncode} before listening on {path}")
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                if s.connect_ex(str(path)) == 0:
                    return
            time.sleep(0.05)
        raise TimeoutError(f"nothing listening on {path}")

    def stop(self, *indices: int, hard: bool = True) -> None:
        """Stop validators: SIGKILL, as a crash would, unless ``hard`` is False."""
        for i in indices or range(len(self.nodes)):
            node = self.nodes[i]
            for proc in (node.cmt, node.app):
                if proc is not None and proc.poll() is None:
                    proc.send_signal(signal.SIGKILL if hard else signal.SIGTERM)
                    try:
                        proc.wait(timeout=20)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
            node.cmt = node.app = None

    def wipe(self, i: int) -> None:
        """Delete a stopped validator's blocks, state and application store, keeping its keys and
        the last height it signed (``priv_validator_state.json``), as after losing a disk."""
        node = self.nodes[i]
        data = node.home / "data"
        for child in data.iterdir():
            if child.name != "priv_validator_state.json":
                shutil.rmtree(child) if child.is_dir() else child.unlink()
        shutil.rmtree(node.app_home, ignore_errors=True)

    def state_sync(self, i: int, servers: tuple[int, int], trust_height: int) -> None:
        """Node ``i`` joins by state sync (Amendment 18, §35.3 item 9): its light client trusts the
        header at ``trust_height`` as ``servers[0]`` gives it, and checks later ones against both.
        Before ``i`` first starts."""
        trust_hash = self.rpc(servers[0], "commit", height=trust_height)["signed_header"]["commit"]["block_id"]["hash"]
        self._configure(self.nodes[i], "", extra={
            ("statesync", "enable"): "true",
            ("statesync", "rpc_servers"): '"' + ",".join(f"127.0.0.1:{self.nodes[s].rpc}" for s in servers) + '"',
            ("statesync", "trust_height"): str(trust_height),
            ("statesync", "trust_hash"): f'"{trust_hash}"',
            ("statesync", "trust_period"): '"168h0m0s"',
            ("statesync", "discovery_time"): '"5s"',
            ("statesync", "chunk_request_timeout"): '"10s"',
        })

    def twin(self, i: int, of: int) -> None:
        """Node ``i`` signs with validator ``of``'s key, as a second copy of it would: a double
        signer, once both propose at one height (ADR 0007 §34.5 item 7). Before ``i`` first starts."""
        shutil.copy(self.nodes[of].home / "config" / "priv_validator_key.json",
                    self.nodes[i].home / "config" / "priv_validator_key.json")

    def validators(self, i: int, height: int) -> list[str]:
        """The addresses of CometBFT's validator set at ``height``, as node ``i`` has it."""
        return sorted(v["address"] for v in self.rpc(i, "validators", height=height, per_page=100)["validators"])

    def report(self, i: int = 0) -> dict[str, Any]:
        """The application's validator report (``/validators``) on node ``i``."""
        value = self.rpc(i, "abci_query", path="/validators")["response"]["value"]
        return json.loads(base64.b64decode(value))

    def lose_engine(self, i: int) -> None:
        """Delete a stopped validator's CometBFT store (blocks, state, WAL: the extended commit of
        its last height with them), keeping its application's store, its keys and the last height
        it signed: the case a recovery is for (ADR 0007 §16, §21)."""
        for child in (self.nodes[i].home / "data").iterdir():
            if child.name != "priv_validator_state.json":
                shutil.rmtree(child) if child.is_dir() else child.unlink()

    def install_restart(self, i: int, genesis: dict[str, Any], package: dict[str, Any]) -> None:
        """Install a recovery on stopped validator ``i`` (ADR 0007 §21): the restart configuration
        as its ``genesis.json``, the package beside its application's store, and CometBFT's store
        and signer state cleared (``cometbft unsafe-reset-all``)."""
        node = self.nodes[i]
        (node.home / "config" / "genesis.json").write_text(json.dumps(genesis, indent=2))
        self._configure(node, "", extra={("statesync", "enable"): "false"})  # its application has the state already
        node.app_home.mkdir(parents=True, exist_ok=True)
        (node.app_home / "recovery.json").write_text(json.dumps(package, sort_keys=True))
        subprocess.run([self.binary, "unsafe-reset-all", "--home", str(node.home)], check=True, capture_output=True)

    def byzantine(self, i: int, drop: list[str], *, forced_too: bool = False) -> None:
        """Validator ``i`` leaves the operations ``drop`` (op_ids) out of its proposals; forced ones
        too if ``forced_too``. An empty list makes it honest again."""
        path = self.nodes[i].app_home / "byzantine.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"drop": drop, "forced_too": forced_too}))

    def insert(self, i: int, txs: list[str]) -> None:
        """Validator ``i`` adds ``txs`` to the end of each of its proposals, whatever CheckTx says.
        An empty list makes it honest again."""
        path = self.nodes[i].app_home / "byzantine.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"insert": txs}))

    def crash(self, i: int, point: str, height: int | None, linger: float = 0.0) -> None:
        """Validator ``i``'s application kills itself at ``point`` of block ``height`` (§10.8 item 3), ``linger`` seconds
        after it: so that the others get its votes for that block, and a whole network stops at one height.
        Without a height: at the first block that changes the validators."""
        path = self.nodes[i].app_home / "crash.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"point": point, "height": height, "linger": linger}))

    def close(self) -> None:
        self.stop()

    def wait(self, predicate, timeout: float = 60, what: str = "condition") -> Any:
        end = time.monotonic() + timeout
        last: Exception | None = None
        while time.monotonic() < end:
            try:
                value = predicate()
                if value:
                    return value
            except (OSError, RuntimeError, ValueError) as e:  # a node starting up or catching up
                last = e
            time.sleep(0.1)
        raise TimeoutError(f"timed out waiting for {what}" + (f" (last error: {last})" if last else ""))

    def wait_ready(self, *indices: int, timeout: float = 60) -> None:
        """Until each validator named (every running one by default) answers and has caught up."""
        for i in indices or [k for k in range(len(self.nodes)) if self.nodes[k].running]:
            self.wait(lambda i=i: not self.rpc(i, "status")["sync_info"]["catching_up"], timeout,
                      f"validator {i} to catch up")

    def wait_height(self, height: int, *indices: int, timeout: float = 60) -> None:
        for i in indices or [k for k in range(len(self.nodes)) if self.nodes[k].running]:
            self.wait(lambda i=i: self.height(i) >= height, timeout, f"validator {i} at height {height}")

    def submit(self, tx: str, *indices: int) -> list[int]:
        """Send an operation to each validator named (all running ones by default), as a client
        does (§10.6.3 item 8). Returns the CheckTx codes. Every validator is tried; if any call
        failed, raises once all were tried, naming each failure. The tests' helper: it sends to
        one validator after another and reads each answer in order, so a validator that does not
        answer delays the rest. Clients use :class:`dgi.cometbft.orderer.NetworkOrderer`, which
        sends to all at once."""
        codes, errors = [], []
        for i in indices or [k for k in range(len(self.nodes)) if self.nodes[k].running]:
            answer = self.broadcast(tx, i)
            if isinstance(answer, str):
                errors.append(answer)
            else:
                codes.append(answer[0])
        if errors:
            raise RuntimeError("broadcast failed: " + "; ".join(errors))
        return codes

    def validator_operator(self, i: int) -> str:
        """The operator of node ``i``'s validator (Amendment 17): its own, in this harness."""
        return f"validator-operator-{i}"

    def operator_key(self, i: int) -> KeyPair:
        return KeyPair.from_seed(hashlib.sha256(f"{self.chain_id}/{self.validator_operator(i)}".encode()).digest())

    def consensus_key(self, i: int) -> KeyPair:
        """Node ``i``'s consensus key, as a registry key pair (for proofs of possession and approvals)."""
        key = json.loads((self.nodes[i].home / "config" / "priv_validator_key.json").read_text())
        return KeyPair.from_seed(base64.b64decode(key["priv_key"]["value"])[:32])

    def validator_address(self, i: int) -> str:
        key = json.loads((self.nodes[i].home / "config" / "priv_validator_key.json").read_text())
        return key["address"]

    def find(self, tx: str, i: int = 0) -> tuple[int, int, int] | None:
        """(height, position, result code) of ``tx`` in the chain, or None (CometBFT's tx index)."""
        digest = hashlib.sha256(tx.encode("utf-8")).hexdigest().upper()
        url = f"http://127.0.0.1:{self.nodes[i].rpc}/tx?hash=0x{digest}"
        body = _get(url)
        if "error" in body:
            return None
        r = body["result"]
        return int(r["height"]), int(r["index"]), int(r["tx_result"].get("code", 0))

    def commit(self, tx: str, *indices: int, timeout: float = 60) -> tuple[int, int, int]:
        """Submit ``tx`` and wait until it is in a block: (height, position, result code)."""
        codes = self.submit(tx, *indices)
        if not any(code == 0 for code in codes):
            raise RuntimeError(f"no validator admitted the operation (CheckTx codes {codes})")
        return self.wait(lambda: self.find(tx), timeout, "the operation in a block")

    def node(self, node_id: str, i: int = 0) -> dict[str, Any]:
        """The node's lifecycle view (Amendment 19): its status at the next height, key and suspensions."""
        r = self.rpc(i, "abci_query", path="/node", data="0x" + node_id.encode("utf-8").hex())
        if int(r["response"].get("code", 0)):
            raise RuntimeError(r["response"].get("log", "query failed"))
        return json.loads(base64.b64decode(r["response"]["value"]))

    def workflow(self, workflow_id: str, i: int = 0) -> dict[str, Any]:
        r = self.rpc(i, "abci_query", path="/workflow", data="0x" + workflow_id.encode("utf-8").hex())
        if int(r["response"].get("code", 0)):
            raise RuntimeError(r["response"].get("log", "query failed"))
        return json.loads(base64.b64decode(r["response"]["value"]))

def rfc3339_ms(text: str) -> int:
    """CometBFT's header time (RFC 3339, UTC, up to nanoseconds) in milliseconds since the epoch."""
    import datetime

    main, _, frac = text.rstrip("Z").partition(".")
    seconds = int(datetime.datetime.fromisoformat(main).replace(tzinfo=datetime.UTC).timestamp())
    return seconds * 1000 + int((frac + "000")[:3])


__all__ = ["BINARY_ENV", "LocalNet", "Node", "rfc3339_ms"]

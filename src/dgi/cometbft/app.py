"""ABCI 2.0 over a socket, for :class:`dgi.orderer.Application` (ADR 0007 §17.2).

The socket is a Unix socket, mode 0600, in a directory of the user's own that no one else may enter
(mode 0700), so only the user that runs the node can connect: any connection may drive the
application as CometBFT does, and a request out of order stops the node. A frame longer than
:func:`max_frame_bytes` or a connection past :data:`MAX_CONNECTIONS` is closed unread (ADR 0007 §40).

CometBFT calls the application on four connections (consensus, mempool, query, snapshot).
Each message is a protobuf ``Request`` behind its length as a uvarint, answered by a
``Response`` framed the same way. Every request is handled under one lock, so the
application sees one call at a time, as it does in process.

What the adapter adds to the application:

* **Blocks.** CometBFT gives the hash of each block (``ProcessProposal``, ``ExtendVote``,
  ``FinalizeBlock``) and checks the header chain itself. The adapter builds a
  :class:`dgi.orderer.Block` with that hash as ``engine_hash``, the committed block and app
  hash as its parent, and the commit round CometBFT gives (``proposed_last_commit`` or
  ``decided_last_commit``).
* **The inclusion reports** are made from ``local_last_commit`` in ``PrepareProposal``: one
  vote per validator that precommitted the block, with its extension and extension signature.
* **The mempool it reports from.** ``ExtendVote`` receives no mempool, so the adapter keeps
  the operations CometBFT's mempool admitted: every new operation that passes ``CheckTx``,
  less those a committed block included or that no longer pass (``recheck``).
* **The genesis.** The validators and the chain id come from CometBFT's ``genesis.json``,
  the consensus parameters of §10.6.3 from its ``app_state`` (``{"dgi": {"params": ...}}``);
  vote extensions are on from height 1 exactly when the parameters say so. ``InitChain``
  refuses a request that differs.
* **The block interval** (Amendment 6, ADR 0007 §18). The application does not start unless
  its node's ``config.toml`` sets ``timeout_commit`` to the genesis ``block_interval_ms`` and
  leaves ``skip_timeout_commit`` off. This catches an honest validator's mistake; it cannot
  show what another validator runs with.
* **A restart after a recovery** (Amendment 7, ADR 0007 §21). The genesis then carries the
  recoveries (``app_state.dgi.recoveries``) and starts at the last one's height H + 1 on its
  app hash, checked here. The application must hold the blocks up to H, and loads the
  recovery package (``recovery.json``), refusing one for another configuration. Until it
  commits past H it reports no block, and answers ``InitChain`` with the app hash at H. Its
  proposal for H + 1 carries the certificate first, and the operations its recovery vote
  reported (``dgi.cometbft.recovery``).

A test that needs a node to misbehave or to stop at a point of a block starts a subclass of the application, from its
own directory (``tests/faulty.py``). Nothing that lies in a node's home makes this one do so (ADR 0020 §3.1 item 5).
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import socket
import stat
import sys
import threading
import tomllib
import traceback
from dataclasses import asdict, fields, replace
from fractions import Fraction
from pathlib import Path
from typing import Any

from .. import versions
from ..beacon import BeaconError, DrandChain, beacon_view
from ..canonical import parse_json
from ..consensus import (
    Branch,
    ConsensusParams,
    Founding,
    Genesis,
    GenesisError,
    Governance,
    Recovery,
    ReportsError,
    Validator,
    check_identity,
    hash_bytes,
    hash_text,
)
from ..founding import differences
from ..operator_view import missing, outlook, standing
from ..orderer import (
    MAX_MEMPOOL_BYTES,
    MAX_MEMPOOL_TXS,
    NO_ANCESTOR,
    Application,
    Block,
    BlockStore,
    Mempool,
    recheck,
    submit_to,
)
from ..snapshot import (
    CHUNK_BYTES,
    FORMAT,
    SNAPSHOT_INTERVAL,
    SNAPSHOT_KEEP,
    Snapshot,
    SnapshotStore,
    snapshot_hash,
)
from ..validators import UPDATE_DELAY, validator_report
from . import engine_problem
from .proto.tendermint.abci import types_pb2 as abci
from .proto.tendermint.crypto import keys_pb2 as crypto
from .proto.tendermint.types import params_pb2

BLOCK_ID_FLAG_COMMIT = 2
CHECK_TX_RECHECK = 1
ACCEPT, REJECT = 1, 2  # ProcessProposal and VerifyVoteExtension statuses
CRASH_POINTS = ("finalize", "before_commit", "commit_write", "committed")
LOG = "abci.log"
COMMIT_WAIT_S = 5.0  # how long a query waits for the commit of a block already executed


def _update(public_key: bytes, power: int) -> Any:
    return abci.ValidatorUpdate(pub_key=crypto.PublicKey(ed25519=public_key), power=power)


class EngineMismatch(RuntimeError):
    """Another CometBFT than this release is made for."""


class GenesisMismatch(RuntimeError):
    """CometBFT's genesis and the application's do not agree: the node must not run."""


ANCESTOR_SNAPSHOT = "ancestor.snapshot"  # beside a branch's genesis.json (ADR 0017 §3.2 item 10)
GENESIS_FIELDS = {"beacon", "branch", "checker_operators", "environment", "founding", "governance", "params", "public", "recoveries", "validator_criteria",
                  "validator_operators"}
DUPLICATE_VOTE = 1  # CometBFT's misbehaviour type for a double sign


def named_environment(path: Path) -> Any:
    """What the genesis names as the environment of its first version: Python, sympy, mpmath and ``PYTHONHASHSEED=0``
    (ADR 0007 §11.5 item 3). A process in another one refuses to start (:func:`serve`)."""
    dgi = (json.loads(path.read_text()).get("app_state") or {}).get("dgi") or {}
    signed = dgi.get("branch") or dgi.get("founding")  # a genesis that is signed has it in the version that it names
    return signed["version"]["environment"] if signed else dgi.get("environment")


def load_genesis(path: Path) -> Genesis:
    """The application's genesis from CometBFT's ``genesis.json`` (§17.2 item 4). For a branch, its ancestor's snapshot comes
    with it if it lies beside that file."""
    doc = json.loads(path.read_text())
    app_state = doc.get("app_state") or {}
    dgi = app_state.get("dgi") or {}
    if set(dgi) - GENESIS_FIELDS:
        raise GenesisMismatch(f"unknown fields in app_state.dgi: {sorted(set(dgi) - GENESIS_FIELDS)}")
    known = {f.name for f in fields(ConsensusParams)}
    raw = dgi.get("params", {})
    unknown = set(raw) - known
    if unknown:
        raise GenesisMismatch(f"unknown consensus parameters in app_state: {sorted(unknown)}")
    params = ConsensusParams(**raw)
    enable = int(((doc.get("consensus_params") or {}).get("abci") or {}).get("vote_extensions_enable_height") or 0)
    if params.vote_extensions != (enable == 1):
        raise GenesisMismatch("vote extensions must be on from height 1 exactly when the parameters say so "
                              f"(vote_extensions_enable_height {enable}; ADR 0007 §10.6.3 item 10)")
    validators = []
    for v in doc.get("validators", []):
        if v["pub_key"]["type"] != "tendermint/PubKeyEd25519":
            raise GenesisMismatch(f"validator key type {v['pub_key']['type']}: only Ed25519 keys are supported")
        validators.append(Validator(base64.b64decode(v["pub_key"]["value"]), int(v["power"])))
    recoveries = tuple(Recovery(**r) for r in dgi.get("recoveries", []))
    listed = dgi.get("checker_operators", [])
    if not isinstance(listed, list) or any(not isinstance(c, dict) or set(c) != {"operator_id", "public_key"}
                                           for c in listed):
        raise GenesisMismatch("checker_operators is a list of {operator_id, public_key} (Amendment 10)")
    ops = dgi.get("validator_operators", [])
    if not isinstance(ops, list) or any(
            not isinstance(c, dict) or set(c) != {"public_key", "operator_id", "operator_public_key"} for c in ops):
        raise GenesisMismatch("validator_operators is a list of {public_key, operator_id, operator_public_key} "
                              "(Amendment 17)")
    beacon = dgi.get("beacon")
    if beacon is not None:  # a drand network (ADR 0009 §3 item 1)
        if not isinstance(beacon, dict) or beacon.get("source") != "drand":
            raise GenesisMismatch("beacon is a drand network's chain information, with source 'drand' (ADR 0009)")
        try:
            beacon = DrandChain.from_dict({k: v for k, v in beacon.items() if k != "source"})
        except BeaconError as e:
            raise GenesisMismatch(f"beacon: {e}") from None
    genesis = Genesis(doc["chain_id"], tuple(validators), params, recoveries,
                      tuple((c["operator_id"], c["public_key"]) for c in listed),
                      tuple((c["public_key"], c["operator_id"], c["operator_public_key"]) for c in ops), beacon,
                      dgi.get("validator_criteria"),
                      Governance.from_dict(dgi["governance"]) if "governance" in dgi else None,
                      Branch.from_dict(dgi["branch"]) if "branch" in dgi else None,
                      founding=Founding.from_dict(dgi["founding"]) if "founding" in dgi else None, public=dgi.get("public", False))
    if "environment" in dgi and (genesis.branch or genesis.founding) is not None:
        raise GenesisMismatch("the environment of a genesis that is signed is in the version it names, which its record covers "
                              "(ADR 0017 §3.2 item 8)")
    if genesis.founding is not None and (differ := differences(genesis, doc)):
        raise GenesisMismatch(f"the file says otherwise than what was signed in {', '.join(differ)} (ADR 0020 §3.3 item 13)")
    if genesis.branch is not None and (beside := path.with_name(ANCESTOR_SNAPSHOT)).exists():
        genesis = replace(genesis, origin=Snapshot.load(beside))
    # A restart configuration (Amendment 7, §21), and a branch: CometBFT starts at H + 1 on the app hash at H.
    initial = int(doc.get("initial_height") or 0) or 1  # CometBFT reads "0" as 1
    rec = genesis.recovery
    from_ = (rec.height, rec.app_hash) if rec is not None else \
        (genesis.start, genesis.branch.first_state) if genesis.branch is not None else None
    want = (1, "") if from_ is None else (from_[0] + 1, hash_bytes(from_[1]).hex().upper())
    if (initial, (doc.get("app_hash") or "").upper()) != want:
        raise GenesisMismatch(f"initial_height {initial} and app_hash {doc.get('app_hash')!r} do not match the "
                              f"genesis's last recovery, or the block it branches from: want {want} (ADR 0007 §21, "
                              "ADR 0017 §3.2 item 7)")
    return genesis


_DURATION_UNITS = {"ns": 1, "us": 10**3, "µs": 10**3, "μs": 10**3, "ms": 10**6, "s": 10**9, "m": 60 * 10**9,
                   "h": 3600 * 10**9}
_DURATION_PART = re.compile(r"(\d+(?:\.\d*)?|\.\d+)(ns|us|µs|μs|ms|s|m|h)")


def parse_duration(text: str) -> int:
    """A Go duration (``"300ms"``, ``"1s"``, ``"1m0.5s"``, ``"0"``) in nanoseconds, as CometBFT
    reads ``timeout_commit``. Negative durations are refused."""
    if text == "0":
        return 0
    pos, total = 0, Fraction(0)
    while pos < len(text):
        m = _DURATION_PART.match(text, pos)
        if m is None:
            raise ValueError(f"not a duration: {text!r}")
        total += Fraction(m.group(1)) * _DURATION_UNITS[m.group(2)]
        pos = m.end()
    if pos == 0:
        raise ValueError(f"not a duration: {text!r}")
    return int(total)


def check_node_config(path: Path, params: ConsensusParams) -> None:
    """The node's ``config.toml`` keeps the genesis block interval (Amendment 6, ADR 0007 §18)."""
    consensus = tomllib.loads(path.read_text()).get("consensus", {})
    raw = consensus.get("timeout_commit")
    try:
        got = parse_duration(raw) if isinstance(raw, str) else None
    except ValueError:
        got = None
    want = params.block_interval_ms * 10**6
    if got != want:
        raise GenesisMismatch(f"timeout_commit is {raw!r} in {path}, but the genesis block interval is "
                              f"{params.block_interval_ms} ms (ADR 0007 §18)")
    if consensus.get("skip_timeout_commit", False) is not False:
        raise GenesisMismatch(f"skip_timeout_commit is on in {path}: it would shorten the genesis block interval "
                              "(ADR 0007 §18)")


def state_sync(path: Path) -> bool:
    """Whether the node's ``config.toml`` has it start from a snapshot, if it is empty (Amendment 18)."""
    return tomllib.loads(path.read_text()).get("statesync", {}).get("enable") is True


def _uvarint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


# CometBFT opens four connections to its application (consensus, mempool, query and snapshot); the
# rest of the cap is room for a CometBFT restarted before its old connections are seen closed.
MAX_CONNECTIONS = 8


def max_frame_bytes(params: ConsensusParams) -> int:
    """The longest request frame read (ADR 0007 §40 item 2). The largest requests carry a block's
    operations (``PrepareProposal``, ``ProcessProposal``, ``FinalizeBlock``), at most the block size
    limit with the votes and their extensions beside them, or a snapshot chunk; twice the larger of
    the two, with 16 MiB of room for the rest, is well above any honest request."""
    return 2 * max(params.max_block_bytes, CHUNK_BYTES) + 16 * 1024 * 1024


def _read_uvarint(conn: socket.socket) -> int | None:
    shift = result = 0
    while True:
        b = conn.recv(1)
        if not b:
            return None
        result |= (b[0] & 0x7F) << shift
        if not b[0] & 0x80:
            return result
        shift += 7
        if shift > 63:
            raise ConnectionError("malformed length")


def _recv_exact(conn: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("closed")
        buf += chunk
    return bytes(buf)


def _text(tx: bytes) -> str | None:
    try:
        return tx.decode("utf-8")
    except UnicodeDecodeError:
        return None


class AbciApplication:
    """The handlers. ``home`` holds the application's store; ``genesis`` is CometBFT's."""

    def __init__(self, home: Path, genesis: Genesis, snapshot_interval: int = SNAPSHOT_INTERVAL,
                 snapshot_keep: int = SNAPSHOT_KEEP, environment: dict[str, Any] | None = None) -> None:
        self.home, self.genesis = home, genesis
        home.mkdir(parents=True, exist_ok=True)
        self.store = BlockStore(home / "application.sqlite", genesis.chain_id, "application", genesis.start)
        # The snapshots this node offers (Amendment 18, §35.3 item 1): local settings.
        self.snapshots = SnapshotStore(home / "snapshots.sqlite", snapshot_interval, snapshot_keep)
        self.app = Application(genesis.chain_id, self.store, None, fault=self._fault, genesis=genesis,
                               snapshots=self.snapshots)
        self.app.environment = environment
        self.app.load()
        self.certificate: dict[str, Any] | None = None
        self.kept: list[str] = []
        rec = genesis.recovery
        if rec is not None:  # a restart configuration (Amendment 7, §21)
            from .recovery import kept_operations, load_package

            height = self.app.info()[0]
            if height < rec.height:
                raise GenesisMismatch(f"the restart is at height {rec.height + 1}, and this application's store "
                                      f"ends at {height}: it needs the blocks up to {rec.height} (ADR 0007 §21)")
            try:  # needed only for the first block after the stop point, and checked against the validators there
                if height == rec.height:
                    self.certificate = load_package(home, genesis, self.app.validator_set(height))
            except ReportsError as e:
                raise GenesisMismatch(str(e)) from e
            self.kept = kept_operations(home, genesis)
        self.pool = Mempool(MAX_MEMPOOL_TXS, MAX_MEMPOOL_BYTES)
        self.lock = threading.RLock()
        self._saved = threading.Condition(self.lock)  # no block is between FinalizeBlock and Commit
        self._finalized: Block | None = None

    # -- logging, for the tests and the build record --------------------------------
    def log(self, event: str, **data: Any) -> None:
        with (self.home / LOG).open("a") as f:
            f.write(json.dumps({"event": event, **data}, sort_keys=True) + "\n")

    def _fault(self, point: str) -> None:
        """Called at each of ``CRASH_POINTS`` of a block. Nothing happens there: for a test's subclass."""

    def _proposed(self, txs: list[str], reports: dict[str, Any] | None, height: int) -> list[str]:
        """The operations of this validator's proposal: what the application chose. For a test's subclass."""
        return txs

    def _block(self, height: int, block_hash: bytes, commit_round: int, txs: list[str], time: Any = None) -> Block:
        """``time``: the header's (a protobuf Timestamp), carried on a drand network only (ADR 0009 §3 item 2)."""
        _, app_hash = self.app.info()
        time_ms = None
        if self.genesis.beacon is not None and time is not None:
            time_ms = time.seconds * 1000 + time.nanos // 1_000_000
        return Block(chain_id=self.genesis.chain_id, height=height, last_block_hash=self.app.last_block_hash,
                     last_app_hash=app_hash, last_commit_round=commit_round, txs=tuple(txs),
                     engine_hash=hash_text(block_hash), time_ms=time_ms)

    def _reports(self, commit: Any, height: int) -> dict[str, Any] | None:
        if not self.app.extensions_at(height):
            return None
        votes = [{"validator": v.validator.address.hex().upper(),
                  "extension": base64.b64encode(v.vote_extension).decode("ascii"),
                  "signature": base64.b64encode(v.extension_signature).decode("ascii")}
                 for v in commit.votes if v.block_id_flag == BLOCK_ID_FLAG_COMMIT]
        return {"height": height - 1, "round": commit.round, "votes": votes}

    # -- handlers ----------------------------------------------------------------------
    def _awaiting_start(self) -> bool:
        """Under a restart configuration, or in a branch, before the application has committed past the
        height H it goes on from. CometBFT's chain then begins at ``initial_height`` H + 1, so the adapter reports
        no block yet and answers ``InitChain`` with the app hash at H. CometBFT v0.40.1 needs
        this: started with an empty store and an application already at H, its handshake saves
        no state and the node fails to start (ADR 0007 §21.2 item 3)."""
        return self._goes_on_from() is not None and self.app.info()[0] == self._goes_on_from()

    def _goes_on_from(self) -> int | None:
        rec = self.genesis.recovery
        return rec.height if rec is not None else self.genesis.start or None

    def info(self, req: Any) -> Any:
        if wrong := engine_problem(req.info.version):  # also for a node that was started without dgi start
            raise EngineMismatch(wrong)
        height, app_hash = self.app.info()
        if self.app.stateless or self._awaiting_start():
            height = 0
        return abci.Response(info=abci.ResponseInfo(
            data="dgi", version="0", app_version=self.app.next_version, last_block_height=height,
            last_block_app_hash=hash_bytes(app_hash) if height else b""))

    def init_chain(self, req: Any) -> Any:
        r = req.init_chain
        if r.chain_id != self.genesis.chain_id:
            raise GenesisMismatch(f"InitChain for chain {r.chain_id!r}, not {self.genesis.chain_id!r}")
        given = sorted((v.pub_key.ed25519, v.power) for v in r.validators)
        if given != sorted((v.public_key, v.power) for v in self.genesis.validators):
            raise GenesisMismatch("InitChain's validators are not the genesis file's")
        if (r.consensus_params.abci.vote_extensions_enable_height == 1) != self.genesis.params.vote_extensions:
            raise GenesisMismatch("InitChain's vote_extensions_enable_height disagrees with the parameters")
        if self.app.stateless:
            raise GenesisMismatch(NO_ANCESTOR)
        if self._awaiting_start():  # the chain goes on at H + 1 on the state at H (§21.2 item 3)
            base = self._goes_on_from()
            if r.initial_height != base + 1:
                raise GenesisMismatch(f"InitChain at height {r.initial_height}, not at {base + 1}")
            # CometBFT starts from the genesis file's validators unless the application names others:
            # it names them from its state, if a change made them differ (Amendment 17). CometBFT takes them for
            # H + 1 and H + 2 alike, so they are those with every change made up to H (§45.2 item 1).
            at = self.app.validator_set(base + UPDATE_DELAY).validators
            named = [] if sorted((v.public_key, v.power) for v in at) == given else [_update(v.public_key, v.power)
                                                                                    for v in at]
            return abci.Response(init_chain=abci.ResponseInitChain(app_hash=hash_bytes(self.app.info()[1]),
                                                                   validators=named))
        self.app.init_chain(r.chain_id)
        return abci.Response(init_chain=abci.ResponseInitChain(app_hash=hash_bytes(self.app.info()[1])))

    def check_tx(self, req: Any) -> Any:
        r = req.check_tx
        tx = _text(r.tx)
        if tx is None:
            return abci.Response(check_tx=abci.ResponseCheckTx(code=1, log="not UTF-8"))
        if r.type == CHECK_TX_RECHECK:  # the adapter rechecked its own copy after the block
            code = 0 if tx in self.pool else 1
            return abci.Response(check_tx=abci.ResponseCheckTx(code=code))
        result = submit_to(self.app, self.pool, tx)
        return abci.Response(check_tx=abci.ResponseCheckTx(code=result.code, log=result.log))

    def prepare_proposal(self, req: Any) -> Any:
        r = req.prepare_proposal
        txs = [t for t in (_text(tx) for tx in r.txs) if t is not None]
        rec = self.genesis.recovery
        if rec is not None and r.height == rec.height + 1:  # the first block after a restart (§16.2 item 5)
            reports = self.certificate
            if reports is None:
                self.log("prepare_proposal", height=r.height, error="no recovery package installed")
            # Mempools were lost at the restart: the operations this validator's recovery vote
            # reported are offered too, so a validator that reported an operation holds it (§21.2 item 5).
            txs += [tx for tx in self.kept if tx not in txs]
        else:
            reports = self._reports(r.local_last_commit, r.height)
        chosen = self._proposed(self.app.prepare_proposal(txs, r.height, max_bytes=r.max_tx_bytes, reports=reports), reports, r.height)
        self.log("prepare_proposal", height=r.height, txs=len(chosen),
                 votes=None if reports is None else len(reports["votes"]))
        return abci.Response(prepare_proposal=abci.ResponsePrepareProposal(txs=[t.encode("utf-8") for t in chosen]))

    def process_proposal(self, req: Any) -> Any:
        r = req.process_proposal
        txs = [_text(tx) for tx in r.txs]
        reason = "an operation is not UTF-8" if None in txs else self.app.proposal_error(
            self._block(r.height, r.hash, r.proposed_last_commit.round, txs, r.time))  # type: ignore[arg-type]
        accept = reason is None
        extra: dict[str, Any] = {}
        if not accept:  # why, and the reports it carried, for the tests and the build record
            extra["reason"] = reason
            try:  # the operation may be why the block is refused
                first = parse_json(txs[0]) if txs and txs[0] is not None else None
            except ValueError:
                first = None
            if isinstance(first, dict) and first.get("operation") == "inclusionReports":
                extra["reports"] = first.get("payload")
        self.log("process_proposal", height=r.height, round=r.proposed_last_commit.round, accept=accept,
                 proposer=r.proposer_address.hex().upper(), **extra)
        return abci.Response(process_proposal=abci.ResponseProcessProposal(status=ACCEPT if accept else REJECT))

    def extend_vote(self, req: Any) -> Any:
        r = req.extend_vote
        ext = self.app.extend_vote(hash_text(r.hash), self.pool.txs())
        return abci.Response(extend_vote=abci.ResponseExtendVote(vote_extension=ext))

    def verify_vote_extension(self, req: Any) -> Any:
        r = req.verify_vote_extension
        ok = self.app.verify_vote_extension(r.vote_extension, hash_text(r.hash))
        if not ok:
            self.log("verify_vote_extension", height=r.height, accept=False,
                     validator=r.validator_address.hex().upper())
        return abci.Response(verify_vote_extension=abci.ResponseVerifyVoteExtension(status=ACCEPT if ok else REJECT))

    def finalize_block(self, req: Any) -> Any:
        r = req.finalize_block
        txs = [_text(tx) for tx in r.txs]
        if None in txs:
            raise RuntimeError(f"decided block {r.height} holds an operation that is not UTF-8")
        block = self._block(r.height, r.hash, r.decided_last_commit.round, txs, r.time)  # type: ignore[arg-type]
        # Double signs and the last commit's signers, for the validator set (Amendment 17, §34.3 item 8).
        bad = tuple(sorted({m.validator.address.hex().upper() for m in r.misbehavior if m.type == DUPLICATE_VOTE}))
        signed = tuple(sorted(v.validator.address.hex().upper() for v in r.decided_last_commit.votes
                              if v.block_id_flag == BLOCK_ID_FLAG_COMMIT))
        block = replace(block, misbehaviour=bad, signers=signed if len(r.decided_last_commit.votes) else None)
        if bad:
            self.log("misbehaviour", height=r.height, validators=list(bad))
        results, app_hash = self.app.finalize_block(block)
        self._finalized = block
        # The headers carry the version of the rules that their block is under (ADR 0016 §3.3).
        now, then = self.app.machine.version, self.app.next_version
        params = None if now == then else params_pb2.ConsensusParams(version=params_pb2.VersionParams(app=then))
        updates = self.app.validator_updates()
        if updates:
            self.log("validator_updates", height=r.height,
                     updates=[{"public_key": k.hex(), "power": p} for k, p in updates])
        return abci.Response(finalize_block=abci.ResponseFinalizeBlock(
            tx_results=[abci.ExecTxResult(code=res.code, log=res.log) for res in results],
            validator_updates=[_update(k, p) for k, p in updates], consensus_param_updates=params,
            app_hash=hash_bytes(app_hash)))

    def commit(self, req: Any) -> Any:
        self._fault("before_commit")
        self.app.commit()
        if self._finalized is not None:
            recheck(self.app, self.pool, self._finalized)
            self._finalized = None
            self._saved.notify_all()
        return abci.Response(commit=abci.ResponseCommit())

    def query(self, req: Any) -> Any:
        """Read-only views of committed state, as JSON. ``/state``: the height, app hash and the
        registry's head hash. ``/workflow`` (data: its id): its registration height, seed delay,
        outcome, and for each role held now, the holder, its grant and its deadline. ``/beacon``: on a drand network, its chain and the rounds
        waited on and not recorded (ADR 0009 §3 item 5). ``/node`` (data:
        its id): its operator, key, status at the next height, suspensions and exit (Amendment 19). ``/operator`` (data: its
        id, or nothing) and ``/operation``: what an operator asks its own node (:mod:`dgi.operator_view`). Between ``FinalizeBlock``
        and ``Commit`` the state is that of a block not committed yet, so a query then waits for the commit."""
        if not self._saved.wait_for(lambda: self._finalized is None, COMMIT_WAIT_S):
            return abci.Response(query=abci.ResponseQuery(code=1, log="a block is being committed: ask again",
                                                          height=self.app.info()[0]))
        height, app_hash = self.app.info()
        if req.query.path == "/state":
            head = self.app.query(lambda m: m.state.head_hash)
            value: Any = {"height": height, "app_hash": app_hash, "head_hash": head, **self._branch_of()}
        elif req.query.path == "/validators":  # the set and its shares (Amendment 17, §34.3 item 9)
            value = self.app.query(lambda m: {**validator_report(m.state, m.params, m.state.height),
                                              **({"seats": m.seat_report()} if m.has_terms else {}),  # ADR 0015 §3.2 item 16
                                              **self._branch_of()})
        elif req.query.path == "/beacon":  # the rounds waited on, for any relayer (ADR 0009 §3 item 5)
            value = self.app.query(lambda m: None if m.beacon is None else beacon_view(m))
        elif req.query.path == "/node":
            value = self.app.query(lambda m: _node_view(m, req.query.data.decode("utf-8")))
            if value is None:
                return abci.Response(query=abci.ResponseQuery(code=1, log="no such node", height=height))
        elif req.query.path == "/workflow":
            value = self.app.query(lambda m: _workflow_view(m, req.query.data.decode("utf-8")))
            if value is None:
                base = self.store.base_height
                log = "no such workflow" if not base else (
                    f"no such workflow in the state; this node was restored from a snapshot at height {base} "
                    "and holds no workflow retired before it (ADR 0007 §35.3 item 8)")
                return abci.Response(query=abci.ResponseQuery(code=1, log=log, height=height))
        elif req.query.path in ("/operator", "/operation"):  # for dgi status and dgi do (ADR 0020 §3.1 items 2 and 4)
            try:
                value = self.app.query(lambda m: _operators_own(m, req.query.path, req.query.data.decode("utf-8")))
            except (ValueError, TypeError, KeyError, AttributeError) as e:
                return abci.Response(query=abci.ResponseQuery(code=1, log=f"malformed question: {type(e).__name__}", height=height))
        else:
            return abci.Response(query=abci.ResponseQuery(code=1, log="unknown path", height=height))
        return abci.Response(query=abci.ResponseQuery(code=0, value=json.dumps(value).encode(), height=height))

    def _branch_of(self) -> dict[str, Any]:
        """The network that this one is a branch of, if it is one (ADR 0017 §3.2 item 15)."""
        return {} if self.genesis.branch is None else \
            {"network_id": self.genesis.chain_id, "branch_of": asdict(self.genesis.branch.ancestor)}

    # -- state sync (Amendment 18, §35.3) ---------------------------------------------
    def list_snapshots(self, req: Any) -> Any:
        snaps = [abci.Snapshot(height=h, format=FORMAT, chunks=n, hash=snapshot_hash(meta), metadata=meta)
                 for h, n, meta in self.snapshots.list()]
        return abci.Response(list_snapshots=abci.ResponseListSnapshots(snapshots=snaps))

    def load_snapshot_chunk(self, req: Any) -> Any:
        r = req.load_snapshot_chunk
        chunk = self.snapshots.chunk(r.height, r.chunk) if r.format == FORMAT else None
        return abci.Response(load_snapshot_chunk=abci.ResponseLoadSnapshotChunk(chunk=chunk or b""))

    def offer_snapshot(self, req: Any) -> Any:
        r = req.offer_snapshot
        snap = r.snapshot
        if snap.format != FORMAT:
            result, why = abci.ResponseOfferSnapshot.REJECT_FORMAT, f"format {snap.format}"
        elif len(snap.metadata) == 0 or snap_hash_mismatch(snap):
            result, why = abci.ResponseOfferSnapshot.REJECT, "its hash is not its metadata's"
        else:
            why = self.app.offer_snapshot(snap.metadata, snap.height, hash_text(r.app_hash), snap.chunks)
            result = abci.ResponseOfferSnapshot.ACCEPT if why is None else abci.ResponseOfferSnapshot.REJECT
        self.log("offer_snapshot", height=snap.height, accepted=why is None, reason=why)
        return abci.Response(offer_snapshot=abci.ResponseOfferSnapshot(result=result))

    def apply_snapshot_chunk(self, req: Any) -> Any:
        r = req.apply_snapshot_chunk
        status, again, senders = self.app.apply_snapshot_chunk(r.index, r.chunk, r.sender)
        result = {"accept": abci.ResponseApplySnapshotChunk.ACCEPT, "retry": abci.ResponseApplySnapshotChunk.RETRY,
                  "reject": abci.ResponseApplySnapshotChunk.REJECT_SNAPSHOT}[status]
        if status != "accept":
            self.log("snapshot_chunk", index=r.index, status=status, refetch=again, reject_senders=senders)
        elif self.store.base_height:
            height, app_hash = self.app.info()
            self.log("restored", height=height, app_hash=app_hash)
        return abci.Response(apply_snapshot_chunk=abci.ResponseApplySnapshotChunk(
            result=result, refetch_chunks=again, reject_senders=senders))

    def handle(self, req: Any) -> Any:
        kind = req.WhichOneof("value")
        simple = {
            "echo": lambda q: abci.Response(echo=abci.ResponseEcho(message=q.echo.message)),
            "flush": lambda q: abci.Response(flush=abci.ResponseFlush()),
            # The snapshots this node offers are read from their own store, without the lock.
            "list_snapshots": self.list_snapshots,
            "load_snapshot_chunk": self.load_snapshot_chunk,
        }
        if kind in simple:
            return simple[kind](req)
        with self.lock:
            return getattr(self, kind)(req)


def snap_hash_mismatch(snap: Any) -> bool:
    return snapshot_hash(snap.metadata) != snap.hash


def _node_view(machine: Any, node_id: str) -> dict[str, Any] | None:
    rec = machine.state.nodes.get(node_id)
    if rec is None:
        return None
    return {"node_id": node_id, "operator_id": rec.operator_id, "public_key": rec.public_key,
            "status": machine.node_status(node_id, machine.state.height + 1), "suspensions": rec.suspensions,
            "containments": rec.containments,
            "operator_away_since": machine.state.operator_presence.get(rec.operator_id, {}).get("away_since"),
            "key_history": rec.key_history, "exited_at": rec.exited_at}


def _operators_own(machine: Any, path: str, data: str) -> dict[str, Any]:
    if path == "/operator":
        return {**outlook(machine), "operator": standing(machine, data) if data else None}
    asked = json.loads(data)
    return missing(machine, asked["operation"], dict(asked["said"]))


def _workflow_view(machine: Any, workflow_id: str) -> dict[str, Any] | None:
    wf = machine.state.workflows.get(workflow_id)
    if wf is None:
        return None
    roles = {}
    for a in wf.current or []:
        role, node = a["role"], a["node_id"]
        roles[role] = {"node_id": node, "grant_id": machine.active_grant(wf, role, node),
                       "deadline": machine.role_deadline(wf, role, node)}
    view = {"height": wf.height, "seed_delay": wf.body["seed_delay"], "outcome": wf.outcome, "roles": roles}
    if machine.beacon is not None:  # its beacon uses and its draw's seed (ADR 0009 §3 item 4)
        view["beacon_uses"] = {k: u for k, u in machine.state.beacon_uses.items() if u["workflow_id"] == workflow_id}
        view["seed"] = None if wf.assignment is None else wf.assignment["seed"]
    return view


def _op_id(tx: str) -> str | None:
    try:
        return parse_json(tx).get("op_id")
    except (ValueError, AttributeError):
        return None


def _serve_connection(app: AbciApplication, conn: socket.socket, max_frame: int | None = None) -> None:
    limit = max_frame_bytes(app.genesis.params) if max_frame is None else max_frame
    try:
        while True:
            n = _read_uvarint(conn)
            if n is None:
                return
            if n > limit:  # closed unread: nothing of it is buffered (ADR 0007 §40 item 2)
                app.log("frame too long", bytes=n, limit=limit)
                return
            req = abci.Request()
            req.ParseFromString(_recv_exact(conn, n))
            try:
                resp = app.handle(req)
            except versions.UnknownVersion as e:  # the node stops before a block that it can't judge (ADR 0016 §3.3 item 20)
                app.log("unknown version", reason=str(e))
                print(e, file=sys.stderr, flush=True)
                os._exit(versions.EXIT_UNKNOWN)
            except EngineMismatch as e:
                print(e, file=sys.stderr, flush=True)
                os._exit(versions.EXIT_UNKNOWN)
            except Exception:  # noqa: BLE001 (any error at all stops the node)
                # An unexpected error stops the node (§10.5): CometBFT sees the connection drop.
                traceback.print_exc()
                sys.stderr.flush()
                os._exit(1)
            body = resp.SerializeToString()
            conn.sendall(_uvarint(len(body)) + body)
    except ConnectionError:
        return
    finally:
        conn.close()


class SocketError(Exception):
    """The ABCI socket's path is not safe to listen on (ADR 0007 §40 item 1)."""


def check_proxy_app(cmt_config: Path, path: Path) -> None:
    """CometBFT's ``proxy_app`` is this Unix socket (ADR 0007 §40 item 1)."""
    proxy = tomllib.loads(cmt_config.read_text()).get("proxy_app")
    if proxy != f"unix://{path}":
        raise SocketError(f"proxy_app in {cmt_config} is {proxy!r}, not unix://{path} (ADR 0007 §40)")


def listen(path: Path) -> socket.socket:
    """A Unix socket at ``path``, mode 0600 from its creation, in a directory of the user's own that
    no one else may enter (ADR 0007 §40 item 1). The directory is made, mode 0700, if it is missing.
    A socket left at ``path`` by a process that has stopped is replaced; one that answers is not."""
    path = path.absolute()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.parent.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise SocketError(f"{path.parent} must be the user's own with mode 0700, not "
                          f"{stat.filemode(info.st_mode)} (ADR 0007 §40)")
    if os.path.lexists(path):
        if not stat.S_ISSOCK(os.lstat(path).st_mode):
            raise SocketError(f"{path} exists and is not a socket")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
            try:
                probe.connect(str(path))
            except (ConnectionRefusedError, FileNotFoundError):
                os.unlink(path)  # left by a process that has stopped
            else:
                raise SocketError(f"another process is listening on {path}")
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old = os.umask(0o177)  # the socket is 0600 when it is made, not after
    try:
        srv.bind(str(path))
    finally:
        os.umask(old)
    srv.listen()
    return srv


def accept_loop(app: AbciApplication, srv: socket.socket, max_connections: int = MAX_CONNECTIONS) -> None:
    """Serves each connection in a thread of its own, at most ``max_connections`` at once; one past
    the cap is closed at once (ADR 0007 §40 item 3)."""
    slots = threading.BoundedSemaphore(max_connections)

    def run(conn: socket.socket) -> None:
        try:
            _serve_connection(app, conn)
        finally:
            slots.release()

    while True:
        conn, _ = srv.accept()
        if not slots.acquire(blocking=False):
            app.log("connection refused", reason="too many connections", limit=max_connections)
            conn.close()
            continue
        threading.Thread(target=run, args=(conn,), daemon=True).start()


def serve(home: Path, cmt_genesis: Path, socket_path: Path, cmt_config: Path,
          snapshot_interval: int = SNAPSHOT_INTERVAL, snapshot_keep: int = SNAPSHOT_KEEP,
          application: type[AbciApplication] = AbciApplication) -> None:
    genesis = load_genesis(cmt_genesis)
    # At every start, and before any file is opened: this one may have changed since dgi setup looked at it. Application asks
    # again, for whoever starts it in another way.
    check_identity(genesis)
    named = named_environment(cmt_genesis) or {}  # {}: refused, it has to name one
    check_node_config(cmt_config, genesis.params)
    socket_path = socket_path.absolute()
    check_proxy_app(cmt_config, socket_path)
    app = application(home, genesis, snapshot_interval, snapshot_keep, named)
    # The environment is that of the version the next block is under. A node that starts from a snapshot doesn't know it
    # yet: it is asked again once the snapshot is restored.
    if app.app.stateless and not state_sync(cmt_config):
        raise GenesisMismatch(NO_ANCESTOR)
    if app.app.needs is not None and (app.app.info()[0] or not state_sync(cmt_config)):
        app.log("unknown version", reason=app.app.needs)
        raise versions.UnknownVersion(app.app.needs)
    if genesis.beacon is not None:  # relay the rounds the network waits on (ADR 0009 §3 item 5)
        from ..beacon import HttpRelay, relays_from_env

        app.app.start_beacon_relay(HttpRelay(genesis.beacon, relays_from_env()))
    srv = listen(socket_path)
    app.log("listening", socket=str(socket_path), height=app.app.info()[0])
    accept_loop(app, srv)


def main(argv: list[str] | None = None, application: type[AbciApplication] = AbciApplication) -> None:
    parser = argparse.ArgumentParser(prog="python -m dgi.cometbft.app", description=__doc__.split("\n")[0])
    parser.add_argument("--home", type=Path, required=True, help="the application's directory")
    parser.add_argument("--genesis", type=Path, required=True, help="CometBFT's genesis.json")
    parser.add_argument("--socket", type=Path, required=True, help="the ABCI Unix socket, in a directory of the "
                        "user's own with mode 0700; CometBFT's proxy_app must be unix://<this path> (ADR 0007 §40)")
    parser.add_argument("--config", type=Path, required=True, help="CometBFT's config.toml, checked against "
                        "the genesis block interval")
    parser.add_argument("--snapshot-interval", type=int, default=SNAPSHOT_INTERVAL,
                        help="offer a snapshot of the state every this many heights, 0 for none (ADR 0007 §35.3 "
                             "item 1; a local setting)")
    parser.add_argument("--snapshot-keep", type=int, default=SNAPSHOT_KEEP, help="how many snapshots to keep")
    args = parser.parse_args(argv)
    try:
        serve(args.home, args.genesis, args.socket, args.config, args.snapshot_interval, args.snapshot_keep, application)
    except versions.UnknownVersion as e:
        print(e, file=sys.stderr, flush=True)
        raise SystemExit(versions.EXIT_UNKNOWN) from None
    except (GenesisError, GenesisMismatch) as e:
        print(f"this node doesn't start: {e}", file=sys.stderr, flush=True)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()


__all__ = ["MAX_CONNECTIONS", "AbciApplication", "EngineMismatch", "GenesisMismatch", "SocketError", "accept_loop",
           "check_node_config", "check_proxy_app", "listen", "load_genesis", "main", "max_frame_bytes", "parse_duration",
           "serve"]

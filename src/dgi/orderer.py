"""The single-validator orderer: step 1 of ADR 0007 §5.1.

It orders operations into blocks and drives the registry's state machine
(:class:`dgi.registry.StateMachine`) through the same stages as an ABCI++
application under CometBFT (§10.3, §10.7): ``InitChain``, ``CheckTx``,
``PrepareProposal``, ``ProcessProposal``, ``FinalizeBlock``, ``Commit`` and
``Info``. There is one validator, in process, and each block is final as soon
as it is committed. The CometBFT step replaces the engine behind these calls;
the application side stays.

Three kinds of state are kept apart (§10.2):

* **committed** state is what ``Info``, ``CheckTx`` and clients read, and the
  only state written to disk;
* the **block draft** is what ``FinalizeBlock`` builds. It becomes committed at
  ``Commit``. The application holds its lock from ``FinalizeBlock`` to
  ``Commit``, so a query from another thread waits and then sees committed
  state, never the draft. If the process stops first, the draft is lost and the
  block is replayed from the engine's store on restart (§10.4);
* proposals build no state: ``PrepareProposal`` and ``ProcessProposal`` read the
  proposal and committed state only.

On disk, next to the Phase 1 log ``<name>.jsonl`` (the applied operations, now a
view, §3.5), are two SQLite stores:

* ``<name>.engine.sqlite``: the engine's decided blocks, written before
  ``FinalizeBlock`` (CometBFT's block store);
* ``<name>.blocks.sqlite``: the application's committed blocks, each with its
  operations, their results and the app hash, written at ``Commit`` in one
  transaction (§10.4 item 1).

**Modes** (§11.6 item 2). In *replay mode* the orderer makes no empty blocks:
a block is made when an operation is submitted, and the runner advances heights
with beacon rounds, as in Phase 1. With one operation per block this reproduces
Phase 1 exactly (§4 item 4, §9 item 1). In *clock mode*, empty blocks advance
time (§4 item 3).

**Forced inclusion** (§10.6). With vote extensions on in the genesis file, the
application also answers ``ExtendVote`` and ``VerifyVoteExtension``; the
proposer's block starts with ``inclusionReports`` and the operations they force,
and ``ProcessProposal`` and ``FinalizeBlock`` check both. The single-validator
orderer runs with them off (§10.6.3 item 10); the simulated network of
:mod:`dgi.simnet` runs with them on.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import versions
from .beacon import BACKLOG_WARN_DEFAULT, BACKLOG_WARN_ENV, RoundRelay, lowest_relayable
from .branch import first_machine, machine_of
from .canonical import canonical_bytes, hash_value, parse_json
from .consensus import (
    MAX_BLOCK_BYTES,
    Ancestor,
    Genesis,
    ReportsError,
    ValidatorSet,
    candidates,
    check_identity,
    decode_extension,
    encode_extension,
    genesis_hash,
    is_certificate,
    verify_certificate,
    verify_reports,
)
from .registry import (
    CODE_APPLIED,
    CODE_AT_CAP,
    CODE_DUPLICATE,
    CODE_REJECTED,
    DUPLICATE_MESSAGE,
    GENESIS_HASH,
    INCLUSION_REPORTS,
    BlockContext,
    Context,
    RegistryError,
    RegistryState,
    Result,
    StateMachine,
    deadline_sensitive,
    operation_id,
)
from .snapshot import (
    ChunkError,
    Restorer,
    Snapshot,
    SnapshotError,
    SnapshotStore,
    encode_metadata,
    make_snapshot,
    parse_metadata,
    restore_state,
    tree_root,
)
from .statetree import StateTree, canonical, full_root

NO_ANCESTOR = ("this node of a branch has no snapshot of its ancestor, so it knows no state to start from. Put the snapshot beside "
               "genesis.json, as ancestor.snapshot, or let the node start by state sync (ADR 0017 §3.2 item 10)")
BACKLOG_LOG = logging.getLogger("dgi.beacon")
VERSION_LOG = logging.getLogger("dgi.versions")

APP_VERSION = 1
# Size limits that ProcessProposal checks (§10.3 item 3). The block size limit and the largest
# deadline-sensitive operation are genesis parameters (dgi.consensus); the CometBFT step sets
# CometBFT's own to match. Phase 1 operations are far below them (the largest, a sealed
# calibration reveal, carries its whole task set).
MAX_OPERATION_BYTES = MAX_BLOCK_BYTES
OPERATION_KEYS = {"network_id", "op_id", "operation", "payload"}
# The mempool's bounds, as CometBFT's own (``mempool.size`` and ``mempool.max_txs_bytes``,
# at their defaults). A full mempool refuses an operation with CODE_MEMPOOL_FULL: not a
# protocol rejection, and never in a block. Besides them, room is kept for one deadline-sensitive
# operation per open role (see Mempool).
MAX_MEMPOOL_TXS = 5000
MAX_MEMPOOL_BYTES = 1024 * 1024 * 1024
CODE_MEMPOOL_FULL = 3
# CheckTx keeps its validation for FinalizeBlock to reuse only for operations up to this size.
CACHE_MAX_OPERATION_BYTES = 1024 * 1024
# Set to check the incremental app hash against a full one after every block (the tests do).
CHECK_APP_HASH_ENV = "DGI_CHECK_APP_HASH"


class RecoveryError(RegistryError):
    """The node refuses to start: what is on disk cannot be reconciled (§10.4 item 4)."""


class NodeStopped(RuntimeError):
    """An unexpected exception stopped the node (§10.5). It must be restarted from disk."""


class StructureError(ValueError):
    """An operation that is malformed as bytes: ProcessProposal rejects a block holding it."""


# ---------------------------------------------------------------------------
# Operations as bytes
# ---------------------------------------------------------------------------

def encode_operation(network_id: str, operation: str, payload: Any) -> str:
    """The operation as it travels and is stored: canonical JSON of its network, id and content."""
    return canonical_bytes({"network_id": network_id, "op_id": operation_id(operation, payload),
                            "operation": operation, "payload": payload}).decode("utf-8")


def decode_operation(tx: str, network_id: str) -> dict[str, Any]:
    """Check an operation's structure (§10.3 item 3) and decode it. Reads nothing from state."""
    if not isinstance(tx, str):
        raise StructureError("an operation is text")
    if len(tx.encode("utf-8")) > MAX_OPERATION_BYTES:
        raise StructureError(f"operation larger than {MAX_OPERATION_BYTES} bytes")
    try:
        op = parse_json(tx)
    except ValueError as e:
        raise StructureError(f"operation does not decode: {e}") from e
    if not isinstance(op, dict) or set(op) != OPERATION_KEYS:
        raise StructureError(f"an operation has exactly the fields {sorted(OPERATION_KEYS)}")
    try:
        canonical = canonical_bytes(op).decode("utf-8")
    except ValueError as e:
        raise StructureError(f"operation is not canonical JSON: {e}") from e
    if canonical != tx:
        raise StructureError("operation is not in canonical encoding")
    if op["op_id"] != operation_id(op["operation"], op["payload"]):
        raise StructureError("op_id does not match payload")
    if op["network_id"] != network_id:
        raise StructureError("operation belongs to a different network")
    return op


# ---------------------------------------------------------------------------
# Blocks
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Block:
    chain_id: str
    height: int
    last_block_hash: str
    last_app_hash: str
    last_commit_round: int
    txs: tuple[str, ...]
    # The engine's own hash of the block, where the engine gives one (CometBFT's header hash,
    # ADR 0007 §17.2 item 2). Extensions name it and the next block's reports are checked against
    # it, so it stands in for the hash of the header below. None in process (§10.7, simnet).
    engine_hash: str | None = None
    # From consensus, for the validator set (Amendment 17, §34.3 item 8): the addresses with evidence
    # of double signing in the block, and those whose precommits are in the last commit (None: not
    # known). Stored with the block, so a replay applies them again.
    misbehaviour: tuple[str, ...] = ()
    signers: tuple[str, ...] | None = None
    # The block's time, in milliseconds (ADR 0009 §3 item 2): CometBFT's header time; in process, the
    # engine's clock. None where the network's beacon needs none (the stand-in), and then not hashed.
    time_ms: int | None = None

    @property
    def header(self) -> dict[str, Any]:
        h = {"chain_id": self.chain_id, "height": self.height, "last_app_hash": self.last_app_hash,
             "last_block_hash": self.last_block_hash, "last_commit_round": self.last_commit_round,
             "txs_hash": hash_value(list(self.txs))}
        if self.time_ms is not None:
            h["time_ms"] = self.time_ms
        return h

    @property
    def hash(self) -> str:
        return self.engine_hash if self.engine_hash is not None else hash_value(self.header)

    def to_dict(self) -> dict[str, Any]:
        d = {"chain_id": self.chain_id, "height": self.height, "last_block_hash": self.last_block_hash,
             "last_app_hash": self.last_app_hash, "last_commit_round": self.last_commit_round,
             "txs": list(self.txs), "block_hash": self.hash}
        if self.engine_hash is not None:
            d["engine_hash"] = self.engine_hash
        if self.misbehaviour:
            d["misbehaviour"] = list(self.misbehaviour)
        if self.signers is not None:
            d["signers"] = list(self.signers)
        if self.time_ms is not None:
            d["time_ms"] = self.time_ms
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Block:
        block = cls(chain_id=d["chain_id"], height=d["height"], last_block_hash=d["last_block_hash"],
                    last_app_hash=d["last_app_hash"], last_commit_round=d["last_commit_round"],
                    txs=tuple(d["txs"]), engine_hash=d.get("engine_hash"),
                    misbehaviour=tuple(d.get("misbehaviour", ())),
                    signers=None if d.get("signers") is None else tuple(d["signers"]),
                    time_ms=d.get("time_ms"))
        if d.get("block_hash", block.hash) != block.hash:
            raise RecoveryError(f"stored block {block.height} does not match its hash")
        return block


# ---------------------------------------------------------------------------
# Stores
# ---------------------------------------------------------------------------

class BlockStore:
    """Blocks by height, without gaps. Each append is one transaction (§10.4 item 1). ``start``: the height before the
    network's first block (:attr:`dgi.consensus.Genesis.start`)."""

    def __init__(self, path: Path | None, network_id: str, kind: str, start: int = 0) -> None:
        self.path, self.network_id, self.kind, self.start = path, network_id, kind, start
        self._memory: list[dict[str, Any]] = []
        self._memory_base: tuple[bytes, list[bytes]] | None = None
        self._memory_trusted: tuple[int, str] | None = None
        self._base_height = 0
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS blocks (height INTEGER PRIMARY KEY, record TEXT NOT NULL)")
            # A node restored from a snapshot (Amendment 18, §35.3 item 7): row 0 its metadata, row i
            # its chunk i - 1. Its blocks start at the snapshot's height + 1.
            db.execute("CREATE TABLE IF NOT EXISTS base (idx INTEGER PRIMARY KEY, data BLOB NOT NULL)")
            # The app hash the light client verified for that snapshot's height, kept apart from it.
            db.execute("CREATE TABLE IF NOT EXISTS trusted (height INTEGER PRIMARY KEY, app_hash TEXT NOT NULL)")
            meta = dict(db.execute("SELECT key, value FROM meta").fetchall())
            want = {"app_version": str(APP_VERSION), "kind": kind, "network_id": network_id}
            if not meta:
                db.executemany("INSERT INTO meta VALUES (?, ?)", sorted(want.items()))
            elif meta != want:
                raise RecoveryError(f"{path.name} was written for {meta}, not {want}")
            row = db.execute("SELECT data FROM base WHERE idx = 0").fetchone()
            orphan = row is None and db.execute("SELECT 1 FROM trusted").fetchone() is not None
        db.close()
        if orphan:
            # The base and its trusted app hash are written together; one without the other is a
            # damaged store, not one that starts from the genesis (§35.9 item 26).
            raise RecoveryError(f"{path.name} keeps a trusted app hash but its base snapshot is missing")
        if row is not None:
            self._base_height = json.loads(row[0])["height"]

    # -- the base snapshot (Amendment 18) -------------------------------------------------
    @property
    def base_height(self) -> int:
        """The height of the snapshot the store starts from, 0 if it starts from the genesis."""
        return self._base_height

    @property
    def _before(self) -> int:
        """The height before the store's first block."""
        return self._base_height or self.start

    def base(self) -> tuple[bytes, list[bytes]] | None:
        """The snapshot's metadata and chunks, if the store starts from one."""
        if self.path is None:
            return self._memory_base
        db = self._connect()
        try:
            rows = db.execute("SELECT idx, data FROM base ORDER BY idx").fetchall()
        finally:
            db.close()
        if not rows:
            return None
        return bytes(rows[0][1]), [bytes(r[1]) for r in rows[1:]]

    def trusted(self) -> tuple[int, str] | None:
        """The height and app hash the base snapshot was accepted against, if the store has a base."""
        if self.path is None:
            return self._memory_trusted
        db = self._connect()
        try:
            rows = db.execute("SELECT height, app_hash FROM trusted").fetchall()
        finally:
            db.close()
        if len(rows) > 1:
            raise RecoveryError(f"{self.kind} store holds {len(rows)} trusted app hashes, not one")
        return (rows[0][0], rows[0][1]) if rows else None

    def set_base(self, metadata: bytes, chunks: list[bytes], trusted_app_hash: str) -> None:
        """Start an empty store from a snapshot, with the app hash it was accepted against, in one
        transaction."""
        if self.last_height() != self.start or self.base() is not None or self.trusted() is not None:
            raise RecoveryError(f"{self.kind} store: a snapshot is the base only of an empty store")
        height = json.loads(metadata)["height"]
        if self.path is None:
            self._memory_base = (metadata, list(chunks))
            self._memory_trusted = (height, trusted_app_hash)
        else:
            db = self._connect()
            try:
                with db:
                    db.executemany("INSERT INTO base VALUES (?, ?)",
                                   [(0, metadata), *((i + 1, c) for i, c in enumerate(chunks))])
                    db.execute("INSERT INTO trusted VALUES (?, ?)", (height, trusted_app_hash))
            finally:
                db.close()
        self._base_height = height

    def _connect(self) -> sqlite3.Connection:
        assert self.path is not None
        return sqlite3.connect(self.path, isolation_level="DEFERRED")

    def last_height(self) -> int:
        if self.path is None:
            return self._before + len(self._memory)
        db = self._connect()
        try:
            return db.execute("SELECT COALESCE(MAX(height), ?) FROM blocks", (self._before,)).fetchone()[0]
        finally:
            db.close()

    def get(self, height: int) -> dict[str, Any] | None:
        if self.path is None:
            i = height - self._before
            return self._memory[i - 1] if 1 <= i <= len(self._memory) else None
        db = self._connect()
        try:
            row = db.execute("SELECT record FROM blocks WHERE height = ?", (height,)).fetchone()
        finally:
            db.close()
        return json.loads(row[0]) if row else None

    def records(self) -> Iterator[dict[str, Any]]:
        if self.path is None:
            yield from self._memory
            return
        db = self._connect()
        try:
            expected = self._before + 1
            for height, record in db.execute("SELECT height, record FROM blocks ORDER BY height"):
                if height != expected:
                    raise RecoveryError(f"{self.path.name} has a gap at height {expected}")
                expected += 1
                yield json.loads(record)
        finally:
            db.close()

    def append(self, records: list[dict[str, Any]], during: Callable[[], None] | None = None) -> None:
        """Write blocks in one transaction. ``during`` runs inside it, before it commits (fault tests)."""
        first = self.last_height() + 1
        if [r["height"] for r in records] != list(range(first, first + len(records))):
            raise RecoveryError(f"{self.kind} store: blocks must follow height {first - 1} without gaps")
        if self.path is None:
            if during is not None:
                during()
            self._memory.extend(json.loads(json.dumps(r)) for r in records)
            return
        db = self._connect()
        try:
            with db:  # one transaction: committed on success, rolled back on any exception
                db.executemany("INSERT INTO blocks VALUES (?, ?)",
                               [(r["height"], json.dumps(r, sort_keys=True, ensure_ascii=False)) for r in records])
                if during is not None:
                    during()
        finally:
            db.close()


def _view_line(entry: dict[str, Any]) -> str:
    return json.dumps(entry, sort_keys=True, ensure_ascii=False)


# ---------------------------------------------------------------------------
# The app hash
# ---------------------------------------------------------------------------

def _digest(value: Any) -> str:
    """The hash of a piece of state: canonical JSON (sorted keys, no whitespace, UTF-8), with a
    dataclass written as the object of its fields and a set as its sorted list."""
    return "sha256:" + hashlib.sha256(canonical(value)).hexdigest()


class StateHasher:
    """A canonical hash of the whole state (ADR 0007 §3.1, §11.6 item 5), kept up to date at a
    bounded cost per block (Amendment 11).

    Every collection of the state is a part of one bucketed Merkle tree (``dgi.statetree``): a block
    rehashes only the entries it changed, their buckets and their buckets' level-one parents. The
    changes are those the state's tracked containers logged, and those ``StateMachine.touched``
    logged for the keyed maps changed in place. The app hash is the hash of the chain head, the
    tree's root, the scalar fields and the hash of the block just applied (Amendment 18, §35.3
    item 5: a snapshot then carries a block hash the header vouches for). It is the same function
    of the state as :meth:`full`, which
    builds the tree from nothing; with ``DGI_CHECK_APP_HASH`` set, every block checks that they agree.
    """

    def __init__(self) -> None:
        self._tree = StateTree()
        self._loaded = False

    def app_hash(self, machine: StateMachine, block_hash: str) -> str:
        state = machine.state
        # A copy, then clear: a query between blocks may log a read (it changes nothing) while this
        # runs, and must not change the set being read.
        changes = set(state.changes)
        state.changes.clear()
        for name, keys in machine.touched.items():
            changes.update((name, key) for key in keys)
            keys.clear()
        if self._loaded:
            self._tree.apply(changes, lambda path: getattr(state, path))
        else:
            self._tree.load(state.leaves())
            self._loaded = True
        return self.seal(machine.state.head_hash, self._tree.root(), machine.state.scalars(), block_hash)

    @staticmethod
    def seal(chain_head: str, root: str, scalars: dict[str, Any], block_hash: str) -> str:
        """The app hash of these parts (a snapshot's metadata is checked with it, §35.3 item 3)."""
        return _digest({"block_hash": block_hash, "chain_head": chain_head, "root": root, "scalars": scalars})

    @classmethod
    def full(cls, machine: StateMachine, block_hash: str) -> str:
        """The same hash, computed from nothing (for checks)."""
        return cls.seal(machine.state.head_hash, full_root(machine.state.leaves()), machine.state.scalars(), block_hash)


# ---------------------------------------------------------------------------
# The application (the ABCI side)
# ---------------------------------------------------------------------------

@dataclass
class _Restoring:
    """A snapshot being restored: its metadata as sent and parsed, its checker, the chunks
    accepted so far, who sent each, and the trusted app hash it was accepted against."""
    raw: bytes
    meta: dict[str, Any]
    restorer: Restorer
    chunks: list[bytes]
    senders: dict[int, str]
    trusted: str


def open_snapshot(raw: bytes, chunks: list[bytes] | tuple[bytes, ...], *, chain_id: str, genesis_hash: str, height: int,
                  app_hash: str) -> tuple[dict[str, Any], list[tuple[str, Any, Any]]]:
    """The metadata and leaves of a snapshot, once it is found to be that network's at that height, with this app hash."""
    meta = parse_metadata(raw, chain_id=chain_id, genesis_hash=genesis_hash, height=height)
    if StateHasher.seal(meta["chain_head"], tree_root(meta["l1"]), meta["scalars"], meta["block_hash"]) != app_hash:
        raise SnapshotError("its metadata does not seal to the trusted app hash")
    restorer = Restorer(meta)
    if len(chunks) != restorer.total:
        raise SnapshotError(f"the store holds {len(chunks)} chunks, its metadata lists {restorer.total}")
    for i, c in enumerate(chunks):
        restorer.apply(i, c)
    return meta, restorer.leaves


def ancestor_state(snapshot: Snapshot, ancestor: Ancestor) -> RegistryState:
    """The state that a branch starts from, if ``snapshot`` is the one its genesis names (ADR 0017 §3.2 item 10)."""
    try:
        meta, leaves = open_snapshot(snapshot.metadata, snapshot.chunks, chain_id=ancestor.chain_id,
                                     genesis_hash=ancestor.genesis_hash, height=ancestor.height, app_hash=ancestor.app_hash)
        if meta["block_hash"] != ancestor.block_hash:
            raise SnapshotError(f"it is of block {meta['block_hash']}, not {ancestor.block_hash}")
        return restore_state(leaves, meta["scalars"])
    except SnapshotError as e:
        raise RecoveryError(f"this isn't the ancestor's snapshot that the branch's genesis names: {e} "
                            "(ADR 0017 §3.2 item 10)") from None


class Application:
    """The registry as an ABCI++ application (§10.3), called in process."""

    def __init__(self, network_id: str, store: BlockStore, view_path: Path | None,
                 fault: Callable[[str], None] | None = None, genesis: Genesis | None = None,
                 snapshots: SnapshotStore | None = None) -> None:
        self.network_id = network_id
        self.genesis = genesis or Genesis(network_id)
        if self.genesis.chain_id != network_id:
            raise RecoveryError(f"genesis is for chain {self.genesis.chain_id!r}, not {network_id!r}")
        check_identity(self.genesis)
        self.params = self.genesis.params
        branch, origin = self.genesis.branch, self.genesis.origin
        # A node of a branch that hasn't its ancestor's snapshot knows no state yet: it can only be given one, by a
        # snapshot of the branch itself (ADR 0017 §3.2 item 10).
        self.stateless = branch is not None and origin is None
        self.machine = machine_of(self.genesis) if branch is None or origin is None else \
            first_machine(self.genesis, ancestor_state(origin, branch.ancestor))
        self.hasher = StateHasher()
        self.store, self.view_path, self.fault = store, view_path, fault
        self.lock = threading.RLock()
        self.stopped = False
        # On a drand network, this validator's own relay of the rounds its network waits on (ADR 0009
        # §3 item 5): the proposer adds the rounds it holds to its block. None: it adds none.
        self.beacon_relay: RoundRelay | None = None
        self.backlog_warn = int(os.environ.get(BACKLOG_WARN_ENV, BACKLOG_WARN_DEFAULT))
        self._backlog_over = False
        self._check_hash = bool(os.environ.get(CHECK_APP_HASH_ENV))
        # Height, app hash, block hash. A branch's chain goes on from its ancestor's block.
        self._committed = (0, self.hasher.app_hash(self.machine, GENESIS_HASH), GENESIS_HASH)
        if branch is not None and origin is not None:
            block = branch.ancestor.block_hash
            self._committed = (self.genesis.start, self.hasher.app_hash(self.machine, block), block)
            if self._committed[1] != branch.first_state:
                raise RecoveryError(f"the ancestor's state gives the first state {self._committed[1]}, and the branch's genesis "
                                    f"names {branch.first_state} (ADR 0017 §3.2 item 10)")
        self._pending: tuple[Block, list[Result], str, int] | None = None
        # State sync (Amendment 18): the snapshots this node offers, and the one being restored.
        self.snapshots = snapshots
        self._restoring: _Restoring | None = None
        # The genesis's environment, if this process has to keep to one (ADR 0007 §11.5 item 3); and why it can't run
        # the next block, if it can't (ADR 0016 §3.3 item 20): then it does nothing more.
        self.environment: dict[str, Any] | None = None
        self.needs: str | None = None
        self._version_warned: str | None = None  # the change that this process has warned of

    # -- Info, Query, InitChain, CheckTx -------------------------------------------
    def info(self) -> tuple[int, str]:
        """The last committed height and app hash (§10.4 item 3). Never the draft."""
        height, app_hash, _ = self._committed
        return height, app_hash

    @property
    def last_block_hash(self) -> str:
        return self._committed[2]

    def query(self, fn: Callable[[StateMachine], Any]) -> Any:
        """Run a read-only query on committed state. It waits for a block being executed."""
        with self.lock:
            self._running()
            return fn(self.machine)

    @property
    def next_version(self) -> int:
        """The version of the rules that the next block is under (ADR 0016 §3.3)."""
        with self.lock:
            return self.machine.version_next(self.machine.state.height + 1)["number"]

    def look_ahead(self, replaying: bool = False) -> None:
        """Find out whether this process can run the next block. ``replaying``: a block that was judged before, in the
        environment of its time, is only compared with what was recorded."""
        height = self._committed[0] + 1
        self.needs = versions.unfit(self.machine.version_next(height), height, None if replaying else self.environment)
        if not replaying and self.needs is None:
            self._warn_version()

    def _warn_version(self) -> None:
        """Log once, as soon as a new version is accepted, that this process won't be able to run it (ADR 0016 §13)."""
        accepted = self.machine.version_accepted()
        if accepted is None or accepted[0] == self._version_warned:
            return
        self._version_warned, version, height = accepted
        if reason := versions.unfit(version, max(height, self._committed[0] + 1), self.environment):
            VERSION_LOG.warning("a new version of the software is accepted (change %s), and this node can't run it yet. As it is "
                                "now: %s", accepted[0], reason)

    def init_chain(self, chain_id: str) -> str:
        if chain_id != self.network_id:
            raise RecoveryError(f"genesis is for chain {chain_id!r}, not {self.network_id!r}")
        return self.info()[1]

    def check_tx(self, tx: str) -> Result:
        """Structure, then validity against committed state as the first operation of the next block."""
        with self.lock:
            self._running()
            try:
                op = decode_operation(tx, self.network_id)
                self._check_size(tx, op)
            except StructureError as e:
                return Result(CODE_REJECTED, str(e))
            keep = len(tx.encode("utf-8")) <= CACHE_MAX_OPERATION_BYTES
            return self._guarded(lambda: self.machine.check(op["operation"], op["payload"], keep=keep))

    def role_key(self, tx: str) -> bytes | None:
        """The key of the open role a deadline-sensitive operation is for, in committed state."""
        with self.lock:
            self._running()
            try:
                op = decode_operation(tx, self.network_id)
            except StructureError:
                return None
            role = self.machine.role_of(op["operation"], op["payload"])
            return None if role is None else role[0]

    def _check_size(self, tx: str, op: dict[str, Any]) -> None:
        if deadline_sensitive(op["operation"], op["payload"]) and \
                len(tx.encode("utf-8")) > self.params.max_deadline_operation_bytes:
            raise StructureError(f"a deadline-sensitive operation is at most {self.params.max_deadline_operation_bytes}"
                                 " bytes (ADR 0007 §10.6.3 item 1)")

    # -- vote extensions (§10.6.3 item 2, Amendment 3 item 1) ----------------------------
    def extensions_at(self, height: int) -> bool:
        """Does the block at ``height`` carry inclusion reports? Not at the first height: there is
        no extended commit before it (§10.6.6, Details). After a recovery, the first block carries
        the recovery certificate in their place (Amendment 5)."""
        return self.params.vote_extensions and height >= self.genesis.start + 2

    def extend_vote(self, block_hash: str, txs: list[str]) -> bytes:
        """The extension for a precommit on ``block_hash``: every reportable operation held, one per
        role, the lowest op_id that passes CheckTx against committed state, ordered by the role's
        deadline and then its key."""
        with self.lock:
            self._running()
            by_role: dict[bytes, list[tuple[str, dict[str, Any]]]] = {}
            deadlines: dict[bytes, int] = {}
            for tx in txs:
                try:
                    op = decode_operation(tx, self.network_id)
                    self._check_size(tx, op)
                except StructureError:
                    continue
                role = self.machine.role_of(op["operation"], op["payload"])
                if role is not None:
                    by_role.setdefault(role[0], []).append((op["op_id"], op))
                    deadlines[role[0]] = role[1]
            entries = []
            for key, ops in by_role.items():
                for op_id, op in sorted(ops, key=lambda item: item[0]):
                    if self.machine.check(op["operation"], op["payload"], keep=False).applied:
                        entries.append((deadlines[key], key, op_id))
                        break
            entries.sort()
            return encode_extension(block_hash, [(key, op_id) for _, key, op_id in entries[:self.params.g_max]])

    def verify_vote_extension(self, extension: bytes, block_hash: str) -> bool:
        """Well formed, and names the block it is a precommit for (Amendment 3 item 1)."""
        try:
            named, _ = decode_extension(extension, self.params)
        except ReportsError:
            return False
        return named == block_hash

    def validator_updates(self) -> list[tuple[bytes, int]]:
        """The validator updates of the block just finalized, for consensus: each (key, new power),
        in effect two heights later (Amendment 17, §34.3 item 7)."""
        with self.lock:
            return list(self.machine.validator_updates)

    def validator_set(self, height: int) -> ValidatorSet:
        """The validators at ``height`` (Amendment 17): from the state when the genesis names their
        operators, else the genesis's, fixed."""
        if self.machine.state.validators:
            return self.machine.validator_set(height)
        return ValidatorSet(self.genesis.validators)

    def forced(self, payload: Any, height: int, commit_round: int) -> list[tuple[int, bytes, str]]:
        """The operations the reports force into the block at ``height``, in their order (§10.6.3
        items 3 and 12): (deadline, role key, op_id). Raises ``ReportsError`` if the reports fail
        §10.6.6. Reads committed state, which must be at ``height - 1``."""
        rec = next((r for r in self.genesis.recoveries if r.height + 1 == height), None)
        if rec is not None:
            # The first block after a recovery forces from the certificate, never from nothing
            # (Amendment 5, §16.2 item 5), checked against the configuration it was signed for.
            vset = self.validator_set(rec.height)  # the set at the stop point (Amendment 17, §34.3 item 7)
            votes = verify_certificate(self.genesis.restart(rec.number), payload, block_hash=self.last_block_hash,
                                       app_hash=self.info()[1], validators=vset)
        elif is_certificate(payload):
            raise ReportsError("a recovery certificate is carried only by the first block after its recovery")
        else:
            vset = self.validator_set(height - 1)  # the set that signed them (Amendment 17, §34.3 item 7)
            votes = verify_reports(self.genesis, payload, height=height - 1, commit_round=commit_round,
                                   block_hash=self.last_block_hash, validators=vset)
        roles = self.machine.roles_with_deadline(height)
        chosen = candidates(votes, vset.total_power)
        return sorted((roles[key], key, op_id) for key, op_id in chosen.items() if key in roles)

    def forcing_error(self, block: Block, ops: list[dict[str, Any]]) -> str | None:
        """Why the block breaks the rules of forced inclusion, or None (§10.6.3 items 3, 4 and 12).
        Reads the proposal and committed state only."""
        reports = [i for i, op in enumerate(ops) if op["operation"] == INCLUSION_REPORTS]
        if not self.extensions_at(block.height):
            return "inclusion reports in a block that carries none" if reports else None
        if reports != [0]:
            return "the block does not start with its inclusion reports, or has more than one"
        try:
            forced = self.forced(ops[0]["payload"], block.height, block.last_commit_round)
        except ReportsError as e:
            return f"inclusion reports refused: {e}"
        for position, (_, key, op_id) in enumerate(forced, start=1):
            if position >= len(ops) or ops[position]["op_id"] != op_id:
                return f"forced operation {op_id} is not at position {position} (ADR 0007 §10.6.3 item 12)"
            role = self.machine.role_of(ops[position]["operation"], ops[position]["payload"])
            if role is None or role[0] != key:
                return f"forced operation {op_id} is not for the role it was forced under"
        return None

    # -- proposals ------------------------------------------------------------------
    def prepare_proposal(self, txs: list[str], height: int, max_bytes: int | None = None, *,
                         reports: dict[str, Any] | None = None) -> list[str]:
        """The proposer's block. Changes no state.

        With vote extensions, ``reports`` is the ``inclusionReports`` payload for the last commit: the
        block starts with it, then the operations it forces, in their order (§10.6.3 item 12), taken
        from ``txs``. Then the rest of ``txs`` in arrival order, within the size limit. With one
        validator there are no reports (§10.8 item 6.7)."""
        with self.lock:
            self._running()
            limit = self.params.max_block_bytes if max_bytes is None else max_bytes
            chosen, first = [], set()
            if reports is not None and self.extensions_at(height):
                chosen.append(encode_operation(self.network_id, INCLUSION_REPORTS, reports))
                try:
                    forced = [op_id for _, _, op_id in self.forced(reports, height, reports.get("round", 0))]
                except ReportsError:
                    forced = []
                by_id = {}
                for tx in txs:
                    try:
                        by_id.setdefault(decode_operation(tx, self.network_id)["op_id"], tx)
                    except StructureError:
                        continue
                for op_id in forced:  # one it does not hold is left out, and the proposal fails
                    if op_id in by_id:
                        chosen.append(by_id[op_id])
                        first.add(by_id[op_id])
            size = sum(len(tx.encode("utf-8")) for tx in chosen)
            # At most the cap's number of rounds, the forced ones counted, so an honest proposer never
            # has a round refused at the cap (ADR 0009 §11.4 item 4).
            rounds_left = self.machine.params_next(height).max_beacon_rounds_per_block - sum(1 for tx in chosen if self._is_round(tx))
            if self.beacon_relay is not None and self.machine.beacon is not None:
                for tx in self.beacon_relay.operations(self.network_id, self.machine.state, max(rounds_left, 0)):
                    n = len(tx.encode("utf-8"))
                    if tx in first or size + n > limit:
                        continue
                    chosen.append(tx)
                    first.add(tx)
                    size += n
                    rounds_left -= 1
            for tx in txs:
                if tx in first:
                    continue
                if self.machine.beacon is not None and self._is_round(tx):
                    if rounds_left <= 0:
                        continue
                    rounds_left -= 1
                n = len(tx.encode("utf-8"))
                if size + n > limit:
                    break
                chosen.append(tx)
                size += n
            return chosen

    def _is_round(self, tx: str) -> bool:
        if '"beaconRound"' not in tx:  # a cheap test first: most operations are not rounds
            return False
        try:
            return decode_operation(tx, self.network_id)["operation"] == "beaconRound"
        except StructureError:
            return False

    def start_beacon_relay(self, source: Callable[[int], str | None], interval: float = 1.0) -> RoundRelay | None:
        """Relay the rounds this network waits on from ``source`` (ADR 0009 §3 item 5): fetched in the
        background, added by this validator's proposals. None on a network that names no drand chain."""
        if self.machine.beacon is None:
            return None

        relay = RoundRelay(self.machine.beacon, source)

        def pending() -> list[int]:  # the lowest 2C, without sorting the backlog (§11.11 item 4)
            with self.lock:  # C as it is now: a vote can change it (ADR 0016)
                relay.max_fetch = relay.max_held = 2 * self.machine.params.max_beacon_rounds_per_block
                return lowest_relayable(self.machine, relay.max_fetch)

        self.beacon_relay = relay
        self.beacon_relay.start(pending, interval)
        return self.beacon_relay

    def process_proposal(self, block: Block) -> bool:
        """Accept or reject a proposal (§10.3 item 3): its structure, then, with vote extensions, its
        inclusion reports and forced operations (§10.6.3 item 4). Changes no state."""
        return self.proposal_error(block) is None

    def proposal_error(self, block: Block) -> str | None:
        """Why :meth:`process_proposal` rejects ``block``, or None if it accepts it."""
        with self.lock:
            self._running()
            mismatch = self.parent_mismatch(block)
            if mismatch is not None:
                return mismatch
            if (block.time_ms is None) != (self.genesis.beacon is None):
                return ("a drand network's blocks carry their time, and a stand-in network's do not "
                        "(ADR 0009 §3 item 2)")
            size, ops = 0, []
            for tx in block.txs:
                try:
                    op = decode_operation(tx, self.network_id)
                    self._check_size(tx, op)
                except StructureError as e:
                    return f"malformed operation: {e}"
                ops.append(op)
                size += len(tx.encode("utf-8"))
            if size > self.params.max_block_bytes:
                return f"the block's operations take {size} bytes, above {self.params.max_block_bytes}"
            return self.forcing_error(block, ops)

    def parent_mismatch(self, block: Block) -> str | None:
        """Why ``block`` does not extend the committed chain, or None if it does: its chain id,
        its height, and the block hash and app hash it names as its parent."""
        height, app_hash, block_hash = self._committed
        for name, have, want in (("chain id", block.chain_id, self.network_id),
                                 ("height", block.height, height + 1),
                                 ("last block hash", block.last_block_hash, block_hash),
                                 ("last app hash", block.last_app_hash, app_hash)):
            if have != want:
                return f"block {block.height} has {name} {have!r}, not {want!r}"
        return None

    # -- FinalizeBlock and Commit ------------------------------------------------------
    def finalize_block(self, block: Block) -> tuple[list[Result], str]:
        """Apply the decided block's operations, in order, to the block draft (§10.3 item 5)."""
        with self.lock:
            self._running()
            if self._pending is not None:
                raise RuntimeError("FinalizeBlock twice without Commit")
            ctx = BlockContext(height=block.height, network_id=self.network_id, block_hash=block.hash,
                               last_commit_round=block.last_commit_round, misbehaviour=block.misbehaviour,
                               signers=block.signers, time_ms=block.time_ms)
            first_entry = len(self.machine.entries)

            def run() -> tuple[list[Result], str]:
                # A decided block that does not extend the committed chain is corruption or a bug,
                # never a rejection: the node stops (§10.5).
                mismatch = self.parent_mismatch(block)
                if mismatch is not None:
                    raise RuntimeError(f"FinalizeBlock: {mismatch}")
                ops = [decode_operation(tx, self.network_id) for tx in block.txs]
                # The reports are checked again, against committed state, before the block opens
                # (§10.6.6 item 7). Under §5.2's assumptions this cannot fail; if it does, they are
                # rejected and force nothing, the same on every validator.
                verdict = None
                if self.extensions_at(block.height) and ops and ops[0]["operation"] == INCLUSION_REPORTS:
                    verdict = self.forcing_error(block, ops) or ""
                self.machine.begin_block(ctx, reports=verdict)
                results = []
                for position, op in enumerate(ops):
                    results.append(self.machine.apply(op["operation"], op["payload"], Context(ctx, position)))
                    self._fault("finalize")
                self.machine.end_block()
                app_hash = self.hasher.app_hash(self.machine, block.hash)
                if self._check_hash and app_hash != StateHasher.full(self.machine, block.hash):
                    raise RuntimeError(f"incremental app hash differs from the full hash at height {block.height}")
                if self._check_hash:
                    self.machine.check_indexes()
                return results, app_hash

            results, app_hash = self._stop_on_error(run)
            self._pending = (block, results, app_hash, first_entry)
            return results, app_hash

    def commit(self) -> None:
        """Write the block, its results and the app hash in one transaction, then make it committed."""
        with self.lock:
            self._running()
            if self._pending is None:
                raise RuntimeError("Commit without FinalizeBlock")
            block, results, app_hash, first_entry = self._pending
            record = {**block.to_dict(), "results": [[r.code, r.log] for r in results], "app_hash": app_hash}

            def run() -> None:
                self.store.append([record], during=lambda: self._fault("commit_write"))
                self._committed = (block.height, app_hash, block.hash)
                self._pending = None
                self._fault("committed")
                self._append_view(self.machine.entries[first_entry:])

            self._stop_on_error(run)
            self.look_ahead()
            self._warn_backlog()
            if self.snapshots is not None and self.snapshots.due(block.height):
                self.take_snapshot()

    def _warn_backlog(self) -> None:
        """Log once when the waiting rounds pass this node's own threshold, and once when they fall
        back to it (ADR 0009 §11.4 item 7). Not part of consensus."""
        if self.machine.beacon is None:
            return
        waiting = len(self.machine.waiting_rounds())
        over = waiting > self.backlog_warn
        if over != self._backlog_over:
            self._backlog_over = over
            BACKLOG_LOG.warning("drand backlog: %d rounds wait to be recorded, %s this node's threshold of %d "
                                "(%s; ADR 0009 §11.4 item 7)", waiting, "above" if over else "back within",
                                self.backlog_warn, BACKLOG_WARN_ENV)

    # -- state sync (Amendment 18, §35.3) -------------------------------------------------
    @property
    def chain_genesis_hash(self) -> str:
        """The hash of the chain's own genesis, without recoveries: a snapshot names it."""
        return genesis_hash(self.genesis.restart(0))

    def take_snapshot(self) -> tuple[dict[str, Any], list[bytes]] | None:
        """Write a snapshot of the committed state (§35.3 item 1). A state that does not fit the
        format's limits is not offered; the node goes on."""
        with self.lock:
            height, _, block_hash = self._committed
            try:
                meta, chunks = make_snapshot(self.machine.state, chain_id=self.network_id,
                                             genesis_hash=self.chain_genesis_hash, height=height,
                                             block_hash=block_hash)
            except SnapshotError:
                return None
            if self.snapshots is not None:
                self.snapshots.save(height, encode_metadata(meta), chunks)
            return meta, chunks

    def offer_snapshot(self, metadata: bytes, height: int, app_hash: str, chunks: int | None = None) -> str | None:
        """Accept a snapshot to restore, or say why not (§35.3 item 3): only into an empty node,
        and only one whose metadata seals to ``app_hash``, the app hash the light client verified.
        ``chunks``, the chunk count the snapshot was offered with, must be the metadata's."""
        with self.lock:
            self._not_stopped()
            self._restoring = None
            start = self.genesis.start
            if self._committed[0] > start or self.store.last_height() > start or self.store.base() is not None:
                return "the node already holds state"
            if height <= start:
                return f"a snapshot is of a height of {start + 1} or more"
            try:
                meta = parse_metadata(metadata, chain_id=self.network_id, genesis_hash=self.chain_genesis_hash,
                                      height=height)
            except SnapshotError as e:
                return str(e)
            if chunks is not None and chunks != sum(meta["chunks"]):
                return f"the snapshot was offered with {chunks} chunks, its metadata lists {sum(meta['chunks'])}"
            sealed = StateHasher.seal(meta["chain_head"], tree_root(meta["l1"]), meta["scalars"], meta["block_hash"])
            if sealed != app_hash:
                return "the snapshot does not seal to the trusted app hash"
            self._restoring = _Restoring(metadata, meta, Restorer(meta), [], {}, app_hash)
            return None

    def apply_snapshot_chunk(self, index: int, chunk: bytes, sender: str = "") -> tuple[str, list[int], list[str]]:
        """Check one chunk (§35.3 item 4). Returns ``("accept", [], [])``; ``("retry", chunks to
        fetch again, senders to reject)`` when a subtree is wrong; or ``("reject", [], [])`` when
        the whole snapshot must be dropped. The last chunk restores the state (item 6)."""
        with self.lock:
            self._not_stopped()
            r = self._restoring
            if r is None:
                return "reject", [], []
            r.senders[index] = sender
            try:
                r.restorer.apply(index, chunk)
            except ChunkError as e:
                again = r.restorer.subtree_chunks(e.subtree)
                del r.chunks[again[0]:]
                bad = sorted({r.senders.get(i, "") for i in again} - {""})
                return "retry", again, bad
            except SnapshotError:
                self._restoring = None
                return "reject", [], []
            r.chunks.append(chunk)
            if not r.restorer.done:
                return "accept", [], []
            self._restoring = None
            try:
                self._install(r.meta, r.restorer.leaves)
            except SnapshotError:
                return "reject", [], []
            self.store.set_base(r.raw, r.chunks, r.trusted)
            self.look_ahead()
            return "accept", [], []

    def _install(self, meta: dict[str, Any], leaves: list[tuple[str, Any, Any]]) -> None:
        """Build the state machine on a restored state, and check it whole: its full app hash must
        be the one its metadata seals to, and its indexes must hold."""
        state = restore_state(leaves, meta["scalars"])
        machine = machine_of(self.genesis)
        try:
            machine.restore(state)
        except (KeyError, ValueError, TypeError, StopIteration, IndexError) as e:
            raise SnapshotError(f"the restored state holds no rules to work with: {e!r}") from None
        hasher = StateHasher()
        app_hash = hasher.app_hash(machine, meta["block_hash"])
        want = StateHasher.seal(meta["chain_head"], tree_root(meta["l1"]), meta["scalars"], meta["block_hash"])
        if app_hash != want or StateHasher.full(machine, meta["block_hash"]) != want:
            raise SnapshotError("the restored state does not have the snapshot's app hash")
        # The state is the chain's, so another snapshot wouldn't help: this node needs another release.
        if reason := versions.unfit(machine.version_now(), state.height):
            raise versions.UnknownVersion(reason)
        try:
            machine.check_indexes()
        except Exception as e:  # noqa: BLE001 (any failed check refuses the snapshot)
            raise SnapshotError(f"the restored state fails its checks: {e}") from None
        self.machine, self.hasher, self.stateless = machine, hasher, False
        self._committed = (meta["height"], app_hash, meta["block_hash"])

    def _load_base(self) -> None:
        base = self.store.base()
        if base is None:
            if self.store.trusted() is not None:
                raise RecoveryError("the store keeps a trusted app hash but its base snapshot is missing")
            return
        raw, chunks = base
        try:
            trusted = self.store.trusted()
            if trusted is None:
                raise SnapshotError("the store keeps no trusted app hash for it")
            if trusted[0] != self.store.base_height:
                raise SnapshotError(f"its trusted app hash is of height {trusted[0]}, not {self.store.base_height}")
            self._install(*open_snapshot(raw, chunks, chain_id=self.network_id, genesis_hash=self.chain_genesis_hash,
                                         height=self.store.base_height, app_hash=trusted[1]))
        except SnapshotError as e:
            raise RecoveryError(f"the store's base snapshot does not restore: {e}") from None

    # -- restart ------------------------------------------------------------------------
    def load(self, after: Callable[[int], None] | None = None) -> None:
        """Rebuild state from genesis by replaying the committed blocks (§10.4 item 6), checking each
        block's results and app hash. A store that starts from a snapshot (Amendment 18) restores
        it first, and replays the blocks after it. ``after`` is called at each height it has reached."""
        self._load_base()
        if after is not None:
            after(self.info()[0])
        for record in self.store.records():
            if self.stateless:
                raise RecoveryError(NO_ANCESTOR)
            block = Block.from_dict(record)
            if block.last_block_hash != self.last_block_hash or block.last_app_hash != self.info()[1]:
                raise RecoveryError(f"stored block {block.height} does not extend the one before it")
            results, app_hash = self.finalize_block(block)
            if [[r.code, r.log] for r in results] != record["results"]:
                raise RecoveryError(f"block {block.height} replays to different results than were recorded")
            if app_hash != record["app_hash"]:
                raise RecoveryError(f"block {block.height} replays to a different app hash than was recorded")
            self._committed = (block.height, app_hash, block.hash)
            self._pending = None
            self.look_ahead(replaying=True)
            if after is not None:
                after(block.height)
        self.look_ahead()

    def sync_view(self) -> None:
        """The Phase 1 log is derived from the blocks (§3.5). A log that is behind them (the process
        stopped while writing it) is completed; one that differs from them is refused."""
        if self.view_path is None:
            return
        derived = [_view_line(e) for e in self.machine.entries]
        if not self.view_path.exists():
            if derived:
                self._write_view(derived)
            return
        text = self.view_path.read_text(encoding="utf-8")
        lines = text.split("\n")
        complete, torn = lines[:-1], lines[-1]  # a last line without its newline is a torn write
        for line in complete:
            if line.strip():
                check_entry_hash(json.loads(line))
        complete = [line for line in complete if line.strip()]
        if complete != derived[:len(complete)]:
            raise RegistryError(f"{self.view_path.name} does not match the committed blocks")
        if len(complete) != len(derived) or torn:
            self._write_view(derived)

    def _write_view(self, lines: list[str]) -> None:
        assert self.view_path is not None
        tmp = self.view_path.with_suffix(self.view_path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            f.write("".join(line + "\n" for line in lines))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.view_path)

    def _append_view(self, entries: list[dict[str, Any]]) -> None:
        if self.view_path is None or not entries:
            return
        self.view_path.parent.mkdir(parents=True, exist_ok=True)
        with self.view_path.open("a", encoding="utf-8") as f:
            f.write("".join(_view_line(e) + "\n" for e in entries))

    # -- failure ----------------------------------------------------------------------
    def _fault(self, point: str) -> None:
        if self.fault is not None:
            self.fault(point)

    def _running(self) -> None:
        self._not_stopped()
        if self.stateless:
            raise RecoveryError(NO_ANCESTOR)
        if self.needs is not None:
            raise versions.UnknownVersion(self.needs)

    def _not_stopped(self) -> None:
        if self.stopped:
            raise NodeStopped("the node stopped after an unexpected error; restart it from disk")

    def _stop_on_error(self, fn: Callable[[], Any]) -> Any:
        """Any exception here stops the node (§10.5): a rejection never reaches this point,
        as the state machine turns it into a result."""
        try:
            return fn()
        except BaseException:
            self.stopped = True
            raise

    def _guarded(self, fn: Callable[[], Any]) -> Any:
        return self._stop_on_error(fn)


def check_entry_hash(entry: Any) -> None:
    body = entry.get("entry") if isinstance(entry, dict) else None
    if not isinstance(body, dict) or hash_value(body) != entry.get("entry_hash"):
        raise RegistryError("entry hash mismatch (log tampered or corrupt)")


def blocks_from_log(network_id: str, entries: list[dict[str, Any]]) -> list[list[str]]:
    """Read a Phase 1 log as blocks, with the ordering checks of today's ``_apply_entry`` (§3.2).

    Entries of one height are one block; a height the log skips is an empty block (an empty
    block, or one whose operations were all rejected, leaves no entry). Returns the operations
    of each block from height 1, empty blocks included."""
    blocks: list[list[str]] = []
    head = GENESIS_HASH
    for entry in entries:
        check_entry_hash(entry)
        body = entry["entry"]
        if body.get("prev_hash") != head:
            raise RegistryError("entry does not extend the current head")
        height = body.get("height")
        if not isinstance(height, int) or isinstance(height, bool) or height < max(len(blocks), 1):
            raise RegistryError("entry height is not sequential")
        if body.get("network_id") != network_id:
            raise RegistryError("entry belongs to a different network")
        if operation_id(body.get("operation"), body.get("payload")) != body.get("op_id"):
            raise RegistryError("op_id does not match payload")
        while len(blocks) < height:
            blocks.append([])
        blocks[height - 1].append(encode_operation(network_id, body["operation"], body["payload"]))
        head = entry["entry_hash"]
    return blocks


# ---------------------------------------------------------------------------
# The mempool
# ---------------------------------------------------------------------------

class Mempool:
    """Operations waiting for a block, in arrival order (§13.2 item 6).

    Its bounds, ``max_txs`` operations and ``max_bytes``, hold every operation but one kind: the
    first deadline-sensitive operation held for each open role takes **room kept for it**
    outside them (§10.8 item 6.10). So a flood of other operations, or of further operations
    for one role, cannot keep an honest checkpoint out of the mempool, and so out of the
    reports. The kept room is bounded too: open roles are at most ``G_max`` (§10.6.3 item 11),
    and a deadline-sensitive operation is at most its size limit."""

    def __init__(self, max_txs: int, max_bytes: int) -> None:
        self.max_txs, self.max_bytes = max_txs, max_bytes
        self._txs: dict[str, tuple[int, bytes | None]] = {}  # tx -> (size, role key)
        self._kept: dict[bytes, str] = {}  # role key -> the operation in its kept room
        self.count = self.bytes = 0  # within the bounds: everything outside the kept room

    def __contains__(self, tx: str) -> bool:
        return tx in self._txs

    def __len__(self) -> int:
        return len(self._txs)

    def txs(self) -> list[str]:
        return list(self._txs)

    @property
    def total_bytes(self) -> int:
        return sum(size for size, _ in self._txs.values())

    def has_room(self, size: int, key: bytes | None) -> bool:
        if key is not None and key not in self._kept:
            return True
        return self.count < self.max_txs and self.bytes + size <= self.max_bytes

    def add(self, tx: str, size: int, key: bytes | None) -> None:
        if tx in self._txs:
            return
        self._txs[tx] = (size, key)
        if key is not None and key not in self._kept:
            self._kept[key] = tx
        else:
            self.count += 1
            self.bytes += size

    def replace(self, txs: list[tuple[str, int, bytes | None]]) -> None:
        """Hold exactly ``txs`` (after a block), with their role keys in the new committed state."""
        self._txs, self._kept, self.count, self.bytes = {}, {}, 0, 0
        for tx, size, key in txs:
            self.add(tx, size, key)


def submit_to(app: Application, pool: Mempool, tx: str) -> Result:
    """CheckTx, then into the mempool. A full mempool refuses a new operation before CheckTx,
    with CODE_MEMPOOL_FULL. The caller holds the engine's lock, so the three are one step."""
    size = len(tx.encode("utf-8"))
    if tx not in pool and not pool.has_room(size, app.role_key(tx)):
        return Result(CODE_MEMPOOL_FULL, f"mempool full ({pool.count} operations, {pool.bytes} bytes); "
                                         "submit again later")
    result = app.check_tx(tx)
    if result.applied:
        pool.add(tx, size, app.role_key(tx))
    return result


def recheck(app: Application, pool: Mempool, block: Block) -> None:
    """After a block: drop what it included and what no longer passes CheckTx."""
    if app.needs is not None:
        return  # this node judges nothing more
    included = set(block.txs)
    pool.replace([(tx, len(tx.encode("utf-8")), app.role_key(tx)) for tx in pool.txs()
                  if tx not in included and app.check_tx(tx).applied])


# ---------------------------------------------------------------------------
# The engine: one validator, in process
# ---------------------------------------------------------------------------

class SingleValidatorOrderer:
    """The ordering layer of §3.2 with one validator: a mempool, the block chain and its store.

    ``path`` is the Phase 1 log; the two stores sit beside it. Without a path everything is
    kept in memory. ``fault`` is called at named points, so tests can stop the process there:
    ``decided``, ``finalize`` (after each operation of FinalizeBlock), ``finalized``,
    ``commit_write`` (inside the store's transaction), ``committed`` and ``after_commit``.
    """

    def __init__(self, network_id: str, path: Path | None = None, *, clock: bool = False,
                 fault: Callable[[str], None] | None = None, max_mempool_txs: int = MAX_MEMPOOL_TXS,
                 max_mempool_bytes: int = MAX_MEMPOOL_BYTES, genesis: Genesis | None = None,
                 time_source: Callable[[], int] | None = None) -> None:
        self.network_id, self.path, self.clock, self.fault = network_id, path, clock, fault
        self.genesis = genesis
        # On a drand network, each block's time in milliseconds (ADR 0009 §3 item 2): the engine's
        # clock, unless a test gives one. Kept increasing, as CometBFT keeps its header time.
        self.time_source = time_source or (lambda: time.time_ns() // 1_000_000)
        self._last_time_ms = 0
        self.max_mempool_txs, self.max_mempool_bytes = max_mempool_txs, max_mempool_bytes
        # One lock for the mempool and the chain: submit, block making and start-up hold it
        # throughout. It is always taken before the application's lock, which never takes it.
        self.lock = threading.RLock()
        with self.lock:
            self._start(path)

    def _start(self, path: Path | None) -> None:
        network_id, fault = self.network_id, self.fault
        engine_path = blocks_path = None
        if path is not None:
            engine_path = path.with_name(path.stem + ".engine.sqlite")
            blocks_path = path.with_name(path.stem + ".blocks.sqlite")
        legacy = path is not None and path.exists() and not blocks_path.exists() and not engine_path.exists()
        start = self.genesis.start if self.genesis is not None else 0
        self.engine = BlockStore(engine_path, network_id, "engine", start)
        self.app = Application(network_id, BlockStore(blocks_path, network_id, "application", start), path, fault,
                               genesis=self.genesis)
        self.pool = Mempool(self.max_mempool_txs, self.max_mempool_bytes)
        self.app.init_chain(network_id)
        if legacy:
            self._import()
        self._handshake()
        self.app.sync_view()

    # -- start (§10.4 items 3 and 4) -------------------------------------------------------
    def _handshake(self) -> None:
        start = self.app.genesis.start
        if self.app.info()[0] == start:
            self.app.load()
        app_height = self.app.info()[0]
        engine_height = self.engine.last_height()
        if engine_height == app_height:
            if app_height > start and Block.from_dict(self.engine.get(app_height)).hash != self.app.last_block_hash:
                raise RecoveryError(f"the application's block {app_height} is not the engine's")
            return
        if engine_height == app_height + 1:  # stopped between deciding a block and committing it
            block = Block.from_dict(self.engine.get(engine_height))
            mismatch = self.app.parent_mismatch(block)
            if mismatch is not None:
                raise RecoveryError(f"the engine's block does not extend the application's chain: {mismatch}; "
                                    "it refuses to start (ADR 0007 §10.4 item 4)")
            self._execute(block)
            return
        where = "ahead of" if app_height > engine_height else f"{engine_height - app_height} blocks behind"
        raise RecoveryError(f"the application is at height {app_height}, {where} the engine at "
                            f"{engine_height}: it refuses to start (ADR 0007 §10.4 item 4)")

    def _import(self) -> None:
        """A Phase 1 log without blocks (written before ADR 0007): each height becomes a block,
        which must apply in full. On any failure the stores are removed and the log is left as it was."""
        assert self.path is not None
        lines = [line for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]
        view, self.app.view_path = self.app.view_path, None  # the log is the input here, not the output
        try:
            for txs in blocks_from_log(self.network_id, [json.loads(line) for line in lines]):
                _, results = self._make(txs)
                refused = next((r for r in results if not r.applied), None)
                if refused is not None:
                    raise RegistryError(refused.log)
            if [_view_line(e) for e in self.app.machine.entries] != lines:
                raise RegistryError("the Phase 1 log does not read back as written")
        except BaseException:
            for store in (self.engine, self.app.store):
                if store.path is not None:
                    store.path.unlink(missing_ok=True)
            raise
        finally:
            self.app.view_path = view

    # -- clients (§3.3) ------------------------------------------------------------------
    def submit(self, tx: str) -> Result:
        """CheckTx, then into the mempool. A rejected operation is not kept (no block is made).
        A full mempool refuses a new operation before CheckTx, with CODE_MEMPOOL_FULL. The room
        check, CheckTx and the append are one step under the orderer's lock."""
        with self.lock:
            return submit_to(self.app, self.pool, tx)

    @property
    def mempool(self) -> list[str]:
        with self.lock:
            return self.pool.txs()

    def mempool_bytes(self) -> int:
        with self.lock:
            return self.pool.total_bytes

    def execute(self, tx: str) -> Result:
        """Submit an operation and wait for the block that holds it: its result in that block.
        One hold of the lock, so no other caller makes that block in between."""
        with self.lock:
            checked = self.submit(tx)
            if not checked.applied:
                return checked
            while True:  # blocks take the mempool in arrival order, so this ends
                block, results = self.make_block()
                if tx in block.txs:
                    return results[block.txs.index(tx)]

    def make_block(self) -> tuple[Block, list[Result]]:
        """Make the next block from the mempool and run it to Commit, then recheck the mempool."""
        with self.lock:
            txs = self.app.prepare_proposal(self.pool.txs(), self.app.info()[0] + 1)
            block, results = self._make(txs)
            recheck(self.app, self.pool, block)
            return block, results

    def advance(self, blocks: int = 1) -> None:
        """Let time pass: clock mode only (§4 item 3, §11.6 item 2)."""
        if not self.clock:
            raise RuntimeError("replay mode makes no empty blocks: the runner advances heights with beacon rounds")
        for _ in range(blocks):
            self.make_block()

    def _make(self, txs: list[str]) -> tuple[Block, list[Result]]:
        with self.lock:
            return self._make_locked(txs)

    def _make_locked(self, txs: list[str]) -> tuple[Block, list[Result]]:
        height, app_hash = self.app.info()
        time_ms = None
        if self.genesis is not None and self.genesis.beacon is not None:
            time_ms = self._last_time_ms = max(self.time_source(), self._last_time_ms + 1)
        block = Block(chain_id=self.network_id, height=height + 1, last_block_hash=self.app.last_block_hash,
                      last_app_hash=app_hash, last_commit_round=0, txs=tuple(txs), time_ms=time_ms)
        if not self.app.process_proposal(block):
            raise RuntimeError(f"the validator rejected its own proposal at height {block.height}")
        self.engine.append([block.to_dict()])  # decided: one validator's vote is all the votes
        self._fault("decided")
        return block, self._execute(block)

    def _execute(self, block: Block) -> list[Result]:
        with self.app.lock:  # FinalizeBlock to Commit: queries wait, and then see committed state
            results, _ = self.app.finalize_block(block)
            self._fault("finalized")
            self.app.commit()
        self._fault("after_commit")
        return results

    def _fault(self, point: str) -> None:
        if self.fault is not None:
            self.fault(point)


__all__ = [
    "APP_VERSION", "CODE_APPLIED", "CODE_AT_CAP", "CODE_DUPLICATE", "CODE_MEMPOOL_FULL", "CODE_REJECTED", "DUPLICATE_MESSAGE", "MAX_BLOCK_BYTES",
    "MAX_OPERATION_BYTES", "Application", "Block", "BlockStore", "Mempool", "NodeStopped", "RecoveryError",
    "SingleValidatorOrderer", "StateHasher", "StructureError", "blocks_from_log", "decode_operation",
    "encode_operation", "recheck", "submit_to",
]

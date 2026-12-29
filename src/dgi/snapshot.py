"""State sync (ADR 0007 Amendment 18, §35.3): snapshots of the state tree, cut by its level-one
subtrees, checked against the app hash as they arrive, and restored to a registry state.

A snapshot at height H is the state after block H. Its **metadata** names the format, the chain,
its genesis, the height, the hash of block H, the chain head, the scalar fields, the 256 level-one
digests of the tree and the number of chunks each level-one subtree takes. It seals to the app hash
of block H (:meth:`dgi.orderer.StateHasher.seal`), which the header of block H + 1 carries, so a
node can check it against a header its light client verified before it accepts a single chunk.

**Chunk** j of subtree i holds leaves of subtree i (``[path, key, value]``), sorted by leaf id, as
canonical JSON. A subtree is one chunk unless it is larger than :data:`CHUNK_BYTES`; it is then cut
at bucket boundaries. A subtree with no leaves still takes one chunk, ``[]``. When the last chunk of
a subtree arrives, its level-one digest is recomputed from its leaves and compared with the
metadata's, so a wrong leaf is found at its own subtree.

Restoring (:func:`restore_state`) is the inverse of ``RegistryState.leaves``: each value is decoded
to the type its field declares (a set as a set, a dataclass as a dataclass), so the restored state
is the state, not only a state with the same hash.
"""

from __future__ import annotations

import hashlib
import sqlite3
import types
import typing
from dataclasses import dataclass, fields, is_dataclass
from pathlib import Path
from typing import Any, Union

from dgi.canonical import MAX_NESTING, parse_json
from dgi.registry import COLLECTIONS, RegistryState
from dgi.statetree import (
    _EMPTY,
    _EMPTY_L1,
    FANOUT,
    _bucket,
    _bucket_digest,
    canonical,
    leaf_id,
    value_digest,
)

FORMAT = 1
CHUNK_BYTES = 8_000_000  # a subtree above this is cut into several chunks (§35.3 item 2)
# Refused before they are parsed (§35.3 item 3, §35.5 item 2). CometBFT v0.40.1 carries a chunk in a
# message of at most 16 MB and the metadata in one of at most 4 MB.
MAX_CHUNK_BYTES = 15_000_000
MAX_METADATA_BYTES = 1_000_000
MAX_CHUNKS_PER_SUBTREE = 64
# A leaf holds parts of operations a few levels down in the state's own records (§43 item 3).
MAX_SNAPSHOT_NESTING = 2 * MAX_NESTING

_SCALARS = tuple(f.name for f in fields(RegistryState) if f.name not in COLLECTIONS)
_HINTS = typing.get_type_hints(RegistryState)


class SnapshotError(Exception):
    """A snapshot or chunk that is malformed, or does not match what it must."""


class ChunkError(SnapshotError):
    """A chunk that is wrong: fetch its subtree again, from another peer (§35.3 item 4)."""

    def __init__(self, message: str, subtree: int) -> None:
        super().__init__(message)
        self.subtree = subtree


# ---------------------------------------------------------------------------
# Making a snapshot
# ---------------------------------------------------------------------------

def _subtrees(state: RegistryState) -> list[dict[int, list[tuple[bytes, list[Any]]]]]:
    """For each level-one subtree, its buckets' leaves: bucket -> [(leaf id, [path, key, value])]."""
    subtrees: list[dict[int, list[tuple[bytes, list[Any]]]]] = [{} for _ in range(FANOUT)]
    for path, key, value in state.leaves():
        lid = leaf_id(path, key)
        b = _bucket(lid)
        subtrees[b >> 8].setdefault(b, []).append((lid, [path, key, value]))
    return subtrees


def _l1_of(buckets: dict[int, dict[bytes, bytes]], i: int) -> bytes:
    if not buckets:
        return _EMPTY_L1
    digests = [buckets.get(b) for b in range(i * FANOUT, (i + 1) * FANOUT)]
    return hashlib.sha256(b"".join(_bucket_digest(d) if d else _EMPTY for d in digests)).digest()


def make_snapshot(state: RegistryState, *, chain_id: str, genesis_hash: str, height: int,
                  block_hash: str) -> tuple[dict[str, Any], list[bytes]]:
    """The metadata and chunks of the snapshot of ``state``, the state after block ``height``."""
    l1: list[str] = []
    counts: list[int] = []
    chunks: list[bytes] = []
    for i, buckets in enumerate(_subtrees(state)):
        entries: dict[int, dict[bytes, bytes]] = {}
        parts: list[bytes] = []
        current: list[bytes] = []
        size = 0
        for b in sorted(buckets):
            leaves = sorted(buckets[b], key=lambda t: t[0])
            entries[b] = {lid: lid + value_digest(leaf[2]) for lid, leaf in leaves}
            encoded = [canonical(leaf) for _, leaf in leaves]
            bucket_size = sum(len(e) + 1 for e in encoded)
            if current and size + bucket_size > CHUNK_BYTES:
                parts.append(b"[" + b",".join(current) + b"]")
                current, size = [], 0
            current.extend(encoded)
            size += bucket_size
        parts.append(b"[" + b",".join(current) + b"]")
        if len(parts) > MAX_CHUNKS_PER_SUBTREE or any(len(p) > MAX_CHUNK_BYTES for p in parts):
            raise SnapshotError(f"subtree {i} does not fit in {MAX_CHUNKS_PER_SUBTREE} chunks of "
                                f"{MAX_CHUNK_BYTES} bytes")
        l1.append(_l1_of(entries, i).hex())
        counts.append(len(parts))
        chunks.extend(parts)
    metadata = {"format": FORMAT, "chain_id": chain_id, "genesis_hash": genesis_hash, "height": height,
                "block_hash": block_hash, "chain_head": state.head_hash, "scalars": state.scalars(),
                "l1": l1, "chunks": counts}
    return metadata, chunks


@dataclass(frozen=True)
class Snapshot:
    """A snapshot as a file: its metadata and its chunks, a line each (canonical JSON has no line breaks)."""

    metadata: bytes
    chunks: tuple[bytes, ...]

    def save(self, path: Path) -> None:
        path.write_bytes(b"\n".join((self.metadata, *self.chunks)) + b"\n")

    @staticmethod
    def load(path: Path) -> Snapshot:
        metadata, *chunks = path.read_bytes().removesuffix(b"\n").split(b"\n")
        return Snapshot(metadata, tuple(chunks))


def encode_metadata(metadata: dict[str, Any]) -> bytes:
    return canonical(metadata)


def snapshot_hash(metadata_bytes: bytes) -> bytes:
    """The snapshot's hash, which CometBFT compares between peers: the hash of its metadata."""
    return hashlib.sha256(metadata_bytes).digest()


def tree_root(l1_hex: list[str]) -> str:
    return "sha256:" + hashlib.sha256(b"".join(bytes.fromhex(d) for d in l1_hex)).hexdigest()


# ---------------------------------------------------------------------------
# Checking the metadata (OfferSnapshot)
# ---------------------------------------------------------------------------

def _is_hex32(x: Any) -> bool:
    if not isinstance(x, str) or len(x) != 64:
        return False
    try:
        bytes.fromhex(x)
    except ValueError:
        return False
    return True


def parse_metadata(raw: bytes, *, chain_id: str, genesis_hash: str, height: int) -> dict[str, Any]:
    """The metadata, if well formed and for this chain, genesis and height; else SnapshotError.
    Whether it seals to the trusted app hash is checked by the caller (it needs the hasher)."""
    if len(raw) > MAX_METADATA_BYTES:
        raise SnapshotError(f"metadata of {len(raw)} bytes exceeds {MAX_METADATA_BYTES}")
    try:
        meta = parse_json(raw.decode("utf-8"), MAX_SNAPSHOT_NESTING)
    except (UnicodeDecodeError, ValueError) as e:
        raise SnapshotError(f"metadata is not JSON: {e}") from None
    if not isinstance(meta, dict) or canonical(meta) != raw:
        raise SnapshotError("metadata is not canonical JSON of an object")
    want = {"format", "chain_id", "genesis_hash", "height", "block_hash", "chain_head", "scalars", "l1", "chunks"}
    if set(meta) != want:
        raise SnapshotError(f"metadata has fields {sorted(meta)}, not {sorted(want)}")
    if meta["format"] != FORMAT:
        raise SnapshotError(f"format {meta['format']!r}, not {FORMAT}")
    if meta["chain_id"] != chain_id:
        raise SnapshotError(f"snapshot of chain {meta['chain_id']!r}, not {chain_id!r}")
    if meta["genesis_hash"] != genesis_hash:
        raise SnapshotError("snapshot of another genesis")
    if meta["height"] != height:
        raise SnapshotError(f"metadata names height {meta['height']!r}, not {height}")
    l1, counts, scalars = meta["l1"], meta["chunks"], meta["scalars"]
    if not (isinstance(l1, list) and len(l1) == FANOUT and all(_is_hex32(d) for d in l1)):
        raise SnapshotError("metadata must list 256 level-one digests")
    if not (isinstance(counts, list) and len(counts) == FANOUT
            and all(type(c) is int and 1 <= c <= MAX_CHUNKS_PER_SUBTREE for c in counts)):
        raise SnapshotError(f"metadata must give each subtree 1 to {MAX_CHUNKS_PER_SUBTREE} chunks")
    if not isinstance(scalars, dict) or set(scalars) != set(_SCALARS):
        raise SnapshotError("metadata's scalar fields are not the state's")
    for name in ("block_hash", "chain_head"):
        if not isinstance(meta[name], str):
            raise SnapshotError(f"metadata's {name} is not a string")
    return meta


# ---------------------------------------------------------------------------
# Checking chunks (ApplySnapshotChunk)
# ---------------------------------------------------------------------------

def _path_ok(path: Any) -> bool:
    if not isinstance(path, str):
        return False
    if path.startswith("records/"):
        return len(path) > len("records/")
    return path in COLLECTIONS


class Restorer:
    """Checks a snapshot's chunks, in order, against its metadata, and collects their leaves."""

    def __init__(self, meta: dict[str, Any]) -> None:
        self.meta = meta
        self.counts: list[int] = meta["chunks"]
        self.total = sum(self.counts)
        # chunk index -> (subtree, position in the subtree)
        self._where = [(i, j) for i, c in enumerate(self.counts) for j in range(c)]
        self.next = 0
        self.leaves: list[tuple[str, Any, Any]] = []
        self._subtree_leaves: list[tuple[str, Any, Any]] = []
        self._buckets: dict[int, dict[bytes, bytes]] = {}
        self._last: bytes | None = None
        self._subtree_start = 0  # the first chunk of the subtree being received

    @property
    def done(self) -> bool:
        return self.next == self.total

    def subtree_chunks(self, i: int) -> list[int]:
        start = sum(self.counts[:i])
        return list(range(start, start + self.counts[i]))

    def apply(self, index: int, raw: bytes) -> None:
        """Check chunk ``index`` (chunks arrive in order). A ChunkError names the subtree to fetch
        again; the restorer is then back at that subtree's first chunk."""
        if not 0 <= index < self.total:
            raise SnapshotError(f"chunk {index} is not one of the snapshot's {self.total}")
        if index != self.next:
            raise SnapshotError(f"chunk {index} out of order: {self.next} expected")
        i, j = self._where[index]
        try:
            self._check(i, raw)
        except ChunkError:
            self._reset_subtree()
            raise
        self.next += 1
        if j == self.counts[i] - 1:
            got = _l1_of(self._buckets, i).hex()
            if got != self.meta["l1"][i]:
                self._reset_subtree()
                raise ChunkError(f"subtree {i}'s leaves do not hash to the metadata's digest", i)
            self.leaves.extend(self._subtree_leaves)
            self._subtree_leaves, self._buckets, self._last = [], {}, None
            self._subtree_start = self.next

    def _reset_subtree(self) -> None:
        self.next = self._subtree_start
        self._subtree_leaves, self._buckets, self._last = [], {}, None

    def _check(self, i: int, raw: bytes) -> None:
        if len(raw) > MAX_CHUNK_BYTES:
            raise ChunkError(f"chunk of {len(raw)} bytes exceeds {MAX_CHUNK_BYTES}", i)
        try:
            items = parse_json(raw.decode("utf-8"), MAX_SNAPSHOT_NESTING)
        except (UnicodeDecodeError, ValueError) as e:
            raise ChunkError(f"chunk is not JSON: {e}", i) from None
        if not isinstance(items, list) or canonical(items) != raw:
            raise ChunkError("chunk is not canonical JSON of a list", i)
        for item in items:
            if not (isinstance(item, list) and len(item) == 3):
                raise ChunkError("a leaf is not [path, key, value]", i)
            path, key, value = item
            if not _path_ok(path) or not (isinstance(key, str) or type(key) is int):
                raise ChunkError(f"a leaf has a malformed path or key: {path!r}, {key!r}", i)
            lid = leaf_id(path, key)
            if lid[0] != i:
                raise ChunkError(f"leaf {path}/{key} is not in subtree {i}", i)
            if self._last is not None and lid <= self._last:
                raise ChunkError("leaves are not sorted by leaf id, or repeat", i)
            self._last = lid
            self._buckets.setdefault(_bucket(lid), {})[lid] = lid + value_digest(value)
            self._subtree_leaves.append((path, key, value))


# ---------------------------------------------------------------------------
# Restoring
# ---------------------------------------------------------------------------

def _decode(tp: Any, v: Any) -> Any:
    """``v`` (decoded JSON) as the type ``tp`` declares."""
    if tp is Any or tp is object:
        return v
    if is_dataclass(tp) and isinstance(tp, type):
        if not isinstance(v, dict):
            raise SnapshotError(f"{tp.__name__} is not an object")
        hints = typing.get_type_hints(tp)
        names = {f.name for f in fields(tp)}
        if not set(v) <= names:
            raise SnapshotError(f"{tp.__name__} has unknown fields {sorted(set(v) - names)}")
        return tp(**{k: _decode(hints[k], x) for k, x in v.items()})
    origin = typing.get_origin(tp)
    args = typing.get_args(tp)
    if origin in (Union, types.UnionType):
        if v is None and type(None) in args:
            return None
        rest = [a for a in args if a is not type(None)]
        if len(rest) == 1:
            return _decode(rest[0], v)
        return v  # e.g. bool | None, whose values JSON keeps
    if origin is list:
        if not isinstance(v, list):
            raise SnapshotError(f"{tp} is not a list")
        return [_decode(args[0], x) for x in v] if args else list(v)
    if origin in (set, frozenset):
        if not isinstance(v, list):
            raise SnapshotError(f"{tp} is not a list")
        out = {_decode(args[0], x) for x in v} if args else set(v)
        return out if origin is set else frozenset(out)
    if origin is dict:
        if not isinstance(v, dict):
            raise SnapshotError(f"{tp} is not an object")
        kt, vt = args if args else (str, Any)
        return {(int(k) if kt is int else k): _decode(vt, x) for k, x in v.items()}
    if origin is tuple:
        return tuple(v)
    return v


def restore_state(leaves: list[tuple[str, Any, Any]], scalars: dict[str, Any]) -> RegistryState:
    """The registry state whose leaves and scalar fields these are (§35.3 item 6)."""
    colls: dict[str, dict[Any, Any]] = {name: {} for name in COLLECTIONS}
    records: dict[str, dict[str, Any]] = {}
    record_kinds: set[str] = set()
    for path, key, value in leaves:
        if path == "records":
            if value is not True or not isinstance(key, str):
                raise SnapshotError("a records leaf must be a kind marked true")
            record_kinds.add(key)
        elif path.startswith("records/"):
            records.setdefault(path[len("records/"):], {})[key] = value
        else:
            vt = typing.get_args(_HINTS[path])[1]
            kt = typing.get_args(_HINTS[path])[0]
            if (kt is int) != (type(key) is int):
                raise SnapshotError(f"{path} has a key of the wrong type: {key!r}")
            colls[path][key] = _decode(vt, value)
    if set(records) - record_kinds:
        raise SnapshotError("records hold a kind without its marker")
    colls["records"] = {kind: records.get(kind, {}) for kind in sorted(record_kinds)}
    values = {name: _decode(_HINTS[name], scalars[name]) for name in _SCALARS}
    state = RegistryState(**values, **colls)
    state.changes.clear()
    return state


# ---------------------------------------------------------------------------
# The snapshots a node offers (local settings, not consensus: §35.3 item 1)
# ---------------------------------------------------------------------------

SNAPSHOT_INTERVAL = 1000
SNAPSHOT_KEEP = 2


class SnapshotStore:
    """The snapshots this node offers: one every ``interval`` heights (0: none), the last ``keep``."""

    def __init__(self, path: Path | None, interval: int = SNAPSHOT_INTERVAL, keep: int = SNAPSHOT_KEEP) -> None:
        if interval < 0 or keep < 1:
            raise ValueError("the snapshot interval is 0 or more, and at least one snapshot is kept")
        self.path, self.interval, self.keep = path, interval, keep
        self._memory: dict[int, tuple[bytes, list[bytes]]] = {}
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            with self._connect() as db:
                db.execute("CREATE TABLE IF NOT EXISTS snapshots (height INTEGER PRIMARY KEY, metadata BLOB NOT NULL)")
                db.execute("CREATE TABLE IF NOT EXISTS chunks (height INTEGER, idx INTEGER, data BLOB NOT NULL, "
                           "PRIMARY KEY (height, idx))")
            db.close()

    def _connect(self) -> sqlite3.Connection:
        assert self.path is not None
        return sqlite3.connect(self.path, isolation_level="DEFERRED")

    def due(self, height: int) -> bool:
        return self.interval > 0 and height > 0 and height % self.interval == 0

    def save(self, height: int, metadata: bytes, chunks: list[bytes]) -> None:
        """Keep this snapshot, and drop all but the last ``keep``, in one transaction."""
        if self.path is None:
            self._memory[height] = (metadata, list(chunks))
            for h in sorted(self._memory)[:-self.keep]:
                del self._memory[h]
            return
        db = self._connect()
        try:
            with db:
                db.execute("DELETE FROM chunks WHERE height = ?", (height,))
                db.execute("INSERT OR REPLACE INTO snapshots VALUES (?, ?)", (height, metadata))
                db.executemany("INSERT INTO chunks VALUES (?, ?, ?)", [(height, i, c) for i, c in enumerate(chunks)])
                old = [h for (h,) in db.execute("SELECT height FROM snapshots ORDER BY height DESC")][self.keep:]
                for h in old:
                    db.execute("DELETE FROM snapshots WHERE height = ?", (h,))
                    db.execute("DELETE FROM chunks WHERE height = ?", (h,))
        finally:
            db.close()

    def list(self) -> list[tuple[int, int, bytes]]:
        """(height, number of chunks, metadata) of each snapshot kept, the oldest first."""
        if self.path is None:
            return [(h, len(c), m) for h, (m, c) in sorted(self._memory.items())]
        db = self._connect()
        try:
            return [(h, n, bytes(m)) for h, n, m in db.execute(
                "SELECT s.height, (SELECT COUNT(*) FROM chunks c WHERE c.height = s.height), s.metadata "
                "FROM snapshots s ORDER BY s.height")]
        finally:
            db.close()

    def chunk(self, height: int, index: int) -> bytes | None:
        if self.path is None:
            snap = self._memory.get(height)
            return snap[1][index] if snap is not None and 0 <= index < len(snap[1]) else None
        db = self._connect()
        try:
            row = db.execute("SELECT data FROM chunks WHERE height = ? AND idx = ?", (height, index)).fetchone()
        finally:
            db.close()
        return bytes(row[0]) if row else None


__all__ = [
    "CHUNK_BYTES",
    "FORMAT",
    "MAX_CHUNKS_PER_SUBTREE",
    "MAX_CHUNK_BYTES",
    "MAX_METADATA_BYTES",
    "SNAPSHOT_INTERVAL",
    "SNAPSHOT_KEEP",
    "ChunkError",
    "Restorer",
    "SnapshotError",
    "SnapshotStore",
    "encode_metadata",
    "make_snapshot",
    "parse_metadata",
    "restore_state",
    "snapshot_hash",
    "tree_root",
]

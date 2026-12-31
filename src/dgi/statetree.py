"""The state commitment of ADR 0007 Amendment 11: one bucketed Merkle tree over every collection
in the registry state, kept up to date at a cost that depends on what a block changes, not on how
large the state is.

Every entry of a collection is a leaf ``(path, key, value)``: ``path`` names the collection (a
state field, or ``records/<kind>`` for the second level of the records), ``key`` is the entry's
key (a set member, a list position counted from 1, a map key). Its leaf id is
``sha256(json([path, key]))`` and its bucket is the first two bytes of the leaf id, one of
65,536. A bucket's digest is the sha256 of its entries' ``leaf id || value digest``, sorted by
leaf id; the value digest is the sha256 of the value's canonical JSON. 256 level-one nodes each
hash 256 bucket digests in order, and the root hashes the 256 level-one digests.

Change tracking: the collections are held in :class:`TrackedDict`, :class:`TrackedSet` and
:class:`TrackedList`, which write ``(path, key)`` to a shared change log on every write, and on
every read of a mutable value (which the caller may change in place). A map whose values are
changed in place without a read through the map (the four keyed maps of
``StateMachine.touched``) is created with ``track_reads=False``. :class:`StateTree` rehashes only
the buckets of logged keys and their level-one parents. :func:`full_root` computes the same root
from nothing; with ``DGI_CHECK_APP_HASH`` set, every block checks that they agree.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Iterator
from dataclasses import fields, is_dataclass
from typing import Any

BUCKET_BITS = 16
BUCKETS = 1 << BUCKET_BITS  # 65,536
FANOUT = 256  # children of a level-one node, and of the root
_EMPTY = hashlib.sha256(b"").digest()
_EMPTY_L1 = hashlib.sha256(_EMPTY * FANOUT).digest()

ChangeLog = set  # of (path, key)
# A field of a record marked with this is left out of its value while it is empty, so that a state which has
# never used it keeps its root (ADR 0012 §3.2 item 11). A restored record has it at its default.
SPARSE = "sparse"


def _extra(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: v for f in fields(value) if (v := getattr(value, f.name)) or not f.metadata.get(SPARSE)}
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    raise TypeError(f"{type(value).__name__} is not part of the registry state")


def canonical(value: Any) -> bytes:
    """Canonical JSON (sorted keys, no whitespace, UTF-8), with a dataclass written as the object
    of its fields and a set as its sorted list. The state holds only what canonical operations put
    there, so no float reaches it."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      default=_extra).encode("utf-8")


def leaf_id(path: str, key: Any) -> bytes:
    return hashlib.sha256(canonical([path, key])).digest()


def value_digest(value: Any) -> bytes:
    return hashlib.sha256(canonical(value)).digest()


def _bucket(lid: bytes) -> int:
    return int.from_bytes(lid[:2], "big")


def _bucket_digest(entries: dict[bytes, bytes]) -> bytes:
    """``entries`` maps each leaf id to ``leaf id || value digest``: sorting those sorts by leaf id."""
    if not entries:
        return _EMPTY
    return hashlib.sha256(b"".join(sorted(entries.values()))).digest()


def _l1_digest(digests: list[bytes], i: int) -> bytes:
    return hashlib.sha256(b"".join(digests[i * FANOUT:(i + 1) * FANOUT])).digest()


# ---------------------------------------------------------------------------
# Change tracking
# ---------------------------------------------------------------------------

_IMMUTABLE = (str, int, bool, float, type(None), tuple, frozenset)


class TrackedDict(dict):
    """A dict that logs ``(path, key)`` for each key it writes, and for each key whose mutable
    value it hands out (unless ``track_reads`` is false)."""

    __slots__ = ("log", "noted", "path", "track_reads")

    def __init__(self, path: str, log: ChangeLog, items: Any = (), track_reads: bool = True) -> None:
        super().__init__()
        self.path, self.log, self.track_reads = path, log, track_reads
        self.noted = 0  # grows with every change, so what is derived from the dict knows when it is out of date
        for k, v in dict(items).items():
            self[k] = v

    def _note(self, key: Any) -> None:
        self.log.add((self.path, key))
        self.noted += 1

    def _read(self, key: Any, value: Any) -> Any:
        if self.track_reads and not isinstance(value, _IMMUTABLE):
            self._note(key)
        return value

    def _wrap(self, key: Any, value: Any) -> Any:
        return value

    def __getitem__(self, key: Any) -> Any:
        return self._read(key, super().__getitem__(key))

    def get(self, key: Any, default: Any = None) -> Any:
        if key in self:
            return self[key]
        return default

    def __setitem__(self, key: Any, value: Any) -> None:
        self._note(key)
        super().__setitem__(key, self._wrap(key, value))

    def __delitem__(self, key: Any) -> None:
        self._note(key)
        super().__delitem__(key)

    def setdefault(self, key: Any, default: Any = None) -> Any:
        if key not in self:
            self[key] = default
        return self[key]

    _MISSING = object()

    def pop(self, key: Any, default: Any = _MISSING) -> Any:
        if key in self:
            self._note(key)
            return super().pop(key)
        if default is TrackedDict._MISSING:
            raise KeyError(key)
        return default

    def popitem(self) -> tuple[Any, Any]:
        key, value = super().popitem()
        self._note(key)
        return key, value

    def update(self, *args: Any, **kwargs: Any) -> None:
        for k, v in dict(*args, **kwargs).items():
            self[k] = v

    def clear(self) -> None:
        for key in list(self):
            del self[key]

    def __ior__(self, other: Any) -> TrackedDict:  # type: ignore[override]  # noqa: PYI034
        self.update(other)
        return self

    def __copy__(self) -> dict:
        return dict(self)

    def __reduce__(self) -> Any:
        return (dict, (dict(self),))


class RecordsDict(TrackedDict):
    """The records (``dgi.records``): kind -> node -> ... . The first level is the leaves
    ``("records", kind)``; each kind is a :class:`TrackedDict` at ``records/<kind>``, keyed by
    node, so a changed counter rehashes one node's records of one kind."""

    __slots__ = ()

    def _wrap(self, key: Any, value: Any) -> Any:
        if isinstance(value, TrackedDict) and value.log is self.log and value.path == f"records/{key}":
            return value
        return TrackedDict(f"records/{key}", self.log, value)

    def __delitem__(self, key: Any) -> None:
        for node in list(super().__getitem__(key)):
            self.log.add((f"records/{key}", node))
        super().__delitem__(key)

    def pop(self, key: Any, default: Any = TrackedDict._MISSING) -> Any:
        if key in self:
            value = dict.__getitem__(self, key)
            del self[key]
            return value
        return super().pop(key, default)

    def popitem(self) -> tuple[Any, Any]:
        key = next(reversed(self))
        return key, self.pop(key)


class TrackedSet(set):
    """A set that logs ``(path, member)`` for each member it adds or removes."""

    __slots__ = ("log", "path")

    def __init__(self, path: str, log: ChangeLog, items: Iterable[Any] = ()) -> None:
        super().__init__()
        self.path, self.log = path, log
        for x in items:
            self.add(x)

    def add(self, x: Any) -> None:
        self.log.add((self.path, x))
        super().add(x)

    def discard(self, x: Any) -> None:
        self.log.add((self.path, x))
        super().discard(x)

    def remove(self, x: Any) -> None:
        self.log.add((self.path, x))
        super().remove(x)

    def pop(self) -> Any:
        x = super().pop()
        self.log.add((self.path, x))
        return x

    def update(self, *others: Iterable[Any]) -> None:
        for other in others:
            for x in other:
                self.add(x)

    def clear(self) -> None:
        for x in list(self):
            self.discard(x)

    def __ior__(self, other: Any) -> TrackedSet:  # type: ignore[override]  # noqa: PYI034
        self.update(other)
        return self

    def __reduce__(self) -> Any:
        return (set, (set(self),))


class TrackedList(list):
    """An append-only list (the beacons): its leaves are keyed by position counted from 1. It logs
    the position of each entry it appends, and of each mutable entry it hands out by index; any
    other change is refused."""

    __slots__ = ("log", "path")

    def __init__(self, path: str, log: ChangeLog, items: Iterable[Any] = ()) -> None:
        super().__init__()
        self.path, self.log = path, log
        for x in items:
            self.append(x)

    def append(self, x: Any) -> None:
        super().append(x)
        self.log.add((self.path, len(self)))

    def extend(self, xs: Iterable[Any]) -> None:
        for x in xs:
            self.append(x)

    def __getitem__(self, i: Any) -> Any:
        value = super().__getitem__(i)
        if isinstance(i, int) and not isinstance(value, _IMMUTABLE):
            self.log.add((self.path, (i % len(self)) + 1))
        elif isinstance(i, slice):
            value = list(value)
            for pos in range(*i.indices(len(self))):
                self.log.add((self.path, pos + 1))
        return value

    def _refuse(self, *args: Any, **kwargs: Any) -> Any:
        raise TypeError(f"{self.path} is append-only (ADR 0007 Amendment 11)")

    __setitem__ = __delitem__ = __iadd__ = __imul__ = insert = pop = remove = clear = _refuse  # type: ignore[assignment]
    sort = reverse = _refuse  # type: ignore[assignment]

    def __reduce__(self) -> Any:
        return (list, (list(self),))


# ---------------------------------------------------------------------------
# Leaves and the tree
# ---------------------------------------------------------------------------

_ABSENT = object()


def collection_leaves(path: str, coll: Any) -> Iterator[tuple[str, Any, Any]]:
    """The leaves of one collection (``records`` gives those of both its levels)."""
    if isinstance(coll, RecordsDict):
        for kind, table in dict.items(coll):
            yield path, kind, True
            for node, value in dict.items(table):
                yield f"records/{kind}", node, value
    elif isinstance(coll, dict):
        yield from ((path, k, v) for k, v in dict.items(coll))
    elif isinstance(coll, set):
        yield from ((path, x, True) for x in coll)
    elif isinstance(coll, list):
        yield from ((path, i + 1, v) for i, v in enumerate(list.__iter__(coll)))
    else:
        raise TypeError(f"{path} is not a collection")


def lookup(collections: Callable[[str], Any], path: str, key: Any) -> Any:
    """The current value of the leaf ``(path, key)``, or ``_ABSENT``."""
    if path.startswith("records/"):
        records = collections("records")
        kind = path[len("records/"):]
        table = dict.get(records, kind) if kind in records else None
        return dict.__getitem__(table, key) if table is not None and key in table else _ABSENT
    coll = collections(path)
    if isinstance(coll, RecordsDict):
        return True if key in coll else _ABSENT
    if isinstance(coll, dict):
        return dict.__getitem__(coll, key) if key in coll else _ABSENT
    if isinstance(coll, set):
        return True if key in coll else _ABSENT
    if isinstance(coll, list):
        return list.__getitem__(coll, key - 1) if isinstance(key, int) and 1 <= key <= len(coll) else _ABSENT
    raise TypeError(f"{path} is not a collection")


def _root(bucket_digests: list[bytes], l1: list[bytes]) -> str:
    return "sha256:" + hashlib.sha256(b"".join(l1)).hexdigest()


def full_root(leaves: Iterable[tuple[str, Any, Any]]) -> str:
    """The root of the tree of these leaves, from nothing (the reference)."""
    buckets: dict[int, dict[bytes, bytes]] = {}
    for path, key, value in leaves:
        lid = leaf_id(path, key)
        buckets.setdefault(_bucket(lid), {})[lid] = lid + value_digest(value)
    digests = [_EMPTY] * BUCKETS
    for b, entries in buckets.items():
        digests[b] = _bucket_digest(entries)
    l1 = [_EMPTY_L1] * FANOUT
    for i in {b >> 8 for b in buckets}:
        l1[i] = _l1_digest(digests, i)
    return _root(digests, l1)


class StateTree:
    """The tree, kept up to date from a change log."""

    def __init__(self) -> None:
        self._buckets: dict[int, dict[bytes, bytes]] = {}
        self._digests = [_EMPTY] * BUCKETS
        self._l1 = [_EMPTY_L1] * FANOUT

    def load(self, leaves: Iterable[tuple[str, Any, Any]]) -> None:
        """Start from these leaves (an empty tree before)."""
        for path, key, value in leaves:
            lid = leaf_id(path, key)
            self._buckets.setdefault(_bucket(lid), {})[lid] = lid + value_digest(value)
        for b, entries in self._buckets.items():
            self._digests[b] = _bucket_digest(entries)
        for i in {b >> 8 for b in self._buckets}:
            self._l1[i] = _l1_digest(self._digests, i)

    def apply(self, changes: Iterable[tuple[str, Any]], collections: Callable[[str], Any]) -> None:
        """Rehash the leaves of these changed keys, their buckets and their level-one parents."""
        dirty: set[int] = set()
        for path, key in changes:
            lid = leaf_id(path, key)
            b = _bucket(lid)
            value = lookup(collections, path, key)
            if value is _ABSENT:
                entries = self._buckets.get(b)
                if entries is None or lid not in entries:
                    continue
                del entries[lid]
                if not entries:
                    del self._buckets[b]
            else:
                self._buckets.setdefault(b, {})[lid] = lid + value_digest(value)
            dirty.add(b)
        for b in dirty:
            self._digests[b] = _bucket_digest(self._buckets.get(b, {}))
        for i in {b >> 8 for b in dirty}:
            self._l1[i] = _l1_digest(self._digests, i)

    def root(self) -> str:
        return _root(self._digests, self._l1)


__all__ = [
    "BUCKETS", "FANOUT", "RecordsDict", "StateTree", "TrackedDict", "TrackedList", "TrackedSet",
    "canonical", "collection_leaves", "full_root", "leaf_id", "lookup", "value_digest",
]

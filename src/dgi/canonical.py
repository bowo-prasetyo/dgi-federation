"""Canonical serialization and content hashing.

Spec §8.8 requires "canonical serialization, integer units, signature encoding".
Phase 1 uses a deliberately small canonical form (a subset of RFC 8785 / JCS):

* JSON objects with keys sorted lexicographically by code point,
* no insignificant whitespace,
* UTF-8 output, non-ASCII characters emitted literally,
* **no floating-point numbers** (integers, strings, booleans, null, lists, objects only).

Rejecting floats sidesteps cross-language float formatting differences and
enforces the spec's "integer units" rule.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

HASH_PREFIX = "sha256:"


class CanonicalizationError(ValueError):
    """Raised when a value cannot be represented in DGI canonical JSON."""


def _check(value: Any, path: str = "$") -> None:
    if value is None or isinstance(value, (bool, str)):
        return
    if isinstance(value, int):
        return
    if isinstance(value, float):
        raise CanonicalizationError(f"float not allowed in canonical JSON at {path}; use integer units")
    if isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            _check(item, f"{path}[{i}]")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise CanonicalizationError(f"non-string key {key!r} at {path}")
            _check(item, f"{path}.{key}")
        return
    raise CanonicalizationError(f"unsupported type {type(value).__name__} at {path}")


def canonical_bytes(value: Any) -> bytes:
    """Return the canonical UTF-8 JSON encoding of ``value``."""
    _check(value)
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def content_hash(data: bytes) -> str:
    """Content hash in the ``sha256:<hex>`` form used throughout the protocol."""
    return HASH_PREFIX + sha256_hex(data)


def hash_value(value: Any) -> str:
    """Content hash of the canonical encoding of a JSON value."""
    return content_hash(canonical_bytes(value))

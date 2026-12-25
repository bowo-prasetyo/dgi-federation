"""Ed25519 keys and domain-separated signatures.

Every signature covers a *signing domain* so that a signature produced for one
purpose (e.g. an artifact) can never be replayed as another (e.g. a checkpoint),
and a signature produced on one network can never be replayed on another
(spec §8.10, §13.8)::

    message = b"DGI-SIG-v0\\x00" + network_id + b"\\x00" + purpose + b"\\x00" + canonical_json(body)

Phase 1 stores private keys unencrypted for local development only.
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from .canonical import canonical_bytes

SIG_VERSION = b"DGI-SIG-v0"
KEY_PREFIX = "ed25519:"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


_B64URL = re.compile(r"[A-Za-z0-9_-]*")


def _unb64(text: str) -> bytes:
    """Base64url without padding, in its one canonical spelling (ADR 0007 §39): the URL-safe alphabet
    only, no padding, and the unused bits of the last character zero, so that the text is what
    :func:`_b64` gives for the bytes. Python's decoder alone also takes other spellings of the same
    bytes (other characters, which it skips; ``+`` and ``/``; nonzero unused bits), and a key or
    signature that two texts name would make every comparison of texts unsound."""
    if not isinstance(text, str) or not _B64URL.fullmatch(text) or len(text) % 4 == 1:
        raise ValueError("not canonical base64url")
    raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    if _b64(raw) != text:
        raise ValueError("not canonical base64url")
    return raw


def signing_message(network_id: str, purpose: str, body: Any) -> bytes:
    for part in (network_id, purpose):
        if "\x00" in part:
            raise ValueError("network_id and purpose must not contain NUL")
    return b"\x00".join([SIG_VERSION, network_id.encode(), purpose.encode(), canonical_bytes(body)])


def encode_public_key(key: Ed25519PublicKey) -> str:
    raw = key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return KEY_PREFIX + _b64(raw)


def decode_public_key(text: str) -> Ed25519PublicKey:
    """The key a text names. Only the canonical text of a key is taken (ADR 0007 §39), so two key
    texts name the same key exactly when they are equal."""
    if not isinstance(text, str):  # never sliced or read: any value but text is refused (ADR 0007 §41)
        raise ValueError(f"a public key is text, not {type(text).__name__}")  # noqa: TRY004
    if not text.startswith(KEY_PREFIX):
        raise ValueError(f"unsupported public key encoding: {text[:16]}...")
    return Ed25519PublicKey.from_public_bytes(_unb64(text[len(KEY_PREFIX):]))


def verify(public_key: str, network_id: str, purpose: str, body: Any, signature: str) -> bool:
    """Return True if ``signature`` is a valid signature over ``body`` in the given domain. A key or
    signature that is not text is no valid signature (ADR 0007 §37 item 2)."""
    if not isinstance(public_key, str) or not isinstance(signature, str):
        return False
    try:
        decode_public_key(public_key).verify(_unb64(signature), signing_message(network_id, purpose, body))
        return True
    except (InvalidSignature, ValueError):
        return False


@dataclass
class KeyPair:
    private_key: Ed25519PrivateKey

    @classmethod
    def generate(cls) -> "KeyPair":
        return cls(Ed25519PrivateKey.generate())

    @classmethod
    def from_seed(cls, seed: bytes) -> "KeyPair":
        """Deterministic key for tests and reproducible demos. Never use in production."""
        if len(seed) != 32:
            raise ValueError("seed must be 32 bytes")
        return cls(Ed25519PrivateKey.from_private_bytes(seed))

    @property
    def public(self) -> str:
        return encode_public_key(self.private_key.public_key())

    def sign(self, network_id: str, purpose: str, body: Any) -> str:
        return _b64(self.private_key.sign(signing_message(network_id, purpose, body)))

    # -- dev-only persistence -------------------------------------------------
    def save(self, path: Path) -> None:
        raw = self.private_key.private_bytes(
            serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_b64(raw))
        path.chmod(0o600)

    @classmethod
    def load(cls, path: Path) -> "KeyPair":
        return cls.from_seed(_unb64(path.read_text().strip()))

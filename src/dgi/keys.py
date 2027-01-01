"""Ed25519 keys and domain-separated signatures.

Every signature covers a *signing domain* so that a signature produced for one
purpose (e.g. an artifact) can never be replayed as another (e.g. a checkpoint),
and a signature produced on one network can never be replayed on another
(spec §8.10, §13.8)::

    message = b"DGI-SIG-v0\\x00" + network_id + b"\\x00" + purpose + b"\\x00" + canonical_json(body)

A key's file (:func:`write_key`, :func:`read_key`) is for its owner alone, and locked with a password unless its owner wants it
open, as a program needs it that starts by itself (ADR 0020 §3.1 item 1). CometBFT keeps a validator's key in a file of its own,
which is read too.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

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

    def save(self, path: Path) -> None:
        """An open file, for local development and the tests; :func:`write_key` makes one that lasts."""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_b64(self._raw()))
        path.chmod(0o600)

    def _raw(self) -> bytes:
        return self.private_key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                              serialization.NoEncryption())

    @classmethod
    def load(cls, path: Path) -> "KeyPair":
        """The key of a file, with the password that the environment names if it is locked (:func:`password_from_env`)."""
        return read_key(path, password_from_env)


# -- files with a key --------------------------------------------------------------------------------------------

KIND = "dgi-key"
PASSWORD_ENV, PASSWORD_FILE_ENV = "DGI_KEY_PASSWORD", "DGI_KEY_PASSWORD_FILE"
MIN_PASSWORD = 12
# scrypt: 128 MiB for each guess. Written into each file, and a file that names others is refused: this release knows none.
SCRYPT = {"n": 2**17, "r": 8, "p": 1}


class KeyFileError(ValueError):
    """A key's file that can't be used. The message never holds anything of the key or the password."""


def password_from_env() -> str | None:
    """For programs that start by themselves: the password, or the file that holds it."""
    if name := os.environ.get(PASSWORD_FILE_ENV):
        path = Path(name)
        _for_the_owner_alone(path)
        return path.read_text(encoding="utf-8").rstrip("\r\n")
    return os.environ.get(PASSWORD_ENV)


def _for_the_owner_alone(path: Path) -> None:
    try:
        mode = path.stat().st_mode
    except OSError as e:
        raise KeyFileError(f"{path}: {e.strerror}") from None
    if os.name == "posix" and mode & 0o077:
        raise KeyFileError(f"{path} is open to other users of this machine: chmod 600 {path}")


def _lock(password: str, salt: bytes) -> ChaCha20Poly1305:
    return ChaCha20Poly1305(Scrypt(salt=salt, length=32, **SCRYPT).derive(unicodedata.normalize("NFC", password).encode("utf-8")))


def write_key(path: Path, key: KeyPair, password: str | None) -> None:
    """A new file, never in place of another. ``password``: None leaves it open."""
    if password is not None and len(password) < MIN_PASSWORD:
        raise KeyFileError(f"a password has at least {MIN_PASSWORD} characters")
    doc: dict[str, Any] = {"kind": KIND, "version": 1, "public_key": key.public}
    if password is None:
        doc["private_key"] = _b64(key._raw())
    else:
        salt, nonce = os.urandom(16), os.urandom(12)
        doc |= {"scrypt": {**SCRYPT, "salt": _b64(salt)}, "nonce": _b64(nonce),
                "locked": _b64(_lock(password, salt).encrypt(nonce, key._raw(), key.public.encode()))}
    _write_new(path, doc)


def _write_new(path: Path, doc: dict[str, Any]) -> None:
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError as e:
        raise KeyFileError(f"{path}: {e.strerror}") from None
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(doc, indent=2) + "\n")
        f.flush()
        os.fsync(f.fileno())


def write_validator_key(path: Path, key: KeyPair) -> None:
    """As CometBFT keeps a validator's key, for ``dgi setup --validator-key``: a new file, which has no password."""
    import base64

    raw, public = key._raw(), key.private_key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    _write_new(path, {"address": hashlib.sha256(public).digest()[:20].hex().upper(),
                      "pub_key": {"type": "tendermint/PubKeyEd25519", "value": base64.b64encode(public).decode()},
                      "priv_key": {"type": "tendermint/PrivKeyEd25519", "value": base64.b64encode(raw + public).decode()}})


def is_validator_key(path: Path) -> bool:
    read_key(path)  # says what is wrong with a damaged one
    doc = _document(path)
    return isinstance(doc, dict) and "priv_key" in doc


def _document(path: Path) -> dict[str, Any] | str:
    """What the file holds: a document, or the bare key that :meth:`KeyPair.save` writes."""
    try:
        text = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError) as e:
        raise KeyFileError(f"{path}: {getattr(e, 'strerror', None) or 'not a text file'}") from None
    if not text.startswith("{"):
        return text
    try:
        return json.loads(text)
    except ValueError:
        raise KeyFileError(f"{path} is damaged: not JSON") from None


def public_of(path: Path) -> tuple[str, bool]:
    """The public key that a file is for, and whether it is locked. Needs no password, so a locked file's public key is only
    what the file says until it is unlocked."""
    doc = _document(path)
    if isinstance(doc, dict) and doc.get("kind") == KIND and "locked" in doc:
        try:
            decode_public_key(doc.get("public_key"))  # type: ignore[arg-type]
        except ValueError:
            raise KeyFileError(f"{path} is damaged: no public key") from None
        return doc["public_key"], True
    return read_key(path).public, False


def read_key(path: Path, password: Callable[[], str | None] = lambda: None) -> KeyPair:
    """The key of a file that :func:`write_key` or :meth:`KeyPair.save` made, or of CometBFT's ``priv_validator_key.json``.
    ``password`` is asked only for a locked one."""
    path = Path(path)
    _for_the_owner_alone(path)
    doc = _document(path)
    try:
        if isinstance(doc, str):
            return KeyPair.from_seed(_unb64(doc))
        if doc.get("kind") != KIND:
            if (doc.get("priv_key") or {}).get("type") != "tendermint/PrivKeyEd25519":
                raise KeyFileError(f"{path} holds no key that dgi knows")
            raw = base64.b64decode(doc["priv_key"]["value"], validate=True)
            if len(raw) != 64:
                raise ValueError
            key = KeyPair.from_seed(raw[:32])
            own = decode_public_key(key.public).public_bytes_raw()
            # CometBFT takes the last 32 bytes for its public key, whatever the rest says: if they were another's, it would
            # vote as a validator that the ledger doesn't know. The other two fields it ignores; wrong ones are damage.
            if raw[32:] != own or doc.get("pub_key") != {"type": "tendermint/PubKeyEd25519", "value": base64.b64encode(own).decode()} \
                    or doc.get("address") != hashlib.sha256(own).digest()[:20].hex().upper():
                raise KeyFileError(f"{path} is damaged: its private key, public key and address don't belong together")
            return key
        if doc.get("version") != 1:
            raise KeyFileError(f"{path} was made by a later release")
        if "locked" not in doc:
            key = KeyPair.from_seed(_unb64(doc["private_key"]))
        else:
            made = {k: doc["scrypt"][k] for k in SCRYPT}
            if made != SCRYPT:
                raise KeyFileError(f"{path} is damaged: it is locked in a way that no release used")
            word = password()
            if word is None:
                raise KeyFileError(f"{path} is locked: give its password, or name it in {PASSWORD_FILE_ENV}")
            try:
                raw = _lock(word, _unb64(doc["scrypt"]["salt"])).decrypt(_unb64(doc["nonce"]), _unb64(doc["locked"]),
                                                                        doc["public_key"].encode())
            except InvalidTag:
                raise KeyFileError(f"wrong password for {path}, or the file is damaged") from None
            key = KeyPair.from_seed(raw)
        if key.public != doc["public_key"]:
            raise KeyFileError(f"{path} is damaged: its public key isn't the key's")
        return key
    except KeyFileError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError):  # the cause may quote the key: it isn't passed on
        raise KeyFileError(f"{path} is damaged") from None

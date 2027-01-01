"""Content-addressed artifact storage and signed artifact envelopes.

Integrity is not availability (spec §12.1): ``get`` checks that the stored bytes
still match their hash, while ``has`` only reports whether this one store holds
a copy right now. Copies at several gateways, and proofs that they are still there,
are in ``dgi.gateway.copies`` (ADR 0013).
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .canonical import canonical_bytes, content_hash
from .keys import KeyPair, verify

ARTIFACT_PURPOSE = "artifact"


class IntegrityError(Exception):
    """Stored content no longer matches its committed hash."""


def _sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def artifact_of(checkpoint: dict[str, Any]) -> dict[str, Any]:
    """A contribution's artifact, as far as its checkpoint on the ledger tells it: without the signature that it had of its own."""
    first = checkpoint["participants"][0]
    return {"body": {"artifact_type": checkpoint["artifact"]["artifact_type"], "content_hash": checkpoint["artifact"]["content_hash"],
                     "network_id": checkpoint["network_id"], "producer": {"node_id": first["node_id"]},
                     "workflow_id": checkpoint["workflow"]["workflow_id"]},
            "signer": first["node_id"], "signature": ""}


class ArtifactStore:
    """Content-addressed store, in memory or backed by a directory."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root
        self._mem: dict[str, bytes] = {}

    def _path(self, digest: str) -> Path:
        assert self.root is not None
        hex_digest = digest.split(":", 1)[1]
        return self.root / "sha256" / hex_digest[:2] / hex_digest

    def put(self, data: bytes) -> str:
        digest = content_hash(data)
        if self.root is None:
            self._mem[digest] = data
        else:
            path = self._path(digest)
            # What is there may be damaged: whoever stores it again expects it to be readable (ADR 0013 §3.1 item 2).
            if not path.exists() or path.read_bytes() != data:
                path.parent.mkdir(parents=True, exist_ok=True)
                # Whole or not at all: a part left by a crash would stand in the way of the same content for good.
                with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".", delete=False) as f:
                    try:
                        f.write(data)
                        f.flush()
                        os.fsync(f.fileno())
                        os.replace(f.name, path)
                    except BaseException:
                        Path(f.name).unlink(missing_ok=True)
                        raise
                # The names too, down from the store itself: a file whose name is lost with the power is lost.
                for directory in (path.parent, path.parent.parent, self.root):
                    _sync_directory(directory)
        return digest

    def location(self, digest: str) -> str:
        """Where a checkpoint says the content is (``content_location``)."""
        return f"local-store:{digest}"

    def put_json(self, value: Any) -> str:
        return self.put(canonical_bytes(value))

    def has(self, digest: str) -> bool:
        return digest in self._mem if self.root is None else self._path(digest).exists()

    def get(self, digest: str) -> bytes:
        data = self._mem[digest] if self.root is None else self._path(digest).read_bytes()
        if content_hash(data) != digest:
            raise IntegrityError(f"content for {digest} does not match its hash")
        return data

    def delete(self, digest: str) -> None:
        """Remove the content, if it is there; the names are gone from the disk when this returns."""
        if self.root is None:
            self._mem.pop(digest, None)
            return
        path = self._path(digest)
        path.unlink(missing_ok=True)
        if path.parent.exists():
            _sync_directory(path.parent)

    def corrupt_for_test(self, digest: str, data: bytes) -> None:
        """Overwrite stored bytes without updating the hash (adversarial tests only)."""
        if self.root is None:
            self._mem[digest] = data
        else:
            self._path(digest).write_bytes(data)


@dataclass(frozen=True)
class SignedArtifact:
    body: dict[str, Any]
    signer: str
    signature: str

    @property
    def content_hash(self) -> str:
        return self.body["content_hash"]

    def to_dict(self) -> dict[str, Any]:
        return {"body": self.body, "signer": self.signer, "signature": self.signature}


def sign_artifact(
    *,
    network_id: str,
    key: KeyPair,
    node_id: str,
    agent_id: str,
    model_provenance_id: str,
    runtime_provenance_id: str,
    workflow_id: str,
    artifact_type: str,
    content: bytes,
    created_at: int,
    store: Any,  # an ArtifactStore, or a node's way to one through a gateway (ADR 0010)
    media_type: str = "application/json",
) -> SignedArtifact:
    digest = store.put(content)
    body = {
        "artifact_type": artifact_type,
        "content_hash": digest,
        "created_at": created_at,
        "format": media_type,
        "network_id": network_id,
        "producer": {
            "agent_id": agent_id,
            "model_provenance_id": model_provenance_id,
            "node_id": node_id,
            "runtime_provenance_id": runtime_provenance_id,
        },
        "size": len(content),
        "workflow_id": workflow_id,
    }
    return SignedArtifact(body=body, signer=node_id, signature=key.sign(network_id, ARTIFACT_PURPOSE, body))


def verify_artifact(artifact: SignedArtifact, public_key: str, network_id: str) -> bool:
    if artifact.body.get("network_id") != network_id:
        return False
    if artifact.body.get("producer", {}).get("node_id") != artifact.signer:
        return False
    return verify(public_key, network_id, ARTIFACT_PURPOSE, artifact.body, artifact.signature)

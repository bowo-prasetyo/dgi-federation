"""Local mock registry: an append-only, hash-chained log.

This stands in for the native DGI chain in Phase 1 (spec §19: "Mock or local
registry"). It is *not* a blockchain and offers no Byzantine fault tolerance:
a single process orders entries. What it does provide, so that Phase 2 can
replace it behind the same interface:

* tamper evidence - every entry commits to the previous entry's hash;
* deterministic replay - the full state is rebuilt from the log and every
  entry is re-validated on load;
* replay protection - unique operation ids and per-signer monotonic sequences
  (spec §8.10);
* the checkpoint validation rules of spec §8.14.

Lifecycle subset implemented: ``registerNode``, ``activateNode`` and
``updateProvenance`` (a material change creates a new provenance version,
spec §5.7). Everything else in §8.5 arrives with the Phase 2 chain.

Checkpoints are validated against the provenance version current at their
position in the log, so checkpoints recorded before an update stay valid on
replay, and a node cannot sign under provenance it no longer declares.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import schemas
from .canonical import hash_value
from .keys import KeyPair, verify
from .provenance import NodeSpec, provenance_differences

GENESIS_HASH = "sha256:" + "0" * 64
FINALITY_STATUS = "local_mock"


class RegistryError(ValueError):
    """An operation was rejected. The registry state is unchanged."""


@dataclass
class NodeRecord:
    node_id: str
    operator_id: str
    public_key: str
    status: str  # Registered | Active
    model: dict[str, Any]
    model_provenance_id: str
    runtime: dict[str, Any]
    runtime_provenance_id: str
    infrastructure: list[str]
    provenance_version: int = 1
    # One entry per version: {"version", "height", "model_provenance_id", "runtime_provenance_id", "changed_fields"}
    provenance_history: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class RegistryState:
    height: int = 0
    head_hash: str = GENESIS_HASH
    authorization_epoch: int = 0
    operators: dict[str, str] = field(default_factory=dict)  # operator_id -> public key
    nodes: dict[str, NodeRecord] = field(default_factory=dict)
    checkpoints: dict[str, dict[str, Any]] = field(default_factory=dict)
    signer_sequences: dict[str, int] = field(default_factory=dict)
    op_ids: set[str] = field(default_factory=set)


# ---------------------------------------------------------------------------
# Payload builders (used by nodes / tooling)
# ---------------------------------------------------------------------------

def build_registration(network_id: str, spec: NodeSpec, operator_key: KeyPair, node_key: KeyPair) -> dict[str, Any]:
    body = {
        "infrastructure": list(spec.infrastructure),
        "model": spec.model.to_dict(),
        "model_provenance_id": spec.model.provenance_id,
        "network_id": network_id,
        "node_id": spec.node_id,
        "node_public_key": node_key.public,
        "operator_id": spec.operator_id,
        "operator_public_key": operator_key.public,
        "runtime": spec.runtime.to_dict(),
        "runtime_provenance_id": spec.runtime.provenance_id,
    }
    return {
        "operation": "registerNode",
        "body": body,
        "operator_signature": operator_key.sign(network_id, "registerNode", body),
        "node_signature": node_key.sign(network_id, "registerNode/proof-of-possession", body),
    }


def build_activation(network_id: str, node_id: str, operator_key: KeyPair) -> dict[str, Any]:
    body = {"network_id": network_id, "node_id": node_id}
    return {"operation": "activateNode", "body": body, "operator_signature": operator_key.sign(network_id, "activateNode", body)}


def build_provenance_update(network_id: str, spec: NodeSpec, operator_key: KeyPair,
                            current: "NodeRecord") -> dict[str, Any]:
    """Operator-signed record that a node now runs under new provenance."""
    model, runtime = spec.model.to_dict(), spec.runtime.to_dict()
    changed = provenance_differences(current.model, model, "model") + \
        provenance_differences(current.runtime, runtime, "runtime")
    body = {
        "changed_fields": changed,
        "model": model,
        "model_provenance_id": spec.model.provenance_id,
        "network_id": network_id,
        "node_id": spec.node_id,
        "previous_model_provenance_id": current.model_provenance_id,
        "previous_runtime_provenance_id": current.runtime_provenance_id,
        "provenance_version": current.provenance_version + 1,
        "runtime": runtime,
        "runtime_provenance_id": spec.runtime.provenance_id,
    }
    return {"operation": "updateProvenance", "body": body,
            "operator_signature": operator_key.sign(network_id, "updateProvenance", body)}


def checkpoint_signing_body(checkpoint: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in checkpoint.items() if k != "signatures"}


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

class LocalRegistry:
    def __init__(self, network_id: str, path: Path | None = None) -> None:
        self.network_id = network_id
        self.path = path
        self.state = RegistryState()
        self.entries: list[dict[str, Any]] = []
        if path is not None and path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    self._apply_entry(json.loads(line), persist=False)

    # -- public queries ------------------------------------------------------
    @property
    def height(self) -> int:
        return self.state.height

    @property
    def authorization_epoch(self) -> int:
        return self.state.authorization_epoch

    def node(self, node_id: str) -> NodeRecord:
        try:
            return self.state.nodes[node_id]
        except KeyError:
            raise RegistryError(f"unknown node {node_id}") from None

    def public_key(self, node_id: str) -> str:
        return self.node(node_id).public_key

    def is_active(self, node_id: str) -> bool:
        rec = self.state.nodes.get(node_id)
        return rec is not None and rec.status == "Active"

    def next_sequence(self, signer: str) -> int:
        return self.state.signer_sequences.get(signer, 0) + 1

    # -- operations ----------------------------------------------------------
    def register_node(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._append("registerNode", payload)

    def activate_node(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._append("activateNode", payload)

    def update_provenance(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._append("updateProvenance", payload)

    def record_checkpoint(self, checkpoint: dict[str, Any]) -> dict[str, Any]:
        return self._append("recordCheckpoint", checkpoint)

    # -- verification ----------------------------------------------------------
    def verify_log(self) -> None:
        """Re-validate the whole log from genesis. Raises RegistryError on any defect."""
        replica = LocalRegistry(self.network_id)
        for entry in self.entries:
            replica._apply_entry(entry, persist=False)
        if replica.state.head_hash != self.state.head_hash:
            raise RegistryError("replayed head hash does not match")

    # -- internals -----------------------------------------------------------
    def _append(self, operation: str, payload: dict[str, Any]) -> dict[str, Any]:
        op_id = hash_value({"operation": operation, "payload": payload})
        entry_body = {
            "height": self.state.height + 1,
            "network_id": self.network_id,
            "op_id": op_id,
            "operation": operation,
            "payload": payload,
            "prev_hash": self.state.head_hash,
        }
        entry = {"entry": entry_body, "entry_hash": hash_value(entry_body)}
        self._apply_entry(entry, persist=True)
        return entry

    def _apply_entry(self, entry: dict[str, Any], *, persist: bool) -> None:
        body = entry.get("entry")
        if not isinstance(body, dict) or hash_value(body) != entry.get("entry_hash"):
            raise RegistryError("entry hash mismatch (log tampered or corrupt)")
        if body.get("prev_hash") != self.state.head_hash:
            raise RegistryError("entry does not extend the current head")
        if body.get("height") != self.state.height + 1:
            raise RegistryError("entry height is not sequential")
        if body.get("network_id") != self.network_id:
            raise RegistryError("entry belongs to a different network")
        operation, payload = body.get("operation"), body.get("payload")
        if hash_value({"operation": operation, "payload": payload}) != body.get("op_id"):
            raise RegistryError("op_id does not match payload")
        if body["op_id"] in self.state.op_ids:
            raise RegistryError("duplicate operation (replay)")

        handler = {
            "registerNode": self._validate_register,
            "activateNode": self._validate_activate,
            "updateProvenance": self._validate_provenance_update,
            "recordCheckpoint": self._validate_checkpoint,
        }.get(operation)
        if handler is None:
            raise RegistryError(f"unsupported operation {operation!r}")
        commit = handler(payload)  # validates fully, returns a state mutation

        commit()
        self.state.op_ids.add(body["op_id"])
        self.state.height = body["height"]
        self.state.head_hash = entry["entry_hash"]
        self.entries.append(entry)
        if persist and self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n")

    def _validate_register(self, payload: dict[str, Any]):
        try:
            schemas.validate("node_registration", payload)
        except schemas.SchemaError as e:
            raise RegistryError(str(e)) from e
        body = payload["body"]
        if body["network_id"] != self.network_id:
            raise RegistryError("registration for a different network")
        node_id, operator_id = body["node_id"], body["operator_id"]
        if node_id in self.state.nodes:
            raise RegistryError(f"node {node_id} already registered")
        known_operator_key = self.state.operators.get(operator_id)
        if known_operator_key is not None and known_operator_key != body["operator_public_key"]:
            raise RegistryError(f"operator {operator_id} is bound to a different key")
        if not verify(body["operator_public_key"], self.network_id, "registerNode", body, payload["operator_signature"]):
            raise RegistryError("invalid operator signature")
        if not verify(body["node_public_key"], self.network_id, "registerNode/proof-of-possession", body, payload["node_signature"]):
            raise RegistryError("invalid node proof of possession")
        if hash_value(body["model"]) != body["model_provenance_id"]:
            raise RegistryError("model_provenance_id does not match model record")
        if hash_value(body["runtime"]) != body["runtime_provenance_id"]:
            raise RegistryError("runtime_provenance_id does not match runtime record")

        def commit() -> None:
            self.state.operators.setdefault(operator_id, body["operator_public_key"])
            self.state.nodes[node_id] = NodeRecord(
                node_id=node_id,
                operator_id=operator_id,
                public_key=body["node_public_key"],
                status="Registered",
                model=body["model"],
                model_provenance_id=body["model_provenance_id"],
                runtime=body["runtime"],
                runtime_provenance_id=body["runtime_provenance_id"],
                infrastructure=list(body["infrastructure"]),
                provenance_history=[{"version": 1, "height": self.state.height + 1,
                                     "model_provenance_id": body["model_provenance_id"],
                                     "runtime_provenance_id": body["runtime_provenance_id"],
                                     "changed_fields": []}],
            )
            self.state.authorization_epoch += 1

        return commit

    def _validate_activate(self, payload: dict[str, Any]):
        body = payload.get("body", {})
        if body.get("network_id") != self.network_id:
            raise RegistryError("activation for a different network")
        rec = self.node(body.get("node_id", ""))
        if rec.status != "Registered":
            raise RegistryError(f"cannot activate node in state {rec.status}")
        operator_key = self.state.operators[rec.operator_id]
        if not verify(operator_key, self.network_id, "activateNode", body, payload.get("operator_signature", "")):
            raise RegistryError("invalid operator signature on activation")

        def commit() -> None:
            rec.status = "Active"
            self.state.authorization_epoch += 1

        return commit

    def _validate_provenance_update(self, payload: dict[str, Any]):
        try:
            schemas.validate("provenance_update", payload)
        except schemas.SchemaError as e:
            raise RegistryError(str(e)) from e
        body = payload["body"]
        if body["network_id"] != self.network_id:
            raise RegistryError("provenance update for a different network")
        rec = self.node(body["node_id"])
        if not verify(self.state.operators[rec.operator_id], self.network_id, "updateProvenance", body,
                      payload["operator_signature"]):
            raise RegistryError("invalid operator signature on provenance update")
        if (body["previous_model_provenance_id"], body["previous_runtime_provenance_id"]) != \
                (rec.model_provenance_id, rec.runtime_provenance_id):
            raise RegistryError("provenance update does not start from the node's current provenance")
        if body["provenance_version"] != rec.provenance_version + 1:
            raise RegistryError(f"provenance_version must be {rec.provenance_version + 1}")
        if hash_value(body["model"]) != body["model_provenance_id"]:
            raise RegistryError("model_provenance_id does not match model record")
        if hash_value(body["runtime"]) != body["runtime_provenance_id"]:
            raise RegistryError("runtime_provenance_id does not match runtime record")
        if (body["model_provenance_id"], body["runtime_provenance_id"]) == \
                (rec.model_provenance_id, rec.runtime_provenance_id):
            raise RegistryError("provenance update changes nothing")
        expected = provenance_differences(rec.model, body["model"], "model") + \
            provenance_differences(rec.runtime, body["runtime"], "runtime")
        if sorted(body["changed_fields"]) != sorted(expected):
            raise RegistryError("changed_fields does not match the actual differences")

        def commit() -> None:
            rec.model, rec.model_provenance_id = body["model"], body["model_provenance_id"]
            rec.runtime, rec.runtime_provenance_id = body["runtime"], body["runtime_provenance_id"]
            rec.provenance_version = body["provenance_version"]
            rec.provenance_history.append({"version": rec.provenance_version, "height": self.state.height + 1,
                                           "model_provenance_id": rec.model_provenance_id,
                                           "runtime_provenance_id": rec.runtime_provenance_id,
                                           "changed_fields": list(body["changed_fields"])})
            # Capabilities may depend on the changed properties (spec §5.7): bump the epoch so
            # authorizations taken before the change are distinguishable from those after it.
            self.state.authorization_epoch += 1

        return commit

    def _validate_checkpoint(self, cp: dict[str, Any]):
        try:
            schemas.validate("checkpoint", cp)
        except schemas.SchemaError as e:
            raise RegistryError(str(e)) from e
        if cp["network_id"] != self.network_id:
            raise RegistryError("checkpoint for a different network")
        cp_id = cp["checkpoint_id"]
        if cp_id in self.state.checkpoints:
            raise RegistryError(f"duplicate checkpoint id {cp_id}")

        wf = cp["workflow"]
        for parent_id in cp["provenance"]["parent_checkpoint_ids"]:
            if parent_id == cp_id:
                raise RegistryError("checkpoint references itself")
            parent = self.state.checkpoints.get(parent_id)
            if parent is None:
                # Parents must already be recorded. This also makes cycles impossible.
                raise RegistryError(f"unknown or future parent checkpoint {parent_id}")
            if parent["workflow"]["workflow_id"] != wf["workflow_id"]:
                raise RegistryError(f"parent {parent_id} belongs to another workflow")
            if parent["workflow"]["sequence"] >= wf["sequence"]:
                raise RegistryError(f"parent {parent_id} sequence is not lower than child sequence")

        auth = cp["authorization"]
        if auth["finality_status"] != FINALITY_STATUS:
            raise RegistryError("local registry only accepts finality_status 'local_mock'")
        if auth["authorization_epoch"] > self.state.authorization_epoch or auth["ledger_height"] > self.state.height:
            raise RegistryError("checkpoint references a future authorization state")

        participant_ids = [p["node_id"] for p in cp["participants"]]
        if len(set(participant_ids)) != len(participant_ids):
            raise RegistryError("duplicate participant")
        for p in cp["participants"]:
            rec = self.state.nodes.get(p["node_id"])
            if rec is None or rec.status != "Active":
                raise RegistryError(f"participant {p['node_id']} is not an Active node")
            if p["model_provenance_id"] != rec.model_provenance_id or p["runtime_provenance_id"] != rec.runtime_provenance_id:
                raise RegistryError(f"participant {p['node_id']} provenance differs from its current "
                                    f"registered version (v{rec.provenance_version})")

        signers = [s["signer"] for s in cp["signatures"]]
        if sorted(signers) != sorted(participant_ids):
            raise RegistryError("every participant must sign exactly once, and only participants may sign")
        if set(cp["signer_sequences"]) != set(signers):
            raise RegistryError("signer_sequences must cover exactly the signers")
        for signer, seq in cp["signer_sequences"].items():
            if seq <= self.state.signer_sequences.get(signer, 0):
                raise RegistryError(f"stale signer sequence for {signer} (replay)")

        body = checkpoint_signing_body(cp)
        for s in cp["signatures"]:
            if not verify(self.state.nodes[s["signer"]].public_key, self.network_id, "recordCheckpoint", body, s["signature"]):
                raise RegistryError(f"invalid signature from {s['signer']}")

        def commit() -> None:
            self.state.checkpoints[cp_id] = cp
            self.state.signer_sequences.update(cp["signer_sequences"])

        return commit

"""A federation node: one operator, one model, one key, one role.

A node signs only what it produced itself. Each artifact gets a checkpoint
signed by its producer; a signature means "this node produced this artifact
under this provenance", never "this artifact is correct" (spec §8.13).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Callable

from .artifacts import ArtifactStore, SignedArtifact, sign_artifact, verify_artifact
from .canonical import canonical_bytes
from .keys import KeyPair
from .provenance import NodeSpec
from .providers import ModelProvider, ProviderError
from .registry import FINALITY_STATUS, LocalRegistry, checkpoint_signing_body
from .tasks import Task
from .transport import LocalBus

METHOD_REFERENCE = "dgi-phase1/hypothesis-review-derivation-synthesis@0.1"
WORKFLOW_TYPE = "hypothesis_verification_synthesis"


class LogicalClock:
    """Monotonic integer clock. Deterministic by default for reproducible runs."""

    def __init__(self, start: int = 1_800_000_000, step: int = 1) -> None:
        self._now = start
        self._step = step

    def __call__(self) -> int:
        self._now += self._step
        return self._now


@dataclass
class Produced:
    artifact: SignedArtifact
    checkpoint: dict[str, Any]
    content: dict[str, Any]


class FederationNode:
    def __init__(self, spec: NodeSpec, key: KeyPair, provider: ModelProvider, *, registry: LocalRegistry,
                 store: ArtifactStore, bus: LocalBus, tasks: dict[str, Task], clock: Callable[[], int]) -> None:
        self.spec = spec
        self.key = key
        self.provider = provider
        self.registry = registry
        self.store = store
        self.bus = bus
        self.tasks = tasks
        self.clock = clock
        self.network_id = registry.network_id
        self._seq = 0
        bus.attach(spec.node_id, self._handle)

    # -- identity helpers ------------------------------------------------------
    @property
    def node_id(self) -> str:
        return self.spec.node_id

    def participant(self) -> dict[str, str]:
        return {
            "agent_id": self.spec.agent_id,
            "model_provenance_id": self.spec.model.provenance_id,
            "node_id": self.node_id,
            "role": self.spec.role,
            "runtime_provenance_id": self.spec.runtime.provenance_id,
        }

    def _next_sequence(self) -> int:
        self._seq = max(self._seq + 1, self.registry.next_sequence(self.node_id))
        return self._seq

    # -- producing artifacts -------------------------------------------------------
    def produce(self, *, workflow_id: str, artifact_type: str, content: dict[str, Any], sequence: int,
                parents: list[str]) -> Produced:
        artifact = sign_artifact(
            network_id=self.network_id, key=self.key, node_id=self.node_id, agent_id=self.spec.agent_id,
            model_provenance_id=self.spec.model.provenance_id, runtime_provenance_id=self.spec.runtime.provenance_id,
            workflow_id=workflow_id, artifact_type=artifact_type, content=canonical_bytes(content),
            created_at=self.clock(), store=self.store,
        )
        signer_seq = self._next_sequence()
        checkpoint = {
            "operation": "recordCheckpoint",
            "checkpoint_id": f"{workflow_id}.cp{sequence}",
            "network_id": self.network_id,
            "workflow": {"workflow_id": workflow_id, "workflow_type": WORKFLOW_TYPE, "sequence": sequence},
            "artifact": {
                "artifact_type": artifact_type,
                "content_hash": artifact.content_hash,
                "content_location": f"local-store:{artifact.content_hash}",
                "format": "application/json",
            },
            "participants": [self.participant()],
            "provenance": {"parent_checkpoint_ids": parents, "method_reference": METHOD_REFERENCE},
            "authorization": {
                "authorization_epoch": self.registry.authorization_epoch,
                "ledger_height": self.registry.height,
                "finality_status": FINALITY_STATUS,
            },
            "signer_sequences": {self.node_id: signer_seq},
            "nonce": hashlib.sha256(f"{self.key.public}|{signer_seq}".encode()).hexdigest()[:32],
            "timestamp": self.clock(),
        }
        signature = self.key.sign(self.network_id, "recordCheckpoint", checkpoint_signing_body(checkpoint))
        checkpoint["signatures"] = [{"signer": self.node_id, "signature": signature}]
        return Produced(artifact, checkpoint, content)

    # -- role actions ------------------------------------------------------------
    def solve(self, task: Task, workflow_id: str, sequence: int, artifact_type: str) -> Produced:
        try:
            result = self.provider.solve(task)
            content = {"task_id": task.task_id, "answer": result["answer"], "rationale": result["rationale"],
                       "served_model": result.get("served_model", self.spec.model.model_id), "error": None}
        except ProviderError as e:
            content = {"task_id": task.task_id, "answer": None, "rationale": "",
                       "served_model": self.spec.model.model_id, "error": str(e)}
        return self.produce(workflow_id=workflow_id, artifact_type=artifact_type, content=content,
                            sequence=sequence, parents=[])

    def review(self, task: Task, hypothesis: SignedArtifact, workflow_id: str, sequence: int,
               parent: str) -> Produced:
        author_key = self.registry.public_key(hypothesis.signer)
        if not verify_artifact(hypothesis, author_key, self.network_id):
            raise ValueError("refusing to review an artifact with an invalid signature")
        hyp_content = json.loads(self.store.get(hypothesis.content_hash))  # integrity-checked read
        try:
            result = self.provider.review(task, hyp_content)
            content = {"task_id": task.task_id, "reviewed_artifact": hypothesis.content_hash,
                       "verdict": result["verdict"], "concerns": result["concerns"],
                       "served_model": result.get("served_model", self.spec.model.model_id), "error": None}
        except ProviderError as e:
            content = {"task_id": task.task_id, "reviewed_artifact": hypothesis.content_hash,
                       "verdict": "unclear", "concerns": [], "served_model": self.spec.model.model_id,
                       "error": str(e)}
        return self.produce(workflow_id=workflow_id, artifact_type="adversarial_review", content=content,
                            sequence=sequence, parents=[parent])

    # -- message handling ----------------------------------------------------------
    def _handle(self, body: dict[str, Any]) -> dict[str, Any]:
        p = body["payload"]
        task = self.tasks[p["task_id"]]
        if body["kind"] == "solve":
            out = self.solve(task, p["workflow_id"], p["sequence"], p["artifact_type"])
        elif body["kind"] == "review":
            art = SignedArtifact(**p["artifact"])
            out = self.review(task, art, p["workflow_id"], p["sequence"], p["parent"])
        else:
            raise ValueError(f"unsupported request kind {body['kind']!r}")
        reply = {"artifact": out.artifact.to_dict(), "checkpoint": out.checkpoint}
        return LocalBus.envelope(self.network_id, self.key, self.node_id, body["sender"], body["kind"] + ".reply",
                                 reply, self.clock())

    def request(self, recipient: str, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        env = LocalBus.envelope(self.network_id, self.key, self.node_id, recipient, kind, payload, self.clock())
        return self.bus.request(env)["payload"]

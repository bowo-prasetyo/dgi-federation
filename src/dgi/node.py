"""A federation node: one operator, one model, one key.

Roles are not part of a node's identity (ADR 0001): for each workflow the
protocol assigns them and issues a task-scoped capability grant, and a node
contributes only under a grant the ledger shows it holds. Without a registered
workflow (ledgers written before ADR 0001), no grant is involved.

A node signs only what it produced itself. Each artifact gets a checkpoint
signed by its producer; a signature means "this node produced this artifact
under this provenance", never "this artifact is correct" (spec §8.13).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Callable

from .affiliations import owner_of
from .artifacts import ArtifactStore, SignedArtifact, sign_artifact, verify_artifact
from .canonical import canonical_bytes, hash_value, parse_json
from .gateway import Gateway, GatewayRefused, NodeAccess
from .gateway.authority import contribution
from .gateways import copies_needed, gateway_of
from .keys import KeyPair
from .local_registry import LocalRegistry
from .provenance import NodeSpec
from .providers import ModelProvider, ProviderError
from .registry import (
    FINALITY_STATUS,
    RegistryError,
    build_withdrawal_request,
    checkpoint_signing_body,
)
from .tasks import Task
from .transport import LocalBus

METHOD_REFERENCE = "dgi-phase1/hypothesis-review-derivation-synthesis@0.2"
WORKFLOW_TYPE = "hypothesis_verification_synthesis"


class LogicalClock:
    """Monotonic integer clock. Deterministic by default for reproducible runs."""

    def __init__(self, start: int = 1_800_000_000, step: int = 1) -> None:
        self._now = start
        self._step = step

    def __call__(self) -> int:
        self._now += self._step
        return self._now


def solution_content(task: Task, provider: ModelProvider, default_model: str, *, sample: int = 0) -> dict[str, Any]:
    """A node's answer to a task, as stored in its artifact and shown to a reviewer.

    Shared by the workflow and by answer recording (``dgi.replay``), so that a
    recorded review was made of exactly the content a live reviewer would see.
    """
    try:
        result = provider.solve(task, sample=sample)
        return {"task_id": task.task_id, "answer": result["answer"], "rationale": result["rationale"],
                "served_model": result.get("served_model", default_model), "error": None}
    except ProviderError as e:
        return {"task_id": task.task_id, "answer": None, "rationale": "", "served_model": default_model,
                "error": str(e)}


class NoAnswer(Exception):
    """The node has no answer or verdict to give for a role it holds (ADR 0004).

    It replies with a signed ``no_answer`` withdrawal instead of an artifact: a liveness
    event, so the role moves on and nothing is checked, scored or counted as wrong.
    """

    def __init__(self, request: dict[str, Any], error: str) -> None:
        super().__init__(error)
        self.request = request


@dataclass
class Produced:
    artifact: SignedArtifact
    checkpoint: dict[str, Any]
    content: dict[str, Any]


class FederationNode:
    def __init__(self, spec: NodeSpec, key: KeyPair, provider: ModelProvider, *, registry: LocalRegistry,
                 store: ArtifactStore | None, bus: LocalBus | None, tasks: dict[str, Task], clock: Callable[[], int],
                 gateway: Gateway | None = None) -> None:
        self.spec = spec
        self.key = key
        self.provider = provider
        self.registry = registry
        self.store = store
        self.gateway = gateway  # with one, the node reaches the store and its model only through it (ADR 0010)
        self.bus = bus
        self.tasks = tasks
        self.clock = clock
        self.network_id = registry.network_id
        self._seq = 0
        # Grant -> the content written under it, for who runs the node and may have to publish it (ADR 0013 §3.2 item 10).
        self.keep: dict[str, bytes] | None = None
        if bus is not None:  # else its messages reach it through gateways (dgi.gateway.mail)
            bus.attach(spec.node_id, self.handle)

    # -- identity helpers ------------------------------------------------------
    @property
    def node_id(self) -> str:
        return self.spec.node_id

    def participant(self, role: str) -> dict[str, str]:
        return {
            "agent_id": self.spec.agent_id,
            "model_provenance_id": self.spec.model.provenance_id,
            "node_id": self.node_id,
            "role": role,
            "runtime_provenance_id": self.spec.runtime.provenance_id,
        }

    def check_grant(self, workflow_id: str, role: str, grant_id: str | None) -> None:
        """Refuse work the ledger does not show this node was assigned (ADR 0001 §5)."""
        if workflow_id not in self.registry.state.workflows:
            if grant_id is not None:
                raise ValueError(f"grant {grant_id} names an unregistered workflow")
            return
        if grant_id is None:
            raise ValueError(f"workflow {workflow_id} is registered: a role grant is required")
        try:
            grant, status = self.registry.grant(workflow_id, grant_id)
        except RegistryError as e:
            raise ValueError(str(e)) from e
        if grant["subject"]["node_id"] != self.node_id or grant["capability"]["action"] != f"contribute:{role}" \
                or status != "active":
            raise ValueError(f"grant {grant_id} does not authorise {self.node_id} to contribute:{role}")

    def _access(self, workflow_id: str, grant_id: str | None) -> NodeAccess | None:
        """The node's way through the gateway for one grant, or None without a gateway."""
        if self.gateway is None:
            return None
        if grant_id is None:
            raise ValueError(f"a gateway allows work only under a role grant; workflow {workflow_id} gave none")
        return self.gateway.access(self.node_id, self.key, workflow_id, grant_id, registry=self.registry)

    def _call_model(self, task: Task, workflow_id: str, grant_id: str | None,
                    call: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        access = self._access(workflow_id, grant_id)
        return call() if access is None else access.call_model(hash_value(task.public_view()), call)

    def _next_sequence(self) -> int:
        self._seq = max(self._seq + 1, self.registry.next_sequence(self.node_id))
        return self._seq

    def _blind(self, workflow_id: str, role: str, artifact_type: str, grant_id: str | None) -> str:
        """256 bits only this node can compute, from a signature it never shows. In a signed content they
        keep the content's hash, which is on the ledger, from giving away an answer someone can guess
        (ADR 0005 §6.2 item 1). Derived, so that a run is reproducible."""
        signature = self.key.sign(self.network_id, "contentBlind", {
            "artifact_type": artifact_type, "grant_id": grant_id, "role": role, "workflow_id": workflow_id})
        return hash_value({"content_blind": signature})[len("sha256:"):]

    # -- producing artifacts -------------------------------------------------------
    def produce(self, *, workflow_id: str, artifact_type: str, content: dict[str, Any], sequence: int,
                parents: list[str], role: str, grant_id: str | None = None) -> Produced:
        content = {**content, "blind": self._blind(workflow_id, role, artifact_type, grant_id)}
        store = self._access(workflow_id, grant_id) or self.store
        artifact = sign_artifact(
            network_id=self.network_id, key=self.key, node_id=self.node_id, agent_id=self.spec.agent_id,
            model_provenance_id=self.spec.model.provenance_id, runtime_provenance_id=self.spec.runtime.provenance_id,
            workflow_id=workflow_id, artifact_type=artifact_type, content=canonical_bytes(content),
            created_at=self.clock(), store=store,
        )
        if self.keep is not None and grant_id is not None:
            self.keep[grant_id] = canonical_bytes(content)
        signer_seq = self._next_sequence()
        authorization: dict[str, Any] = {
            "authorization_epoch": self.registry.authorization_epoch,
            "ledger_height": self.registry.height,
            "finality_status": FINALITY_STATUS,
        }
        if grant_id is not None:
            authorization["capability_grant_id"] = grant_id
        checkpoint: dict[str, Any] = {
            "operation": "recordCheckpoint",
            "checkpoint_id": f"{workflow_id}.cp{sequence}",
            "network_id": self.network_id,
            "workflow": {"workflow_id": workflow_id, "workflow_type": WORKFLOW_TYPE, "sequence": sequence},
            "artifact": {
                "artifact_type": artifact_type,
                "content_hash": artifact.content_hash,
                "content_location": store.location(artifact.content_hash),
                "format": "application/json",
            },
            "participants": [self.participant(role)],
            "provenance": {"parent_checkpoint_ids": parents, "method_reference": METHOD_REFERENCE},
            "authorization": authorization,
            "signer_sequences": {self.node_id: signer_seq},
            "nonce": hashlib.sha256(f"{self.key.public}|{signer_seq}".encode()).hexdigest()[:32],
            "timestamp": self.clock(),
        }
        if self._copies(workflow_id, grant_id):  # who stored it (ADR 0013 §3.1 item 3)
            if store is self.store:
                raise GatewayRefused("refused", "the grant's policy asks for copies at gateways, and the node has none")
            checkpoint["storage"] = store.storage(artifact.content_hash)
        self._sign(checkpoint)
        return Produced(artifact, checkpoint, content)

    def _sign(self, checkpoint: dict[str, Any]) -> None:
        signature = self.key.sign(self.network_id, "recordCheckpoint", checkpoint_signing_body(checkpoint))
        checkpoint["signatures"] = [{"signer": self.node_id, "signature": signature}]

    def store_again(self, checkpoint: dict[str, Any], content: bytes) -> dict[str, Any] | None:
        """The same contribution with receipts the ledger takes, if it refuses those of ``checkpoint`` because a
        gateway was stopped, or two were found to have one owner, since they signed; else None. Raises :class:`GatewayRefused` if too few others store it."""
        wid, grant_id = checkpoint["workflow"]["workflow_id"], checkpoint["authorization"]["capability_grant_id"]
        receipts = checkpoint.get("storage", {}).get("receipts", {})
        good = {g: s for g, s in receipts.items()
                if (gateway_of(self.registry.state, g) or {"stopped_at": 0})["stopped_at"] is None}
        first = {self._owner_of_gateway(g): g for g in sorted(good, reverse=True)}
        good = {g: s for g, s in good.items() if g in first.values()}  # one for each owner (ADR 0014 §3.1 item 3)
        access = self._access(wid, grant_id)
        if len(good) == len(receipts) or access is None:
            return None
        digest = access.put(content, good)  # type: ignore[call-arg]
        unsigned = {k: v for k, v in checkpoint.items() if k != "signatures"}
        again = {**unsigned, "storage": access.storage(digest),
                 "artifact": {**checkpoint["artifact"], "content_location": access.location(digest)}}
        self._sign(again)
        return again

    def _owner_of_gateway(self, gateway_id: str) -> str:
        state = self.registry.state
        return owner_of(state, gateway_of(state, gateway_id)["operator_id"])  # type: ignore[index]

    # -- role actions ------------------------------------------------------------
    def solve(self, task: Task, workflow_id: str, sequence: int, artifact_type: str, *, role: str,
              grant_id: str | None = None) -> Produced:
        self.check_grant(workflow_id, role, grant_id)
        content = self._call_model(task, workflow_id, grant_id,
                                   lambda: solution_content(task, self.provider, self.spec.model.model_id))
        if content["error"] is not None:
            self._no_answer(workflow_id, role, content["error"])
        return self.produce(workflow_id=workflow_id, artifact_type=artifact_type, content=content,
                            sequence=sequence, parents=[], role=role, grant_id=grant_id)

    def review(self, task: Task, hypothesis: SignedArtifact, workflow_id: str, sequence: int,
               parent: str, *, grant_id: str | None = None) -> Produced:
        self.check_grant(workflow_id, "review", grant_id)
        author_key = self.registry.public_key(hypothesis.signer)
        # The ledger's record of it is enough: its author signed the checkpoint that names this content. Else who
        # passes on a signature that doesn't hold could make the reviewer look silent (ADR 0012 §12).
        if not (self._recorded(workflow_id, hypothesis) or verify_artifact(hypothesis, author_key, self.network_id)):
            raise ValueError("refusing to review an artifact with an invalid signature")
        store = self._access(workflow_id, grant_id) or self.store
        hyp_content = parse_json(store.get(hypothesis.content_hash).decode("utf-8"))  # integrity-checked read
        hyp_content.pop("blind", None)  # it says nothing about the answer: no prompt carries it (ADR 0005 §6)
        try:
            result = self._call_model(task, workflow_id, grant_id, lambda: self.provider.review(task, hyp_content))
            content = {"task_id": task.task_id, "reviewed_artifact": hypothesis.content_hash,
                       "verdict": result["verdict"], "concerns": result["concerns"],
                       "own_answer": result.get("own_answer", ""),
                       "served_model": result.get("served_model", self.spec.model.model_id), "error": None}
        except ProviderError as e:
            self._no_answer(workflow_id, "review", str(e))
            content = {"task_id": task.task_id, "reviewed_artifact": hypothesis.content_hash,
                       "verdict": "unclear", "concerns": [], "own_answer": "",
                       "served_model": self.spec.model.model_id,
                       "error": str(e)}
        return self.produce(workflow_id=workflow_id, artifact_type="adversarial_review", content=content,
                            sequence=sequence, parents=[parent], role="review", grant_id=grant_id)

    def _recorded(self, workflow_id: str, hypothesis: SignedArtifact) -> bool:
        wf = self.registry.state.workflows.get(workflow_id)
        return wf is not None and contribution(self.registry.machine, wf, "hypothesis") == hypothesis.content_hash \
            and wf.holder("hypothesis")["node_id"] == hypothesis.signer

    def _no_answer(self, workflow_id: str, role: str, error: str) -> None:
        """Raise :class:`NoAnswer` for a registered workflow. Ledgers written before ADR 0001
        have no grants to withdraw from: there the error stays in the artifact, as before."""
        if workflow_id not in self.registry.state.workflows:
            return
        raise NoAnswer(self._withdrawal(workflow_id, role), error)

    def _copies(self, workflow_id: str, grant_id: str | None) -> int:
        """How many gateways the ledger asks for a receipt from, for what is contributed under the grant."""
        wf = self.registry.state.workflows.get(workflow_id)
        grant = wf.grants.get(grant_id) if wf is not None else None
        return 0 if grant is None else copies_needed(self.registry.state, grant)

    def _withdrawal(self, workflow_id: str, role: str, reason: str = "no_answer") -> dict[str, Any]:
        return build_withdrawal_request(self.network_id, workflow_id=workflow_id, role=role, node_id=self.node_id,
                                        reason=reason, signer_kind="node", signer_id=self.node_id, key=self.key)

    # -- message handling ----------------------------------------------------------
    def _task(self, p: dict[str, Any]) -> Task:
        """The task a request is about: as it carries it, once that is the task the ledger names (ADR 0012 §3.3
        item 15). A task the node has under the same id is used if it is the same: the mock answers are there."""
        view, wf = p.get("task"), self.registry.state.workflows.get(p["workflow_id"])
        held = self.tasks.get(p["task_id"])
        if view is None or wf is None:
            if held is None:
                raise ValueError(f"the request carries no task, and {self.node_id} has none named {p['task_id']}")
            return held
        if hash_value(view) != wf.body["task_hash"]:
            raise ValueError(f"the request's task is not the one workflow {p['workflow_id']} registered")
        return held if held is not None and held.public_view() == view else Task.from_public_view(view)

    def handle(self, body: dict[str, Any]) -> dict[str, Any]:
        """Do what a checked request asks, and return the signed reply."""
        p = body["payload"]
        task = self._task(p)
        try:
            if body["kind"] == "solve":
                out = self.solve(task, p["workflow_id"], p["sequence"], p["artifact_type"],
                                 role=p.get("role", "hypothesis"), grant_id=p.get("grant_id"))
            elif body["kind"] == "review":
                art = SignedArtifact(**p["artifact"])
                out = self.review(task, art, p["workflow_id"], p["sequence"], p["parent"],
                                  grant_id=p.get("grant_id"))
            else:
                raise ValueError(f"unsupported request kind {body['kind']!r}")
            reply: dict[str, Any] = {"artifact": out.artifact.to_dict(), "checkpoint": out.checkpoint}
        except GatewayRefused as e:
            # The node could not do the work: a liveness event, like a model that gives no answer (ADR 0004).
            # If the gateway has stopped the node itself, it takes no reply from it either. Where copies are asked
            # for, the node says so if it was the gateways that failed (ADR 0013 §3.1 item 5).
            failed = e.unavailable and self._copies(p["workflow_id"], p.get("grant_id"))
            reply = {"no_answer": self._withdrawal(p["workflow_id"], p.get("role", "review"),
                                                   "unavailable" if failed else "no_answer"),
                     "error": f"gateway: {e}"}
        except NoAnswer as e:
            reply = {"no_answer": e.request, "error": str(e)}
        return self.reply(body, reply)

    def reply(self, body: dict[str, Any], reply: dict[str, Any]) -> dict[str, Any]:
        p = body["payload"]
        reply.update({k: p[k] for k in ("workflow_id", "grant_id") if p.get(k) is not None})
        return LocalBus.envelope(self.network_id, self.key, self.node_id, body["sender"], body["kind"] + ".reply",
                                 reply, self.clock())

    def give_up(self, body: dict[str, Any], error: str) -> dict[str, Any]:
        """The reply to a request the node can't fulfil: its role moves on at once, and not at its deadline."""
        p = body["payload"]
        return self.reply(body, {"no_answer": self._withdrawal(p["workflow_id"], p["role"]), "error": error})

    def request(self, recipient: str, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        env = LocalBus.envelope(self.network_id, self.key, self.node_id, recipient, kind, payload, self.clock())
        return self.bus.request(env)["payload"]

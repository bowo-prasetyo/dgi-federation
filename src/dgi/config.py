"""Load a federation configuration (TOML) and assemble a local federation.

See ``configs/genesis-mock.toml`` for the format. Secrets never live in the
config: real providers read credentials from the environment.
"""

from __future__ import annotations

import hashlib
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .artifacts import ArtifactStore
from .keys import KeyPair
from .node import FederationNode, LogicalClock
from .provenance import ModelProvenance, NodeSpec, RuntimeProvenance
from .providers import ModelProvider, build_provider
from .registry import LocalRegistry, build_activation, build_registration
from .tasks import Task
from .transport import LocalBus
from .workflow import Workflow

ROLES = ("hypothesis", "review", "synthesis")


@dataclass
class NodeConfig:
    spec: NodeSpec
    provider: dict[str, Any]


@dataclass
class FederationConfig:
    network_id: str
    nodes: list[NodeConfig]
    allow_code_execution: bool
    deterministic_keys: bool

    def node_for(self, role: str) -> NodeConfig:
        return next(n for n in self.nodes if n.spec.role == role)


def load_config(path: Path) -> FederationConfig:
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    nodes = []
    for n in raw.get("nodes", []):
        m, r = n["model"], n.get("runtime", {})
        spec = NodeSpec(
            node_id=n["node_id"],
            operator_id=n["operator_id"],
            role=n["role"],
            model=ModelProvenance(
                model_id=m["model_id"], family=m["family"], provider=m["provider"], version=m.get("version", "unspecified"),
                architecture=m.get("architecture", "unknown"), known_ancestors=tuple(m.get("known_ancestors", [])),
                lineage_status=m.get("lineage_status", "unknown"), weights_hash=m.get("weights_hash"),
            ),
            runtime=RuntimeProvenance(runtime_id=r.get("runtime_id", "dgi-reference-node"), version=r.get("version", "0.1.0"),
                                      image_digest=r.get("image_digest"), sandbox=r.get("sandbox", "none")),
            infrastructure=tuple(n.get("infrastructure", [])),
        )
        nodes.append(NodeConfig(spec=spec, provider=n["provider"]))
    roles = sorted(n.spec.role for n in nodes)
    if roles != sorted(ROLES):
        raise ValueError(f"Phase 1 needs exactly one node per role {ROLES}; got {roles}")
    if len({n.spec.node_id for n in nodes}) != len(nodes):
        raise ValueError("duplicate node_id")
    verification = raw.get("verification", {})
    return FederationConfig(
        network_id=raw["network_id"],
        nodes=nodes,
        allow_code_execution=bool(verification.get("allow_code_execution", False)),
        deterministic_keys=bool(raw.get("deterministic_keys", False)),
    )


@dataclass
class Federation:
    config: FederationConfig
    registry: LocalRegistry
    store: ArtifactStore
    bus: LocalBus
    nodes: dict[str, FederationNode]
    providers: dict[str, ModelProvider]
    workflow: Workflow

    def by_role(self, role: str) -> FederationNode:
        return next(n for n in self.nodes.values() if n.spec.role == role)


def _key(cfg: FederationConfig, state_dir: Path | None, name: str) -> KeyPair:
    if cfg.deterministic_keys:
        # Reproducible demo keys. Anyone can derive them: never use outside local testing.
        return KeyPair.from_seed(hashlib.sha256(f"DGI-DEV-ONLY|{cfg.network_id}|{name}".encode()).digest())
    if state_dir is None:
        return KeyPair.generate()
    path = state_dir / "keys" / f"{name}.key"
    if path.exists():
        return KeyPair.load(path)
    key = KeyPair.generate()
    key.save(path)
    return key


def build_federation(cfg: FederationConfig, tasks: list[Task], *, state_dir: Path | None = None,
                     providers: dict[str, ModelProvider] | None = None) -> Federation:
    registry = LocalRegistry(cfg.network_id, state_dir / "registry.jsonl" if state_dir else None)
    store = ArtifactStore(state_dir / "artifacts" if state_dir else None)
    bus = LocalBus(registry)
    clock = LogicalClock()
    task_map = {t.task_id: t for t in tasks}
    nodes: dict[str, FederationNode] = {}
    built: dict[str, ModelProvider] = {}
    keys: dict[str, KeyPair] = {}  # one key per name, so an operator running several nodes keeps one key

    def key(name: str) -> KeyPair:
        if name not in keys:
            keys[name] = _key(cfg, state_dir, name)
        return keys[name]

    for nc in cfg.nodes:
        spec = nc.spec
        op_key = key(f"operator-{spec.operator_id}")
        node_key = key(f"node-{spec.node_id}")
        existing = registry.state.nodes.get(spec.node_id)
        if existing is None:
            registry.register_node(build_registration(cfg.network_id, spec, op_key, node_key))
            registry.activate_node(build_activation(cfg.network_id, spec.node_id, op_key))
        elif existing.public_key != node_key.public:
            raise ValueError(f"node {spec.node_id} is registered with a different key")
        elif existing.model_provenance_id != spec.model.provenance_id or existing.runtime_provenance_id != spec.runtime.provenance_id:
            raise ValueError(f"node {spec.node_id} provenance changed since registration; "
                             "material changes need a new provenance version (not supported in Phase 1)")
        provider = (providers or {}).get(spec.node_id) or build_provider(spec.model.model_id, spec.model.family, nc.provider)
        built[spec.node_id] = provider
        nodes[spec.node_id] = FederationNode(spec, node_key, provider, registry=registry, store=store, bus=bus,
                                             tasks=task_map, clock=clock)

    def role(r: str) -> FederationNode:
        return next(n for n in nodes.values() if n.spec.role == r)

    workflow = Workflow(registry, role("hypothesis"), role("review"), role("synthesis"),
                        allow_code_execution=cfg.allow_code_execution)
    return Federation(cfg, registry, store, bus, nodes, built, workflow)

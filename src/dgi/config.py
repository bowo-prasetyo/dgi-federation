"""Load a federation configuration (TOML) and assemble a local federation.

See ``configs/genesis-mock.toml`` for the format. Secrets never live in the
config: real providers read credentials from the environment.
"""

from __future__ import annotations

import hashlib
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from .artifacts import ArtifactStore
from .keys import KeyPair
from .node import FederationNode, LogicalClock
from .provenance import ModelProvenance, NodeSpec, RuntimeProvenance, derive_runtime, provenance_differences
from .providers import ModelProvider, build_provider
from .registry import LocalRegistry, build_activation, build_provenance_update, build_registration
from .tasks import Task
from .transport import LocalBus
from .verification import code_pytest
from .workflow import Workflow

ROLES = ("hypothesis", "review", "synthesis")

# Provenance fields the software derives from what actually runs. A config
# cannot set them: a declared prompt hash would be a claim, not a measurement.
DERIVED_MODEL_FIELDS = ("system_prompt_hash", "prompt_template_version", "inference_config_hash", "provider_sdk")
DERIVED_RUNTIME_FIELDS = ("version", "software_hash", "dependencies", "verification_policy")


class ProvenanceChanged(ValueError):
    """A node's provenance differs from its registered version, and no update was accepted."""

    def __init__(self, node_id: str, changed: list[str]) -> None:
        self.node_id, self.changed = node_id, changed
        super().__init__(
            f"node {node_id} provenance changed since its registered version: {', '.join(changed)}. "
            "Results produced before and after the change are not comparable. To record the change as a "
            "new provenance version in the ledger, rerun with --accept-provenance-change "
            "(or use a new state directory).")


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
        for table, derived in (("model", DERIVED_MODEL_FIELDS), ("runtime", DERIVED_RUNTIME_FIELDS)):
            bad = sorted(set(n.get(table, {})) & set(derived))
            if bad:
                raise ValueError(f"node {n.get('node_id')}: {table}.{', '.join(bad)} cannot be set in the config; "
                                 "these are derived from the running setup")
        spec = NodeSpec(
            node_id=n["node_id"],
            operator_id=n["operator_id"],
            role=n["role"],
            model=ModelProvenance(
                model_id=m["model_id"], family=m["family"], provider=m["provider"], version=m.get("version", "unspecified"),
                architecture=m.get("architecture", "unknown"), known_ancestors=tuple(m.get("known_ancestors", [])),
                lineage_status=m.get("lineage_status", "unknown"), weights_hash=m.get("weights_hash"),
            ),
            runtime=RuntimeProvenance(runtime_id=r.get("runtime_id", "dgi-reference-node"), version="derived",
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


def verification_policy(cfg: FederationConfig) -> dict[str, str | int | bool]:
    """The verification and execution policy, recorded in every node's runtime provenance."""
    policy: dict[str, str | int | bool] = {"code_execution": cfg.allow_code_execution}
    if cfg.allow_code_execution:
        policy.update({
            "code_isolation": "subprocess with rlimits (not a security sandbox)",
            "code_timeout_seconds": code_pytest.TIMEOUT_SECONDS,
            "code_memory_limit_bytes": code_pytest.MEMORY_LIMIT_BYTES,
            "code_cpu_limit_seconds": code_pytest.CPU_LIMIT_SECONDS,
        })
    return policy


def effective_spec(spec: NodeSpec, provider: ModelProvider, cfg: FederationConfig) -> NodeSpec:
    """The declared spec plus the provenance derived from what will actually run."""
    return replace(spec, model=spec.model.with_behaviour(provider.describe()),
                   runtime=derive_runtime(spec.runtime, verification_policy(cfg)))


def build_federation(cfg: FederationConfig, tasks: list[Task], *, state_dir: Path | None = None,
                     providers: dict[str, ModelProvider] | None = None,
                     accept_provenance_change: bool = False) -> Federation:
    """Assemble the federation.

    A node whose provenance (declared or derived) differs from its registered
    version is refused unless ``accept_provenance_change``; then the change is
    recorded in the ledger as a new provenance version, signed by the operator.
    """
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
        provider = (providers or {}).get(nc.spec.node_id) or \
            build_provider(nc.spec.model.model_id, nc.spec.model.family, nc.provider)
        spec = effective_spec(nc.spec, provider, cfg)
        op_key = key(f"operator-{spec.operator_id}")
        node_key = key(f"node-{spec.node_id}")
        existing = registry.state.nodes.get(spec.node_id)
        if existing is None:
            registry.register_node(build_registration(cfg.network_id, spec, op_key, node_key))
            registry.activate_node(build_activation(cfg.network_id, spec.node_id, op_key))
        elif existing.public_key != node_key.public:
            raise ValueError(f"node {spec.node_id} is registered with a different key")
        elif (existing.model_provenance_id, existing.runtime_provenance_id) != \
                (spec.model.provenance_id, spec.runtime.provenance_id):
            if not accept_provenance_change:
                raise ProvenanceChanged(spec.node_id,
                                        provenance_differences(existing.model, spec.model.to_dict(), "model")
                                        + provenance_differences(existing.runtime, spec.runtime.to_dict(), "runtime"))
            registry.update_provenance(build_provenance_update(cfg.network_id, spec, op_key, existing))
        built[spec.node_id] = provider
        nodes[spec.node_id] = FederationNode(spec, node_key, provider, registry=registry, store=store, bus=bus,
                                             tasks=task_map, clock=clock)

    def role(r: str) -> FederationNode:
        return next(n for n in nodes.values() if n.spec.role == r)

    workflow = Workflow(registry, role("hypothesis"), role("review"), role("synthesis"),
                        allow_code_execution=cfg.allow_code_execution)
    return Federation(cfg, registry, store, bus, nodes, built, workflow)

"""Load a federation configuration (TOML) and assemble a local federation.

See ``configs/genesis-mock.toml`` (three nodes, fixed roles) and
``configs/pool-mock.toml`` (a pool with task-scoped role assignment, ADR 0001)
for the format. Secrets never live in the config: real providers read
credentials from the environment.

Roles: a node's ``role`` is only used by ``[selection] mode = "fixed"`` (the
pre-ADR setup, kept as experiment configuration A). In every other mode the
protocol draws the roles for each workflow. A config with no ``[selection]``
table whose nodes declare exactly one hypothesis, one review and one
synthesis/derivation node keeps the fixed setup, so existing configs behave as
before. Any other config without a mode gets ``paired_contributors``, the default
since ADR 0001 §14.8.
"""

from __future__ import annotations

import hashlib
import os
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from .artifacts import ArtifactStore
from .consensus import Genesis
from .gateway import Gateway, GatewayPolicy, OrdererSource
from .keys import KeyPair
from .node import FederationNode, LogicalClock
from .environment import check_checker
from .provenance import (SYNTHETIC_DATA_VALUES, ModelProvenance, NodeSpec, RuntimeProvenance, dependency_versions,
                         derive_runtime, provenance_differences, software_hash)
from .providers import ModelProvider, build_provider
from .registry import (
    LocalRegistry,
    build_activation,
    build_checker_registration,
    build_provenance_update,
    build_registration,
    build_requester_registration,
    build_supplier_registration,
)
from .selection import FIXED_ROLE_ALIASES, ROLES, TASK_KINDS, SelectionConfig
from .tasks import Task
from .transport import LocalBus
from .verification import code_pytest
from .workflow import Requester, Workflow

REQUESTER_ID = "requester-local"
GATEWAY_ID = "gateway-1"  # the one gateway of a federation that runs with [gateway] enabled (ADR 0010)
# Checkers attest the checks the state machine does not settle itself (ADR 0007 §7.4, Amendment 8).
# Their operators run no nodes, so they never hold a solving role in a workflow (§7.4 item 3). A
# config may name its own under [[checkers]]; these are used when it names none.
DEFAULT_CHECKERS = (("checker-1", "checker-operator-1"), ("checker-2", "checker-operator-2"))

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
    selection: SelectionConfig = field(default_factory=SelectionConfig)
    baseline_node: str = ""  # node whose model the single-model baselines use
    code_sandbox: str = "bubblewrap"  # where model-written code runs: "bubblewrap" or "none" (code_pytest)
    checkers: tuple[tuple[str, str], ...] = DEFAULT_CHECKERS  # (checker_id, operator_id)
    gateway: bool = False  # nodes reach their models and the artifact store through a gateway (ADR 0010)

    def baseline_node_id(self) -> str:
        """The node whose model the single-model baselines use: ``[evaluation] baseline_node``,
        else the configured hypothesis node, else the first node."""
        if self.baseline_node:
            return self.baseline_node
        try:
            return self.node_for("hypothesis").spec.node_id
        except StopIteration:
            return self.nodes[0].spec.node_id

    def node_for(self, role: str) -> NodeConfig:
        """The node configured with ``role`` (fixed-role configs). ``derivation`` and
        the older name ``synthesis`` are the same role."""
        role = FIXED_ROLE_ALIASES.get(role, role)
        return next(n for n in self.nodes if FIXED_ROLE_ALIASES.get(n.spec.role) == role)


def _selection(raw: dict[str, Any], nodes: list[NodeConfig]) -> SelectionConfig:
    table = dict(raw.get("selection", {}))
    unknown = set(table) - {"mode", "independence", "insufficient_policy", "seed_delay", "beacon_seed",
                            "reviewer_min_reviews",
                            "reviewer_max_missed_permille", "reviewer_max_false_rejection_permille",
                            "contributor_min_contributions", "contributor_min_right_permille",
                            "contributor_min_operators", "contributor_paired_min_discordant",
                            "contributor_paired_max_p_permille", "pair_min_pairs", "pair_max_p_permille",
                            "rescue_min_failures", "rescue_max_p_permille",
                            "acceptance", "deadline", "liveness_min_assigned", "liveness_max_missed_permille"}
    if unknown:
        raise ValueError(f"unknown [selection] keys: {', '.join(sorted(unknown))}")
    by_role: dict[str, list[str]] = {}
    for n in nodes:
        if n.spec.role:
            if n.spec.role not in FIXED_ROLE_ALIASES:
                raise ValueError(f"node {n.spec.node_id}: unknown role {n.spec.role!r}")
            by_role.setdefault(FIXED_ROLE_ALIASES[n.spec.role], []).append(n.spec.node_id)
    complete = sorted(by_role) == sorted(ROLES) and all(len(v) == 1 for v in by_role.values())
    mode = table.pop("mode", "fixed" if complete and len(nodes) == 3 else "paired_contributors")
    if mode == "fixed" and not complete:
        raise ValueError(f"selection mode 'fixed' needs exactly one node per role {ROLES}; got "
                         + ", ".join(f"{r}={v}" for r, v in sorted(by_role.items())))
    return SelectionConfig(mode=mode, fixed_roles={r: v[0] for r, v in by_role.items()} if complete else {},
                           **{k: (int(v) if k not in ("independence", "insufficient_policy", "beacon_seed", "acceptance")
                                     else str(v))
                              for k, v in table.items()})


def _check_lineage(node_id: str, m: ModelProvenance) -> None:
    """A lineage declaration must say what it rests on (spec §4.4).

    ``declared`` needs the base model named (``known_ancestors``): the rule in the pool configs is that the
    model card names the base model and its maker. Training on other models' outputs is recorded with
    ``synthetic_data``; named teachers go in ``synthetic_teachers`` and count as ancestry.
    """
    if m.lineage_status not in ("declared", "partial", "unknown"):
        raise ValueError(f"node {node_id}: lineage_status must be declared, partial or unknown")
    if m.lineage_status == "declared" and not m.known_ancestors:
        raise ValueError(f"node {node_id}: lineage_status \"declared\" needs known_ancestors (the base model)")
    if m.synthetic_data is not None and m.synthetic_data not in SYNTHETIC_DATA_VALUES:
        raise ValueError(f"node {node_id}: synthetic_data must be one of {', '.join(SYNTHETIC_DATA_VALUES)}")
    named = m.synthetic_data == "teachers_named"
    if named != bool(m.synthetic_teachers):
        raise ValueError(f"node {node_id}: synthetic_teachers is required exactly when synthetic_data is "
                         "\"teachers_named\"")


def load_config(path: Path, *, least: int = 3) -> FederationConfig:
    """``least``: how many nodes it names at least. Three make a federation; whoever runs one in another's network, or only
    checks, names fewer."""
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
            role=n.get("role", ""),
            model=ModelProvenance(
                model_id=m["model_id"], family=m["family"], provider=m["provider"], version=m.get("version", "unspecified"),
                architecture=m.get("architecture", "unknown"), known_ancestors=tuple(m.get("known_ancestors", [])),
                lineage_status=m.get("lineage_status", "unknown"), weights_hash=m.get("weights_hash"),
                lineage_source=m.get("lineage_source"), synthetic_data=m.get("synthetic_data"),
                synthetic_teachers=tuple(m["synthetic_teachers"]) if "synthetic_teachers" in m else None,
            ),
            runtime=RuntimeProvenance(runtime_id=r.get("runtime_id", "dgi-reference-node"), version="derived",
                                      image_digest=r.get("image_digest"), sandbox=r.get("sandbox", "none")),
            infrastructure=tuple(n.get("infrastructure", [])),
            capabilities=tuple(n.get("capabilities", TASK_KINDS)),
        )
        _check_lineage(spec.node_id, spec.model)
        bad = [c for c in spec.capabilities if c not in TASK_KINDS] or \
            (["(none)"] if not spec.capabilities else []) or \
            (["(duplicates)"] if len(set(spec.capabilities)) != len(spec.capabilities) else [])
        if bad:
            raise ValueError(f"node {spec.node_id}: capabilities must be distinct kinds from {TASK_KINDS}; "
                             f"got {', '.join(bad)}")
        nodes.append(NodeConfig(spec=spec, provider=n["provider"]))
    if len(nodes) < least:
        raise ValueError("a federation needs at least three nodes (hypothesis, derivation and review)" if least == 3
                         else f"the config names {len(nodes)} nodes, and at least {least} is needed")
    if len({n.spec.node_id for n in nodes}) != len(nodes):
        raise ValueError("duplicate node_id")
    verification = raw.get("verification", {})
    baseline = str(raw.get("evaluation", {}).get("baseline_node", ""))
    if baseline and baseline not in {n.spec.node_id for n in nodes}:
        raise ValueError(f"[evaluation] baseline_node {baseline!r} is not a node in this config")
    allow_code = bool(verification.get("allow_code_execution", False))
    code_sandbox = str(verification.get("code_sandbox", "bubblewrap"))
    if code_sandbox not in code_pytest.SANDBOXES:
        raise ValueError(f"[verification] code_sandbox must be one of {', '.join(code_pytest.SANDBOXES)}; "
                         f"got {code_sandbox!r}")
    if allow_code:
        code_pytest.use_sandbox(code_sandbox)  # refuses here, before any run, if the sandbox cannot run
    checkers = tuple((str(c["checker_id"]), str(c["operator_id"])) for c in raw.get("checkers", [])) \
        or DEFAULT_CHECKERS
    node_operators = {n.spec.operator_id for n in nodes}
    if len({c for c, _ in checkers}) != len(checkers) or len({o for _, o in checkers}) < 2 \
            or any(o in node_operators for _, o in checkers):
        raise ValueError("[[checkers]] needs distinct checker ids under at least two operators that run no nodes "
                         "(ADR 0007 §7.4 items 2 and 3)")
    gateway = raw.get("gateway", {})
    if set(gateway) - {"enabled"} or not isinstance(gateway.get("enabled", False), bool):
        raise ValueError("[gateway] takes one key, enabled, true or false")
    return FederationConfig(
        network_id=raw["network_id"],
        nodes=nodes,
        allow_code_execution=allow_code,
        code_sandbox=code_sandbox,
        deterministic_keys=bool(raw.get("deterministic_keys", False)),
        selection=_selection(raw, nodes),
        baseline_node=baseline,
        checkers=checkers,
        gateway=gateway.get("enabled", False),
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
    requester: Requester
    operator_keys: dict[str, KeyPair] = field(default_factory=dict, repr=False)
    gateway: Gateway | None = None

    def register_supplier(self, supplier_id: str, supplier_key: KeyPair) -> None:
        """Register a calibration supplier under the operator of the federation's requester, so the
        sets it commits are run, and held, by that operator's workflows (ADR 0007 §33.3 items 1 and 2)."""
        operator_id = self.registry.state.requester_operators[REQUESTER_ID]
        self.registry.register_supplier(build_supplier_registration(
            self.config.network_id, supplier_id=supplier_id, supplier_key=supplier_key, operator_id=operator_id,
            operator_key=self.operator_keys[operator_id]))

    def by_role(self, role: str) -> FederationNode:
        """The node *configured* with a role (fixed-role configs only)."""
        return self.nodes[self.config.node_for(role).spec.node_id]

    def baseline(self) -> FederationNode:
        return self.nodes[self.config.baseline_node_id()]


def gateway_log(state_dir: Path, gateway_id: str) -> Path:
    return state_dir / "gateway" / f"{gateway_id}.jsonl"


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
            "code_isolation": code_pytest.ISOLATION[cfg.code_sandbox],
            "code_timeout_seconds": code_pytest.TIMEOUT_SECONDS,
            "code_memory_limit_bytes": code_pytest.MEMORY_LIMIT_BYTES,
            "code_cpu_limit_seconds": code_pytest.CPU_LIMIT_SECONDS,
        })
    return policy


def effective_spec(spec: NodeSpec, provider: ModelProvider, cfg: FederationConfig) -> NodeSpec:
    """The declared spec plus the provenance derived from what will actually run."""
    return replace(spec, model=spec.model.with_behaviour(provider.describe()),
                   runtime=derive_runtime(spec.runtime, verification_policy(cfg)))


def checker_environment(cfg: FederationConfig) -> dict[str, Any]:
    """The environment objective checks run in, named in every synthesis record (ADR 0001 §8)."""
    return {"software_hash": software_hash(), "dependencies": dict(dependency_versions()),
            "verification_policy": verification_policy(cfg)}


def build_federation(cfg: FederationConfig, tasks: list[Task], *, state_dir: Path | None = None,
                     providers: dict[str, ModelProvider] | None = None,
                     accept_provenance_change: bool = False, run_label: str = "",
                     clock: bool = False,
                     checker_operators: tuple[tuple[str, str], ...] | None = None,
                     beacon: Any = None, time_source: Any = None, beacon_source: Any = None) -> Federation:
    """Assemble the federation.

    A node whose provenance (declared or derived) differs from its registered
    version is refused unless ``accept_provenance_change``; then the change is
    recorded in the ledger as a new provenance version, signed by the operator.

    ``clock``: run the ledger in clock mode, where empty blocks let time pass (ADR 0007 §11.6
    item 2). The default, replay mode, reproduces Phase 1.

    With ``DGI_ORDERER=cometbft`` in the environment, the ledger is ordered by four local CometBFT
    validators started for this federation (ADR 0007 §19; :mod:`dgi.cometbft.orderer`) in place
    of the single-validator orderer. It needs the extra ``cometbft`` and ``DGI_COMETBFT_BIN``,
    and keeps nothing between runs, so it takes no ``state_dir``.

    ``checker_operators``: the genesis's list of checker operators (Amendment 10). By default, the
    operators of the config's checkers, with their keys; ``()`` for the open mode (Amendment 8).
    """
    if cfg.checkers:
        check_checker()  # before anything starts, not at the first attestation (ADR 0016 §15)
    keys: dict[str, KeyPair] = {}  # one key per name, so an operator running several nodes keeps one key

    def key(name: str) -> KeyPair:
        if name not in keys:
            keys[name] = _key(cfg, state_dir, name)
        return keys[name]

    if checker_operators is None:
        checker_operators = tuple((op, key(f"operator-{op}").public)
                                  for op in sorted({op for _, op in cfg.checkers}))
    orderer = None
    kind = os.environ.get("DGI_ORDERER", "single")
    if kind == "cometbft":
        if state_dir is not None:
            raise ValueError("DGI_ORDERER=cometbft keeps no ledger between runs: give no state directory")
        from .cometbft.orderer import start_network_orderer
        orderer = start_network_orderer(cfg.network_id, clock=clock, checker_operators=checker_operators,
                                        beacon=beacon)
    elif kind != "single":
        raise ValueError(f"DGI_ORDERER must be single or cometbft, not {kind!r}")
    # ``beacon``: a drand network's chain information (ADR 0009), with ``time_source`` the in-process
    # engine's clock in milliseconds; by default the stand-in, and the wall clock.
    registry = LocalRegistry(cfg.network_id, state_dir / "registry.jsonl" if state_dir else None, clock=clock,
                             orderer=orderer, genesis=Genesis(cfg.network_id, checker_operators=checker_operators,
                                                              beacon=beacon), time_source=time_source)
    store = ArtifactStore(state_dir / "artifacts" if state_dir else None)
    gateway = None
    if cfg.gateway:
        gateway_key = key(f"gateway-{GATEWAY_ID}")
        gateway = Gateway(GatewayPolicy(cfg.network_id, ((GATEWAY_ID, gateway_key.public),)), GATEWAY_ID, gateway_key,
                          OrdererSource(registry.orderer), store=store,
                          log_path=gateway_log(state_dir, GATEWAY_ID) if state_dir else None)
    bus = LocalBus(registry, gateway)
    clock = LogicalClock()
    task_map = {t.task_id: t for t in tasks}
    nodes: dict[str, FederationNode] = {}
    built: dict[str, ModelProvider] = {}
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
        elif sorted(existing.declared_capabilities) != sorted(spec.capabilities):
            raise ValueError(f"node {spec.node_id} declares capabilities {sorted(spec.capabilities)}, but it is "
                             f"registered with {sorted(existing.declared_capabilities)}; Phase 1 has no operation "
                             "to change them (use a new state directory)")
        elif (existing.model_provenance_id, existing.runtime_provenance_id) != \
                (spec.model.provenance_id, spec.runtime.provenance_id):
            if not accept_provenance_change:
                raise ProvenanceChanged(spec.node_id,
                                        provenance_differences(existing.model, spec.model.to_dict(), "model")
                                        + provenance_differences(existing.runtime, spec.runtime.to_dict(), "runtime"))
            registry.update_provenance(build_provenance_update(cfg.network_id, spec, op_key, existing))
        built[spec.node_id] = provider
        nodes[spec.node_id] = FederationNode(spec, node_key, provider, registry=registry, store=store, bus=bus,
                                             tasks=task_map, clock=clock, gateway=gateway)

    requester = Requester(REQUESTER_ID, key("requester"), bus, cfg.network_id, clock)
    if cfg.nodes and REQUESTER_ID not in registry.state.requester_operators:
        # A requester of workflows with a real check is tied to a registered operator (ADR 0007
        # §11.4 item 2): here the operator of the first node.
        operator_id = cfg.nodes[0].spec.operator_id
        registry.register_requester(build_requester_registration(
            cfg.network_id, requester_id=REQUESTER_ID, requester_key=requester.key, operator_id=operator_id,
            operator_key=key(f"operator-{operator_id}")))
    checkers = []
    for checker_id, operator_id in cfg.checkers:
        checker_key = key(f"checker-{checker_id}")
        if checker_id not in registry.state.checkers:
            registry.register_checker(build_checker_registration(
                cfg.network_id, checker_id=checker_id, checker_key=checker_key, operator_id=operator_id,
                operator_key=key(f"operator-{operator_id}"), environment=checker_environment(cfg)))
        elif registry.state.checkers[checker_id]["public_key"] != checker_key.public:
            raise ValueError(f"checker {checker_id} is registered with a different key")
        checkers.append((checker_id, checker_key))
    workflow = Workflow(registry, store, nodes, requester, cfg.selection,
                        allow_code_execution=cfg.allow_code_execution, checker_environment=checker_environment(cfg),
                        run_label=run_label, checkers=checkers, gateway=gateway)
    if beacon is not None:
        # The runner relays the rounds its network waits on (ADR 0009 §3 item 5): from drand's relays
        # unless ``beacon_source`` names another source, such as a test beacon.
        from .beacon import HttpRelay, relays_from_env

        workflow.beacon_source = beacon_source if beacon_source is not None else HttpRelay(beacon, relays_from_env())
    operator_keys = {name.removeprefix("operator-"): k for name, k in keys.items() if name.startswith("operator-")}
    return Federation(cfg, registry, store, bus, nodes, built, workflow, requester, operator_keys, gateway)

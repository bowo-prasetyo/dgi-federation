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

Task-scoped role assignment (ADR 0001) adds ``registerWorkflow``,
``beaconRound``, ``roleAssignment``, ``recordWithdrawal`` and
``recordSynthesis``. The registry **recomputes** every draw, replacement and
capability grant from its own state and rejects a record that differs, so an
assignment in the ledger is one anyone can reproduce. Checkpoints of a
registered workflow must present a matching, unused, unrevoked grant. Ledgers
written before these operations replay unchanged.

Checkpoints are validated against the provenance version current at their
position in the log, so checkpoints recorded before an update stay valid on
replay, and a node cannot sign under provenance it no longer declares.

ADR 0007 splits it in two (§3). :class:`StateMachine` holds the state and every
rule, and applies one ordered operation at a time. The ordering layer, the
single-validator orderer of :mod:`dgi.orderer`, puts operations in blocks and
stores them. :class:`LocalRegistry` is what clients use: it submits an operation
and waits for its block. The hash-chained log above is kept as a view of the
applied operations (§3.5).

Forced inclusion (§10.6) adds what the state machine knows about roles with a
deadline: which are open (``RegistryState.open_grants``), the cap on them
(``G_max``, refused with ``CODE_AT_CAP``), which role a deadline-sensitive
operation is for (:meth:`StateMachine.role_of`), and the ``inclusionReports``
operation, checked by the application and recorded in its block but not in the
Phase 1 log. A workflow ends when a withdrawal finds no replacement or its first
synthesis is recorded; the end takes effect at the end of the block, where the
workflow's grants still active are closed. A grant past its expiry leaves the
open grants at the end of the block it expires in (ADR 0007 §15, Amendment 4).
``roleAssignment``, ``recordWithdrawal`` and ``assignCorroboration``
may carry only their request (§11.2): the state machine works out the rest at
the operation's position, and the Phase 1 log still shows the full payload.
"""

from __future__ import annotations

import bisect
import json
import os
import re
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from . import acceptance, calibration, records, schemas, selection
from .beacon import DRAND, DRAW, POINTS, BeaconRules, DrandChain
from .canonical import content_hash, hash_value
from .consensus import ConsensusParams, answer_role_key, beacon_round_key, role_key
from .keys import KeyPair, verify
from .nodes import LEDGER_REASONS, NodeRules
from .provenance import NodeSpec, provenance_differences
from .statetree import (
    RecordsDict,
    TrackedDict,
    TrackedList,
    TrackedSet,
    collection_leaves,
)
from .tasks import Task
from .validators import ValidatorRules
from .verification import (
    COMPARISON_KEYS,
    CheckResult,
    bounded,
    check,
    check_is_derivable,
    comparison_task,
)

GENESIS_HASH = "sha256:" + "0" * 64
# A checkpoint names a committed height, final under §6.1 (Amendment 19, §36.3 item 8). Ledgers written
# before it said "local_mock", accepted only under ``ConsensusParams.local_mock_finality``.
FINALITY_STATUS = "finalized"
LEGACY_FINALITY_STATUS = "local_mock"
GRANT_TTL = 10_000  # ledger heights a role grant stays valid (protocol-defined expiry, ADR 0001 §5)
MAX_SEED_DELAY = 16
# Why a role moved on without the holder's contribution (ADR 0004). Each is a liveness
# event, never an epistemic result, and each names who may record it:
#   withdrawn        the node's operator, signed with the operator's key;
#   no_answer        the node itself, signed with its key: it replied without an answer or
#                    a verdict (for example its model failed);
#   missed_deadline  anyone, unsigned: the registry checks it against its own height (the
#                    grant expired with nothing recorded). A requester's claim that a node
#                    was unavailable is no longer accepted: it could swap a role holder.
WITHDRAWAL_REASONS = ("withdrawn", "no_answer", "missed_deadline", "suspended", "exited", "revoked")
# Commit and reveal (ADR 0007 §7, §11.3 to §11.5). A salt shorter than this is refused: a check
# on mistakes, not on entropy (§11.5.1 item 6).
MIN_SALT_HEX = 32  # 128 bits
MAX_SALT_HEX = 128
CHECKS_COMMITMENT = "dgi-checks-commitment-v1"
# The missed-reveal gate (§11.4 item 3): once the requesters of an operator have this many
# workflows with a real check past their reveal deadline, an operator with more than this share
# missed may not register new ones.
REVEAL_GATE_MIN = 20
REVEAL_GATE_PERMILLE = 100
# Settlement (ADR 0007 §7.4, §11.5.2, §11.6 item 8). A check the bounded comparison does not settle
# is settled by checker attestations: at least this many operators agreeing, who outnumber the
# operators behind any other outcome. A workflow's requirements may ask for more.
MIN_ATTESTATIONS = 2
OUTCOMES = ("passed", "failed", "error", "not_applicable", "skipped")
MAX_ATTESTED_TEXT = 2000  # characters of an attested method or detail
# No identity test under the stand-in beacon (§11.5.1 item 9): a network that names the stand-in has
# no beacon round r* to draw points from, so a comparison of expressions with variables is not
# covered and falls back to attestation. A network whose genesis names drand runs the test on the
# round r* its reveal named (ADR 0009 §3 item 7; :meth:`StateMachine._points_beacon`).
IDENTITY_TEST_BEACON = None
# Where a named drand round sorts among forced operations: after every role's (ADR 0009 §3 item 5).
BEACON_ROUND_ORDER = 2 ** 62


class RegistryError(ValueError):
    """An operation was rejected. The registry state is unchanged."""


class CapError(RegistryError):
    """A draw refused at the open-role cap (§10.6.3 item 11): rejected with ``CODE_AT_CAP``. The
    same request may be submitted again once a role closes (§11.2 item 4)."""


@dataclass
class NodeRecord:
    node_id: str
    operator_id: str
    public_key: str
    status: str  # Registered | Active | Exited; Suspended is read against the height (Amendment 19, dgi.nodes)
    model: dict[str, Any]
    model_provenance_id: str
    runtime: dict[str, Any]
    runtime_provenance_id: str
    infrastructure: list[str]
    provenance_version: int = 1
    # One entry per version: {"version", "height", "model_provenance_id", "runtime_provenance_id", "changed_fields"}
    provenance_history: list[dict[str, Any]] = field(default_factory=list)
    # Kinds of task the node declares it can handle. None: registered before
    # capabilities were declared, read as every kind.
    capabilities: list[str] | None = None
    # The lifecycle (Amendment 19, §36.3): suspensions in force or not yet lifted, by authority
    # ("operator", "validators") -> {"reason_hash", "from", "until"}; every key the node has held,
    # [height from which it held, key]; the versions its operator's and the validators' operations
    # name, each the next; the height of its exit.
    suspensions: dict[str, dict[str, Any]] = field(default_factory=dict)
    key_history: list[list[Any]] = field(default_factory=list)
    operator_version: int = 0
    validators_version: int = 0
    exited_at: int | None = None

    @property
    def declared_capabilities(self) -> list[str]:
        return list(self.capabilities) if self.capabilities is not None else list(selection.TASK_KINDS)


@dataclass
class WorkflowState:
    """A registered workflow and everything the ledger records about its roles."""

    workflow_id: str
    height: int  # h: the pool is frozen here
    body: dict[str, Any]
    pool: list[dict[str, Any]]
    pool_hash: str
    assignment: dict[str, Any] | None = None  # the roleAssignment payload
    outcome: str | None = None  # assigned | assigned_weaker | insufficient | unassigned (Amendment 15)
    current: list[dict[str, str]] = field(default_factory=list)  # role holders now, after replacements
    weakened: list[str] = field(default_factory=list)
    withdrawn_operators: set[str] = field(default_factory=set)
    withdrawals: list[dict[str, Any]] = field(default_factory=list)
    grants: dict[str, dict[str, Any]] = field(default_factory=dict)
    # grant_id -> active | used | revoked | closed (its workflow ended, ADR 0007 §15). A grant past
    # its expiry keeps its status: expiry is read from its constraints.
    grant_status: dict[str, str] = field(default_factory=dict)
    contributed: dict[str, int] = field(default_factory=dict)  # role -> height its contribution was recorded
    syntheses: list[dict[str, Any]] = field(default_factory=list)
    # The operation ids of the syntheses recorded, the one-time key of ``recordSynthesis`` (Amendment 13).
    synthesis_ids: set[str] = field(default_factory=set)
    calibration_set: str | None = None  # set once its calibration set is revealed (ADR 0001 §17)
    corroboration: dict[str, Any] | None = None  # the third-solver draw, once asked for (ADR 0005)
    sealed_score: dict[str, bool | None] | None = None  # role -> right, once scored on a sealed answer (§18)
    # Commit and reveal (ADR 0007 §7, §11.5.2), for a workflow with a real check; None otherwise:
    #   closed_at        h_close, the block after which no role of the workflow is open (§11.3)
    #   answer_deadline  the height at which an answer not on the ledger is recorded missed
    #   answer_roles     role -> grant_id, node_id, content_hash: the solving roles that contributed
    #   answers          role -> {"text", "height"}: published, or carried in the reveal
    #   missed           the roles whose answer was recorded missed at the answer deadline
    #   settled_at       the settlement height (§11.4 item 1)
    #   reveal_deadline  settled_at + the reveal window: the first height at which it is missed
    #   revealed         {"height", "checks", "salt"} once revealed
    #   missed_reveal    True once ``missedReveal`` is applied: the workflow ends with no status
    # and settlement (§11.5.2 items 2 to 4):
    #   outcomes         role -> {"result": the check result, "settled_by", "settled_at", ...}: final
    #   attest_roles     the roles whose check the bounded comparison did not settle, fixed at the
    #                    end of the reveal's block; their outcomes are attested
    #   attestations     [{"checker_id", "operator_id", "outcomes", "height"}], each kept
    #   outcomes_settled_at  the block in which the last outcome settled: records update in it
    #   synthesis_deadline   outcomes_settled_at + the synthesis window
    #   missed_synthesis     once ``missedSynthesis`` is applied: {"height", "status", ...}
    checks: dict[str, Any] | None = None
    # Retirement (Amendment 14, §31): the ids of the workflow's checkpoints, which leave the state with
    # it; and the height at which it ended (None while it runs). The schedule may still name it after
    # it retires (Amendment 16, §33.3 item 5).
    checkpoint_ids: list[str] = field(default_factory=list)
    ended_at: int | None = None
    # Grants the validators revoked (Amendment 19, §36.3 item 5): never usable again; each role moves
    # on by a withdrawal the ledger signs.
    authority_revoked: list[str] = field(default_factory=list)

    @property
    def requirements(self) -> dict[str, Any]:
        return self.body["requirements"]

    def holder(self, role: str) -> dict[str, str] | None:
        return next((a for a in self.current if a["role"] == role), None)


@dataclass
class RegistryState:
    height: int = 0
    head_hash: str = GENESIS_HASH
    authorization_epoch: int = 0
    operators: dict[str, str] = field(default_factory=dict)  # operator_id -> public key
    nodes: dict[str, NodeRecord] = field(default_factory=dict)
    # Every key a node has held -> the node (Amendment 19, §36.3 item 1): never used again.
    node_keys: dict[str, str] = field(default_factory=dict)
    checkpoints: dict[str, dict[str, Any]] = field(default_factory=dict)
    signer_sequences: dict[str, int] = field(default_factory=dict)
    requesters: dict[str, str] = field(default_factory=dict)  # requester_id -> public key
    workflows: dict[str, WorkflowState] = field(default_factory=dict)
    # Beacon rounds kept, by round: {"round", "height", "value"}. Rounds no workflow can read again are
    # pruned from the oldest (Amendment 15, §32.3 item 2): the kept ones are beacon_head..beacon_next - 1.
    beacons: dict[int, dict[str, Any]] = field(default_factory=dict)
    beacon_head: int = 1  # the lowest round kept
    beacon_next: int = 1  # the next round's number
    beacon_pruned_height: int = 0  # the height of the last round pruned, 0 if none
    beacon_seed: str | None = None  # fixed by the first beacon round
    # On a drand network (ADR 0009 §3 items 3 to 5): each waiting use of beacon randomness, by
    # "<kind>:<workflow_id>" -> {"kind", "workflow_id", "namings": [[height, time_ms, round], ...],
    # "stood_at", "stood_time_ms", "confirmed_time_ms", "candidates"}; the uses not yet confirmed
    # (Amendment 1), with their last naming's height, or the height at which it stood; how many uses
    # name each round now; and the recorded rounds, by round -> {"value", "height"}, kept while a use
    # names them.
    beacon_uses: dict[str, dict[str, Any]] = field(default_factory=dict)
    beacon_unchecked: dict[str, int] = field(default_factory=dict)
    beacon_wanted: dict[int, int] = field(default_factory=dict)
    # The rounds anyone may relay: for each round not yet recorded, how many uses whose naming stood
    # name it (ADR 0009 §9 item 33). Read by relayers, so their cost follows distinct rounds, not uses.
    beacon_relayable: dict[int, int] = field(default_factory=dict)
    drand_rounds: dict[int, dict[str, Any]] = field(default_factory=dict)
    issuer_sequence: int = 0  # grants issued by the selection protocol
    records: dict[str, Any] = field(default_factory=dict)  # see dgi.records
    withdrawals_by_operator: dict[str, int] = field(default_factory=dict)
    calibration_sets: dict[str, dict[str, Any]] = field(default_factory=dict)  # set_id -> commit and reveal
    suppliers: dict[str, str] = field(default_factory=dict)  # supplier_id -> public key
    # Grants of open roles (ADR 0007 §10.6.3 item 11): issued, neither used, revoked nor closed.
    # grant_id -> workflow_id. After block h is committed, no grant here expires at or before h
    # (Amendment 4, §15.2 item 5).
    open_grants: dict[str, str] = field(default_factory=dict)
    # Commit and reveal (ADR 0007 §7, §11.4, §11.5.2).
    requester_operators: dict[str, str] = field(default_factory=dict)  # requester_id -> operator_id
    supplier_operators: dict[str, str] = field(default_factory=dict)  # supplier_id -> operator_id (Amendment 16)
    # operator_id -> {"due": workflows with a real check past their reveal deadline, "missed": missed reveals}
    reveal_records: dict[str, dict[str, int]] = field(default_factory=dict)
    # Workflows with a real check whose roles are not all closed yet, and those with answers pending.
    unclosed: dict[str, None] = field(default_factory=dict)
    answer_pending: dict[str, None] = field(default_factory=dict)
    # height -> [[kind, workflow_id]]: what the state machine does at that height with no operation
    # ("answers": record missed answers; "reveal": count a reveal deadline passed).
    schedule: dict[str, list[list[str]]] = field(default_factory=dict)
    # Checkers (Amendment 8): checker_id -> {"operator_id", "public_key", "environment"}.
    checkers: dict[str, dict[str, Any]] = field(default_factory=dict)
    # operator_id -> missed syntheses of its requesters' workflows (§11.5.2 item 4).
    missed_syntheses: dict[str, int] = field(default_factory=dict)
    # Revealed workflows whose bounded comparisons have not all run, in reveal order: reveal
    # height, then position in the block (Amendment 9). At most ``max_comparisons_per_block``
    # comparisons run at the end of each block, from the front. A map from position to workflow,
    # the front at ``settlement_head`` and the next free position at ``settlement_tail``, so a
    # block changes only the entries it adds and removes (Amendment 11).
    settlement_queue: dict[int, str] = field(default_factory=dict)
    settlement_head: int = 0
    settlement_tail: int = 0
    # Indexes, kept by the operations that record what they index, so that no operation scans a
    # collection that grows with the ledger's history (Amendment 12). They are state, in the tree.
    # workflow_id -> {"<role>/<node_id>" of a checkpoint's first participant -> the first such
    # checkpoint's id}, for every recorded checkpoint, whether or not its workflow is registered.
    checkpoints_by_workflow: dict[str, dict[str, str]] = field(default_factory=dict)
    # task_hash -> the ids of the workflows registered for that task, in registration order.
    workflows_by_task: dict[str, list[str]] = field(default_factory=dict)
    # task_hash -> the height at which a workflow for that task was first registered. Never removed:
    # a calibration reveal refuses a task that ran before its commitment, whether or not that
    # workflow has retired (Amendment 14, §31.8).
    task_first_registered: dict[str, int] = field(default_factory=dict)
    # Finished workflows waiting to retire, in the order they ended (Amendment 14, §31.3 item 4): a
    # map from position to workflow, as the settlement queue is.
    retire_queue: dict[int, str] = field(default_factory=dict)
    retire_head: int = 0
    retire_tail: int = 0
    # Calibration sets committed and neither revealed nor missed, by their supplier's operator:
    # operator_id -> {set_id -> commit height} (§31.3 item 5, Amendment 16 §33.3 item 3).
    calibration_open: dict[str, dict[str, int]] = field(default_factory=dict)
    # The validator set (Amendment 17, §34.3 item 1): consensus key -> {"operator_id", "status",
    # "powers": [[from_height, power], ...], "last_change", "address", "missed"}. Empty when the genesis
    # names no validator operators: the set is then the genesis's, fixed.
    validators: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Open proposals to change the set, by proposal id (§34.3 items 3 and 4).
    validator_proposals: dict[str, dict[str, Any]] = field(default_factory=dict)
    # operator_id -> its declared affiliation {"group", "version", "region", "provider", "p2p_id"} (§34.3 item 6).
    validator_affiliations: dict[str, dict[str, Any]] = field(default_factory=dict)

    # -- the state commitment (ADR 0007 Amendment 11) ------------------------------
    # Every collection field is held in a tracked container that logs (path, key) of each entry it
    # writes, or hands out to be changed in place, to ``changes``; the app hash rehashes only those
    # (``dgi.statetree``). The four keyed maps are changed in place without a read through the map,
    # so their in-place changes are logged by ``StateMachine.touched`` instead.
    def __post_init__(self) -> None:
        object.__setattr__(self, "changes", set())
        for name in COLLECTIONS:
            setattr(self, name, getattr(self, name))

    def __setattr__(self, name: str, value: Any) -> None:
        changes = self.__dict__.get("changes")
        if name in COLLECTIONS and changes is not None:
            old = self.__dict__.get(name)
            value = _track(name, value, changes)
            for coll in (old, value):
                if coll is not None:
                    changes.update((p, k) for p, k, _ in collection_leaves(name, coll))
        object.__setattr__(self, name, value)

    def leaves(self) -> Any:
        """Every leaf of the state tree: (path, key, value)."""
        for name in COLLECTIONS:
            yield from collection_leaves(name, getattr(self, name))

    def scalars(self) -> dict[str, Any]:
        """The fields that are not collections, committed directly by the app hash."""
        return {f.name: getattr(self, f.name) for f in fields(self) if f.name not in COLLECTIONS}

    def enqueue(self, workflow_id: str) -> None:
        """Add a revealed workflow at the back of the settlement queue."""
        self.settlement_queue[self.settlement_tail] = workflow_id
        self.settlement_tail += 1

    def queued(self) -> list[str]:
        """The settlement queue, front first."""
        return [self.settlement_queue[i] for i in range(self.settlement_head, self.settlement_tail)]

    def enqueue_retirement(self, workflow_id: str) -> None:
        """Add a finished workflow at the back of the retirement queue (Amendment 14)."""
        self.retire_queue[self.retire_tail] = workflow_id
        self.retire_tail += 1

    def retiring(self) -> list[str]:
        """The retirement queue, front first."""
        return [self.retire_queue[i] for i in range(self.retire_head, self.retire_tail)]


# The collection fields of the state, each a part of the state tree (Amendment 11).
COLLECTIONS = (
    "operators", "nodes", "checkpoints", "signer_sequences", "requesters", "workflows",
    "beacons", "records", "withdrawals_by_operator", "calibration_sets", "suppliers", "open_grants",
    "requester_operators", "supplier_operators", "reveal_records", "unclosed", "answer_pending", "schedule", "checkers",
    "missed_syntheses", "settlement_queue", "checkpoints_by_workflow", "workflows_by_task",
    "task_first_registered", "retire_queue", "calibration_open", "validators", "validator_proposals",
    "validator_affiliations", "node_keys", "beacon_uses", "beacon_unchecked", "beacon_wanted", "drand_rounds",
    "beacon_relayable",
)
# Maps whose values are changed in place without a read through the map: their in-place changes are
# logged by ``StateMachine.touched`` (a checkpoint is never changed once recorded).
KEYED = ("nodes", "workflows", "calibration_sets", "checkpoints")


def _track(name: str, value: Any, changes: set) -> Any:
    if name == "records":
        return value if isinstance(value, RecordsDict) and value.log is changes else RecordsDict(name, changes, value)
    if isinstance(value, (set, frozenset)):
        return value if isinstance(value, TrackedSet) and value.log is changes else TrackedSet(name, changes, value)
    if isinstance(value, list):
        return value if isinstance(value, TrackedList) and value.log is changes else TrackedList(name, changes, value)
    if isinstance(value, dict):
        if isinstance(value, TrackedDict) and value.log is changes and value.path == name:
            return value
        return TrackedDict(name, changes, value, track_reads=name not in KEYED)
    raise TypeError(f"state field {name} must be a collection")


# ---------------------------------------------------------------------------
# Payload builders (used by nodes / tooling)
# ---------------------------------------------------------------------------

def build_registration(network_id: str, spec: NodeSpec, operator_key: KeyPair, node_key: KeyPair) -> dict[str, Any]:
    body = {
        "capabilities": list(spec.capabilities),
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
                            current: NodeRecord) -> dict[str, Any]:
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


_EXPIRY_SUFFIX = re.compile(r"\.r(0|[1-9][0-9]*)$")


def expiring_workflow_id(name: str, register_by: int) -> str:
    """A workflow id that carries its registration's expiry (Amendment 14, §31.3 item 2)."""
    return f"{name}.r{register_by}"


def task_key(task_hash: str) -> str:
    """A task's key in ``task_first_registered``: the first 16 hexadecimal digits (64 bits) of its hash.
    A collision can only refuse an honest calibration task, never admit an early one (ADR 0007
    §32.3 item 3)."""
    return task_hash.removeprefix("sha256:")[:16]


def register_by_of(workflow_id: str) -> int | None:
    """The ``register_by`` a workflow id carries, or None if it carries none."""
    m = _EXPIRY_SUFFIX.search(workflow_id) if isinstance(workflow_id, str) else None
    return int(m.group(1)) if m else None


def latest_register_by(registry: Any) -> int:
    """The latest ``register_by`` a registration submitted now may carry: the committed height plus
    the registration window, which the next block accepts (§31.3 item 1)."""
    machine = getattr(registry, "machine", registry)
    return machine.state.height + machine.params.registration_window


def rounded_register_by(registry: Any) -> int:
    """The ``register_by`` the runner gives a registration submitted now: a multiple of half the
    registration window, at least half a window and at most a whole window past the committed
    height. A registration then has at least half the window to land, and ids, which seed the role
    draw, do not change with small differences in height between two runs of the same work."""
    machine = getattr(registry, "machine", registry)
    height, step = machine.state.height, max(1, machine.params.registration_window // 2)
    return (height // step + 2) * step


def build_workflow_registration(network_id: str, *, workflow_id: str, workflow_type: str, task_id: str,
                                task_hash: str, requirements: dict[str, Any], seed_delay: int,
                                requester_id: str, requester_key: KeyPair,
                                comparison: dict[str, Any] | None = None,
                                checks_commitment: str | None = None,
                                register_by: int | None = None) -> dict[str, Any]:
    """``comparison``: how two answers to the task are compared (``verification.comparison_spec``),
    fixed before any answer exists, so the registry can recompute agreement (ADR 0006).
    ``checks_commitment``: for a task with a real check, the salted hash of its checks (ADR 0007
    §7.1 item 1, :func:`checks_commitment`); required for such a task, and only for one.
    ``register_by``: the last height at which the registration is valid (Amendment 14); by default,
    the one ``workflow_id`` carries (:func:`expiring_workflow_id`)."""
    if register_by is None:
        register_by = register_by_of(workflow_id)
        if register_by is None:
            raise ValueError(f"workflow id {workflow_id!r} carries no register_by (.r<height>; ADR 0007 §31)")
    body = {
        "comparison": {"type": "none"} if comparison is None else dict(comparison),
        "network_id": network_id,
        "register_by": register_by,
        "requester_id": requester_id,
        "requester_public_key": requester_key.public,
        "requirements": requirements,
        "seed_delay": seed_delay,
        "task_hash": task_hash,
        "task_id": task_id,
        "workflow_id": workflow_id,
        "workflow_type": workflow_type,
    }
    if checks_commitment is not None:
        body["checks_commitment"] = checks_commitment
    return {"operation": "registerWorkflow", "body": body,
            "requester_signature": requester_key.sign(network_id, "registerWorkflow", body)}


def build_withdrawal_request(network_id: str, *, workflow_id: str, role: str, node_id: str, reason: str,
                             signer_kind: str, signer_id: str, key: KeyPair | None) -> dict[str, Any]:
    """The signed part of a withdrawal; the registry fills in the replacement.

    A missed deadline (ADR 0004) is unsigned: pass ``signer_kind="ledger"``, ``signer_id=""``
    and ``key=None``, or use :func:`build_missed_deadline`.
    """
    body = {"network_id": network_id, "node_id": node_id, "reason": reason, "role": role,
            "signer_id": signer_id, "signer_kind": signer_kind, "workflow_id": workflow_id}
    return {"body": body, "signature": "" if key is None else key.sign(network_id, "recordWithdrawal", body)}


def build_missed_deadline(network_id: str, *, workflow_id: str, role: str, node_id: str) -> dict[str, Any]:
    """A missed deadline (ADR 0004): anyone may submit it once the holder's grant has expired."""
    return build_withdrawal_request(network_id, workflow_id=workflow_id, role=role, node_id=node_id,
                                    reason="missed_deadline", signer_kind="ledger", signer_id="", key=None)


def checks_of(task: Task) -> dict[str, Any]:
    """A task's checks (ADR 0007 §7.1 item 1): the verifier fields that say what a right answer is,
    the reference answers or the hidden tests. The fields answer comparison reads
    (``COMPARISON_KEYS``) are registered in the open; these are committed to, and revealed later."""
    return {k: v for k, v in task.verifier.items() if k not in COMPARISON_KEYS}


def checks_commitment(network_id: str, workflow_id: str, task_id: str, checks: dict[str, Any], salt: str) -> str:
    """The salted hash a registration carries for a task with a real check (§7.1 item 1)."""
    return hash_value({"domain": CHECKS_COMMITMENT, "network_id": network_id, "workflow_id": workflow_id,
                       "task_id": task_id, "checks": checks, "salt": salt})


def build_requester_registration(network_id: str, *, requester_id: str, requester_key: KeyPair, operator_id: str,
                                 operator_key: KeyPair) -> dict[str, Any]:
    """``registerRequester`` (§11.4 item 2): a registered operator ties a requester to itself. Only
    such a requester may register a workflow with a real check."""
    body = {"network_id": network_id, "operator_id": operator_id, "requester_id": requester_id,
            "requester_public_key": requester_key.public}
    return {"body": body, "operator_signature": operator_key.sign(network_id, "registerRequester", body),
            "requester_signature": requester_key.sign(network_id, "registerRequester/proof-of-possession", body)}


def build_supplier_registration(network_id: str, *, supplier_id: str, supplier_key: KeyPair, operator_id: str,
                                operator_key: KeyPair) -> dict[str, Any]:
    """``registerSupplier`` (Amendment 16, §33.3 item 1): a registered operator ties a calibration
    supplier to itself. Only such a supplier may commit a calibration set."""
    body = {"network_id": network_id, "operator_id": operator_id, "supplier_id": supplier_id,
            "supplier_public_key": supplier_key.public}
    return {"body": body, "operator_signature": operator_key.sign(network_id, "registerSupplier", body),
            "supplier_signature": supplier_key.sign(network_id, "registerSupplier/proof-of-possession", body)}


def build_publish_answer(network_id: str, *, workflow_id: str, role: str, text: str) -> dict[str, Any]:
    """``publishAnswer`` (§11.5.2 item 1): no new signature, anyone holding the text may submit it."""
    return {"network_id": network_id, "role": role, "text": text, "workflow_id": workflow_id}


def build_reveal(network_id: str, *, workflow_id: str, checks: dict[str, Any], salt: str,
                 answers: dict[str, str] | None = None) -> dict[str, Any]:
    """``revealChecks`` (§7.1 item 2): the checks and the salt, and the contributed answers not
    yet published, by role. Unsigned: matching the commitment is what authorizes it."""
    return {"answers": dict(answers or {}), "checks": checks, "network_id": network_id, "salt": salt,
            "workflow_id": workflow_id}


def build_missed_reveal(network_id: str, *, workflow_id: str) -> dict[str, Any]:
    """``missedReveal`` (§11.4 item 1): unsigned; anyone may submit it once the reveal deadline passed."""
    return {"network_id": network_id, "workflow_id": workflow_id}


def build_checker_registration(network_id: str, *, checker_id: str, checker_key: KeyPair, operator_id: str,
                               operator_key: KeyPair, environment: dict[str, Any]) -> dict[str, Any]:
    """``registerChecker`` (Amendment 8): an operator registers a checker, its key and the environment
    it runs checks in. The operator's key is bound by it if the operator is new, as ``registerNode``
    binds it."""
    body = {"checker_id": checker_id, "checker_public_key": checker_key.public, "environment": environment,
            "network_id": network_id, "operator_id": operator_id, "operator_public_key": operator_key.public}
    return {"body": body, "operator_signature": operator_key.sign(network_id, "registerChecker", body),
            "checker_signature": checker_key.sign(network_id, "registerChecker/proof-of-possession", body)}


def build_attestation(network_id: str, *, workflow_id: str, checker_id: str, checker_key: KeyPair,
                      outcomes: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """``attestChecks`` (§7.4 item 1): a checker's outcomes for the roles of a revealed workflow whose
    check the bounded comparison did not settle. Each outcome is a check result: ``outcome``,
    ``method``, ``detail`` and ``complete``."""
    body = {"checker_id": checker_id, "network_id": network_id, "outcomes": outcomes, "workflow_id": workflow_id}
    return {"body": body, "signature": checker_key.sign(network_id, "attestChecks", body)}


def build_missed_synthesis(network_id: str, *, workflow_id: str) -> dict[str, Any]:
    """``missedSynthesis`` (§11.5.2 item 4): unsigned; anyone may submit it once the synthesis deadline passed."""
    return {"network_id": network_id, "workflow_id": workflow_id}


def check_result_dict(result: CheckResult) -> dict[str, Any]:
    """A check result as an attestation and the state carry it."""
    return {"complete": result.complete, "detail": result.detail, "method": result.method, "outcome": result.outcome}


def _result(d: dict[str, Any]) -> CheckResult:
    return CheckResult(outcome=d["outcome"], method=d["method"], detail=d["detail"], complete=d["complete"])


def beacon_value(network_id: str, beacon_seed: str, round_: int) -> str:
    """Phase 1 stand-in beacon round. Independent of the ledger's contents, like a
    real beacon, but anyone who knows ``beacon_seed`` can compute every future
    round: **not manipulation-resistant** (ADR 0001 §9)."""
    return hash_value({"beacon": selection.RANDOMNESS_SOURCE, "beacon_seed": beacon_seed, "network_id": network_id,
                       "round": round_})


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

# Result codes (ADR 0007 §3.1, §3.4): an operation is applied, or rejected with a fixed code
# and no effect. The text of the rejection is kept as a log, outside the app hash.
CODE_APPLIED = 0
CODE_REJECTED = 1  # a protocol rule refused it (a RegistryError)
CODE_DUPLICATE = 2  # its op_id was applied earlier in the same block (§3.4; Amendment 13)

CODE_AT_CAP = 4  # a draw that would raise the roles with a deadline above G_max (§10.6.3 item 11)
# (Code 3 is the orderer's "mempool full", which is never in a block.)

DUPLICATE_MESSAGE = "duplicate operation (replay)"
CHECK_REPLAY_ENV = "DGI_CHECK_REPLAY"

# The one-time key each operation uses up (ADR 0007 Amendment 13, §30.2): once an operation is
# applied, its handler refuses the same request, so no set of used operation ids is kept. An
# operation is admitted only with its key named here; tests/test_replay_protection.py checks the table covers
# the handler table, and with DGI_CHECK_REPLAY every applied operation is replayed at once.
ONE_TIME_KEYS: dict[str, str] = {
    "registerNode": "the node id, never removed",
    "activateNode": "the node's status, Registered to Active, one way",
    "updateProvenance": "the node's provenance version, which must be the next",
    "recordCheckpoint": "the checkpoint id, never removed; and a role's grant, used once, or the signers' sequences",
    "registerWorkflow": "the workflow id while it is in the state; once it has retired, its register_by, which "
                        "the id carries (Amendment 14)",
    "beaconRound": "the round, which must be the next; on a drand network, the round, recorded once while a use "
                   "names it",
    "roleAssignment": "the workflow's assignment, made once",
    "recordWithdrawal": "the role's grant, which leaves the issued status once",
    "assignCorroboration": "the workflow's third solver, drawn once",
    "recordSynthesis": "the synthesis's operation id, kept per workflow",
    "commitCalibration": "the set id, never removed",
    "revealCalibration": "the set's reveal, made once",
    "scoreCalibration": "the workflow's score, made once",
    "registerRequester": "the requester id, never removed",
    "registerSupplier": "the supplier id, never removed",
    "publishAnswer": "the role's pending answer, published once",
    "revealChecks": "the workflow's reveal, made once",
    "missedReveal": "the workflow's missed reveal, recorded once",
    "registerChecker": "the checker id, never removed",
    "attestChecks": "the (checker, workflow) pair, attested once",
    "missedSynthesis": "the workflow's missed synthesis, recorded once",
    "proposeValidator": "the validator key, never used again once proposed or admitted; and valid_until",
    "proposeValidatorPower": "the validator's last change, and valid_until",
    "proposeValidatorRemoval": "the validator's last change, and valid_until",
    "proposeAffiliation": "the operator's affiliation version, which must be the next; and valid_until",
    "approveValidatorChange": "the (proposal, validator) pair, approved once",
    "rotateValidatorKey": "the validator's last change; the new key, never used again",
    "exitValidator": "the validator's status, active or suspended to exited, one way",
    "declareAffiliation": "the operator's affiliation version, which must be the next",
    "rotateKey": "the node's operator version, which must be the next; the new key, never used again",
    "suspendNode": "the node's operator version, or for the validators the open proposal and, once applied, the "
                   "node's validators version, each the next",
    "reinstateNode": "as suspendNode",
    "revokeCapability": "the open proposal, then the grant, revoked once",
    "exitNode": "the node's status, to Exited, one way",
}
INCLUSION_REPORTS = "inclusionReports"
# Operations that may carry only their request (§11.2), and the fields of the request.
REQUEST_FIELDS = {
    "roleAssignment": {"network_id", "workflow_id"},
    "recordWithdrawal": {"body", "signature"},
    "assignCorroboration": {"network_id", "workflow_id", "contents"},
}
# How many validations check() keeps for apply() to reuse. Dropping one is always safe:
# the operation is then validated again when its block is executed.
CHECK_CACHE_SIZE = 256


@dataclass(frozen=True)
class BlockContext:
    """What ordering supplies once per block (ADR 0007 §3.1, §11.6 item 6). The block's time is read
    only to name beacon rounds, on a drand network (ADR 0009 §3 item 2)."""

    height: int
    network_id: str
    block_hash: str
    last_commit_round: int
    # From consensus (Amendment 17, §34.3 item 8): the addresses of validators with evidence of double
    # signing in the block, and those that signed the last commit (None: not known).
    misbehaviour: tuple[str, ...] = ()
    signers: tuple[str, ...] | None = None
    time_ms: int | None = None  # the block's (median) time, in milliseconds since the Unix epoch


@dataclass(frozen=True)
class Context:
    """The context of one operation: its block and its position in the block (ADR 0007 §3.1)."""

    block: BlockContext
    position: int


@dataclass(frozen=True)
class Result:
    code: int
    log: str = ""
    entry: dict[str, Any] | None = None  # the Phase 1 entry of an applied operation (§3.5)

    @property
    def applied(self) -> bool:
        return self.code == CODE_APPLIED


def operation_id(operation: Any, payload: Any) -> str:
    return hash_value({"operation": operation, "payload": payload})


def request_of(operation: Any, payload: Any) -> Any:
    """The request an operation carries (§11.2 item 1): the payload itself, except for the three
    operations whose effects the state machine works out, where it is the request's fields."""
    fields_ = REQUEST_FIELDS.get(operation) if isinstance(operation, str) else None
    if fields_ is None or not isinstance(payload, dict) or not fields_ <= set(payload):
        return payload
    return {k: payload[k] for k in fields_}


def used_id(operation: Any, payload: Any) -> str:
    """The id the duplicate check uses: the request's (§11.2 item 3). Two copies of one request
    are one operation, whether they carry the request alone or the full payload."""
    return operation_id(operation, request_of(operation, payload))


def deadline_sensitive(operation: Any, payload: Any) -> bool:
    """Is this, by its form, an operation for a role with a deadline (§10.6.3 item 1)? A checkpoint
    under a grant, a ``no_answer`` or ``withdrawn`` event, or a ``publishAnswer`` (§11.5 Revision 6).
    A drand ``beaconRound`` is reported and forced the same way (ADR 0009 §3 item 5)."""
    if not isinstance(payload, dict):
        return False
    if operation == "beaconRound":
        return payload.get("source") == DRAND and type(payload.get("round")) is int
    if operation == "publishAnswer":
        return isinstance(payload.get("workflow_id"), str) and isinstance(payload.get("role"), str)
    if operation == "recordCheckpoint":
        auth = payload.get("authorization")
        return isinstance(auth, dict) and isinstance(auth.get("capability_grant_id"), str)
    if operation == "recordWithdrawal":
        body = payload.get("body")
        return isinstance(body, dict) and body.get("reason") in ("no_answer", "withdrawn")
    return False


class StateMachine(ValidatorRules, NodeRules, BeaconRules):
    """The registry's state and rules, applied one ordered operation at a time (ADR 0007 §3.1).

    ``apply(operation, context)`` is deterministic: it does no I/O and reads no clock. It
    knows nothing of blocks on disk, entry hashes or consensus; the ordering layer
    (:mod:`dgi.orderer`) supplies the order and the context. Operations in one block share
    its height (§4 item 2): inside a block every rule that said "the next height" reads the
    block's height, and ``previous_state_hash`` is the chain head at the end of the previous
    block (§11.2 item 2). Outside a block, the queries and ``prepare_*`` read committed
    state and assume the next block.
    """

    def __init__(self, network_id: str, params: ConsensusParams | None = None,
                 checker_operators: tuple[tuple[str, str], ...] = (),
                 validators: tuple[tuple[bytes, int, str, str], ...] = (),
                 beacon: DrandChain | None = None) -> None:
        self.network_id = network_id
        self.params = params or ConsensusParams()
        # The genesis's drand beacon, or None for the stand-in (ADR 0009 §3 items 1 and 9).
        self.beacon = beacon
        # From the genesis (Amendment 10): operator_id -> public key of the operators whose checkers
        # may attest. Empty: the open mode, in which any operator may (Amendment 8).
        self.checker_operators: dict[str, str] = dict(checker_operators)
        self.state = RegistryState()
        self.entries: list[dict[str, Any]] = []  # the applied operations, as the Phase 1 log (§3.5)
        self._block: BlockContext | None = None
        self._block_head = GENESIS_HASH  # the chain head at the end of the previous block
        # Keys of state an applied operation may have changed, for the incremental app hash.
        self.touched: dict[str, set[str]] = {"nodes": set(), "workflows": set(), "calibration_sets": set()}
        # The request ids applied in the open block, for the duplicate code (§3.4). Not state.
        self._block_ids: set[str] = set()
        # With DGI_CHECK_REPLAY set (the tests), every applied operation is validated again at once
        # and must be refused by the one-time key it used up (Amendment 13).
        self._check_replay = bool(os.environ.get(CHECK_REPLAY_ENV))
        # Validations done by check(), by op_id, with the state they were done against.
        self._checked: dict[str, tuple[tuple[int, str], Any]] = {}
        # The open block's inclusion reports (§10.6.6): None if it has none to carry, "" if the
        # application found them valid, else why not.
        self._reports: str | None = None
        # Workflows ended by an operation of the open block -> whether the end is ``insufficient``.
        # The end takes effect at the end of the block (Amendment 4, §15.2 item 2).
        self._ending: dict[str, bool] = {}
        # Retired workflows, with their checkpoints (Amendment 14, §31.3 item 7): workflow_id ->
        # {"retired_at", "workflow", "checkpoints"}. Not state: the node rebuilds it, as it rebuilds
        # the state, by replaying its blocks (§10.4 item 6).
        self.archive: dict[str, dict[str, Any]] = {}
        # Workflows attested by an operation of the open block: their outcomes settle at the end of
        # the block if they can (§11.5.2 item 2). Revealed workflows wait in the state's
        # settlement queue instead (Amendment 9).
        self._attested: set[str] = set()
        # The validator set (Amendment 17): the updates the open block returns to consensus, as (key, power);
        # the power changed so far in the block, and the set's power when it opened. Not state.
        self.validator_updates: list[tuple[bytes, int]] = []
        self._admitting: dict[str, str] = {}
        self._block_power_changed: dict[str, int] = {}
        self._init_validators(validators)
        self._block_start_total = self._latest_total()
        # Beacon round signatures the open block has had checked, valid or not, for the cap (ADR 0009
        # §11.10 item 1). Not state.
        self._block_rounds = 0
        # The waiting rounds (wanted, not yet recorded), sorted, and the state they were built from
        # (ADR 0009 §11.4 item 3). Derived: rebuilt whenever ``self.state`` is replaced.
        self._waiting: list[int] = []
        self._waiting_of: RegistryState | None = None
        # The time of the last block this machine executed, for the backlog figures (§11.4 item 6). Not state.
        self.last_block_time_ms: int | None = None

    def restore(self, state: RegistryState) -> None:
        """Start from a state restored from a snapshot (Amendment 18, §35.3 item 6): the state after
        a committed height, with no block open. The archive and the Phase 1 log before that height
        are not state, so a restored machine holds neither (§35.3 item 8)."""
        if self._block is not None or self.entries:
            raise RuntimeError("a snapshot is restored only into a machine that has applied nothing")
        self.state = state
        for keys in self.touched.values():
            keys.clear()
        self._checked.clear()
        self.archive = {}
        self._block_start_total = self._latest_total()

    # -- blocks and operations (ADR 0007 §3.1) --------------------------------------
    def begin_block(self, block: BlockContext, reports: str | None = None) -> None:
        """Open a block. ``reports`` is the application's verdict on the block's inclusion
        reports, made against committed state before the block opens (§10.6.6 item 7): None if
        the block carries none, "" if they pass, else the reason they fail."""
        if self._block is not None:
            raise RuntimeError(f"block {self._block.height} is still open")
        if block.network_id != self.network_id:
            raise RuntimeError(f"block for network {block.network_id!r}, not {self.network_id!r}")
        if block.height != self.state.height + 1:
            raise RuntimeError(f"block {block.height} does not follow committed height {self.state.height}")
        self._block, self._block_head, self._reports = block, self.state.head_hash, reports
        self._block_rounds = 0
        self._ending = {}
        self._attested = set()
        self._block_ids = set()
        self.validator_updates = []
        self._block_power_changed, self._block_start_total = {}, self._latest_total()
        self._run_schedule(block.height)

    def end_block(self) -> None:
        if self._block is None:
            raise RuntimeError("no block is open")
        self._end_validators(self._block.height, self._block.misbehaviour, self._block.signers)
        self._check_namings(self._block.height)  # ADR 0009 §3 item 3
        self._settle(self._block.height)
        self._end_workflows()
        self._close_workflows(self._block.height)
        self._drop_expired(self._block.height)
        self._retire(self._block.height)
        self._prune_beacons(self._block.height)
        self.state.height = self._block.height
        if self._block.time_ms is not None:
            self.last_block_time_ms = self._block.time_ms
        self._block = None
        self._block_ids = set()
        self._block_rounds = 0
        self._checked.clear()
        self._block_power_changed, self._block_start_total = {}, self._latest_total()

    def _end_workflows(self) -> None:
        """The end of the workflows the block ended (Amendment 4, §15.2 items 1 to 3). Until now
        they ran, so no operation of the block was invalidated by their end, a forced one
        included (§10.6.3 item 14). Closing records nothing about the nodes."""
        for wid, insufficient in sorted(self._ending.items()):
            wf = self.state.workflows[wid]
            if insufficient:
                wf.outcome = "insufficient"
            if wf.ended_at is None:  # it can retire from here on (Amendment 14, §31.3 item 3)
                wf.ended_at = self._block.height
                self.state.enqueue_retirement(wid)
            for gid, status in wf.grant_status.items():
                if status == "active":
                    wf.grant_status[gid] = "closed"
                    self.state.open_grants.pop(gid, None)
            self.touched["workflows"].add(wid)
        self._ending = {}

    def _drop_expired(self, height: int) -> None:
        """Remove from the open grants those that cannot be used after ``height`` (Amendment 4,
        §15.2 item 5). The rules read expiry from the grant itself, so no result changes."""
        expired = [gid for gid, wid in self.state.open_grants.items()
                   if self.state.workflows[wid].grants[gid]["constraints"]["expires_at"] <= height]
        for gid in expired:
            del self.state.open_grants[gid]

    # -- retirement (ADR 0007 Amendment 14, §31.3 items 3 and 4) ------------------------
    def _retire(self, height: int) -> None:
        """At the end of the block: retire finished workflows from the front of the retirement queue,
        at most ``max_retirements_per_block``. The queue is in the order they ended, so it stops at
        the first that ended less than ``workflow_retention`` heights ago. One still held (§31.3
        item 3) goes to the back, so it holds up no other (§31.8)."""
        state, params = self.state, self.params
        budget = params.max_retirements_per_block
        oldest_open = {op: min(sets.values()) for op, sets in state.calibration_open.items()}
        while budget > 0 and state.retire_head < state.retire_tail:
            wid = state.retire_queue[state.retire_head]
            wf = state.workflows[wid]
            if height < wf.ended_at + params.workflow_retention:
                break
            del state.retire_queue[state.retire_head]
            state.retire_head += 1
            budget -= 1
            if self.retirement_hold(wf, height, oldest_open) is not None:
                state.enqueue_retirement(wid)
            else:
                self._retire_one(wf, height)

    def retirement_hold(self, wf: WorkflowState, height: int,
                        oldest_open: dict[str, int] | None = None) -> str | None:
        """Why a finished workflow cannot retire at the end of block ``height``, or None if it can
        (§31.3 item 3, apart from its retention, which the queue's order gives)."""
        state, wid = self.state, wf.workflow_id
        if wf.ended_at is None:
            return "it has not ended"
        if height < wf.body["register_by"]:
            return "its registration has not expired"
        if wid in state.unclosed or wid in state.answer_pending or self.comparison_pending(wf):
            return "a role or an answer of it is still open"
        if any(state.open_grants.get(gid) == wid for gid in wf.grants):
            return "a grant of it is still open"
        # Only a set of the operator that registered its requester can count it (Amendment 16, §33.3 item 3).
        operator = state.requester_operators.get(wf.body["requester_id"])
        sets = state.calibration_open.get(operator) if operator is not None else None
        if sets:
            opened = oldest_open[operator] if oldest_open is not None else min(sets.values())
            if opened < wf.height:
                return "an unrevealed calibration set of its requester's operator may hold its task"
        cset = state.calibration_sets.get(wf.calibration_set or "")
        if cset and cset.get("sealed_tasks") and wf.sealed_score is None \
                and height < cset["revealed"]["height"] + self.params.calibration_score_window:
            return "it can still be scored on its sealed answer"
        return None

    def _retire_one(self, wf: WorkflowState, height: int) -> None:
        """Remove a workflow, its checkpoints and its index entries from the state; keep them in the
        archive, which is not state (§31.3 items 3 and 7)."""
        state, wid = self.state, wf.workflow_id
        checkpoints = {cp_id: state.checkpoints.pop(cp_id) for cp_id in wf.checkpoint_ids}
        state.checkpoints_by_workflow.pop(wid, None)
        task_hash = wf.body["task_hash"]
        rest = [w for w in state.workflows_by_task[task_hash] if w != wid]
        if rest:
            state.workflows_by_task[task_hash] = rest
        else:
            del state.workflows_by_task[task_hash]
        del state.workflows[wid]
        self.touched["workflows"].discard(wid)
        self.archive[wid] = {"retired_at": height, "workflow": wf, "checkpoints": checkpoints}

    # -- role assignment deadline and beacon rounds (ADR 0007 Amendment 15, §32.3 items 1 and 2) ----
    def assignment_deadline(self, wf: WorkflowState) -> int | None:
        """The height before which a workflow must be assigned: its registration height, plus its
        ``seed_delay``, plus ``assignment_window`` (§32.3 item 1). On a drand network, the height at
        which its draw's round stood plus ``assignment_window``; None while it has not stood
        (ADR 0009 §3 item 4)."""
        if self.beacon is not None:
            stood = self.draw_stood_at(wf.workflow_id)
            return None if stood is None else stood + self.params.assignment_window
        return wf.height + wf.body["seed_delay"] + self.params.assignment_window

    def _prune_beacons(self, height: int) -> None:
        """At the end of block ``height``: remove the beacon rounds below ``height - assignment_window -
        MAX_SEED_DELAY``, from the oldest, at most ``max_retirements_per_block``. A workflow still
        waiting for its assignment has a target at or above ``height - assignment_window``, so it can
        read none of them (§32.3 item 2)."""
        state = self.state
        floor = height - self.params.assignment_window - MAX_SEED_DELAY
        budget = self.params.max_retirements_per_block
        while budget > 0 and state.beacon_head < state.beacon_next:
            beacon = state.beacons[state.beacon_head]
            if beacon["height"] >= floor:
                break
            state.beacon_pruned_height = beacon["height"]
            del state.beacons[state.beacon_head]
            state.beacon_head += 1
            budget -= 1

    def all_workflows(self) -> list[WorkflowState]:
        """Every workflow registered so far: those in the state, then those retired (from the archive),
        in registration order. For reports, outside consensus (§31.3 item 7)."""
        out = list(self.state.workflows.values()) + [a["workflow"] for a in self.archive.values()]
        return sorted(out, key=lambda wf: (wf.height, wf.workflow_id))

    def any_workflow(self, workflow_id: str) -> WorkflowState:
        """A workflow in the state, or else retired; for reports, outside consensus."""
        wf = self.state.workflows.get(workflow_id)
        if wf is not None:
            return wf
        if workflow_id in self.archive:
            return self.archive[workflow_id]["workflow"]
        raise RegistryError(f"unknown workflow {workflow_id}")

    # -- commit and reveal: what happens at a height with no operation (ADR 0007 §11.5.2) ----
    def _window(self, wf: WorkflowState, name: str) -> int:
        """A commit-and-reveal window in heights: the requirement if set, else the workflow's role
        ``deadline``, else ``GRANT_TTL``."""
        req = wf.requirements
        return req.get(name, req.get("deadline", GRANT_TTL))

    def _schedule(self, height: int, kind: str, wid: str, *extra: str) -> None:
        """Add an entry ``[kind, id, *extra]`` at ``height``. No entry holds a workflow's retirement:
        each acts on its own, or not at all, once its workflow has retired (Amendment 16, §33.3 item 5)."""
        self.state.schedule.setdefault(str(height), []).append([kind, wid, *extra])

    def _run_schedule(self, height: int) -> None:
        """At ``height``, before any operation of its block: record the answers missed at their
        deadline (§11.5.2 item 1, Revision 7), and count the reveal deadlines that passed for the
        missed-reveal gate (§11.4 item 3). Neither needs an operation, and none can prevent it."""
        for kind, wid, *extra in self.state.schedule.pop(str(height), []):
            if kind == "calibration":  # its reveal window passed (Amendment 14, §31.3 item 5)
                cset = self.state.calibration_sets[wid]
                if cset["revealed"] is None:
                    cset["missed"] = True
                    self._close_calibration(wid)
                    self.touched["calibration_sets"].add(wid)
                continue
            if kind == "reveal":  # counted for the operator it names, read when scheduled (Amendment 16)
                rec = self.state.reveal_records.setdefault(extra[0], {"due": 0, "missed": 0})
                rec["due"] += 1
                continue
            if kind == "validatorProposal":  # an open proposal to change the set expires (Amendment 17)
                self._expire_proposal(wid, height)
                continue
            if kind == "assignment":  # its assignment window passed (Amendment 15, §32.3 item 1)
                wf = self.state.workflows.get(wid)
                if wf is not None and wf.assignment is None and wf.outcome is None:
                    wf.outcome = "unassigned"
                    if self.beacon is not None:
                        self.release_use(DRAW, wid)
                    self._ending.setdefault(wid, False)
                    self.touched["workflows"].add(wid)
                continue
            if kind != "answers" or wid not in self.state.answer_pending:
                continue  # its answers have settled: nothing to do, and the workflow may have retired
            wf = self.state.workflows[wid]
            cr = wf.checks
            for role in sorted(cr["answer_roles"]):
                if role not in cr["answers"]:
                    cr["missed"].append(role)
                    records.apply_liveness(self.state.records, node_id=cr["answer_roles"][role]["node_id"],
                                           reason=records.WITHHELD_ANSWER)
            self._settle_answers(wf, height)
            self.touched["workflows"].add(wid)

    def _requester_operator(self, wf: WorkflowState) -> str:
        return self.state.requester_operators[wf.body["requester_id"]]

    def _settle_answers(self, wf: WorkflowState, height: int) -> None:
        """Every contributed answer is on the ledger or missed: the settlement height, from which
        the reveal deadline counts (§11.4 item 1)."""
        cr = wf.checks
        cr["settled_at"] = height
        cr["reveal_deadline"] = height + self._window(wf, "reveal_deadline")
        self._schedule(cr["reveal_deadline"], "reveal", wf.workflow_id, self._requester_operator(wf))
        self.state.answer_pending.pop(wf.workflow_id, None)

    def _close_workflows(self, height: int) -> None:
        """At the end of the block: a workflow with a real check whose last role closed in it
        has h_close = ``height`` (§11.3). Its solving roles that contributed become
        answer-pending, with one answer deadline for the workflow (§11.5.2 item 1)."""
        for wid in list(self.state.unclosed):
            wf = self.state.workflows[wid]
            if wf.outcome == "insufficient":  # no synthesis and nothing to settle (§15.2 item 6)
                del self.state.unclosed[wid]
                continue
            if any(self.state.open_grants.get(gid) == wid and g["constraints"]["expires_at"] > height
                   for gid, g in wf.grants.items()):
                continue
            del self.state.unclosed[wid]
            cr = wf.checks
            cr["closed_at"] = height
            for role in records.SOLVING_ROLES:
                if role in wf.contributed:
                    cp = self._role_checkpoint(wf, role)
                    grant_id = cp["authorization"]["capability_grant_id"]
                    cr["answer_roles"][role] = {"grant_id": grant_id, "node_id": cp["participants"][0]["node_id"],
                                                "content_hash": cp["artifact"]["content_hash"]}
            cr["answer_deadline"] = height + self._window(wf, "answer_deadline")
            if cr["answer_roles"]:
                self.state.answer_pending[wid] = None
                self._schedule(cr["answer_deadline"], "answers", wid)
            else:
                self._settle_answers(wf, height)
            self.touched["workflows"].add(wid)

    def _pending_answers(self, wf: WorkflowState) -> list[str]:
        """The solving roles of a workflow with a real check whose answer is still owed: contributed,
        neither on the ledger nor missed. They count toward ``G_max`` from the contribution on, so
        a role turning from open to answer-pending never raises the count (§10.6.3 item 11)."""
        cr = wf.checks
        if cr is None or wf.outcome == "insufficient" or cr["settled_at"] is not None:
            return []
        if cr["closed_at"] is None:
            return [r for r in records.SOLVING_ROLES if r in wf.contributed]
        return [r for r in sorted(cr["answer_roles"]) if r not in cr["answers"] and r not in cr["missed"]]

    def _answer_role(self, wf: WorkflowState, role: str) -> dict[str, Any] | None:
        """The answer-pending role ``role`` of ``wf`` at the executing height, or None."""
        if wf.workflow_id not in self.state.answer_pending:
            return None
        cr = wf.checks
        if role not in cr["answer_roles"] or role in cr["answers"] or role in cr["missed"]:
            return None
        return cr["answer_roles"][role]

    # -- settlement (ADR 0007 §7.3, §7.4, §11.5.2 items 2 and 3) -----------------------
    def _settle(self, height: int) -> None:
        """At the end of the block: run at most ``max_comparisons_per_block`` bounded comparisons from
        the front of the settlement queue, a workflow with none counting as one, then settle the attested outcomes whose attestations are
        met (§11.5.2 item 2 as Amendment 9 changes it). No operation is needed for either, and the
        records update in the block in which a workflow's last outcome settles."""
        state, budget = self.state, self.params.max_comparisons_per_block
        queue = state.settlement_queue
        while state.settlement_head < state.settlement_tail and budget > 0:
            wf = state.workflows[queue[state.settlement_head]]
            if self.beacon is not None and not self._points_ready(wf):
                break  # the head waits for its r*, and the queue behind it (ADR 0009 §3 item 6)
            if self._uncompared(wf):
                budget = self._compare(wf, height, budget)
                if self._uncompared(wf):
                    break
            else:
                # A workflow with no answer to compare (all missed) counts as one comparison, so at
                # most K workflows leave the queue in a block (Amendment 9, Revision 1).
                budget -= 1
            self._compared(wf, height)
            del queue[state.settlement_head]
            state.settlement_head += 1
        for wid in sorted(self._attested):
            self._settle_attested(self.state.workflows[wid], height)
        self._attested = set()

    def _points_ready(self, wf: WorkflowState) -> bool:
        """On a drand network: whether a revealed workflow has its round r* (ADR 0009 §3 items 4 and 6).
        Once it has, the round goes into the workflow's checks as ``beacon`` and the use is released.
        Until then the workflow waits at the front of the queue, with no other source of randomness.
        A workflow whose comparisons need no identity test (none has variables) does not wait."""
        cr = wf.checks
        if "beacon" in cr:
            return True
        ready = self.ready_round(POINTS, wf.workflow_id)
        if ready is None and self._needs_points(wf):
            return False
        cr["beacon"] = ready
        self.release_use(POINTS, wf.workflow_id)
        self.touched["workflows"].add(wf.workflow_id)
        return True

    def _needs_points(self, wf: WorkflowState) -> bool:
        """Whether a comparison of the workflow needs the identity test, so its round r*."""
        verifier = self.verifier_of(wf)
        for role in self._uncompared(wf):
            content = self._answer_content(wf.checks["answers"][role]["text"])
            if content is None:
                continue
            try:
                bounded.recompute(verifier, content.get("answer"), beacon=None, raise_needs_beacon=True)
            except bounded.NeedsBeacon:
                return True
        return False

    def _points_beacon(self, wf: WorkflowState) -> bounded.Beacon | None:
        if self.beacon is None:
            return IDENTITY_TEST_BEACON
        r = wf.checks.get("beacon")
        return None if r is None else bounded.Beacon(self.network_id, wf.workflow_id, r["value"])

    def verifier_of(self, wf: WorkflowState) -> dict[str, Any]:
        """A revealed workflow's full verifier: its registered comparison and its revealed checks."""
        return {**wf.body["comparison"], **wf.checks["revealed"]["checks"]}

    @staticmethod
    def _answer_content(text: str) -> dict[str, Any] | None:
        try:
            content = json.loads(text)
        except ValueError:
            return None
        return content if isinstance(content, dict) else None

    @staticmethod
    def _uncompared(wf: WorkflowState) -> list[str]:
        """The published answers of a revealed workflow whose bounded comparison has not run yet."""
        cr = wf.checks
        return [role for role in sorted(cr["answers"]) if role not in cr["outcomes"] and role not in cr["attest_roles"]]

    def comparison_pending(self, wf: WorkflowState) -> bool:
        """Whether a revealed workflow still waits in the settlement queue (Amendment 9)."""
        cr = wf.checks
        return cr is not None and cr["revealed"] is not None and bool(self._uncompared(wf))

    def _compare(self, wf: WorkflowState, height: int, budget: int) -> int:
        """The bounded comparison (§11.5) for as many of a workflow's uncompared answers as the
        block's budget allows; returns what is left of it. What it settles is final; what it does
        not is left to checker attestations."""
        cr = wf.checks
        roles = self._uncompared(wf)[:budget]
        if not roles:
            return budget
        verifier = self.verifier_of(wf)
        high_stakes = acceptance.name_of(acceptance.policy_of(wf.requirements)) == "high_stakes"
        for role in roles:
            content = self._answer_content(cr["answers"][role]["text"])
            found = None if content is None else bounded.recompute(
                verifier, content.get("answer"), beacon=self._points_beacon(wf), identity_test=not high_stakes)
            if found is None:
                cr["attest_roles"].append(role)
            else:
                outcome = {"result": check_result_dict(found.result), **found.settlement(), "settled_at": height}
                if outcome.get("method") == bounded.IDENTITY_TEST and cr.get("beacon") is not None:
                    # The bound is k times eps over the round's k candidates (ADR 0009 Amendment 1).
                    outcome["candidates"] = cr["beacon"]["candidates"]
                cr["outcomes"][role] = outcome
        self.touched["workflows"].add(wf.workflow_id)
        return budget - len(roles)

    def _compared(self, wf: WorkflowState, height: int) -> None:
        """Every comparison of the workflow has run: with nothing left to attestation, its outcomes
        settle now."""
        if not wf.checks["attest_roles"]:
            self._settled(wf, height)
            self.touched["workflows"].add(wf.workflow_id)

    def attestations_needed(self, wf: WorkflowState) -> int:
        return wf.requirements.get("attestations", MIN_ATTESTATIONS)

    def _settle_attested(self, wf: WorkflowState, height: int) -> None:
        """§7.4 item 2, §11.6 item 8: the outcomes that at least ``attestations_needed`` operators
        attested, and that outnumber, in operators, every other set of outcomes. A differing
        attestation is kept."""
        cr = wf.checks
        if cr["outcomes_settled_at"] is not None:
            return
        support: dict[str, set[str]] = {}
        for a in cr["attestations"]:
            support.setdefault(hash_value(a["outcomes"]), set()).add(a["operator_id"])
        ranked = sorted(support.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        if not ranked or len(ranked[0][1]) < self.attestations_needed(wf) \
                or (len(ranked) > 1 and len(ranked[1][1]) >= len(ranked[0][1])):
            return
        key, operators = ranked[0]
        settled = next(a["outcomes"] for a in cr["attestations"] if hash_value(a["outcomes"]) == key)
        for role in cr["attest_roles"]:
            differing = sum(1 for a in cr["attestations"] if a["outcomes"][role] != settled[role])
            cr["outcomes"][role] = {"result": dict(settled[role]), "settled_by": "attested", "settled_at": height,
                                    "attestations": len(operators), "differing": differing}
        self._settled(wf, height)
        self.touched["workflows"].add(wf.workflow_id)

    def _settled(self, wf: WorkflowState, height: int) -> None:
        """Every outcome is settled: the solvers' records update now, not from the synthesis
        (§11.5.2 item 3), and the synthesis deadline starts."""
        cr = wf.checks
        cr["outcomes_settled_at"] = height
        cr["synthesis_deadline"] = height + self._window(wf, "synthesis_deadline")
        holders = {role: cr["answer_roles"][role]["node_id"] for role in cr["outcomes"]}
        errors = {role for role in cr["outcomes"]
                  if (self._answer_content(cr["answers"][role]["text"]) or {}).get("error")}
        records.apply_settlement(self.state.records, task_kind=wf.requirements["task_kind"], holders=holders,
                                 checks={role: o["result"] for role, o in cr["outcomes"].items()}, errors=errors)

    def settled_checks(self, wf: WorkflowState) -> dict[str, CheckResult]:
        """A settled workflow's check results by solving role. A role whose answer was missed has
        none: nothing is tested or scored for it (§11.5.2 item 1)."""
        cr = wf.checks
        if cr is None or cr["outcomes_settled_at"] is None:
            raise RegistryError(f"the outcomes of workflow {wf.workflow_id} are not settled (ADR 0007 §11.5.2 item 2)")
        return {role: _result(o["result"]) for role, o in cr["outcomes"].items()}

    def settlement_of(self, wf: WorkflowState) -> dict[str, dict[str, Any]]:
        """How each outcome was settled, for the record's ``outcomes`` (§6.3): ``derived``,
        ``recomputed`` (with its method) or ``attested``, with the heights."""
        if wf.checks is None:
            return {role: {"settled_by": "derived"} for role in records.SOLVING_ROLES}
        cr = wf.checks
        return {role: {**{k: v for k, v in o.items() if k != "result"}, "revealed_at": cr["revealed"]["height"]}
                for role, o in sorted(cr["outcomes"].items())}

    def skip_to(self, height: int) -> None:
        """Empty blocks up to ``height``: they change nothing but the height. Used to read a
        Phase 1 log, which does not show empty blocks or rejected operations (§3.5)."""
        if self._block is not None or height < self.state.height:
            raise RuntimeError("cannot skip back, or inside a block")
        for at in sorted(int(h) for h in self.state.schedule):
            if self.state.height < at <= height:
                self._run_schedule(at)
        self._drop_expired(height)
        self.state.height = height

    def apply(self, operation: str, payload: Any, context: Context) -> Result:
        """Apply one operation at its position in the open block.

        A ``RegistryError`` while validating is a rejection: the result carries its code and
        the state is unchanged. Any other exception, and any exception while the validated
        change is made, propagates: the node stops and nothing from the block is written
        (ADR 0007 §10.5).
        """
        if self._block is None or context.block != self._block:
            raise RuntimeError("apply outside its block")
        if operation == INCLUSION_REPORTS:
            return self._apply_reports(context)
        op_id, used = operation_id(operation, payload), used_id(operation, payload)
        # A copy of a request applied earlier in this block is a duplicate (§3.4). A copy of one
        # applied in an earlier block is refused by the one-time key it used up (Amendment 13).
        if used in self._block_ids:
            return Result(CODE_DUPLICATE, DUPLICATE_MESSAGE)
        if operation == "beaconRound":  # the cap counts signature checks, valid or not (ADR 0009 §11.10)
            refused = self.round_check_allowed(payload)
            if refused is not None:
                return Result(CODE_REJECTED, refused)
        checked = self._checked.pop(op_id, None)
        if checked is not None and checked[0] == (self.state.height, self.state.head_hash):
            # check() validated it against this very state: nothing was applied since, in this
            # block or another. Validating again would give the same change; reuse it.
            commit = checked[1]
        else:
            try:
                commit = self._handler(operation)(payload)  # validates fully, returns a state mutation
            except CapError as e:
                return Result(CODE_AT_CAP, str(e))
            except RegistryError as e:
                return Result(CODE_REJECTED, str(e))
        commit()
        self._touch(operation, payload)
        self._block_ids.add(used)
        if self._check_replay:
            self._refuses_replay(operation, payload)
        # The Phase 1 entry carries the full payload, and its op_id is that payload's, as in Phase 1
        # (§11.2 item 5). A request-only operation gets its full payload from the handler.
        full = getattr(commit, "full", payload)
        body = {"height": self._block.height, "network_id": self.network_id, "op_id": operation_id(operation, full),
                "operation": operation, "payload": full, "prev_hash": self.state.head_hash}
        entry = {"entry": body, "entry_hash": hash_value(body)}
        self.state.head_hash = entry["entry_hash"]
        self.entries.append(entry)
        return Result(CODE_APPLIED, entry=entry)

    def _apply_reports(self, context: Context) -> Result:
        """``inclusionReports`` (§10.6.3 item 7): first in a block that carries them, and valid by the
        application's check. Applied, it changes no state, and it is not in the Phase 1 log; the
        block keeps it. A failed check rejects it and forces nothing (§10.6.6 item 7)."""
        if self._reports is None or context.position != 0:
            return Result(CODE_REJECTED, "inclusion reports come first, in a block with vote extensions after "
                                         "the first height (ADR 0007 §10.6.3 items 3 and 10)")
        if self._reports:
            return Result(CODE_REJECTED, self._reports)
        return Result(CODE_APPLIED)

    def check(self, operation: str, payload: Any, *, keep: bool = True) -> Result:
        """Would the operation be applied first in the next block? Changes nothing (CheckTx).

        With ``keep``, the validation is kept for :meth:`apply` to reuse, among the last
        ``CHECK_CACHE_SIZE``; the oldest is dropped first."""
        if self._block is not None:
            raise RuntimeError("check inside a block")
        if operation == INCLUSION_REPORTS:
            return Result(CODE_REJECTED, "inclusion reports are made by the proposer, not submitted")
        op_id = operation_id(operation, payload)
        try:
            commit = self._handler(operation)(payload)
        except CapError as e:
            return Result(CODE_AT_CAP, str(e))
        except RegistryError as e:
            return Result(CODE_REJECTED, str(e))
        if keep:
            self._checked.pop(op_id, None)
            self._checked[op_id] = ((self.state.height, self.state.head_hash), commit)
            while len(self._checked) > CHECK_CACHE_SIZE:
                del self._checked[next(iter(self._checked))]
        return Result(CODE_APPLIED)

    def _exec_height(self) -> int:
        """The height an operation is applied at: the open block's, else the next block's (§4 item 2)."""
        return self._block.height if self._block is not None else self.state.height + 1

    def _block_start_head(self) -> str:
        """The chain head at the end of the previous block (§11.2 item 2)."""
        return self._block_head if self._block is not None else self.state.head_hash

    def _refuses_replay(self, operation: str, payload: Any) -> None:
        """For checks: the request just applied, validated again at once, is refused by the one-time
        key it used up (Amendment 13). Not at the cap: a cap frees, a used key does not."""
        try:
            self._handler(operation)(request_of(operation, payload))
        except CapError as e:
            raise RuntimeError(f"a replay of {operation} was refused only at the cap: {e}") from e
        except RegistryError:
            return
        raise RuntimeError(f"a replay of {operation} would be applied again (Amendment 13)")

    def _handler(self, operation: Any):
        handler = self.handlers().get(operation) if isinstance(operation, str) else None
        if handler is None:
            raise RegistryError(f"unsupported operation {operation!r}")
        return handler

    def handlers(self) -> dict[str, Any]:
        """Each operation and its handler, which validates and returns the change."""
        return {
            "registerNode": self._validate_register,
            "activateNode": self._validate_activate,
            "updateProvenance": self._validate_provenance_update,
            "recordCheckpoint": self._validate_checkpoint,
            "registerWorkflow": self._validate_workflow_registration,
            "beaconRound": self._validate_beacon,
            "roleAssignment": self._validate_role_assignment,
            "recordWithdrawal": self._validate_withdrawal,
            "assignCorroboration": self._validate_corroboration,
            "recordSynthesis": self._validate_synthesis,
            "commitCalibration": self._validate_calibration_commit,
            "revealCalibration": self._validate_calibration_reveal,
            "scoreCalibration": self._validate_calibration_score,
            "registerRequester": self._validate_requester,
            "registerSupplier": self._validate_supplier,
            "publishAnswer": self._validate_publish_answer,
            "revealChecks": self._validate_reveal,
            "missedReveal": self._validate_missed_reveal,
            "registerChecker": self._validate_checker,
            "attestChecks": self._validate_attestation,
            "missedSynthesis": self._validate_missed_synthesis,
            **self._validator_handlers(),
            **self._node_handlers(),
        }

    def _touch(self, operation: str, payload: dict[str, Any]) -> None:
        """Record which nodes, workflows and calibration sets an applied operation may have
        changed. The app hash rehashes only those (:class:`dgi.orderer.StateHasher`); a test
        compares it with a full hash after every block of the suite."""
        body = payload.get("body") if isinstance(payload.get("body"), dict) else {}
        if operation in ("registerNode", "activateNode", "updateProvenance", "rotateKey", "exitNode") or \
                operation in ("suspendNode", "reinstateNode") and body.get("authority") == "operator":
            self.touched["nodes"].add(body["node_id"])
        elif operation == "recordCheckpoint":
            self.touched["workflows"].add(payload["workflow"]["workflow_id"])
        elif operation == "registerWorkflow" or operation == "recordWithdrawal":
            self.touched["workflows"].add(body["workflow_id"])
        elif operation in ("roleAssignment", "assignCorroboration", "recordSynthesis", "scoreCalibration",
                           "publishAnswer", "revealChecks", "missedReveal", "missedSynthesis"):
            self.touched["workflows"].add(payload["workflow_id"])
        elif operation == "attestChecks":
            self.touched["workflows"].add(body["workflow_id"])
        elif operation in ("commitCalibration", "revealCalibration"):
            sid = body["set_id"]
            self.touched["calibration_sets"].add(sid)
            revealed = self.state.calibration_sets[sid]["revealed"]
            if revealed:
                self.touched["workflows"].update(revealed["workflows"])

    # -- roles with a deadline (ADR 0007 §10.6.3) ---------------------------------
    def open_role_count(self) -> int:
        """Roles with a deadline at the executing height (item 11): open roles, grants neither used,
        revoked nor expired, and the answers still owed in workflows with a real check (§11.5
        Revision 5), counted from their contribution on."""
        height, wfs = self._exec_height(), self.state.workflows
        held = sum(len(self._pending_answers(wfs[wid])) for wid in {**self.state.unclosed, **self.state.answer_pending})
        return held + sum(1 for gid, wid in self.state.open_grants.items()
                          if wfs[wid].grants[gid]["constraints"]["expires_at"] >= height)

    def _check_cap(self, new_roles: int) -> None:
        if new_roles and self.open_role_count() + new_roles > self.params.g_max:
            raise CapError(f"{self.open_role_count()} roles have a deadline, and this draw opens {new_roles}: above the cap "
                           f"G_max = {self.params.g_max}; submit it again once roles close (ADR 0007 §10.6.3 item 11)")

    def role_of(self, operation: Any, payload: Any) -> tuple[bytes, int] | None:
        """The role key and deadline of the open role a deadline-sensitive operation is for, by
        the grant it names (a checkpoint) or the active grant for its workflow, role and node (a
        withdrawal), in current state; None if it is not deadline-sensitive or its role is not open."""
        if not deadline_sensitive(operation, payload):
            return None
        if operation == "beaconRound":
            round_ = payload["round"]
            if self.beacon is None or round_ not in self.state.beacon_wanted or round_ in self.state.drand_rounds:
                return None
            # Its rank among the waiting rounds, by bisection (ADR 0009 §11.4 item 3). The open roles
            # are counted only for a round that could be forced at all (§9 item 34).
            rank = bisect.bisect_left(self.waiting_rounds(), round_)
            if rank >= min(self.params.g_max, self.params.max_beacon_rounds_per_block):
                return None
            if rank >= self.params.g_max - len(self._deadline_roles(self._exec_height())):
                return None
            return beacon_round_key(round_), BEACON_ROUND_ORDER
        if operation == "publishAnswer":
            wf = self.state.workflows.get(payload["workflow_id"])
            role = None if wf is None else self._answer_role(wf, payload["role"])
            if role is None:
                return None
            return answer_role_key(role["grant_id"]), wf.checks["answer_deadline"] - 1
        if operation == "recordCheckpoint":
            gid = payload["authorization"]["capability_grant_id"]
            wid = self.state.open_grants.get(gid)
            wf_ref = payload.get("workflow")
            if wid is None or not isinstance(wf_ref, dict) or wf_ref.get("workflow_id") != wid:
                return None
            wf = self.state.workflows[wid]
        else:
            body = payload["body"]
            wf = self.state.workflows.get(body.get("workflow_id")) if isinstance(body.get("workflow_id"), str) else None
            if wf is None or not isinstance(body.get("role"), str) or not isinstance(body.get("node_id"), str):
                return None
            gid = self.active_grant(wf, body["role"], body["node_id"])
            if gid is None or gid not in self.state.open_grants:
                return None
        grant = wf.grants[gid]
        deadline = self.role_deadline(wf, grant["capability"]["scope"]["role"], grant["subject"]["node_id"])
        return role_key(gid), deadline

    def roles_with_deadline(self, height: int) -> dict[bytes, int]:
        """Role key -> deadline, for the roles with a deadline at or after ``height``, open or
        answer-pending: the roles an operation can still be forced for in the block at ``height``
        (§10.6.3 item 14). The deadline is the last height an operation for the role may be applied at.
        On a drand network, the named rounds that may be forced follow, after every role."""
        roles = self._deadline_roles(height)
        for round_ in self._forceable_rounds(height, len(roles)):
            roles[beacon_round_key(round_)] = BEACON_ROUND_ORDER
        return roles

    def _deadline_roles(self, height: int) -> dict[bytes, int]:
        roles = {}
        for gid, wid in self.state.open_grants.items():
            wf = self.state.workflows[wid]
            grant = wf.grants[gid]
            if grant["constraints"]["expires_at"] < height:
                continue
            deadline = self.role_deadline(wf, grant["capability"]["scope"]["role"], grant["subject"]["node_id"])
            if deadline is not None and deadline >= height:
                roles[role_key(gid)] = deadline
        # Answer-pending roles: a publishAnswer is on time below the answer deadline, so the last
        # height it can be applied at is the deadline less one (§11.5.2 item 1).
        for wid in self.state.answer_pending:
            cr = self.state.workflows[wid].checks
            last = cr["answer_deadline"] - 1
            if last >= height:
                for role in self._pending_answers(self.state.workflows[wid]):
                    roles[answer_role_key(cr["answer_roles"][role]["grant_id"])] = last
        return roles

    def _forceable_rounds(self, height: int, roles: int | None = None) -> list[int]:
        """The named drand rounds not yet recorded that reports may force in the block at ``height``
        (ADR 0009 §3 item 5): the lowest, in the room the roles with a deadline leave under G_max, so
        the bounds of §10.6.3 item 6 hold as they are, and at most the cap a block may record, so they
        always fit under it (§11.4 item 2). None on a stand-in network."""
        if self.beacon is None or not self.state.beacon_wanted:
            return []
        if roles is None:
            roles = len(self._deadline_roles(height))
        room = min(max(self.params.g_max - roles, 0), self.params.max_beacon_rounds_per_block)
        return self.waiting_rounds()[:room]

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
        """Active at the executing height: neither suspended nor exited (Amendment 19)."""
        return self.node_status(node_id) == "Active"

    def next_sequence(self, signer: str) -> int:
        return self.state.signer_sequences.get(signer, 0) + 1

    def sender_key(self, sender: str) -> str | None:
        """Public key of an Active node or of a requester known to the ledger."""
        if self.is_active(sender):
            return self.state.nodes[sender].public_key
        return self.state.requesters.get(sender)

    def workflow(self, workflow_id: str) -> WorkflowState:
        try:
            return self.state.workflows[workflow_id]
        except KeyError:
            raise RegistryError(f"unknown workflow {workflow_id}") from None

    def grant(self, workflow_id: str, grant_id: str) -> tuple[dict[str, Any], str]:
        wf = self.workflow(workflow_id)
        if grant_id not in wf.grants:
            raise RegistryError(f"unknown grant {grant_id}")
        return wf.grants[grant_id], wf.grant_status[grant_id]

    def check_indexes(self) -> None:
        """Check the indexes of Amendment 12 against the collections they index, rebuilt from
        nothing, and that beacon rounds are in height order (for checks: with
        ``DGI_CHECK_APP_HASH`` set, every block runs it)."""
        by_workflow: dict[str, dict[str, str]] = {}
        for cp_id, cp in self.state.checkpoints.items():
            first = cp["participants"][0]
            by_workflow.setdefault(cp["workflow"]["workflow_id"], {}) \
                .setdefault(f"{first['role']}/{first['node_id']}", cp_id)
        by_task: dict[str, list[str]] = {}
        for wid, wf in self.state.workflows.items():
            by_task.setdefault(wf.body["task_hash"], []).append(wid)
        if by_workflow != self.state.checkpoints_by_workflow:
            raise RuntimeError("checkpoints_by_workflow differs from the checkpoints it indexes")
        if by_task != self.state.workflows_by_task:
            raise RuntimeError("workflows_by_task differs from the workflows it indexes")
        # Amendment 14: the retirement queue holds exactly the finished workflows, once each, and no
        # index names a retired one; the schedule may (Amendment 16, §33.3 item 5).
        state = self.state
        queued = state.retiring()
        ended = sorted(wid for wid, wf in state.workflows.items() if wf.ended_at is not None)
        if sorted(queued) != ended:
            raise RuntimeError("the retirement queue differs from the finished workflows")
        if set(state.retire_queue) != set(range(state.retire_head, state.retire_tail)):
            raise RuntimeError("the retirement queue has a gap")
        live = state.workflows
        named = list(state.unclosed) + list(state.answer_pending) + list(state.open_grants.values()) \
            + state.queued()
        missing = sorted({wid for wid in named if wid not in live})
        if missing:
            raise RuntimeError(f"an index names a workflow not in the state: {missing[0]}")
        for wid in self.archive:
            if wid in live:
                raise RuntimeError(f"workflow {wid} is both in the state and retired")
        for wf in live.values():
            if any(cp_id not in state.checkpoints for cp_id in wf.checkpoint_ids):
                raise RuntimeError(f"a checkpoint of workflow {wf.workflow_id} is not in the state")
        if not self.params.checkpoints_without_grant:  # Amendment 15, §32.3 item 4
            stray = sorted(set(state.checkpoints_by_workflow) - set(live))
            if stray:
                raise RuntimeError(f"checkpoints_by_workflow names a workflow not in the state: {stray[0]}")
            if sum(len(wf.checkpoint_ids) for wf in live.values()) != len(state.checkpoints):
                raise RuntimeError("a checkpoint in the state belongs to no workflow in the state")
        open_sets: dict[str, dict[str, int]] = {}
        for sid, c in state.calibration_sets.items():
            if c["revealed"] is None and not c.get("missed"):
                open_sets.setdefault(state.supplier_operators[c["supplier_id"]], {})[sid] = c["commit_height"]
        if open_sets != {op: dict(sets) for op, sets in state.calibration_open.items()}:
            raise RuntimeError("calibration_open differs from the calibration sets neither revealed nor missed")
        for entries in state.schedule.values():  # Amendment 16: a reveal entry names its operator
            for kind, wid, *extra in entries:
                if kind == "reveal" and (len(extra) != 1 or extra[0] not in state.operators):
                    raise RuntimeError(f"the reveal entry of workflow {wid} does not name an operator")
        self.check_validators()  # Amendment 17
        self.check_nodes()  # Amendment 19
        self.check_beacon()  # ADR 0009
        # Amendment 15: the kept beacon rounds are contiguous, numbered by their keys, in height order,
        # and above the last one pruned.
        if sorted(state.beacons) != list(range(state.beacon_head, state.beacon_next)):
            raise RuntimeError("the kept beacon rounds are not beacon_head..beacon_next - 1")
        heights = [state.beacons[r]["height"] for r in range(state.beacon_head, state.beacon_next)]
        if any(state.beacons[r]["round"] != r for r in state.beacons):
            raise RuntimeError("a beacon round is kept under another round's number")
        if heights != sorted(heights) or (heights and heights[0] < state.beacon_pruned_height):
            raise RuntimeError("beacon rounds are not in height order")

    def seed_for(self, workflow_id: str) -> dict[str, Any] | None:
        """The first beacon at or after height h + k, or None if it does not exist yet. On a drand
        network: the draw's named round, once it stood and is recorded (ADR 0009 §3 item 4)."""
        if self.beacon is not None:
            return self.ready_round(DRAW, workflow_id)
        wf = self.workflow(workflow_id)
        target = wf.height + wf.body["seed_delay"]
        # Rounds are recorded in height order, so a binary search finds the first (Amendment 12).
        state = self.state
        if state.beacon_head > 1 and target <= state.beacon_pruned_height:  # cannot happen for a workflow still waiting (§32.3 item 2)
            raise RuntimeError(f"the seed of {workflow_id} (height {target}) may be a pruned beacon round")
        beacons = state.beacons
        i = bisect.bisect_left(range(state.beacon_head, state.beacon_next), target,
                               key=lambda r: dict.__getitem__(beacons, r)["height"])
        return beacons[state.beacon_head + i] if state.beacon_head + i < state.beacon_next else None

    def beacon_round(self, beacon_seed: str) -> dict[str, Any]:
        """The payload of the next stand-in beacon round."""
        round_ = self.state.beacon_next
        return {"beacon_seed": beacon_seed, "network_id": self.network_id, "round": round_,
                "source": selection.RANDOMNESS_SOURCE, "value": beacon_value(self.network_id, beacon_seed, round_)}

    # -- prepared records: what a request produces against committed state ---------
    def prepare_role_assignment(self, workflow_id: str) -> dict[str, Any]:
        """The ``roleAssignment`` record for a workflow, computed from the ledger alone.

        Anyone can call this; the registry calls it again to validate a submitted record.
        """
        wf = self.workflow(workflow_id)
        seed = self.seed_for(workflow_id)
        if seed is None and self.beacon is not None:
            raise RegistryError(f"seed for {workflow_id} is not available yet: its named drand round has not stood "
                                "or is not recorded (ADR 0009 §3 item 4)")
        if seed is None:
            raise RegistryError(f"seed for {workflow_id} is not available yet (needs a beacon at height >= "
                                f"{wf.height + wf.body['seed_delay']})")
        result = selection.draw(wf.pool, seed["value"], workflow_id, wf.requirements,
                                self.inactive_nodes(e["node_id"] for e in wf.pool))
        body = {
            "network_id": self.network_id,
            "workflow_id": workflow_id,
            "selection_protocol": selection.SELECTION_PROTOCOL,
            "pool_height": wf.height,
            "pool_hash": wf.pool_hash,
            "seed": seed if self.beacon is not None else {
                "source": selection.RANDOMNESS_SOURCE, "round": seed["round"], "height": seed["height"],
                "value": seed["value"]},
            "independence_evidence": selection.INDEPENDENCE_EVIDENCE,
            "mode": wf.requirements["mode"],
            "insufficient_policy": wf.requirements["insufficient_policy"],
            **result,
        }
        proof = hash_value(body)
        grants, _ = self._issue(wf, body["assignments"], proof, suffix="")
        return {**body, "grants": grants}

    def prepare_withdrawal(self, request: dict[str, Any]) -> dict[str, Any]:
        """Complete a signed withdrawal request with its deterministic replacement and grant."""
        body = request["body"]
        wf = self.workflow(body["workflow_id"])
        excluded = wf.withdrawn_operators | {self._operator_of(wf, body)}
        if body["role"] == selection.CORROBORATION:
            result = selection.corroborator(wf.pool, wf.assignment["seed"]["value"], wf.workflow_id, wf.requirements,
                                            wf.current, excluded, self.inactive_nodes(e["node_id"] for e in wf.pool))
        else:
            result = selection.replacement(wf.pool, wf.assignment["seed"]["value"], wf.workflow_id, wf.requirements,
                                           wf.current, body["role"], excluded,
                                           self.inactive_nodes(e["node_id"] for e in wf.pool))
        new = next((a for a in result["assignments"] if a["role"] == body["role"]), None)
        proof = hash_value({"request": request, "result": result})
        grants, _ = self._issue(wf, [new] if new else [], proof, suffix=f".r{len(wf.withdrawals) + 1}")
        return {**request, "result": result, "grants": grants}

    def prepare_corroboration(self, workflow_id: str, contents: dict[str, str]) -> dict[str, Any]:
        """The ``assignCorroboration`` record: the third independent solver for an agreed answer
        (ADR 0005), computed from the ledger alone. Anyone can call it; the registry recomputes it.

        ``contents`` is the signed content of the hypothesis, derivation and review: the registry
        draws a third solver only if they establish agreement (ADR 0006 §7)."""
        wf = self.workflow(workflow_id)
        if wf.assignment is None:
            raise RegistryError(f"workflow {workflow_id} has no role assignment")
        result = selection.corroborator(wf.pool, wf.assignment["seed"]["value"], wf.workflow_id, wf.requirements,
                                        wf.current, wf.withdrawn_operators,
                                        self.inactive_nodes(e["node_id"] for e in wf.pool))
        body = {"network_id": self.network_id, "workflow_id": workflow_id, "contents": dict(contents),
                "result": result}
        grants, _ = self._issue(wf, result["assignments"], hash_value(body), suffix="")
        return {**body, "grants": grants}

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
        if node_id in self.state.requesters:
            raise RegistryError(f"{node_id} is already a requester id")
        known_operator_key = self.state.operators.get(operator_id)
        if known_operator_key is not None and known_operator_key != body["operator_public_key"]:
            raise RegistryError(f"operator {operator_id} is bound to a different key")
        if operator_id in self.checker_operators:
            raise RegistryError(f"operator {operator_id} is a checker operator of the genesis: it runs no nodes "
                                "(Amendment 10 item 4)")
        if not verify(body["operator_public_key"], self.network_id, "registerNode", body, payload["operator_signature"]):
            raise RegistryError("invalid operator signature")
        if not verify(body["node_public_key"], self.network_id, "registerNode/proof-of-possession", body, payload["node_signature"]):
            raise RegistryError("invalid node proof of possession")
        self._not_a_validator_key(body["node_public_key"], body["operator_public_key"])
        self.not_a_node_key(body["operator_public_key"])
        if body["node_public_key"] in self.state.node_keys:
            raise RegistryError("this key has been a node's key: a node key is never used again (ADR 0007 §36.3 item 1)")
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
                capabilities=list(body["capabilities"]) if "capabilities" in body else None,
                provenance_history=[{"version": 1, "height": self._exec_height(),
                                     "model_provenance_id": body["model_provenance_id"],
                                     "runtime_provenance_id": body["runtime_provenance_id"],
                                     "changed_fields": []}],
                key_history=[[self._exec_height(), body["node_public_key"]]],
            )
            self.state.node_keys[body["node_public_key"]] = node_id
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
            rec.provenance_history.append({"version": rec.provenance_version, "height": self._exec_height(),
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
        if auth["finality_status"] != FINALITY_STATUS and not (
                self.params.local_mock_finality and auth["finality_status"] == LEGACY_FINALITY_STATUS):
            raise RegistryError(f"a checkpoint's finality_status is {FINALITY_STATUS!r}: it names a committed height "
                                "(ADR 0007 §36.3 item 8)")
        if auth["authorization_epoch"] > self.state.authorization_epoch or auth["ledger_height"] > self.state.height:
            raise RegistryError("checkpoint references a future authorization state")

        participant_ids = [p["node_id"] for p in cp["participants"]]
        if len(set(participant_ids)) != len(participant_ids):
            raise RegistryError("duplicate participant")
        for p in cp["participants"]:
            rec = self.state.nodes.get(p["node_id"])
            if rec is None or self.node_status(p["node_id"]) != "Active":
                raise RegistryError(f"participant {p['node_id']} is not an Active node")
            if p["model_provenance_id"] != rec.model_provenance_id or p["runtime_provenance_id"] != rec.runtime_provenance_id:
                raise RegistryError(f"participant {p['node_id']} provenance differs from its current "
                                    f"registered version (v{rec.provenance_version})")

        wf_state = self.state.workflows.get(wf["workflow_id"])
        grant_id = auth.get("capability_grant_id")
        if wf_state is not None:
            self._check_grant(wf_state, grant_id, cp["participants"])
        elif grant_id is not None:
            raise RegistryError("checkpoint references a grant, but its workflow is not registered")
        elif not self.params.checkpoints_without_grant:  # only to re-read ledgers before ADR 0001 (§32.3 item 4)
            raise RegistryError("a checkpoint needs a registered workflow and a grant (ADR 0007 §32.3 item 4)")

        signers = [s["signer"] for s in cp["signatures"]]
        if sorted(signers) != sorted(participant_ids):
            raise RegistryError("every participant must sign exactly once, and only participants may sign")
        if set(cp["signer_sequences"]) != set(signers):
            raise RegistryError("signer_sequences must cover exactly the signers")
        # A checkpoint for a role is deadline-sensitive and its sequence is neither checked nor
        # advanced (§10.6.3 item 13): its grant can be used once, and that is its replay protection.
        role_checkpoint = wf_state is not None
        if not role_checkpoint:
            for signer, seq in cp["signer_sequences"].items():
                if seq <= self.state.signer_sequences.get(signer, 0):
                    raise RegistryError(f"stale signer sequence for {signer} (replay)")

        body = checkpoint_signing_body(cp)
        for s in cp["signatures"]:
            if not verify(self.state.nodes[s["signer"]].public_key, self.network_id, "recordCheckpoint", body, s["signature"]):
                raise RegistryError(f"invalid signature from {s['signer']}")

        def commit() -> None:
            self.state.checkpoints[cp_id] = cp
            first = cp["participants"][0]
            self.state.checkpoints_by_workflow.setdefault(wf["workflow_id"], {}) \
                .setdefault(f"{first['role']}/{first['node_id']}", cp_id)
            if role_checkpoint:
                wf_state.checkpoint_ids.append(cp_id)
                wf_state.grant_status[grant_id] = "used"
                self.state.open_grants.pop(grant_id, None)
                wf_state.contributed[cp["participants"][0]["role"]] = self._exec_height()
            else:
                self.state.signer_sequences.update(cp["signer_sequences"])

        return commit

    # -- task-scoped roles (ADR 0001) ------------------------------------------
    def _check_grant(self, wf: WorkflowState, grant_id: str | None, participants: list[dict[str, Any]]) -> None:
        if grant_id is None:
            raise RegistryError("a checkpoint of a registered workflow must reference its role grant")
        if len(participants) != 1:
            raise RegistryError("a role contribution has exactly one participant")
        grant, status = wf.grants.get(grant_id), wf.grant_status.get(grant_id)
        if grant is None:
            raise RegistryError(f"unknown grant {grant_id} for workflow {wf.workflow_id}")
        p = participants[0]
        if grant["subject"]["node_id"] != p["node_id"]:
            raise RegistryError(f"grant {grant_id} was issued to {grant['subject']['node_id']}, not {p['node_id']}")
        if grant["capability"]["action"] != f"contribute:{p['role']}":
            raise RegistryError(f"grant {grant_id} allows {grant['capability']['action']}, not contribute:{p['role']}")
        if status != "active":
            raise RegistryError(f"grant {grant_id} is {status}")
        if grant_id in wf.authority_revoked:
            raise RegistryError(f"grant {grant_id} was revoked by the validators (ADR 0007 §36.3 item 5)")
        height = self._exec_height()
        if not grant["constraints"]["valid_from"] <= height <= grant["constraints"]["expires_at"]:
            raise RegistryError(f"grant {grant_id} is not valid at height {height}")
        deadline = self.role_deadline(wf, p["role"], p["node_id"])
        if deadline is not None and height > deadline:  # ADR 0004: a late answer is never recorded
            raise RegistryError(f"the deadline for {p['role']} passed at height {deadline}: too late")

    def role_deadline(self, wf: WorkflowState, role: str, node_id: str) -> int | None:
        """The last height at which the holder of ``role`` may contribute (ADR 0004), or None
        if it holds no active grant for it.

        A role's turn starts when its grant is issued, and the review's not before both
        answers are recorded, as the review is asked for only then. The deadline is the
        workflow's ``deadline`` (ledger heights) after that, and never beyond the grant's
        expiry. Without a ``deadline`` the grant's expiry is the deadline, as before ADR 0004.
        """
        gid = self.active_grant(wf, role, node_id)
        if gid is None:
            return None
        constraints = wf.grants[gid]["constraints"]
        if "deadline" not in wf.requirements:
            return constraints["expires_at"]
        start = constraints["valid_from"]
        if role == "review":
            start = max([start] + [wf.contributed[r] for r in ("hypothesis", "derivation") if r in wf.contributed])
        return min(start + wf.requirements["deadline"], constraints["expires_at"])

    def _issue(self, wf: WorkflowState, assignments: list[dict[str, str]], proof: str,
               suffix: str) -> tuple[list[dict[str, Any]], int]:
        """Capability grants a role assignment issues automatically (ADR 0001 §5)."""
        seq, grants = self.state.issuer_sequence, []
        valid_from = self._exec_height()
        for a in assignments:
            seq += 1
            role, wid = a["role"], wf.workflow_id
            grants.append({
                "operation": "grantCapability",
                "grant_id": f"{wid}.grant.{role}{suffix}",
                "network_id": self.network_id,
                "subject": {"node_id": a["node_id"]},
                "capability": {"resource": f"workflow:{wid}", "action": f"contribute:{role}",
                               "scope": {"role": role, "task_kind": wf.requirements["task_kind"], "workflow_id": wid}},
                "constraints": {"valid_from": valid_from, "expires_at": valid_from + GRANT_TTL, "max_uses": 1,
                                "delegation": {"allowed": False}},
                "consistency_class": "strict",
                "issuer": selection.SELECTION_PROTOCOL,
                "issuer_sequence": seq,
                "nonce": hash_value({"grant": f"{wid}.{role}{suffix}", "proof": proof})[7:39],
                "authorization_epoch": self.state.authorization_epoch,
                "authorization_proof": proof,
                "previous_state_hash": self._block_start_head(),
            })
        return grants, seq

    def _pool_snapshot(self, requirements: dict[str, Any]) -> list[dict[str, Any]]:
        reviews = self.state.records.get("review", {})
        contributions = self.state.records.get("contribution", {})
        pool = [{
            "node_id": rec.node_id,
            "operator_id": rec.operator_id,
            "model": rec.model,
            "model_provenance_id": rec.model_provenance_id,
            "runtime_provenance_id": rec.runtime_provenance_id,
            "infrastructure": list(rec.infrastructure),
            "capabilities": rec.declared_capabilities,
            "review_records": json.loads(json.dumps(reviews.get(rec.node_id, {}))),
            "contribution_records": json.loads(json.dumps(contributions.get(rec.node_id, {}))),
        } for rec in sorted(self.state.nodes.values(), key=lambda r: r.node_id) if self.is_active(rec.node_id)]
        if requirements["mode"] in selection.PAIRED_MODES:
            # Only workflows that use them carry the paired records, so the pools (and
            # hashes) of ledgers written before configuration F replay unchanged.
            pairing = self.state.records.get("pairing", {})
            for entry in pool:
                entry["pairing_records"] = json.loads(json.dumps(pairing.get(entry["node_id"], {})))
        # The liveness gate's evidence (ADR 0004), in every mode. Added only to nodes that have a
        # liveness event, so pools (and hashes) without any are unchanged.
        liveness = self.state.records.get("liveness", {})
        for entry in pool:
            rec = liveness.get(entry["node_id"], {})
            if any(rec.get(k, 0) for k in records.LIVENESS_EVENTS):
                entry["liveness_records"] = dict(rec)
        if requirements["mode"] in selection.CO_FAILURE_MODES:
            # Configuration G only (ADR 0001 §16): which pairs failed together.
            co = self.state.records.get("co_failure", {})
            for entry in pool:
                entry["co_failure_records"] = json.loads(json.dumps(co.get(entry["node_id"], {})))
        return pool

    def _validate_workflow_registration(self, payload: dict[str, Any]):
        body = payload.get("body")
        keys = {"comparison", "network_id", "register_by", "requester_id", "requester_public_key", "requirements",
                "seed_delay", "task_hash", "task_id", "workflow_id", "workflow_type"}
        if not isinstance(body, dict) or set(body) - {"checks_commitment"} != keys \
                or set(payload) != {"operation", "body", "requester_signature"}:
            raise RegistryError("malformed workflow registration")
        if body["network_id"] != self.network_id:
            raise RegistryError("workflow registration for a different network")
        wid = body["workflow_id"]
        if not isinstance(wid, str) or not _IDENTIFIER.match(wid) or len(wid) > 96:
            raise RegistryError("workflow_id is not a valid identifier")
        # A registration expires, and the id carries its expiry, so neither a replay nor a reuse of
        # the id is valid once its workflow may have retired (Amendment 14, §31.3 items 1 and 2).
        by, height = body["register_by"], self._exec_height()
        if not isinstance(by, int) or isinstance(by, bool):
            raise RegistryError("register_by must be an integer height")
        if register_by_of(wid) != by:
            raise RegistryError(f"workflow id {wid} must end in .r{by}, its register_by (ADR 0007 §31.3 item 2)")
        if by < height:
            raise RegistryError(f"the registration expired at height {by} (register_by; ADR 0007 §31.3 item 1)")
        if by > height + self.params.registration_window:
            raise RegistryError(f"register_by {by} is more than {self.params.registration_window} heights ahead "
                                "(registration_window; ADR 0007 §31.3 item 1)")
        if wid in self.state.workflows or wid in self.state.checkpoints_by_workflow:
            raise RegistryError(f"workflow {wid} already exists")
        rid, rkey = body["requester_id"], body["requester_public_key"]
        if not isinstance(rid, str) or not _IDENTIFIER.match(rid) or rid in self.state.nodes:
            raise RegistryError("requester_id must be an identifier that is not a node id")
        if self.state.requesters.get(rid, rkey) != rkey:
            raise RegistryError(f"requester {rid} is bound to a different key")
        if not verify(rkey, self.network_id, "registerWorkflow", body, payload["requester_signature"]):
            raise RegistryError("invalid requester signature")
        k = body["seed_delay"]
        if not isinstance(k, int) or isinstance(k, bool) or not 1 <= k <= MAX_SEED_DELAY:
            raise RegistryError(f"seed_delay must be an integer in 1..{MAX_SEED_DELAY}")
        if self.beacon is not None and k != 1:
            raise RegistryError("on a drand network the draw's round is named at registration, so seed_delay is 1 "
                                "(ADR 0009 §3 item 4)")
        _check_requirements(body["requirements"])
        comparison = body["comparison"]
        if not isinstance(comparison, dict) or not set(comparison) <= set(COMPARISON_KEYS) \
                or not isinstance(comparison.get("type"), str):
            raise RegistryError(f"comparison names how answers are compared: a 'type', and only {COMPARISON_KEYS}")
        checked = not check_is_derivable(comparison)
        if checked:
            self._check_checked_registration(body)
        elif "checks_commitment" in body:
            raise RegistryError("a task without a real check commits to no checks")
        pool = self._pool_snapshot(body["requirements"])

        def commit() -> None:
            self.state.requesters.setdefault(rid, rkey)
            self.state.workflows[wid] = WorkflowState(workflow_id=wid, height=self._exec_height(), body=body,
                                                      pool=pool, pool_hash=hash_value(pool))
            self.state.workflows_by_task.setdefault(body["task_hash"], []).append(wid)
            self.state.task_first_registered.setdefault(task_key(body["task_hash"]), self._exec_height())
            if self.beacon is not None:  # the draw's round is named here (ADR 0009 §3 item 4); its
                self.name_use(DRAW, wid)  # window is scheduled once the naming stands
            else:
                self._schedule(self.assignment_deadline(self.state.workflows[wid]), "assignment", wid)
            if checked:
                self.state.workflows[wid].checks = {
                    "closed_at": None, "answer_deadline": None, "answer_roles": {}, "answers": {}, "missed": [],
                    "settled_at": None, "reveal_deadline": None, "revealed": None, "missed_reveal": False,
                    "outcomes": {}, "attest_roles": [], "attestations": [], "outcomes_settled_at": None,
                    "synthesis_deadline": None, "missed_synthesis": None}

        return commit

    def _check_checked_registration(self, body: dict[str, Any]) -> None:
        """A workflow with a real check (ADR 0007 §7.1 item 1, §11.4 items 2 and 3): it carries a
        commitment to its checks, its requester is tied to a registered operator, and that
        operator is not over the missed-reveal gate."""
        commitment = body.get("checks_commitment")
        if not isinstance(commitment, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", commitment):
            raise RegistryError("a workflow for a task with a real check carries the salted hash of its checks "
                                "(checks_commitment, ADR 0007 §7.1 item 1)")
        operator = self.state.requester_operators.get(body["requester_id"])
        if operator is None:
            raise RegistryError(f"requester {body['requester_id']} is not registered by an operator: only such a "
                                "requester may register a workflow with a real check (ADR 0007 §11.4 item 2)")
        rec = self.state.reveal_records.get(operator, {"due": 0, "missed": 0})
        if rec["due"] >= REVEAL_GATE_MIN and rec["missed"] * 1000 > REVEAL_GATE_PERMILLE * rec["due"]:
            raise RegistryError(f"operator {operator}'s requesters missed {rec['missed']} of {rec['due']} reveals, above "
                                f"{REVEAL_GATE_PERMILLE / 10:g}%: no new workflow with a real check until the share "
                                "falls (ADR 0007 §11.4 item 3)")

    def _validate_requester(self, payload: dict[str, Any]):
        body = payload.get("body") if isinstance(payload, dict) else None
        if not isinstance(body, dict) or set(payload) != {"body", "operator_signature", "requester_signature"} \
                or set(body) != {"network_id", "operator_id", "requester_id", "requester_public_key"}:
            raise RegistryError("malformed requester registration")
        if body["network_id"] != self.network_id:
            raise RegistryError("requester registration for a different network")
        rid, rkey, op = body["requester_id"], body["requester_public_key"], body["operator_id"]
        if not isinstance(rid, str) or not _IDENTIFIER.match(rid) or rid in self.state.nodes:
            raise RegistryError("requester_id must be an identifier that is not a node id")
        if rid in self.state.requester_operators:
            raise RegistryError(f"requester {rid} is already registered by operator {self.state.requester_operators[rid]}")
        if self.state.requesters.get(rid, rkey) != rkey:
            raise RegistryError(f"requester {rid} is bound to a different key")
        if op not in self.state.operators:
            raise RegistryError(f"operator {op} is not registered")
        if not verify(self.state.operators[op], self.network_id, "registerRequester", body,
                      payload["operator_signature"]):
            raise RegistryError("invalid operator signature")
        if not isinstance(rkey, str) or not verify(rkey, self.network_id, "registerRequester/proof-of-possession",
                                                   body, payload["requester_signature"]):
            raise RegistryError("invalid requester signature")
        self._not_a_validator_key(rkey)
        self.not_a_node_key(rkey)

        def commit() -> None:
            self.state.requesters.setdefault(rid, rkey)
            self.state.requester_operators[rid] = op

        return commit

    def _checked_workflow(self, payload: Any, keys: set[str], what: str) -> WorkflowState:
        if not isinstance(payload, dict) or set(payload) != keys:
            raise RegistryError(f"malformed {what}")
        if payload["network_id"] != self.network_id:
            raise RegistryError(f"{what} for a different network")
        wf = self.workflow(str(payload["workflow_id"]))
        if wf.checks is None:
            raise RegistryError(f"workflow {wf.workflow_id} has no real check: it has no {what}")
        return wf

    def _validate_publish_answer(self, payload: dict[str, Any]):
        wf = self._checked_workflow(payload, {"network_id", "role", "text", "workflow_id"}, "publishAnswer")
        role, text, height = payload["role"], payload["text"], self._exec_height()
        cr = wf.checks
        if cr["closed_at"] is None:
            raise RegistryError(f"a role of workflow {wf.workflow_id} is still open: its answers are published once "
                                "no role is (ADR 0007 §11.5.2 item 1)")
        answer = self._answer_role(wf, str(role))
        if answer is None:
            raise RegistryError(f"{role} of workflow {wf.workflow_id} has no answer pending")
        if height >= cr["answer_deadline"]:  # a missed answer is recorded at the deadline, before this
            raise RegistryError(f"the answer deadline of workflow {wf.workflow_id} is {cr['answer_deadline']}: too late")
        if not isinstance(text, str) or content_hash(text.encode("utf-8")) != answer["content_hash"]:
            raise RegistryError(f"the {role} answer is not the one its node signed in its checkpoint")

        def commit() -> None:
            cr["answers"][role] = {"text": text, "height": height}
            if not self._pending_answers(wf):
                self._settle_answers(wf, height)

        return commit

    def _validate_reveal(self, payload: dict[str, Any]):
        wf = self._checked_workflow(payload, {"answers", "checks", "network_id", "salt", "workflow_id"},
                                    "revealChecks")
        cr, height = wf.checks, self._exec_height()
        if cr["revealed"] is not None:
            raise RegistryError(f"workflow {wf.workflow_id} is already revealed")
        if cr["missed_reveal"]:
            raise RegistryError(f"workflow {wf.workflow_id} missed its reveal and ended with no status")
        if wf.outcome == "insufficient":
            raise RegistryError(f"workflow {wf.workflow_id} ended insufficient: it has nothing to settle "
                                "(ADR 0007 §15.2 item 6)")
        if cr["closed_at"] is None:
            raise RegistryError(f"a role of workflow {wf.workflow_id} is still open: the reveal waits until no role, "
                                "the review included, is open (ADR 0007 §11.3)")
        if cr["reveal_deadline"] is not None and height >= cr["reveal_deadline"]:
            raise RegistryError(f"the reveal deadline of workflow {wf.workflow_id} was {cr['reveal_deadline']}")
        salt, checks = payload["salt"], payload["checks"]
        if not isinstance(salt, str) or not re.fullmatch(f"[0-9a-f]{{{MIN_SALT_HEX},{MAX_SALT_HEX}}}", salt):
            raise RegistryError(f"the salt is {MIN_SALT_HEX} to {MAX_SALT_HEX} lowercase hex digits: at least 128 bits "
                                "(ADR 0007 §11.5.1 item 6)")
        if not isinstance(checks, dict) or checks_commitment(self.network_id, wf.workflow_id, wf.body["task_id"],
                                                             checks, salt) != wf.body["checks_commitment"]:
            raise RegistryError("the revealed checks do not match the workflow's commitment")
        answers = payload["answers"]
        if not isinstance(answers, dict):
            raise RegistryError("answers maps roles to their answer's text")
        carried = {}
        for role, text in sorted(answers.items()):
            if role not in cr["answer_roles"]:
                raise RegistryError(f"{role} of workflow {wf.workflow_id} contributed no answer")
            if role in cr["missed"]:
                raise RegistryError(f"the {role} answer was recorded missed at height {cr['answer_deadline']}: "
                                    "a reveal cannot carry it (ADR 0007 §11.5 Revision 7)")
            if not isinstance(text, str) or content_hash(text.encode("utf-8")) != \
                    cr["answer_roles"][role]["content_hash"]:
                raise RegistryError(f"the {role} answer is not the one its node signed in its checkpoint")
            if role not in cr["answers"]:
                carried[role] = text
        lacking = [r for r in sorted(cr["answer_roles"])
                   if r not in cr["answers"] and r not in cr["missed"] and r not in carried]
        if lacking:
            raise RegistryError(f"the reveal lacks the answers of {lacking}: each contributed answer is carried, "
                                "published, or recorded missed (ADR 0007 §7.1 item 2)")
        # Carrying is publishing, with the same deadline. At or after it every answer is already
        # published or missed, so nothing is left to carry (§11.5 Revision 7).
        if carried and height >= cr["answer_deadline"]:
            raise RegistryError(f"the answer deadline of workflow {wf.workflow_id} was {cr['answer_deadline']}")

        def commit() -> None:
            for role, text in carried.items():
                cr["answers"][role] = {"text": text, "height": height}
            if cr["settled_at"] is None:
                self._settle_answers(wf, height)
            cr["revealed"] = {"height": height, "checks": checks, "salt": salt}
            self.state.enqueue(wf.workflow_id)
            if self.beacon is not None:  # r* is named at h_rev (ADR 0009 §3 item 4)
                self.name_use(POINTS, wf.workflow_id)

        return commit

    def _validate_missed_reveal(self, payload: dict[str, Any]):
        wf = self._checked_workflow(payload, {"network_id", "workflow_id"}, "missedReveal")
        cr, height = wf.checks, self._exec_height()
        if cr["revealed"] is not None or cr["missed_reveal"]:
            raise RegistryError(f"workflow {wf.workflow_id} is already revealed, or its reveal recorded missed")
        if cr["reveal_deadline"] is None or height < cr["reveal_deadline"]:
            raise RegistryError(f"the reveal deadline of workflow {wf.workflow_id} has not passed "
                                f"({cr['reveal_deadline']}; ADR 0007 §11.4 item 1)")

        def commit() -> None:
            cr["missed_reveal"] = True
            rec = self.state.reveal_records.setdefault(self._requester_operator(wf), {"due": 0, "missed": 0})
            rec["missed"] += 1
            self._ending.setdefault(wf.workflow_id, False)  # it ends with no status (Amendment 14, §31.3 item 3)

        return commit

    def _validate_checker(self, payload: dict[str, Any]):
        """``registerChecker`` (Amendment 8). Signed by its operator, whose key it binds if the operator
        is new, and by the checker, as proof that it holds its key."""
        body = payload.get("body") if isinstance(payload, dict) else None
        keys = {"checker_id", "checker_public_key", "environment", "network_id", "operator_id", "operator_public_key"}
        if not isinstance(body, dict) or set(payload) != {"body", "operator_signature", "checker_signature"} \
                or set(body) != keys:
            raise RegistryError("malformed checker registration")
        if body["network_id"] != self.network_id:
            raise RegistryError("checker registration for a different network")
        cid, op, okey = body["checker_id"], body["operator_id"], body["operator_public_key"]
        if not isinstance(cid, str) or not _IDENTIFIER.match(cid) or cid in self.state.nodes \
                or cid in self.state.requesters or cid in self.state.checkers:
            raise RegistryError("checker_id must be a new identifier, not a node, requester or checker id")
        if not isinstance(op, str) or not _IDENTIFIER.match(op):
            raise RegistryError("operator_id is not a valid identifier")
        if self.state.operators.get(op, okey) != okey:
            raise RegistryError(f"operator {op} is bound to a different key")
        if self.checker_operators and op not in self.checker_operators:
            raise RegistryError(f"operator {op} is not a checker operator of the genesis (Amendment 10)")
        if self.checker_operators and self.checker_operators[op] != okey:
            raise RegistryError(f"operator {op} is listed in the genesis with a different key (Amendment 10)")
        env = body["environment"]
        if not isinstance(env, dict) or not {"software_hash", "dependencies"} <= set(env):
            raise RegistryError("a checker names its environment (software_hash, dependencies)")
        if not isinstance(okey, str) or not verify(okey, self.network_id, "registerChecker", body,
                                                   payload["operator_signature"]):
            raise RegistryError("invalid operator signature")
        if not isinstance(body["checker_public_key"], str) or not verify(
                body["checker_public_key"], self.network_id, "registerChecker/proof-of-possession", body,
                payload["checker_signature"]):
            raise RegistryError("invalid checker signature")
        self._not_a_validator_key(body["checker_public_key"], okey)
        self.not_a_node_key(body["checker_public_key"], okey)

        def commit() -> None:
            self.state.operators.setdefault(op, okey)
            self.state.checkers[cid] = {"operator_id": op, "public_key": body["checker_public_key"],
                                        "environment": env}

        return commit

    def solving_operators(self, wf: WorkflowState) -> set[str]:
        """The operators of every node granted a solving role in ``wf``, replacements included."""
        return {self.state.nodes[g["subject"]["node_id"]].operator_id for g in wf.grants.values()
                if g["capability"]["scope"]["role"] in records.SOLVING_ROLES}

    def _validate_attestation(self, payload: dict[str, Any]):
        """``attestChecks`` (§7.4): a registered checker's outcomes for the roles a revealed workflow
        left to attestation. Its operator holds no solving role in the workflow (§7.4 item 3)."""
        body = payload.get("body") if isinstance(payload, dict) else None
        if not isinstance(body, dict) or set(payload) != {"body", "signature"} \
                or set(body) != {"checker_id", "network_id", "outcomes", "workflow_id"}:
            raise RegistryError("malformed attestation")
        if body["network_id"] != self.network_id:
            raise RegistryError("attestation for a different network")
        wf = self.workflow(str(body["workflow_id"]))
        cr = wf.checks
        if cr is None or cr["revealed"] is None or self.comparison_pending(wf):
            raise RegistryError(f"workflow {wf.workflow_id} has no compared checks to attest yet: the outcomes left "
                                "to attestation are fixed when its bounded comparisons have run (Amendment 9)")
        if not cr["attest_roles"]:
            raise RegistryError(f"the bounded comparison settled every check of workflow {wf.workflow_id}")
        if cr["outcomes_settled_at"] is not None:
            raise RegistryError(f"the outcomes of workflow {wf.workflow_id} are already settled")
        checker = self.state.checkers.get(body["checker_id"])
        if checker is None:
            raise RegistryError(f"checker {body['checker_id']} is not registered (Amendment 8)")
        if not verify(checker["public_key"], self.network_id, "attestChecks", body, payload["signature"]):
            raise RegistryError("invalid checker signature")
        if any(a["checker_id"] == body["checker_id"] for a in cr["attestations"]):
            raise RegistryError(f"checker {body['checker_id']} already attested workflow {wf.workflow_id}")
        if checker["operator_id"] in self.solving_operators(wf):
            raise RegistryError(f"operator {checker['operator_id']} holds a solving role in workflow "
                                f"{wf.workflow_id}: its checkers may not attest it (ADR 0007 §7.4 item 3)")
        outcomes = body["outcomes"]
        if not isinstance(outcomes, dict) or sorted(outcomes) != sorted(cr["attest_roles"]):
            raise RegistryError(f"an attestation gives the outcomes of exactly {sorted(cr['attest_roles'])}")
        for role, o in outcomes.items():
            if not isinstance(o, dict) or set(o) != {"complete", "detail", "method", "outcome"} \
                    or o["outcome"] not in OUTCOMES or not isinstance(o["complete"], bool) \
                    or not all(isinstance(o[k], str) and len(o[k]) <= MAX_ATTESTED_TEXT for k in ("method", "detail")):
                raise RegistryError(f"the {role} outcome is a check result: outcome (one of {OUTCOMES}), method, "
                                    f"detail (at most {MAX_ATTESTED_TEXT} characters each) and complete")
        height = self._exec_height()

        def commit() -> None:
            cr["attestations"].append({"checker_id": body["checker_id"], "operator_id": checker["operator_id"],
                                       "outcomes": outcomes, "height": height})
            self._attested.add(wf.workflow_id)

        return commit

    def _validate_missed_synthesis(self, payload: dict[str, Any]):
        """``missedSynthesis`` (§11.5.2 item 4): past the synthesis deadline with no synthesis. The
        workflow's status comes from the settled outcomes with no review; the review's calibration
        is not recorded."""
        wf = self._checked_workflow(payload, {"network_id", "workflow_id"}, "missedSynthesis")
        cr, height = wf.checks, self._exec_height()
        if cr["outcomes_settled_at"] is None:
            raise RegistryError(f"the outcomes of workflow {wf.workflow_id} are not settled")
        if wf.syntheses or cr["missed_synthesis"] is not None:
            raise RegistryError(f"workflow {wf.workflow_id} already has its synthesis, or its synthesis recorded missed")
        if height < cr["synthesis_deadline"]:
            raise RegistryError(f"the synthesis deadline of workflow {wf.workflow_id} has not passed "
                                f"({cr['synthesis_deadline']}; ADR 0007 §11.5.2 item 4)")
        status = self._status_without_review(wf)

        def commit() -> None:
            cr["missed_synthesis"] = {"height": height, **status}
            op = self._requester_operator(wf)
            self.state.missed_syntheses[op] = self.state.missed_syntheses.get(op, 0) + 1
            self._ending.setdefault(wf.workflow_id, False)

        return commit

    def _status_without_review(self, wf: WorkflowState) -> dict[str, Any]:
        """The status the synthesis rules give from the settled outcomes and the published answers,
        with no review: a policy that requires a review accepts nothing (§11.5.2 item 4). A role
        whose answer was missed has no answer and no outcome."""
        from .workflow import synthesis_from_contents

        cr = wf.checks
        task = comparison_task(wf.body["task_id"], wf.requirements["task_kind"], wf.body["comparison"])
        checks = self.settled_checks(wf)
        contents: dict[str, dict[str, Any]] = {"review": {"verdict": "none", "concerns": []}}
        for role in records.SOLVING_ROLES:
            contents[role] = self._answer_content(cr["answers"][role]["text"]) or {} if role in cr["answers"] else {}
            checks.setdefault(role, CheckResult("skipped", "withheld_answer",
                                                "the answer was not on the ledger by its deadline"))
        record = synthesis_from_contents(self, wf, task, contents, checks["hypothesis"], checks["derivation"],
                                         validate=False)
        acc = record["acceptance"]
        return {"status": record["status"], "accepted_answer": record["accepted_answer"],
                "accepted_from": record["accepted_from"], "route": acc["route"], "reason": acc["reason"]}

    def _close_calibration(self, sid: str) -> None:
        """A set is revealed or missed: it no longer holds its operator's workflows (§33.3 item 3)."""
        operator = self.state.supplier_operators[self.state.calibration_sets[sid]["supplier_id"]]
        sets = self.state.calibration_open[operator]
        del sets[sid]
        if not sets:
            del self.state.calibration_open[operator]

    def _validate_supplier(self, payload: dict[str, Any]):
        """``registerSupplier`` (Amendment 16, §33.3 item 1): a registered operator ties a calibration
        supplier to itself, as ``registerRequester`` does a requester."""
        body = payload.get("body") if isinstance(payload, dict) else None
        if not isinstance(body, dict) or set(payload) != {"body", "operator_signature", "supplier_signature"} \
                or set(body) != {"network_id", "operator_id", "supplier_id", "supplier_public_key"}:
            raise RegistryError("malformed supplier registration")
        if body["network_id"] != self.network_id:
            raise RegistryError("supplier registration for a different network")
        sid, skey, op = body["supplier_id"], body["supplier_public_key"], body["operator_id"]
        if not isinstance(sid, str) or not _IDENTIFIER.match(sid) or sid in self.state.nodes:
            raise RegistryError("supplier_id must be an identifier that is not a node id")
        if sid in self.state.supplier_operators:
            raise RegistryError(f"supplier {sid} is already registered by operator {self.state.supplier_operators[sid]}")
        if self.state.suppliers.get(sid, skey) != skey:
            raise RegistryError(f"supplier {sid} is bound to a different key")
        if op not in self.state.operators:
            raise RegistryError(f"operator {op} is not registered")
        if not verify(self.state.operators[op], self.network_id, "registerSupplier", body, payload["operator_signature"]):
            raise RegistryError("invalid operator signature")
        if not isinstance(skey, str) or not verify(skey, self.network_id, "registerSupplier/proof-of-possession",
                                                   body, payload["supplier_signature"]):
            raise RegistryError("invalid supplier signature")
        self._not_a_validator_key(skey)
        self.not_a_node_key(skey)

        def commit() -> None:
            self.state.suppliers.setdefault(sid, skey)
            self.state.supplier_operators[sid] = op

        return commit

    def _validate_calibration_commit(self, payload: dict[str, Any]):
        body = payload.get("body")
        keys = {"network_id", "set_id", "supplier_id", "supplier_public_key", "commitment", "count"}
        if set(payload) != {"body", "signature"} or not isinstance(body, dict) or set(body) != keys:
            raise RegistryError("malformed calibration commitment")
        if body["network_id"] != self.network_id:
            raise RegistryError("calibration commitment for a different network")
        sid, sup, skey = body["set_id"], body["supplier_id"], body["supplier_public_key"]
        for name, value in (("set_id", sid), ("supplier_id", sup)):
            if not isinstance(value, str) or not _IDENTIFIER.match(value):
                raise RegistryError(f"{name} is not a valid identifier")
        if sid in self.state.calibration_sets:
            raise RegistryError(f"calibration set {sid} already exists")
        if sup in self.state.nodes:
            raise RegistryError("supplier_id must not be a node id")
        operator = self.state.supplier_operators.get(sup)
        if operator is None:
            raise RegistryError(f"supplier {sup} is not registered by an operator: only such a supplier may commit a "
                                "calibration set (ADR 0007 §33.3 item 1)")
        if self.state.suppliers[sup] != skey:
            raise RegistryError(f"supplier {sup} is bound to a different key")
        open_sets = len(self.state.calibration_open.get(operator) or ())
        if open_sets >= self.params.max_open_calibration_sets:
            raise RegistryError(f"operator {operator} has {open_sets} calibration sets neither revealed nor missed, "
                                f"at most max_open_calibration_sets ({self.params.max_open_calibration_sets}): "
                                "reveal one first (ADR 0007 §33.3 item 4)")
        n = body["count"]
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= calibration.MAX_SET_SIZE:
            raise RegistryError(f"count must be an integer in 1..{calibration.MAX_SET_SIZE}")
        if not isinstance(body["commitment"], str) or not body["commitment"].startswith("sha256:"):
            raise RegistryError("commitment must be a sha256 hash")
        if not verify(skey, self.network_id, "commitCalibration", body, payload["signature"]):
            raise RegistryError("invalid calibration commitment signature")

        def commit() -> None:
            height = self._exec_height()
            deadline = height + self.params.calibration_reveal_window
            self.state.calibration_sets[sid] = {"supplier_id": sup, "commitment": body["commitment"], "count": n,
                                                "commit_height": height, "revealed": None,
                                                "reveal_deadline": deadline, "missed": False}
            self.state.calibration_open.setdefault(operator, {})[sid] = height
            self._schedule(deadline, "calibration", sid)
        return commit

    def _validate_calibration_reveal(self, payload: dict[str, Any]):
        body = payload.get("body")
        keys = {"network_id", "set_id", "supplier_id", "salt", "task_hashes"}
        if set(payload) != {"body", "signature"} or not isinstance(body, dict) or \
                set(body) not in (keys, keys | {"sealed_tasks"}):
            raise RegistryError("malformed calibration reveal")
        if body["network_id"] != self.network_id:
            raise RegistryError("calibration reveal for a different network")
        cset = self.state.calibration_sets.get(body["set_id"])
        if cset is None:
            raise RegistryError(f"no calibration commitment for set {body['set_id']}")
        if cset["revealed"] is not None:
            raise RegistryError(f"calibration set {body['set_id']} is already revealed")
        if cset["missed"] or self._exec_height() >= cset["reveal_deadline"]:
            raise RegistryError(f"calibration set {body['set_id']} missed its reveal deadline "
                                f"({cset['reveal_deadline']}; ADR 0007 §31.3 item 5)")
        if body["supplier_id"] != cset["supplier_id"]:
            raise RegistryError("only the supplier that committed a set can reveal it")
        if not verify(self.state.suppliers[cset["supplier_id"]], self.network_id, "revealCalibration", body,
                      payload["signature"]):
            raise RegistryError("invalid calibration reveal signature")
        hashes = body["task_hashes"]
        if not isinstance(hashes, list) or hashes != sorted(set(hashes)) or not isinstance(body["salt"], str):
            raise RegistryError("task_hashes must be a sorted list without repeats, and salt a string")
        sealed = body.get("sealed_tasks")
        if sealed is not None:  # sealed answers (ADR 0001 §18): every task, in full, under its hash
            if not isinstance(sealed, dict) or sorted(sealed) != hashes:
                raise RegistryError("sealed_tasks must hold every task of the set, under its task hash")
            for h, t in sealed.items():
                try:
                    task = Task.from_dict(t) if isinstance(t, dict) and set(t) == _SEALED_TASK_KEYS else None
                except (ValueError, KeyError, TypeError) as e:
                    raise RegistryError(f"sealed task {h} is not a valid task: {e}") from e
                if task is None or calibration.task_hash(task) != h:
                    raise RegistryError(f"sealed task {h} is not the task with that hash")
        if len(hashes) != cset["count"] or \
                calibration.commitment(body["set_id"], body["salt"], hashes, sealed) != cset["commitment"]:
            raise RegistryError("the revealed set does not match its commitment")
        # Only workflows registered after the commitment by a requester of the supplier's operator run the
        # set's tasks (Amendment 16, §33.3 item 2); the check of earlier registrations below reads them all.
        operator = self.state.supplier_operators[cset["supplier_id"]]
        by_hash = {h: [wf for wf in (self.state.workflows[wid] for wid in self.state.workflows_by_task.get(h, ()))
                       if wf.height > cset["commit_height"]
                       and self.state.requester_operators.get(wf.body["requester_id"]) == operator]
                   for h in hashes}
        for h in hashes:
            wfs = by_hash.get(h, [])
            # Read from the first registration, kept after its workflow retires (Amendment 14, §31.8).
            first = self.state.task_first_registered.get(task_key(h))  # by its prefix (Amendment 15, §32.3 item 3)
            if first is not None and first <= cset["commit_height"]:
                early = next((wid for wid in self.state.workflows_by_task.get(h, ())
                              if self.state.workflows[wid].height <= cset["commit_height"]), None)
                raise RegistryError(f"task {h} was registered before the commitment "
                                    f"({f'workflow {early}' if early else f'at height {first}'}): "
                                    "the ledger cannot show it was unseen")
            if not wfs:
                raise RegistryError(f"task {h} of the set has not run for operator {operator}: a set is revealed only "
                                    "after all its tasks, run by its own operator's requesters (ADR 0007 §33.3 item 2)")
            pending = [wf.workflow_id for wf in wfs if not wf.syntheses and wf.outcome != "insufficient"]
            if pending:
                raise RegistryError(f"workflow {pending[0]} of the set has not finished")
        workflows = sorted(wf.workflow_id for wfs in by_hash.values() for wf in wfs)

        def commit() -> None:
            cset["revealed"] = {"height": self._exec_height(), "workflows": workflows}
            self._close_calibration(body["set_id"])
            if sealed is not None:
                cset["sealed_tasks"] = sealed
            for wfs in by_hash.values():
                for wf in wfs:
                    wf.calibration_set = body["set_id"]
        return commit

    def _validate_calibration_score(self, payload: dict[str, Any]):
        """Score a workflow on a task without a check against its sealed answer (ADR 0001 §18).

        Anyone may submit it: each answer is checked against the content hash its node
        signed in the workflow's checkpoint, so the submitter cannot change what is scored.
        """
        if set(payload) != {"network_id", "workflow_id", "contents"} or not isinstance(payload["contents"], dict):
            raise RegistryError("malformed calibration score")
        if payload["network_id"] != self.network_id:
            raise RegistryError("calibration score for a different network")
        wf = self.workflow(str(payload["workflow_id"]))
        cset = self.state.calibration_sets.get(wf.calibration_set or "")
        sealed = (cset or {}).get("sealed_tasks")
        if not sealed:
            raise RegistryError(f"workflow {wf.workflow_id} is not in a revealed calibration set with sealed answers")
        task = Task.from_dict(sealed[wf.body["task_hash"]])
        if task.verifier.get("type") != "none":
            raise RegistryError(f"task {task.task_id} has an objective check: its synthesis already scored it")
        if not wf.syntheses:
            raise RegistryError(f"workflow {wf.workflow_id} has no synthesis to score")
        if wf.sealed_score is not None:
            raise RegistryError(f"workflow {wf.workflow_id} is already scored")
        contents = payload["contents"]
        if set(contents) != {"hypothesis", "derivation"}:
            raise RegistryError("a calibration score carries the hypothesis and the derivation answers")
        first = wf.syntheses[0]
        holders, score = {}, {}
        for role in selection.ROLES:
            cp = self.state.checkpoints[first["inputs"][role]["checkpoint_id"]]
            holders[role] = cp["participants"][0]["node_id"]
        for role in ("hypothesis", "derivation"):
            text = contents[role]
            if not isinstance(text, str) or \
                    content_hash(text.encode("utf-8")) != first["inputs"][role]["content_hash"]:
                raise RegistryError(f"the {role} answer is not the one its node signed in the ledger")
            try:
                answer = json.loads(text).get("answer")
            except (ValueError, AttributeError) as e:
                raise RegistryError(f"the {role} answer is not a JSON object") from e
            score[role] = calibration.score_answer(task, answer)
        verdict = first["record"]["review"]["verdict"]
        checks = {c["subject"]: c for c in first["record"]["objective_checks"]}
        settled = {role: records.definitive(checks[role]) for role in ("hypothesis", "derivation")}

        def commit() -> None:
            wf.sealed_score = score
            records.apply_sealed_score(self.state.records, task_kind=wf.requirements["task_kind"], holders=holders,
                                       verdict=verdict, hyp=score["hypothesis"], der=score["derivation"],
                                       settled=settled)
        return commit

    def _validate_beacon(self, payload: dict[str, Any]):
        if self.beacon is not None:  # a drand network takes drand rounds only (ADR 0009 §3 item 9)
            return self._validate_drand_round(payload)
        if isinstance(payload, dict) and payload.get("source") == DRAND:
            raise RegistryError("this network names the stand-in beacon: it refuses drand rounds (ADR 0009 §3 item 9)")
        round_ = self.state.beacon_next
        seed = payload.get("beacon_seed")
        if not isinstance(seed, str) or not seed:
            raise RegistryError("beacon round needs a beacon_seed")
        if self.state.beacon_seed is not None and seed != self.state.beacon_seed:
            raise RegistryError("beacon_seed differs from the one this ledger's beacon started with")
        expected = {"beacon_seed": seed, "network_id": self.network_id, "round": round_,
                    "source": selection.RANDOMNESS_SOURCE, "value": beacon_value(self.network_id, seed, round_)}
        if payload != expected:
            raise RegistryError("beacon round does not match the stand-in beacon rule")

        def commit() -> None:
            self.state.beacon_seed = seed
            self.state.beacons[round_] = {"round": round_, "height": self._exec_height(), "value": expected["value"]}
            self.state.beacon_next = round_ + 1

        return commit

    def _validate_role_assignment(self, payload: dict[str, Any]):
        if not isinstance(payload, dict):
            raise RegistryError("malformed role assignment")
        request = set(payload) == REQUEST_FIELDS["roleAssignment"]
        if request and payload["network_id"] != self.network_id:
            raise RegistryError("role assignment for a different network")
        wf = self.workflow(str(payload.get("workflow_id", "")))
        if wf.assignment is not None:
            raise RegistryError(f"workflow {wf.workflow_id} already has a role assignment")
        deadline = self.assignment_deadline(wf)
        if wf.outcome == "unassigned" or (deadline is not None and self._exec_height() >= deadline):
            raise RegistryError(f"workflow {wf.workflow_id}: its assignment window has passed at height "
                                f"{self.assignment_deadline(wf)} (ADR 0007 §32.3 item 1)")
        full = self.prepare_role_assignment(wf.workflow_id)
        if not request and payload != full:
            raise RegistryError("role assignment does not match the draw recomputed from the ledger")
        self._validate_grants(full["grants"])
        self._check_cap(len(full["grants"]))
        payload = full

        def commit() -> None:
            wf.assignment = payload
            wf.outcome = payload["outcome"]
            if self.beacon is not None:
                self.release_use(DRAW, wf.workflow_id)
            wf.current = [dict(a) for a in payload["assignments"]]
            wf.weakened = list(payload["weakened"])
            self._commit_grants(wf, payload["grants"])
            if wf.checks is not None and wf.outcome != "insufficient":
                self.state.unclosed[wf.workflow_id] = None
            if wf.outcome == "insufficient":  # it issues no grants and is finished (Amendment 14, §31.3 item 3)
                self._ending.setdefault(wf.workflow_id, False)

        commit.full = payload  # type: ignore[attr-defined]
        return commit

    def _validate_grants(self, grants: list[dict[str, Any]]) -> None:
        for g in grants:
            try:
                schemas.validate("capability_grant", g)
            except schemas.SchemaError as e:
                raise RegistryError(str(e)) from e

    def _commit_grants(self, wf: WorkflowState, grants: list[dict[str, Any]]) -> None:
        for g in grants:
            wf.grants[g["grant_id"]] = g
            wf.grant_status[g["grant_id"]] = "active"
            self.state.open_grants[g["grant_id"]] = wf.workflow_id
            records.apply_assigned(self.state.records, node_id=g["subject"]["node_id"])
        self.state.issuer_sequence += len(grants)

    def _operator_of(self, wf: WorkflowState, body: dict[str, Any]) -> str:
        holder = wf.holder(body.get("role", ""))
        if holder is None or holder["node_id"] != body.get("node_id"):
            raise RegistryError(f"{body.get('node_id')} does not hold role {body.get('role')} "
                                f"in workflow {wf.workflow_id}")
        return holder["operator_id"]

    def active_grant(self, wf: WorkflowState, role: str, node_id: str) -> str | None:
        return next((gid for gid, g in wf.grants.items() if wf.grant_status[gid] == "active"
                     and g["subject"]["node_id"] == node_id and g["capability"]["action"] == f"contribute:{role}"),
                    None)

    def _validate_corroboration(self, payload: dict[str, Any]):
        request = isinstance(payload, dict) and set(payload) == REQUEST_FIELDS["assignCorroboration"]
        if not isinstance(payload, dict) or not request and set(payload) != {"network_id", "workflow_id", "contents",
                                                                            "result", "grants"}:
            raise RegistryError("malformed corroboration assignment")
        if payload["network_id"] != self.network_id:
            raise RegistryError("corroboration assignment for a different network")
        wf = self.workflow(str(payload["workflow_id"]))
        if wf.assignment is None or wf.outcome == "insufficient":
            raise RegistryError(f"workflow {wf.workflow_id} has no active role assignment")
        if not acceptance.needs_third(acceptance.policy_of(wf.requirements)):
            raise RegistryError("the workflow's acceptance policy does not ask for a third independent solver")
        if wf.corroboration is not None:
            raise RegistryError("the third independent solver was already drawn")
        if wf.syntheses:
            raise RegistryError("the workflow already has its synthesis")
        if not {"hypothesis", "derivation", "review"} <= set(wf.contributed):
            raise RegistryError("a third solver is drawn only after the hypothesis, derivation and review are recorded")
        if not isinstance(payload["contents"], dict):
            raise RegistryError("malformed corroboration assignment")
        self._check_agreed(wf, payload["contents"])
        full = self.prepare_corroboration(wf.workflow_id, payload["contents"])
        if not request and payload != full:
            raise RegistryError("corroboration assignment does not match the one recomputed from the ledger")
        self._validate_grants(full["grants"])
        self._check_cap(len(full["grants"]))
        payload = full

        def commit() -> None:
            wf.corroboration = payload["result"]
            wf.current += [dict(a) for a in payload["result"]["assignments"]]
            self._commit_grants(wf, payload["grants"])

        commit.full = payload  # type: ignore[attr-defined]
        return commit

    def _check_substance(self, wf: WorkflowState, payload: dict[str, Any]) -> None:
        """The record must follow from what the nodes signed (ADR 0006).

        The payload carries the content of every input. Each must be the content its node signed
        (its checkpoint's content hash), and the record must be exactly what synthesis computes from
        them: answers, agreement, the effective review verdict, the third solver's answer and
        agreement, the status and the acceptance decision. The objective check outcomes are derived
        from the answers where the task has no check, and are otherwise the outcomes the state
        machine settled after the reveal (ADR 0007 §11.5.2): the record must use them as settled.
        """
        from .workflow import (
            synthesis_from_contents,  # synthesis is deterministic code, not a model call
        )

        inputs, contents = payload["inputs"], payload["contents"]
        if not isinstance(contents, dict) or set(contents) != set(inputs):
            raise RegistryError("synthesis contents must give the content of every input")
        parsed = {}
        for role, text in contents.items():
            if not isinstance(text, str) or content_hash(text.encode("utf-8")) != inputs[role]["content_hash"]:
                raise RegistryError(f"the {role} content is not the one its node signed")
            try:
                parsed[role] = json.loads(text)
            except ValueError as e:
                raise RegistryError(f"the {role} content is not JSON") from e
        record = payload["record"]
        try:
            task = comparison_task(wf.body["task_id"], wf.requirements["task_kind"], wf.body["comparison"])
            if check_is_derivable(wf.body["comparison"]):
                # No objective check: the outcomes follow from the answers alone, so they are worked
                # out here, not taken from the record (ADR 0006 §7).
                checks = self._derived_checks(task, parsed)
            else:
                # A real check: the outcomes the state machine settled, never the record's (ADR 0007
                # §7.1 item 4, §11.5.2 item 4). This closes ADR 0006 §3's forged outcome.
                checks = self.settled_checks(wf)
            expected = synthesis_from_contents(self, wf, task, parsed, checks["hypothesis"], checks["derivation"])
        except (KeyError, TypeError, ValueError) as e:
            raise RegistryError(f"synthesis cannot be recomputed from its inputs: {e}") from e
        if expected != record:
            diff = sorted(k for k in set(expected) | set(record) if expected.get(k) != record.get(k))
            raise RegistryError("the synthesis record does not follow from the signed contents (ADR 0006): "
                                + ", ".join(diff))

    @staticmethod
    def _derived_checks(task: Task, parsed: dict[str, dict[str, Any]]) -> dict[str, CheckResult]:
        """Check outcomes for a task without an objective check, from the answers alone: exactly what
        ``verification.check`` returns for it, with no reference answer involved."""
        return {role: check(task, parsed[role].get("answer"), allow_code_execution=False)
                for role in ("hypothesis", "derivation")}

    def _role_checkpoint(self, wf: WorkflowState, role: str) -> dict[str, Any]:
        """The checkpoint the current holder of ``role`` recorded in ``wf``."""
        holder = wf.holder(role)
        cp_id = None if holder is None else \
            self.state.checkpoints_by_workflow.get(wf.workflow_id, {}).get(f"{role}/{holder['node_id']}")
        if cp_id is not None:
            return self.state.checkpoints[cp_id]
        raise RegistryError(f"no {role} contribution recorded by its holder in workflow {wf.workflow_id}")

    def _check_agreed(self, wf: WorkflowState, contents: Any) -> None:
        """A third solver is drawn only for an agreed answer, and the registry establishes it (ADR 0006 §7).

        Agreement is possible only where the task has no objective check; there the check outcomes
        follow from the answers alone. So the registry recomputes the synthesis the workflow would
        record without a third solver, from the signed contents, and requires its status to be
        ``agreed``. Nothing is taken on trust.
        """
        from .workflow import synthesis_from_contents

        roles = ("hypothesis", "derivation", "review")
        if not isinstance(contents, dict) or set(contents) != set(roles):
            raise RegistryError("a corroboration assignment carries the hypothesis, derivation and review contents")
        if not check_is_derivable(wf.body["comparison"]):
            raise RegistryError("the task has an objective check: its answers cannot be 'agreed', so no third "
                                "solver is drawn")
        parsed = {}
        for role in roles:
            text = contents[role]
            if not isinstance(text, str) or \
                    content_hash(text.encode("utf-8")) != self._role_checkpoint(wf, role)["artifact"]["content_hash"]:
                raise RegistryError(f"the {role} content is not the one its node signed")
            try:
                parsed[role] = json.loads(text)
            except ValueError as e:
                raise RegistryError(f"the {role} content is not JSON") from e
        task = comparison_task(wf.body["task_id"], wf.requirements["task_kind"], wf.body["comparison"])
        checks = self._derived_checks(task, parsed)
        try:
            status = synthesis_from_contents(self, wf, task, parsed, checks["hypothesis"],
                                             checks["derivation"])["status"]
        except (KeyError, TypeError, ValueError) as e:
            raise RegistryError(f"agreement cannot be established from the contents: {e}") from e
        if status != "agreed":
            raise RegistryError(f"the signed contents do not establish agreement (status {status!r}): no third "
                                "solver is drawn")

    def _validate_withdrawal(self, payload: dict[str, Any]):
        request = isinstance(payload, dict) and set(payload) == REQUEST_FIELDS["recordWithdrawal"]
        if not isinstance(payload, dict) or not request and set(payload) != {"body", "signature", "result", "grants"}:
            raise RegistryError("malformed withdrawal")
        body = payload["body"]
        keys = {"network_id", "node_id", "reason", "role", "signer_id", "signer_kind", "workflow_id"}
        if not isinstance(body, dict) or set(body) != keys:
            raise RegistryError("malformed withdrawal")
        wf = self.workflow(str(body["workflow_id"]))
        if body["network_id"] != self.network_id:
            raise RegistryError("withdrawal for a different network")
        if wf.assignment is None or wf.outcome == "insufficient":
            raise RegistryError(f"workflow {wf.workflow_id} has no active role assignment")
        if body["reason"] not in WITHDRAWAL_REASONS:
            raise RegistryError(f"withdrawal reason must be one of {WITHDRAWAL_REASONS}")
        operator = self._operator_of(wf, body)
        grant_id = self.active_grant(wf, body["role"], body["node_id"])
        if grant_id is None:
            raise RegistryError("the role was already contributed (or its grant revoked or closed); it cannot be "
                                "withdrawn")
        signers = {"withdrawn": ("operator", operator), "no_answer": ("node", body["node_id"]),
                   "missed_deadline": ("ledger", ""), "suspended": ("ledger", ""), "exited": ("ledger", ""),
                   "revoked": ("ledger", "")}
        if (body["signer_kind"], body["signer_id"]) != signers[body["reason"]]:
            raise RegistryError("a withdrawal is signed by the node's operator; 'no_answer' by the node itself; "
                                "'missed_deadline' by no one (signer_kind 'ledger', empty signer_id), as the "
                                "registry checks it against the grant's expiry")
        if body["reason"] == "missed_deadline":
            expires = self.role_deadline(wf, body["role"], body["node_id"])
            if self._exec_height() <= expires:
                raise RegistryError(f"the deadline has not passed: the role is open until height {expires}")
            if payload["signature"] != "":
                raise RegistryError("a missed deadline carries no signature")
        elif body["reason"] in LEDGER_REASONS:  # Amendment 19, §36.3 items 4 to 6
            self.ledger_withdrawal_allowed(wf, body["reason"], body["node_id"], grant_id)
            if payload["signature"] != "":
                raise RegistryError(f"a {body['reason']!r} withdrawal is signed by the ledger: no signature")
        else:
            if body["reason"] == "no_answer" and not self.is_active(body["node_id"]):
                raise RegistryError(f"node {body['node_id']} is not Active: it signs nothing (ADR 0007 §36.3 item 1)")
            key = self.state.operators[operator] if body["reason"] == "withdrawn" \
                else self.state.nodes[body["node_id"]].public_key
            if not verify(key, self.network_id, "recordWithdrawal", body, payload["signature"]):
                raise RegistryError("invalid withdrawal signature")
        full = self.prepare_withdrawal({"body": body, "signature": payload["signature"]})
        if not request and payload != full:
            raise RegistryError("withdrawal replacement does not match the one recomputed from the ledger")
        self._validate_grants(full["grants"])
        payload = full  # a replacement closes a role as it opens one: never refused at the cap

        def commit() -> None:
            result = payload["result"]
            wf.grant_status[grant_id] = "revoked"
            self.state.open_grants.pop(grant_id, None)
            wf.withdrawn_operators.add(operator)
            wf.withdrawals.append({"role": body["role"], "node_id": body["node_id"], "operator_id": operator,
                                   "reason": body["reason"], "signer_kind": body["signer_kind"],
                                   "height": self._exec_height(), "outcome": result["outcome"]})
            self.state.withdrawals_by_operator[operator] = self.state.withdrawals_by_operator.get(operator, 0) + 1
            if body["reason"] not in LEDGER_REASONS:  # an authority's act, not silence (Amendment 19, §36.9)
                records.apply_liveness(self.state.records, node_id=body["node_id"], reason=body["reason"])
            if body["role"] == selection.CORROBORATION:
                # No third solver left is not too few participants: the agreed answer is simply not
                # corroborated, and the workflow still records its synthesis (ADR 0005).
                wf.current = [a for a in wf.current if a["role"] != body["role"]]
                wf.current += [dict(a) for a in result["assignments"]]
                self._commit_grants(wf, payload["grants"])
                return
            if result["outcome"] == "insufficient":
                # The workflow ends, at the end of the block (Amendment 4, §15.2 item 2).
                wf.current = [a for a in wf.current if a["role"] != body["role"]]
                self._ending[wf.workflow_id] = True
                return
            new = next(a for a in result["assignments"] if a["role"] == body["role"])
            wf.current = [dict(new) if a["role"] == body["role"] else a for a in wf.current]
            wf.weakened = sorted(set(wf.weakened) | set(result["weakened"]))
            if wf.weakened:
                wf.outcome = "assigned_weaker"
            self._commit_grants(wf, payload["grants"])

        commit.full = payload  # type: ignore[attr-defined]
        return commit

    def _validate_synthesis(self, payload: dict[str, Any]):
        keys = {"network_id", "workflow_id", "inputs", "contents", "record", "record_hash", "checker_environment",
                "method_reference"}
        if set(payload) != keys:
            raise RegistryError("malformed synthesis record")
        if payload["network_id"] != self.network_id:
            raise RegistryError("synthesis for a different network")
        wf = self.workflow(str(payload["workflow_id"]))
        if operation_id("recordSynthesis", payload) in wf.synthesis_ids:
            raise RegistryError(f"this synthesis is already recorded for workflow {wf.workflow_id}")
        if wf.assignment is None or wf.outcome == "insufficient":
            raise RegistryError(f"workflow {wf.workflow_id} has no active role assignment")
        cr = wf.checks
        if cr is not None and cr["missed_reveal"]:
            raise RegistryError(f"workflow {wf.workflow_id} missed its reveal and ended with no status "
                                "(ADR 0007 §11.4 item 1)")
        if cr is not None and cr["outcomes_settled_at"] is None:
            raise RegistryError(f"the outcomes of workflow {wf.workflow_id} are not settled: a synthesis is accepted "
                                "only after they are (ADR 0007 §7.1 item 4)")
        if cr is not None and cr["missed_synthesis"] is not None:
            raise RegistryError(f"workflow {wf.workflow_id} missed its synthesis (ADR 0007 §11.5.2 item 4)")
        if cr is not None and not wf.syntheses and self._exec_height() >= cr["synthesis_deadline"]:
            raise RegistryError(f"the synthesis deadline of workflow {wf.workflow_id} was {cr['synthesis_deadline']}")
        try:
            schemas.validate("verification_record", payload["record"])
        except schemas.SchemaError as e:
            raise RegistryError(str(e)) from e
        if hash_value(payload["record"]) != payload["record_hash"]:
            raise RegistryError("record_hash does not match the record")
        if payload["record"]["task_id"] != wf.body["task_id"]:
            raise RegistryError("synthesis is for a different task than the workflow")
        problem = acceptance.recheck(payload["record"], acceptance.policy_of(wf.requirements))
        if problem:
            raise RegistryError(f"synthesis acceptance (ADR 0003): {problem}")
        env = payload["checker_environment"]
        if not isinstance(env, dict) or not {"software_hash", "dependencies"} <= set(env):
            raise RegistryError("synthesis must name its checker environment (software_hash, dependencies)")
        inputs = payload["inputs"]
        roles = set(selection.ROLES) | ({selection.CORROBORATION} & set(inputs if isinstance(inputs, dict) else {}))
        if not isinstance(inputs, dict) or set(inputs) != roles:
            raise RegistryError("synthesis inputs must name one checkpoint per role")
        # ADR 0005: a third solver's answer is in the record exactly when one was asked for, and is an
        # input exactly when one was given.
        if (wf.corroboration is not None) != ("corroboration" in payload["record"]):
            raise RegistryError("the record has a third solver's answer exactly when one was drawn")
        if selection.CORROBORATION in inputs and payload["record"]["corroboration"]["answer"] is None:
            raise RegistryError("a third solver's input with no answer in the record")
        holders = {}
        for role in sorted(roles, key=lambda r: (r not in selection.ROLES, r)):
            ref = inputs[role]
            cp = self.state.checkpoints.get(ref.get("checkpoint_id", "")) if isinstance(ref, dict) else None
            if cp is None or cp["workflow"]["workflow_id"] != wf.workflow_id:
                raise RegistryError(f"{role} input is not a checkpoint of workflow {wf.workflow_id}")
            p = cp["participants"][0]
            holder = wf.holder(role)
            if p["role"] != role or holder is None or p["node_id"] != holder["node_id"]:
                raise RegistryError(f"{role} input was not produced by the node holding that role")
            if ref.get("content_hash") != cp["artifact"]["content_hash"]:
                raise RegistryError(f"{role} input content hash does not match its checkpoint")
            holders[role] = p["node_id"]
        holders.pop(selection.CORROBORATION, None)  # the third solver enters no quality record (ADR 0005)
        self._check_substance(wf, payload)

        synthesis_id = operation_id("recordSynthesis", payload)

        def commit() -> None:
            first = not wf.syntheses
            wf.syntheses.append(payload)
            wf.synthesis_ids.add(synthesis_id)
            if first:  # the workflow ends, at the end of the block (Amendment 4, §15.2 item 1)
                self._ending.setdefault(wf.workflow_id, False)
            if first and cr is not None:  # the solvers were counted at settlement (§11.5.2 item 3)
                records.apply_review(self.state.records, task_kind=wf.requirements["task_kind"],
                                     reviewer=holders["review"], record=payload["record"])
            elif first:  # a repeat submission (other environment, or a fault) is recorded but not counted twice
                records.apply_synthesis(self.state.records, task_kind=wf.requirements["task_kind"],
                                        holders=holders, record=payload["record"])

        return commit


def all_workflows(source: Any) -> list[WorkflowState]:
    """Every workflow registered so far, retired ones included (Amendment 14, §31.3 item 7), from a
    registry or a state machine; from a bare state, those in it. For reports, outside consensus."""
    machine = getattr(source, "machine", source)
    if isinstance(machine, StateMachine):
        return machine.all_workflows()
    state = getattr(source, "state", source)
    return sorted(state.workflows.values(), key=lambda wf: (wf.height, wf.workflow_id))


def settlement_report(state: Any, workflow_ids: Any = None) -> dict[str, Any]:
    """What a report over workflows with a real check states (ADR 0007 §11.5.2 item 5): it counts
    every revealed workflow, not only the synthesized ones, and states separately the missed
    reveals and missed syntheses. Outcomes are counted by how they settled, and the identity tests
    give the sum of their error bounds, log2 of sum eps_i (§11.5.1 item 8), None if there are none.
    ``outcomes_by_comparison`` splits the outcomes by the workflow's comparison type (§9 item 7).
    A report, read from committed state outside consensus: it may use floating point."""
    import math

    # ``state``: a registry or a state machine, so retired workflows count too (Amendment 14); or a state.
    chosen = sorted((wf for wf in all_workflows(state)
                     if wf.checks is not None and (workflow_ids is None or wf.workflow_id in workflow_ids)),
                    key=lambda wf: wf.workflow_id)
    kinds = ("recomputed_exact", "recomputed_identity_test", "attested")
    outcomes = dict.fromkeys(kinds, 0)
    by_type: dict[str, dict[str, int]] = {}
    epsilons = []
    over_one = 0  # identity tests whose round had more than one candidate (ADR 0009 Amendment 1)
    rounds: dict[str, set[int]] = {}  # drand chain hash -> the rounds r* of identity tests (ADR 0009 §3 item 7)
    for wf in chosen:
        for o in wf.checks["outcomes"].values():
            if o["settled_by"] == "attested":
                kind = "attested"
            elif o["method"] == bounded.IDENTITY_TEST:
                kind = "recomputed_identity_test"
                k = o.get("candidates", 1)
                epsilons.append(bounded.log2_epsilon(o["degree_bound"], o["points"], candidates=k))
                over_one += k > 1
                r = wf.checks.get("beacon")
                if r is not None:
                    rounds.setdefault(r["chain_hash"], set()).add(r["round"])
            else:
                kind = "recomputed_exact"
            outcomes[kind] += 1
            by_type.setdefault(wf.body["comparison"]["type"], dict.fromkeys(kinds, 0))[kind] += 1
    top = max(epsilons, default=None)
    from .beacon import backlog_figures

    backlog = backlog_figures(getattr(state, "machine", state))
    return {
        "workflows": len(chosen),
        "revealed": sum(1 for wf in chosen if wf.checks["revealed"] is not None),
        "settled": sum(1 for wf in chosen if wf.checks["outcomes_settled_at"] is not None),
        "synthesized": sum(1 for wf in chosen if wf.checks["revealed"] is not None and wf.syntheses),
        "missed_reveals": sum(1 for wf in chosen if wf.checks["missed_reveal"]),
        "missed_syntheses": sum(1 for wf in chosen if wf.checks["missed_synthesis"] is not None),
        "outcomes": outcomes,
        "outcomes_by_comparison": dict(sorted(by_type.items())),
        "identity_tests": len(epsilons),
        "sum_epsilon_log2": None if top is None else top + math.log2(sum(2 ** (e - top) for e in epsilons)),
        **({"beacon": {"source": "drand", "rounds": {h: sorted(rs) for h, rs in sorted(rounds.items())},
                       "identity_tests_with_candidates_over_1": over_one,
                       "draws_with_candidates_over_1": sum(
                           1 for wf in chosen if wf.assignment is not None
                           and (wf.assignment.get("seed") or {}).get("candidates", 1) > 1),
                       # From a registry or a state machine; a bare state has no derived index (§11.4 item 6).
                       **({"backlog": backlog} if backlog is not None else {}),
                       "assumption": DRAND_ASSUMPTION}} if rounds or backlog is not None else {}),
    }


# What an identity test on a drand round rests on (ADR 0009 §3 items 7 and 8, Amendment 1; ADR 0007 §11.5.1 item 6).
DRAND_ASSUMPTION = ("the points were unknown when the answers were fixed unless a threshold of drand's members "
                    "colluded to know a round early; a coalition able to stall consensus could choose among the "
                    "candidate rounds each record counts, and the stated bound covers that choice; honest "
                    "validators commit within beacon_margin_ms - beacon_skew_ms of a block's time (partial "
                    "synchrony); a coalition with a third or more of the voting power is not covered; BLS on "
                    "BLS12-381 is assumed secure")


_SEALED_TASK_KEYS = {"task_id", "kind", "prompt", "answer_format", "verifier", "reference"}
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


def _check_requirements(req: Any) -> None:
    if not isinstance(req, dict):
        raise RegistryError("requirements must be an object")
    allowed = {"mode", "independence", "insufficient_policy", "task_kind", "fixed_roles", "reviewer_eligibility",
               "contributor_eligibility", "paired_contributor_eligibility", "pair_complementarity", "pair_rescue", "acceptance",
               "deadline", "liveness", "answer_deadline", "reveal_deadline", "synthesis_deadline", "attestations"}
    if not set(req) <= allowed or not {"mode", "independence", "insufficient_policy", "task_kind"} <= set(req):
        raise RegistryError("requirements have missing or unknown fields")
    for name, options in (("mode", selection.MODES), ("independence", selection.INDEPENDENCE_LEVELS),
                          ("insufficient_policy", selection.POLICIES), ("task_kind", selection.TASK_KINDS)):
        if req[name] not in options:
            raise RegistryError(f"requirements.{name} must be one of {options}")
    if "acceptance" in req:  # ADR 0003; absent means the default policy
        try:
            acceptance.validate(req["acceptance"])
        except ValueError as e:
            raise RegistryError(f"requirements.acceptance: {e}") from e
        if req["acceptance"] == acceptance.DEFAULT:
            raise RegistryError("requirements.acceptance names the default policy; leave it out instead")
    # ADR 0004: both are left out at their defaults.
    if "deadline" in req and (not isinstance(req["deadline"], int) or isinstance(req["deadline"], bool)
                              or not selection.MIN_DEADLINE <= req["deadline"] <= GRANT_TTL):
        raise RegistryError(f"requirements.deadline must be an integer from {selection.MIN_DEADLINE} to {GRANT_TTL} "
                            "ledger heights (ADR 0007 §10.6.3 item 9)")
    for name in ("answer_deadline", "reveal_deadline", "synthesis_deadline"):  # ADR 0007 §11.4, §11.5.2
        if name in req and (not isinstance(req[name], int) or isinstance(req[name], bool)
                            or not selection.MIN_DEADLINE <= req[name] <= GRANT_TTL):
            raise RegistryError(f"requirements.{name} must be an integer from {selection.MIN_DEADLINE} to "
                                f"{GRANT_TTL} ledger heights (ADR 0007 §11.5.2 item 1)")
    n = req.get("attestations")
    if "attestations" in req and (not isinstance(n, int) or isinstance(n, bool) or not MIN_ATTESTATIONS < n <= 16):
        raise RegistryError(f"requirements.attestations must be an integer above {MIN_ATTESTATIONS}, at most 16, and "
                            "is left out at the default (ADR 0007 §7.4 item 2)")
    lv = req.get("liveness")
    if lv is not None and (not isinstance(lv, dict) or set(lv) != {"min_assigned", "max_missed_permille"}
                           or not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in lv.values())
                           or lv["max_missed_permille"] > 1000 or lv == selection.LIVENESS_DEFAULT):
        raise RegistryError("requirements.liveness needs integers min_assigned and max_missed_permille "
                            "(permille: 0..1000), and is left out at its default")
    if (req["mode"] == "fixed") != ("fixed_roles" in req):
        raise RegistryError("fixed_roles is required for, and only for, mode 'fixed'")
    if "fixed_roles" in req and (not isinstance(req["fixed_roles"], dict)
                                 or set(req["fixed_roles"]) != set(selection.ROLES)):
        raise RegistryError("fixed_roles must name one node per role")
    if (req["mode"] in selection.ELIGIBLE_MODES) != ("reviewer_eligibility" in req):
        raise RegistryError("reviewer_eligibility is required for, and only for, modes "
                            + " and ".join(repr(m) for m in selection.ELIGIBLE_MODES))
    if (req["mode"] == "eligible_contributors") != ("contributor_eligibility" in req):
        raise RegistryError("contributor_eligibility is required for, and only for, mode 'eligible_contributors'")
    crules = req.get("contributor_eligibility")
    if crules is not None and (not isinstance(crules, dict)
                               or set(crules) != {"min_contributions", "min_right_permille", "min_operators"}
                               or not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0
                                          for v in crules.values())
                               or crules["min_right_permille"] > 1000):
        raise RegistryError("contributor_eligibility needs integers min_contributions, min_right_permille "
                            "(permille: 0..1000) and min_operators")
    if (req["mode"] in selection.PAIRED_MODES) != ("paired_contributor_eligibility" in req):
        raise RegistryError("paired_contributor_eligibility is required for, and only for, modes "
                            + " and ".join(repr(m) for m in selection.PAIRED_MODES))
    if (req["mode"] == "complementary_pairs") != ("pair_complementarity" in req):
        raise RegistryError("pair_complementarity is required for, and only for, mode 'complementary_pairs'")
    pc = req.get("pair_complementarity")
    if pc is not None and (not isinstance(pc, dict) or set(pc) != {"min_pairs", "max_p_permille"}
                           or not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in pc.values())
                           or pc["max_p_permille"] > 1000):
        raise RegistryError("pair_complementarity needs integers min_pairs and max_p_permille (permille: 0..1000)")
    if (req["mode"] == "rescue_pairs") != ("pair_rescue" in req):
        raise RegistryError("pair_rescue is required for, and only for, mode 'rescue_pairs'")
    pr = req.get("pair_rescue")
    if pr is not None and (not isinstance(pr, dict) or set(pr) != {"min_failures", "max_p_permille"}
                           or not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in pr.values())
                           or pr["max_p_permille"] > 1000):
        raise RegistryError("pair_rescue needs integers min_failures and max_p_permille (permille: 0..1000)")
    prules = req.get("paired_contributor_eligibility")
    if prules is not None and (not isinstance(prules, dict)
                               or set(prules) != {"min_discordant", "max_p_permille", "min_operators"}
                               or not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0
                                          for v in prules.values())
                               or prules["max_p_permille"] > 1000):
        raise RegistryError("paired_contributor_eligibility needs integers min_discordant, max_p_permille "
                            "(permille: 0..1000) and min_operators")
    rules = req.get("reviewer_eligibility")
    if rules is not None and (set(rules) != {"min_reviews", "max_missed_permille", "max_false_rejection_permille"}
                              or not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0
                                         for v in rules.values())
                              or max(rules["max_missed_permille"], rules["max_false_rejection_permille"]) > 1000):
        raise RegistryError("reviewer_eligibility needs integers min_reviews, max_missed_permille and "
                            "max_false_rejection_permille (permille: 0..1000)")


# ---------------------------------------------------------------------------
# The client interface (ADR 0007 §3.3)
# ---------------------------------------------------------------------------

class LocalRegistry:
    """The registry as its clients see it: submit an operation, query committed state.

    Behind it, the single-validator orderer (:mod:`dgi.orderer`) puts each operation in a
    block and runs the block through the state machine to ``Commit``; the call returns once
    the block is final. An operation the state machine would refuse raises ``RegistryError``
    and makes no block, as in Phase 1. ``path`` is the Phase 1 log, now a view of the
    applied operations (§3.5); the blocks are stored beside it.

    ``clock=False`` is replay mode: no empty blocks, and the runner lets heights pass with
    beacon rounds, so a Phase 1 run is reproduced exactly. ``clock=True`` is clock mode:
    :meth:`advance` makes empty blocks, and :meth:`wait_past` waits for blocks (§11.6 item 2).
    """

    def __init__(self, network_id: str, path: Path | None = None, *, clock: bool = False,
                 orderer: Any = None, genesis: Any = None, time_source: Any = None) -> None:
        """``orderer``: another ordering layer with the single-validator orderer's interface
        (``app``, ``execute``, ``advance``), such as validators on CometBFT
        (:class:`dgi.cometbft.orderer.NetworkOrderer`). By default, the single-validator orderer."""
        from .orderer import SingleValidatorOrderer

        self.network_id = network_id
        self.path = path
        self.clock = clock
        self.orderer = orderer if orderer is not None else SingleValidatorOrderer(network_id, path, clock=clock,
                                                                                  genesis=genesis,
                                                                                  time_source=time_source)
        self.machine: StateMachine = self.orderer.app.machine
        if orderer is not None and genesis is not None:
            held = orderer.app.genesis
            for name in ("chain_id", "checker_operators", "beacon"):
                if getattr(held, name) != getattr(genesis, name):
                    # Running the orderer's rules while the caller asked for others would pass
                    # unseen, such as a drand network run as a stand-in one (ADR 0009).
                    raise ValueError(f"the orderer's genesis differs from the one asked for, in {name}")
        # Where heights pass by themselves, a full payload prepared for the next block can land
        # later and no longer match: the requests are sent instead (§11.2; ADR 0007 §19).
        self.requests = bool(getattr(self.orderer, "requests_only", False))

    # -- committed state --------------------------------------------------------------
    @property
    def state(self) -> RegistryState:
        return self.machine.state

    @property
    def entries(self) -> list[dict[str, Any]]:
        return self.machine.entries

    @property
    def height(self) -> int:
        return self.machine.state.height

    @property
    def app_hash(self) -> str:
        return self.orderer.app.info()[1]

    @property
    def authorization_epoch(self) -> int:
        return self.machine.authorization_epoch

    def node(self, node_id: str) -> NodeRecord:
        return self.machine.node(node_id)

    def public_key(self, node_id: str) -> str:
        return self.machine.public_key(node_id)

    def is_active(self, node_id: str) -> bool:
        return self.machine.is_active(node_id)

    def next_sequence(self, signer: str) -> int:
        return self.machine.next_sequence(signer)

    def sender_key(self, sender: str) -> str | None:
        return self.machine.sender_key(sender)

    def workflow(self, workflow_id: str) -> WorkflowState:
        return self.machine.workflow(workflow_id)

    def all_workflows(self) -> list[WorkflowState]:
        return self.machine.all_workflows()

    def any_workflow(self, workflow_id: str) -> WorkflowState:
        return self.machine.any_workflow(workflow_id)

    def grant(self, workflow_id: str, grant_id: str) -> tuple[dict[str, Any], str]:
        return self.machine.grant(workflow_id, grant_id)

    def seed_for(self, workflow_id: str) -> dict[str, Any] | None:
        return self.machine.seed_for(workflow_id)

    def role_deadline(self, wf: WorkflowState, role: str, node_id: str) -> int | None:
        return self.machine.role_deadline(wf, role, node_id)

    def active_grant(self, wf: WorkflowState, role: str, node_id: str) -> str | None:
        return self.machine.active_grant(wf, role, node_id)

    def prepare_role_assignment(self, workflow_id: str) -> dict[str, Any]:
        return self.machine.prepare_role_assignment(workflow_id)

    def prepare_withdrawal(self, request: dict[str, Any]) -> dict[str, Any]:
        return self.machine.prepare_withdrawal(request)

    def prepare_corroboration(self, workflow_id: str, contents: dict[str, str]) -> dict[str, Any]:
        return self.machine.prepare_corroboration(workflow_id, contents)

    # -- operations -------------------------------------------------------------------
    def submit(self, operation: str, payload: Any) -> Result:
        """Submit an operation and wait until its block is final; return its result."""
        from .orderer import encode_operation

        return self.orderer.execute(encode_operation(self.network_id, operation, payload))

    def register_node(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._append("registerNode", payload)

    def activate_node(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._append("activateNode", payload)

    def update_provenance(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._append("updateProvenance", payload)

    def record_checkpoint(self, checkpoint: dict[str, Any]) -> dict[str, Any]:
        return self._append("recordCheckpoint", checkpoint)

    def register_workflow(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._append("registerWorkflow", payload)

    def append_beacon(self, beacon_seed: str) -> dict[str, Any]:
        return self._append("beaconRound", self.machine.beacon_round(beacon_seed))

    def record_beacon(self, payload: dict[str, Any]) -> dict[str, Any]:
        """A drand round, as anyone relays it (ADR 0009 §3 item 5)."""
        return self._append("beaconRound", payload)

    def record_role_assignment(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.requests:
            payload = {"network_id": payload["network_id"], "workflow_id": payload["workflow_id"]}
        return self._append("roleAssignment", payload)

    def record_withdrawal(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._append("recordWithdrawal", self._request(payload))

    def assign_corroboration(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._append("assignCorroboration", self._request(payload))

    def commit_calibration(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._append("commitCalibration", payload)

    def reveal_calibration(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._append("revealCalibration", payload)

    def score_calibration(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._append("scoreCalibration", payload)

    def register_requester(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._append("registerRequester", payload)

    def register_supplier(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._append("registerSupplier", payload)

    def publish_answer(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._append("publishAnswer", payload)

    def reveal_checks(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._append("revealChecks", payload)

    def record_missed_reveal(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._append("missedReveal", payload)

    def register_checker(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._append("registerChecker", payload)

    def attest_checks(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._append("attestChecks", payload)

    def record_missed_synthesis(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._append("missedSynthesis", payload)

    def settled_checks(self, wf: WorkflowState) -> dict[str, CheckResult]:
        return self.machine.settled_checks(wf)

    def comparison_pending(self, wf: WorkflowState) -> bool:
        return self.machine.comparison_pending(wf)

    def settlement_of(self, wf: WorkflowState) -> dict[str, dict[str, Any]]:
        return self.machine.settlement_of(wf)

    def submit_synthesis(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        """Record a synthesis. An identical submission already in the ledger is recorded
        once (same content, same op_id): returns None and changes nothing."""
        wf = self.state.workflows.get(payload.get("workflow_id")) if isinstance(payload, dict) else None
        if wf is not None and operation_id("recordSynthesis", payload) in wf.synthesis_ids:
            return None
        return self._append("recordSynthesis", payload)

    # -- time (ADR 0007 §4) -----------------------------------------------------------
    def advance(self, blocks: int = 1) -> None:
        """Clock mode: let ``blocks`` blocks pass, empty unless operations are waiting."""
        self.orderer.advance(blocks)

    def wait_past(self, height: int, beacon_seed: str) -> None:
        """Wait until the ledger is past ``height``. Clock mode waits for blocks; replay mode
        submits beacon rounds, which stand in for the passing of time as in Phase 1."""
        while self.height <= height:
            if self.clock:
                self.advance()
            else:
                self.append_beacon(beacon_seed)

    # -- verification ----------------------------------------------------------------
    def verify_log(self) -> None:
        """Re-validate the Phase 1 log from genesis. Raises RegistryError on any defect."""
        from .orderer import blocks_from_log, decode_operation

        replica = StateMachine(self.network_id, self.machine.params, tuple(self.machine.checker_operators.items()))
        for height, txs in enumerate(blocks_from_log(self.network_id, self.entries), start=1):
            if not txs:
                continue
            replica.skip_to(height - 1)
            block = BlockContext(height=height, network_id=self.network_id, block_hash="", last_commit_round=0)
            replica.begin_block(block)
            for position, tx in enumerate(txs):
                op = decode_operation(tx, self.network_id)
                result = replica.apply(op["operation"], op["payload"], Context(block, position))
                if not result.applied:
                    raise RegistryError(result.log)
            replica.end_block()
        if replica.state.head_hash != self.state.head_hash:
            raise RegistryError("replayed head hash does not match")

    # -- internals -----------------------------------------------------------
    def _request(self, payload: dict[str, Any]) -> dict[str, Any]:
        """A prepared withdrawal or corroboration as its request: without the effects the state
        machine works out at the operation's position (§11.2)."""
        if not self.requests:
            return payload
        return {k: v for k, v in payload.items() if k not in ("result", "grants")}

    def _append(self, operation: str, payload: dict[str, Any]) -> dict[str, Any]:
        result = self.submit(operation, payload)
        if not result.applied:
            raise RegistryError(result.log)
        assert result.entry is not None
        return result.entry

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
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import acceptance, records, selection
from .beacon import DRAND, DRAW, POINTS, BeaconRules, DrandChain
from .canonical import hash_value
from .consensus import ConsensusParams, answer_role_key, beacon_round_key, role_key
from .nodes import NodeRules
from .operations import (  # noqa: F401 (re-exported: moved from here, ADR 0007 §3)
    _EXPIRY_SUFFIX,
    CHECKS_COMMITMENT,
    _result,
    beacon_value,
    build_activation,
    build_attestation,
    build_checker_registration,
    build_missed_deadline,
    build_missed_reveal,
    build_missed_synthesis,
    build_provenance_update,
    build_publish_answer,
    build_registration,
    build_requester_registration,
    build_reveal,
    build_supplier_registration,
    build_withdrawal_request,
    build_workflow_registration,
    check_result_dict,
    checkpoint_signing_body,
    checks_commitment,
    checks_of,
    expiring_workflow_id,
    latest_register_by,
    register_by_of,
    rounded_register_by,
    task_key,
)
from .rules import (  # noqa: F401 (re-exported: moved from here, ADR 0007 §3)
    _IDENTIFIER,
    GRANT_TTL,
    MAX_SEED_DELAY,
    MIN_ATTESTATIONS,
    REQUEST_FIELDS,
    CapError,
    RegistryError,
    operation_id,
)
from .rules.calibration import (  # noqa: F401 (re-exported)
    _SEALED_TASK_KEYS,
    CalibrationRules,
)
from .rules.commit_reveal import (  # noqa: F401 (re-exported: moved from here, ADR 0007 §3)
    MAX_ATTESTED_TEXT,
    MAX_SALT_HEX,
    MIN_SALT_HEX,
    OUTCOMES,
    REVEAL_GATE_MIN,
    REVEAL_GATE_PERMILLE,
    CommitRevealRules,
)
from .rules.roles import (  # noqa: F401 (re-exported: moved from here, ADR 0007 §3)
    FINALITY_STATUS,
    LEGACY_FINALITY_STATUS,
    WITHDRAWAL_REASONS,
    RoleRules,
    _check_requirements,
)
from .state import (  # noqa: F401 (re-exported: moved from here, ADR 0007 §3)
    COLLECTIONS,
    GENESIS_HASH,
    KEYED,
    NodeRecord,
    RegistryState,
    WorkflowState,
    _track,
)
from .validators import ValidatorRules
from .verification import (
    CheckResult,
    bounded,
)

# No identity test under the stand-in beacon (§11.5.1 item 9): a network that names the stand-in has
# no beacon round r* to draw points from, so a comparison of expressions with variables is not
# covered and falls back to attestation. A network whose genesis names drand runs the test on the
# round r* its reveal named (ADR 0009 §3 item 7; :meth:`StateMachine._points_beacon`).
IDENTITY_TEST_BEACON = None
# Where a named drand round sorts among forced operations: after every role's (ADR 0009 §3 item 5).
BEACON_ROUND_ORDER = 2 ** 62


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


class StateMachine(ValidatorRules, NodeRules, BeaconRules, RoleRules, CommitRevealRules, CalibrationRules):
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

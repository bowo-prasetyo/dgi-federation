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
import os
from dataclasses import dataclass
from typing import Any

from . import selection, versions
from .admission import AdmissionRules
from .beacon import DRAND, DRAW, BeaconRules, DrandChain
from .canonical import canonical_bytes, hash_value
from .consensus import (
    Branch,
    ConsensusParams,
    Founding,
    Governance,
    answer_role_key,
    beacon_round_key,
    is_certificate,
    role_key,
)
from .gateways import GatewayRules
from .guests import GuestRules
from .incidents import IncidentRules
from .membership import MemberRules
from .nodes import NodeRules
from .offices import OfficeRules
from .operations import (  # noqa: F401 (re-exported: moved from here, ADR 0007 §3)
    _EXPIRY_SUFFIX,
    CHECKS_COMMITMENT,
    _result,
    beacon_value,
    build_activation,
    build_agreement_claim,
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
from .operator_keys import OperatorKeyRules
from .payments import PaymentRules
from .presence import PresenceRules
from .rule_changes import ChangeRules
from .rules import (  # noqa: F401 (re-exported: moved from here, ADR 0007 §3)
    _IDENTIFIER,
    GRANT_TTL,
    MAX_SEED_DELAY,
    MIN_ATTESTATIONS,
    REQUEST_FIELDS,
    UNFORESEEN,
    CapError,
    RegistryError,
    Unforeseen,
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
from .rules.settlement import (  # noqa: F401 (re-exported)
    IDENTITY_TEST_BEACON,
    SettlementRules,
)
from .seats import SeatRules
from .state import (  # noqa: F401 (re-exported: moved from here, ADR 0007 §3)
    COLLECTIONS,
    GENESIS_HASH,
    KEYED,
    NodeRecord,
    RegistryState,
    WorkflowState,
    _track,
)
from .statements import StatementRules
from .transfers import TransferRules
from .treasury import TreasuryRules
from .validators import ValidatorRules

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

# The operations with texts that describe something and that no rule reads, such as a node's infrastructure or a
# checkpoint's format. The state keeps them, so each of these operations has a largest size (ADR 0007 §48).
DESCRIPTIVE = frozenset(("registerNode", "updateProvenance", "registerChecker", "registerWorkflow", "recordCheckpoint"))
MAX_DESCRIPTIVE_BYTES = 8_192  # of its payload in canonical JSON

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
    "recordSynthesis": "the workflow's synthesis, recorded once",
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
    "applyValidator": "the number of the operator's applications, of which it must be the next; and valid_until",
    "challengeApplication": "the (operator, application) pair, once while the application is open",
    "answerChallenge": "the number of the applicant's answers for the application, of which it must be the next",
    "voteOnApplication": "the number of the validator's votes on the application, of which it must be the next",
    "withdrawApplication": "the application, which ends",
    "applyMember": "the number of the operator's applications to become a member, of which it must be the next; and "
                   "valid_until",
    "voteAsMember": "the number of the member's votes on the ballot, of which it must be the next",
    "renewMembership": "the last height of the membership, which each renewal raises",
    "leaveMembership": "the membership, by the height since which it lasts",
    "proposeMemberRemoval": "the open proposal and valid_until, and the membership it names",
    "proposeRuleChange": "the number of the operator's proposals, of which it must be the next",
    "reviewRuleChange": "the (operator, change) pair, once while the change is open",
    "declareReady": "the number of the operator's declarations on the change, of which it must be the next",
    "voteOnRuleChange": "the number of the operator's votes on the change, of which it must be the next",
    "proposeValidatorPower": "the validator's last change, and valid_until",
    "proposeValidatorRemoval": "the validator's last change, and valid_until",
    "proposeAffiliation": "the number of findings about the operator, of which it must be the next; and valid_until",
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
    "containNodes": "the nodes' operator versions, or for the validators the open proposal and valid_until, and once "
                    "applied the nodes' validators versions",
    "releaseNodes": "as containNodes",
    "stopWorkflow": "the open proposal and valid_until, then the workflow, stopped once",
    "proposeGatewayPolicy": "the policy's version, which must be the next; and valid_until",
    "exitGateway": "the gateway's stop, one way",
    "anchorGatewayLog": "the event's number, above the gateway's last anchor",
    "leaveNetwork": "the number of the operator's leavings and returns, of which it must be the next",
    "joinNetwork": "as leaveNetwork",
    "standForOffice": "the number of the operator's candidacies, of which it must be the next; and valid_until",
    "voteOnCandidate": "the number of the member's votes on the candidacy, of which it must be the next",
    "voteOnHolder": "the holder's term, by its first height, and the number of the operator's votes in it, of which it must "
                    "be the next",
    "leaveOffice": "the holder's term, by its first height, or the candidacy, which ends",
    "announceAbsence": "the holder's term, by its first height, in which one absence is announced",
    "publishStatement": "the holder's term, by its first height, and the number of its statements in it, of which it must be "
                        "the next",
    "answerStatement": "the number of the owner's answers to the statement, of which it must be the next",
    "proposeTreasuryGrant": "the number of the operator's proposals, of which it must be the next",
    "voteOnTreasuryGrant": "the number of the operator's votes on the grant, of which it must be the next",
    "transferCoins": "the number of the operator's transfers, of which it must be the next",
    "rotateOperatorKey": "the operator's key, which it replaces; the new key, never used before",
    "vouchFor": "the number of the operator's vouches and withdrawals, of which it must be the next",
    "withdrawVouch": "as vouchFor",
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
    under a grant, a ``no_answer``, ``unavailable`` or ``withdrawn`` event, or a ``publishAnswer`` (§11.5 Revision 6).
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
        return isinstance(body, dict) and body.get("reason") in ("no_answer", "unavailable", "withdrawn")
    return False


class StateMachine(ValidatorRules, AdmissionRules, MemberRules, ChangeRules, SeatRules, NodeRules, IncidentRules, GatewayRules,
                   PresenceRules, GuestRules, OperatorKeyRules, OfficeRules, StatementRules, TreasuryRules, PaymentRules, TransferRules, BeaconRules,
                   RoleRules, CommitRevealRules, CalibrationRules, SettlementRules):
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
                 beacon: DrandChain | None = None, validator_criteria: str | None = None,
                 governance: Governance | None = None, branch: Branch | None = None,
                 state: RegistryState | None = None, founding: Founding | None = None) -> None:
        self.network_id = network_id
        # The height the genesis stands at: that of the block a branch starts from (ADR 0017 §3.2 item 7), else 0.
        self.start = branch.ancestor.height if branch is not None else 0
        signed = branch or founding
        self.first_version = signed.version if signed is not None else versions.FIRST
        self.params = params or ConsensusParams()
        # The genesis's drand beacon, or None for the stand-in (ADR 0009 §3 items 1 and 9).
        self.beacon = beacon
        # The genesis's hash of what is asked of a validator, or None: then nobody can apply (ADR 0015 §12).
        self.validator_criteria = validator_criteria
        # The genesis's members and what is asked of one, or None: then the rules are fixed (ADR 0016 §3).
        self.governance = governance
        # From the genesis (Amendment 10): operator_id -> public key of the operators whose checkers
        # may attest. Empty: the open mode, in which any operator may (Amendment 8).
        self.checker_operators: dict[str, str] = dict(checker_operators)
        # A branch's begins with what goes along from its ancestor (:func:`dgi.branch.convert`).
        self.state = state if state is not None else RegistryState()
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
        self._power_before: dict[str, int] = {}
        self._admitting: dict[str, str] = {}
        self._declaring: dict[str, str | None] = {}
        self._shared_keys: tuple[Any, ...] | None = None  # derived from the state: OperatorKeyRules._with_one_key
        self._block_power_changed: dict[str, int] = {}
        self._init_validators(validators)
        self.member_events: list[tuple[Any, ...]] = []
        self._init_members()
        self._init_rules()
        self._init_offices()
        self._init_treasury()
        self._bring_in([op for _, _, op, _ in validators] + list(self.state.governance_members))
        self._run_guests()  # in a branch: only who holds a place in it goes on vouching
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
        self._load_rules()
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
        self.validator_updates, self._power_before = [], {}
        self.member_events, self.rule_events, self.office_events, self.treasury_events = [], [], [], []
        self._block_power_changed, self._block_start_total = {}, self._latest_total()
        if str(block.height) in self.state.schedule:
            # What is due now changes the state before any operation, so a validation kept by check() was
            # made against another state. A validator that kept one would differ from one that did not.
            self._checked.clear()
        self._run_schedule(block.height)

    def end_block(self) -> None:
        if self._block is None:
            raise RuntimeError("no block is open")
        self._count_votes(self._block.signers)  # ADR 0019 §3.3 item 13
        self._end_validators(self._block.height, self._block.misbehaviour, self._block.signers)
        self._run_members(self._block.height)  # ADR 0016 §3.1
        self._run_changes(self._block.height)  # and §3.2
        self._run_offices(self._block.height)  # ADR 0018 §3.1
        self._run_grants(self._block.height)  # ADR 0019 §3.2
        self._run_guests()  # ADR 0020 §3.2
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
            self.state.guest_work.pop(wid, None)
            self._work_ended(wf)  # ADR 0019 §3.3 item 12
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
        state = self.state
        budget = self.params.max_retirements_per_block
        oldest_open = {op: min(sets.values()) for op, sets in state.calibration_open.items()}
        while budget > 0 and state.retire_head < state.retire_tail:
            wid = state.retire_queue[state.retire_head]
            wf = state.workflows[wid]
            if height < wf.ended_at + self.params_at(wf.ended_at).workflow_retention:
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
        if wf.stopped is not None and wid in state.queued():
            return "it waits in the settlement queue"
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
                and height < (h := cset["revealed"]["height"]) + self.params_at(h).calibration_score_window:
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
        self._policy_released(wf)  # ADR 0011 §3.1 item 2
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
            return None if stood is None else stood + self.params_at(stood).assignment_window
        return wf.height + wf.body["seed_delay"] + self.params_at(wf.height).assignment_window

    def _prune_beacons(self, height: int) -> None:
        """At the end of block ``height``: remove the beacon rounds below ``height - assignment_window -
        MAX_SEED_DELAY``, from the oldest, at most ``max_retirements_per_block``. A workflow still
        waiting for its assignment has a target at or above ``height - assignment_window``, so it can
        read none of them (§32.3 item 2)."""
        state = self.state
        floor = height - self.longest_assignment_window(height) - MAX_SEED_DELAY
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
            return self._apply_reports(context, payload)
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
                commit = self._validate(operation, payload)  # validates fully, returns a state mutation
            except CapError as e:
                return Result(CODE_AT_CAP, str(e))
            except RegistryError as e:
                return Result(CODE_REJECTED, str(e))
        commit()
        self._touch(operation, payload)
        self._seen(operation, payload)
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

    def _apply_reports(self, context: Context, payload: Any) -> Result:
        """``inclusionReports`` (§10.6.3 item 7): first in a block that carries them, and valid by the
        application's check. Applied, it changes no state, unless it is a recovery's certificate
        (§45.2), and it is not in the Phase 1 log; the block keeps it. A failed check rejects it and forces nothing (§10.6.6 item 7)."""
        if self._reports is None or context.position != 0:
            return Result(CODE_REJECTED, "inclusion reports come first, in a block with vote extensions after "
                                         "the first height (ADR 0007 §10.6.3 items 3 and 10)")
        if self._reports:
            return Result(CODE_REJECTED, self._reports)
        if is_certificate(payload) and self._bring_changes_forward(self._block.height):
            self._checked.clear()  # check() made them against the validators as they were before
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
            commit = self._validate(operation, payload)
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

    def _validate(self, operation: Any, payload: Any):
        """The operation's handler, run on its payload: the change to make, or a ``RegistryError``. A
        payload that is not an object is refused before any handler reads it: every operation's
        payload is one (ADR 0007 §37 item 1)."""
        handler = self._handler(operation)
        if not isinstance(payload, dict):
            raise RegistryError(f"the payload of {operation} is not an object")
        if operation in DESCRIPTIVE and len(canonical_bytes(payload)) > MAX_DESCRIPTIVE_BYTES:
            raise RegistryError(f"{operation} is longer than {MAX_DESCRIPTIVE_BYTES} bytes (ADR 0007 §48)")
        try:
            commit = handler(payload)
            self.not_away(operation, payload)
        except RegistryError:
            raise
        except UNFORESEEN as e:
            raise Unforeseen(f"malformed {operation}: {type(e).__name__}") from e
        return commit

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
            **self._admission_handlers(),
            **self._member_handlers(),
            **self._change_handlers(),
            **self._node_handlers(),
            **self._gateway_handlers(),
            **self._incident_handlers(),
            **self._presence_handlers(),
            **self._office_handlers(),
            **self._statement_handlers(),
            **self._treasury_handlers(),
            **self._transfer_handlers(),
            **self._operator_key_handlers(),
            **self._guest_handlers(),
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
            if rank >= min(self.params.g_max, self.params_next(self._exec_height()).max_beacon_rounds_per_block):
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
        room = min(max(self.params.g_max - roles, 0), self.params_next(height).max_beacon_rounds_per_block)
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
        self.check_gateways()
        for entries in state.schedule.values():  # Amendment 16: a reveal entry names its operator
            for kind, wid, *extra in entries:
                if kind == "reveal" and (len(extra) != 1 or extra[0] not in state.operators):
                    raise RuntimeError(f"the reveal entry of workflow {wid} does not name an operator")
        self.check_validators()  # Amendment 17
        self.check_admissions()  # ADR 0015
        self.check_members()  # ADR 0016
        self.check_rules()
        self.check_seats()
        self.check_nodes()  # Amendment 19
        self.check_presence()  # ADR 0017
        self.check_offices()  # ADR 0018
        self.check_statements()
        self.check_treasury()  # ADR 0019
        self.check_operator_keys()
        self.check_guests()  # ADR 0020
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
        return self.first_beacon(wf.height + wf.body["seed_delay"])

    def first_beacon(self, target: int) -> dict[str, Any] | None:
        """The first stand-in round recorded at or after height ``target``."""
        # Rounds are recorded in height order, so a binary search finds the first (Amendment 12).
        state = self.state
        if state.beacon_head > 1 and target <= state.beacon_pruned_height:  # cannot happen for a workflow still waiting (§32.3 item 2)
            raise RuntimeError(f"the first beacon round from height {target} on may be a pruned one")
        beacons = state.beacons
        i = bisect.bisect_left(range(state.beacon_head, state.beacon_next), target,
                               key=lambda r: dict.__getitem__(beacons, r)["height"])
        return beacons[state.beacon_head + i] if state.beacon_head + i < state.beacon_next else None

    def beacon_round(self, beacon_seed: str) -> dict[str, Any]:
        """The payload of the next stand-in beacon round."""
        round_ = self.state.beacon_next
        return {"beacon_seed": beacon_seed, "network_id": self.network_id, "round": round_,
                "source": selection.RANDOMNESS_SOURCE, "value": beacon_value(self.network_id, beacon_seed, round_)}


# Moved out of this module (ADR 0007 §3), and still importable from it. They import this module, so
# they are loaded on first use rather than here.
_MOVED_OUT = {"LocalRegistry": "local_registry", "all_workflows": "reports", "settlement_report": "reports",
              "DRAND_ASSUMPTION": "reports"}


def __getattr__(name: str) -> Any:
    """``from dgi.registry import LocalRegistry`` and the like keep working (PEP 562)."""
    if name in _MOVED_OUT:
        import importlib

        return getattr(importlib.import_module(f".{_MOVED_OUT[name]}", __package__), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

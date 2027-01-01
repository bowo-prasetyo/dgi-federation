"""The registry's state types (ADR 0007 §3): the nodes, the workflows and the whole state the state
machine of :mod:`dgi.registry` applies operations to, with the tracking that lets the app hash rehash
only what a block changed (Amendment 11). Moved here from :mod:`dgi.registry`, which re-exports them."""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from typing import Any

from . import selection
from .statetree import (
    SPARSE,
    RecordsDict,
    TrackedDict,
    TrackedList,
    TrackedSet,
    collection_leaves,
)

GENESIS_HASH = "sha256:" + "0" * 64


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
    # The lifecycle (Amendment 19, §36.3): suspensions in force or not yet lifted, and the validators' last, by authority
    # ("operator", "validators") -> {"reason_hash", "from", "until"}, the validators'
    # with "earlier" if older ones, each [from, until], may still excuse the node in an open turn (ADR 0012 §13);
    # every key the node has held, [height from which it held, key]; the versions its operator's and the validators' operations
    # name, each the next; the height of its exit.
    suspensions: dict[str, dict[str, Any]] = field(default_factory=dict)
    key_history: list[list[Any]] = field(default_factory=list)
    operator_version: int = 0
    validators_version: int = 0
    exited_at: int | None = None
    # Containments (ADR 0012 §3.2), by authority -> {"roles", "open_work", "from", "until", "incident_id",
    # "reason_code", "reason_hash"}: the operator's until it lifts it, the validators' last one, kept after its
    # end, with "stopped": role -> [from, until], when the open work in it was last stopped, and "earlier": role ->
    # the times before that which an open turn may still need, if there are any.
    containments: dict[str, dict[str, Any]] = field(default_factory=dict, metadata={SPARSE: True})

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
    outcome: str | None = None  # assigned | assigned_weaker | insufficient | unassigned (Amendment 15) | stopped (ADR 0012)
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
    # The requester's claim that the answers agree, on which the draw was made (ADR 0005 §6): "operator_id",
    # who answers for it; "deadline", the first height at which it is unproved; "held", the liveness events of
    # the third solver's role, [node_id, reason], counted only if it is proved; and "outcome", None until
    # settled, then proved | false | unproved.
    claim: dict[str, Any] | None = None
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
    # Once the validators have stopped it (ADR 0012 §3.2 item 8): {"height", "incident_id", "reason_code",
    # "reason_hash"}. Its outcome is then "stopped".
    stopped: dict[str, Any] | None = field(default=None, metadata={SPARSE: True})
    # Who gave a role up as ``unavailable``, as [role, node_id], while no other node has done it (ADR 0013 §3.1 item 5).
    unavailable: list[list[str]] = field(default_factory=list, metadata={SPARSE: True})
    # What the status takes from who the contributors are, as it was when the last role closed (ADR 0014 §3.1 item 4,
    # :func:`dgi.affiliations.independence_now`): nothing anyone declares later changes it.
    independence: dict[str, Any] | None = field(default=None, metadata={SPARSE: True})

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
    # operator_id -> {"due": workflows with a real check past their reveal deadline, "missed": missed reveals},
    # and "probation" once it was over the gate: the last workflow it registered then (ADR 0007 §44)
    reveal_records: dict[str, dict[str, Any]] = field(default_factory=dict)
    # operator_id -> {"made": claims of agreement its requesters made, "bad": those false or unproved}
    # (ADR 0005 §6.2 item 7), and "probation" as above.
    claim_records: dict[str, dict[str, Any]] = field(default_factory=dict)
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
    # How one gets in (ADR 0015 §3.1). A validator that came by an application has "trial" in its record:
    # {"application_id", "power": the full one, "blocks", "signed", "result", "ended"}, the last two None until it is over.
    # Open applications, by id -> {"operator_id", "validator_key", "power", "applied_at", "criteria_hash",
    # "disclosure_hash", "valid_until", "answers", "votes": validator key -> its last vote {"number", "vote"}}; the validator keys they name -> their ids;
    # those that have had a yes; operator_id -> {"number": of its last application, "open": the id of the one that is
    # open or on trial, or None}; and operator_id -> the applications it challenged, some of which may have ended.
    validator_applications: dict[str, dict[str, Any]] = field(default_factory=dict)
    validator_applying: dict[str, str] = field(default_factory=dict)
    validator_supported: dict[str, None] = field(default_factory=dict)
    validator_applicants: dict[str, dict[str, Any]] = field(default_factory=dict)
    validator_challenges: dict[str, list[str]] = field(default_factory=dict)
    validator_on_trial: str | None = None  # its key: one at a time
    # Where validators have terms (ADR 0015 §3.2): seat number, as text -> {"holder": validator key or None, "incoming": the
    # one drawn, until the old one has left, "ends", "empty_since"}; and operator_id -> {"terms": in a row, "left": when,
    # or None while it holds a seat, "ends"}.
    validator_seats: dict[str, dict[str, Any]] = field(default_factory=dict)
    validator_served: dict[str, dict[str, Any]] = field(default_factory=dict)
    validator_seat_power: int = 0
    validator_draws: int = 0  # so far
    # The last draw: {"number", "seat", "listed_at", "candidates": owner -> application id, "drawn_at", "round", "winner"},
    # the last three None while it waits for its beacon round. Replaced, never changed in place. "struck": the candidates that
    # lost their ticket, since their owner turned out to have another one; only there if there are any (ADR 0015 §13).
    validator_draw: dict[str, Any] | None = None
    # In a branch (ADR 0017 §3.2 item 13): every key that was a validator's in the networks before it, or was to become one.
    ancestor_validator_keys: dict[str, None] = field(default_factory=dict)
    # Members (ADR 0016 §3.1): operator_id -> {"since", "until": the last height at which it counts}. Open applications
    # to become one, by id -> {"operator_id", "applied_at", "criteria_hash", "disclosure_hash", "valid_until", "answers",
    # "votes": operator_id -> the member's last vote {"number", "vote"}, "validator_votes": validator key -> its last,
    # from when there were too few members}; those that have had a yes; operator_id -> {"number", "open"}, as for validators;
    # and open proposals to remove a member -> {"operator_id": whom, "proposer", "proposed_at", "valid_until", "votes"}.
    governance_members: dict[str, dict[str, Any]] = field(default_factory=dict)
    member_applications: dict[str, dict[str, Any]] = field(default_factory=dict)
    member_supported: dict[str, None] = field(default_factory=dict)
    member_applicants: dict[str, dict[str, Any]] = field(default_factory=dict)
    member_removals: dict[str, dict[str, Any]] = field(default_factory=dict)
    # The rules in force (ADR 0016 §3.2 item 15), where they can change: each parameter, and the checker operators, the two
    # criteria, the constitution and the software's version (§3.3) -> [[the first height, the value from then on], ...], the oldest first. Open changes, by
    # id -> {"proposer", "kind", "changes": [{"name", "from", "to"}], "document_hash", "proposed_at", "opens": the last
    # height without a vote, "closes": the last with one, "effective_at", "accepted", "reviews": operator_id -> hash,
    # "votes" and, while it waits, "stops": operator_id -> its last {"number", "vote"}, and of a new version
    # "ready": operator_id -> its last {"number", "ready"}, and "ready_by"}; operator_id -> {"number": of its
    # last proposal, "open": its id until the count, or None}; and the waiting changes that somebody wants stopped.
    rules_in_force: dict[str, list[list[Any]]] = field(default_factory=dict)
    rule_changes: dict[str, dict[str, Any]] = field(default_factory=dict)
    rule_proposers: dict[str, dict[str, Any]] = field(default_factory=dict)
    rule_changes_objected: dict[str, None] = field(default_factory=dict)
    # The Presidium (ADR 0018 §3.1), empty where there is none: office -> {"holder": operator_id or None, "since": the first
    # height of its term, "ends": the last of the term, whoever holds it, "empty_since", "next": who takes it then, if
    # drawn already, "absent_until", "votes": operator_id -> its last {"number", "vote": "against" or "withdrawn"} on this
    # holder in this term, "said": how many statements it has published, "missed": reports in a row, None until its
    # first period has ended}. Open candidacies, by id -> {"operator_id", "offices", "applied_at", "document_hash",
    # "valid_until", "votes": operator_id -> its last {"number", "vote"}}; those that have had a yes; operator_id ->
    # {"number": of its last candidacy, "open": its id or None}; operator_id -> {"terms": in a row, "left": when, or None
    # while it holds an office}; and under "last" the last draw, as ``validator_draw``, with "office" for "seat".
    offices: dict[str, dict[str, Any]] = field(default_factory=dict)
    office_candidacies: dict[str, dict[str, Any]] = field(default_factory=dict)
    office_supported: dict[str, None] = field(default_factory=dict)
    office_candidates: dict[str, dict[str, Any]] = field(default_factory=dict)
    office_served: dict[str, dict[str, Any]] = field(default_factory=dict)
    office_draw: dict[str, dict[str, Any]] = field(default_factory=dict)
    # What offices have said and is open for answers (ADR 0018 §3.2), by id -> {"office": None for the joint report, "kind",
    # "operator_id", "to", "published_at", "valid_until", "answers": operator_id -> its last {"number", "answer"}, one of each
    # owner, "offices": office -> what its holder said last, {"operator_id", "answer"}}. Under "now", the period of reports: {"number", "from", "ends",
    # "reported": the offices that have, "joint": whether there was a joint one}.
    office_statements: dict[str, dict[str, Any]] = field(default_factory=dict)
    office_period: dict[str, dict[str, Any]] = field(default_factory=dict)
    # The coin (ADR 0019 §3.2), all empty where there is none, in millionths of one. operator_id -> its balance; and under
    # "now" the treasury: {"balance", "new": how many were made since the start, "period": its number, "from", "ends", "start":
    # the balance when the period began, "granted": what grants have paid in it, "fees": the usual fees of it, not shared yet}. Open grants, by id -> {"proposer", "purpose",
    # "payments": [{"operator_id", "amount"}], "document_hash", "proposed_at", "opens", "closes", "effective_at", "accepted",
    # "votes", "stops"}, as ``rule_changes``; and as there, the proposers, and the waiting grants that somebody wants stopped.
    accounts: dict[str, int] = field(default_factory=dict)
    treasury: dict[str, dict[str, int]] = field(default_factory=dict)
    treasury_grants: dict[str, dict[str, Any]] = field(default_factory=dict)
    treasury_proposers: dict[str, dict[str, Any]] = field(default_factory=dict)
    treasury_grants_objected: dict[str, None] = field(default_factory=dict)
    # What is paid for work (ADR 0019 §3.3). Workflow that runs -> {"operator_id": who pays, "price": of a role, "roles": how many
    # it was locked for, "settled": those whose price has gone somewhere}; those of them without a draw yet; and operator_id -> how many
    # blocks of the treasury's period its validators have signed.
    coins_locked: dict[str, dict[str, Any]] = field(default_factory=dict)
    work_undrawn: dict[str, None] = field(default_factory=dict)
    blocks_signed: dict[str, int] = field(default_factory=dict)
    # operator_id -> the number of its last transfer of coins (§3.4 item 15). And every key that an operator has replaced ->
    # whose it was, and since which height it isn't: {operator_id: height} (item 16). It is never used again.
    coins_sent: dict[str, int] = field(default_factory=dict)
    former_operator_keys: dict[str, dict[str, int]] = field(default_factory=dict)
    # Open proposals to change the set, by proposal id (§34.3 items 3 and 4).
    validator_proposals: dict[str, dict[str, Any]] = field(default_factory=dict)
    # operator_id -> its affiliation (§34.3 item 6, ADR 0014 §3.1): {"group", "version": of its own last declaration,
    # 0 if there is none, "dependencies": those it declared, by kind (§3.2 item 7), "p2p_id", "findings": how many the
    # validators have made about it, "evidence_hash": of the last one about its group while it stands, else None,
    # "found": None, or {"dependencies", "evidence_hash"} of the last one about those}.
    validator_affiliations: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Operators that have left the network at some time (ADR 0017 §3.1): operator_id -> {"number": of its last leaving or
    # return, "away_since": the height at which it left, or None once it is back}.
    operator_presence: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Guests (ADR 0020 §3.2, :mod:`dgi.guests`). Operator, registered or not -> who vouches for it: {operator_id: {"key": the one that
    # the vouch names, "at": when}}; who has ever vouched -> {"number": of its last vouch or withdrawal, "given": the heights of
    # those in the last period, "for": whom it vouches for now}; the operators that held a place to the end of its term, and
    # have none now -> when; where there are guests, operator_id -> when it last sent something; and the running work that guests asked for.
    vouches: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)
    vouchers: dict[str, dict[str, Any]] = field(default_factory=dict)
    operators_served: dict[str, int] = field(default_factory=dict)
    operators_seen: dict[str, int] = field(default_factory=dict)
    guest_work: dict[str, None] = field(default_factory=dict)
    # Gateways (ADR 0011 §3.1): gateway_id -> {"operator_id", "public_key", "tls_public_key", "stopped_at",
    # "anchor": None or {"seq", "head", "height"}}, never removed; every key one has held -> its gateway.
    gateways: dict[str, dict[str, Any]] = field(default_factory=dict)
    gateway_keys: dict[str, str] = field(default_factory=dict)
    # Policy version -> {"from": the first height of the grants it governs, "policy"}: the current one, and
    # those a grant in the state was issued under; and how many such grants there are for each version.
    gateway_policies: dict[int, dict[str, Any]] = field(default_factory=dict)
    gateway_policy_grants: dict[int, int] = field(default_factory=dict)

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
    "requester_operators", "supplier_operators", "reveal_records", "claim_records", "unclosed", "answer_pending", "schedule", "checkers",
    "missed_syntheses", "settlement_queue", "checkpoints_by_workflow", "workflows_by_task",
    "task_first_registered", "retire_queue", "calibration_open", "validators", "validator_proposals",
    "validator_affiliations", "node_keys", "beacon_uses", "beacon_unchecked", "beacon_wanted", "drand_rounds",
    "beacon_relayable", "gateways", "gateway_keys", "gateway_policies", "gateway_policy_grants",
    "validator_applications", "validator_applying", "validator_supported", "validator_applicants",
    "validator_challenges", "validator_seats", "validator_served", "governance_members", "member_applications",
    "member_supported", "member_applicants", "member_removals", "rules_in_force", "rule_changes", "rule_proposers",
    "rule_changes_objected", "operator_presence", "ancestor_validator_keys", "offices", "office_candidacies",
    "office_supported", "office_candidates", "office_served", "office_draw", "office_statements", "office_period",
    "accounts", "treasury", "treasury_grants", "treasury_proposers", "treasury_grants_objected",
    "coins_locked", "work_undrawn", "blocks_signed", "coins_sent", "former_operator_keys",
    "vouches", "vouchers", "operators_served", "operators_seen", "guest_work",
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

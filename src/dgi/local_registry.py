"""The registry as its clients see it (ADR 0007 §3.3): :class:`LocalRegistry`. Moved here from
:mod:`dgi.registry`, which re-exports it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .registry import BlockContext, Context, Result, StateMachine
from .rules import RegistryError
from .state import NodeRecord, RegistryState, WorkflowState
from .verification import CheckResult
from .verification.bounded import Beacon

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

    def prepare_corroboration(self, workflow_id: str, signature: str) -> dict[str, Any]:
        return self.machine.prepare_corroboration(workflow_id, signature)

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

    def independence_of(self, wf: WorkflowState) -> dict[str, Any]:
        return self.machine.independence_of(wf)

    def settled_checks(self, wf: WorkflowState) -> dict[str, CheckResult]:
        return self.machine.settled_checks(wf)

    def comparison_pending(self, wf: WorkflowState) -> bool:
        return self.machine.comparison_pending(wf)

    def settlement_of(self, wf: WorkflowState) -> dict[str, dict[str, Any]]:
        return self.machine.settlement_of(wf)

    def points_beacon(self, wf: WorkflowState) -> Beacon | None:
        return self.machine.points_beacon(wf)

    def submit_synthesis(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        """Record a synthesis. A workflow has one (ADR 0007 §48). If somebody has recorded the same record already,
        in whatever environment, returns None and changes nothing."""
        if self._same_synthesis(payload):
            return None
        try:
            return self._append("recordSynthesis", payload)
        except RegistryError:
            if self._same_synthesis(payload):  # somebody else's came first
                return None
            raise

    def _same_synthesis(self, payload: Any) -> bool:
        wf = self.state.workflows.get(payload.get("workflow_id")) if isinstance(payload, dict) else None
        return wf is not None and bool(wf.syntheses) and wf.syntheses[0]["record"] == payload.get("record")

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

        replica = StateMachine(self.network_id, self.machine.params, tuple(self.machine.checker_operators.items()),
                               validator_criteria=self.machine.validator_criteria)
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

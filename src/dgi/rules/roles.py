"""Task-scoped roles (ADR 0001, ADR 0004 to ADR 0006): workflow registration, role assignment,
withdrawals and replacements, third-solver draws, syntheses and research checkpoints, and the grants
that tie a role to a node. :class:`RoleRules` is mixed into :class:`dgi.registry.StateMachine`; its
methods were moved here from it, unchanged."""

from __future__ import annotations

import json
from typing import Any

from .. import acceptance, records, schemas, selection
from ..affiliations import GUESTS, evidence_level, independence_now, pool_now
from ..beacon import DRAW
from ..canonical import canonical_bytes, content_hash, hash_value, parse_json
from ..gateways import copies_needed
from ..incidents import barred_from, open_work_stopped, work_stopped_between
from ..keys import verify
from ..nodes import BY_OPERATOR, LEDGER_REASONS
from ..operations import checkpoint_signing_body, register_by_of, task_key
from ..state import WorkflowState
from ..tasks import Task
from ..verification import (
    COMPARISON_KEYS,
    CheckResult,
    check,
    check_is_derivable,
    comparison_task,
)
from . import (
    _IDENTIFIER,
    _SHA256,
    GRANT_TTL,
    MAX_SEED_DELAY,
    MIN_ATTESTATIONS,
    REQUEST_FIELDS,
    RegistryError,
    operation_id,
)

# A checkpoint names a committed height, final under §6.1 (Amendment 19, §36.3 item 8). Ledgers written
# before it said "local_mock", accepted only under ``ConsensusParams.local_mock_finality``.
FINALITY_STATUS = "finalized"
LEGACY_FINALITY_STATUS = "local_mock"
# Why a role moved on without the holder's contribution (ADR 0004). Each is a liveness
# event, never an epistemic result, and each names who may record it:
#   withdrawn        the node's operator, signed with the operator's key;
#   no_answer        the node itself, signed with its key: it replied without an answer or
#                    a verdict (for example its model failed);
#   unavailable      the node itself, where its policy asks for copies: no gateway gave it what the
#                    role needs, or stored its work. It counts as a ``no_answer`` once another node
#                    has done the role, and not before (ADR 0013 §3.1 item 5);
#   missed_deadline  anyone, unsigned: the registry checks it against its own height (the
#                    grant expired with nothing recorded). A requester's claim that a node
#                    was unavailable is no longer accepted: it could swap a role holder.
UNAVAILABLE = "unavailable"
WITHDRAWAL_REASONS = ("withdrawn", "no_answer", UNAVAILABLE, "missed_deadline", *LEDGER_REASONS)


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
    # A rule object that is present is an object: a present null is refused, not read as absent, since
    # the draw reads it as present (ADR 0007 §41).
    lv = req.get("liveness")
    if "liveness" in req and (not isinstance(lv, dict) or set(lv) != {"min_assigned", "max_missed_permille"}
                           or not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in lv.values())
                           or lv["max_missed_permille"] > 1000 or lv == selection.LIVENESS_DEFAULT):
        raise RegistryError("requirements.liveness needs integers min_assigned and max_missed_permille "
                            "(permille: 0..1000), and is left out at its default")
    if (req["mode"] == "fixed") != ("fixed_roles" in req):
        raise RegistryError("fixed_roles is required for, and only for, mode 'fixed'")
    if "fixed_roles" in req and (not isinstance(req["fixed_roles"], dict)
                                 or set(req["fixed_roles"]) != set(selection.ROLES)
                                 or not all(isinstance(n, str) for n in req["fixed_roles"].values())):
        raise RegistryError("fixed_roles must name one node per role")
    if (req["mode"] in selection.ELIGIBLE_MODES) != ("reviewer_eligibility" in req):
        raise RegistryError("reviewer_eligibility is required for, and only for, modes "
                            + " and ".join(repr(m) for m in selection.ELIGIBLE_MODES))
    if (req["mode"] == "eligible_contributors") != ("contributor_eligibility" in req):
        raise RegistryError("contributor_eligibility is required for, and only for, mode 'eligible_contributors'")
    crules = req.get("contributor_eligibility")
    if "contributor_eligibility" in req and (not isinstance(crules, dict)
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
    if "pair_complementarity" in req and (not isinstance(pc, dict) or set(pc) != {"min_pairs", "max_p_permille"}
                           or not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in pc.values())
                           or pc["max_p_permille"] > 1000):
        raise RegistryError("pair_complementarity needs integers min_pairs and max_p_permille (permille: 0..1000)")
    if (req["mode"] == "rescue_pairs") != ("pair_rescue" in req):
        raise RegistryError("pair_rescue is required for, and only for, mode 'rescue_pairs'")
    pr = req.get("pair_rescue")
    if "pair_rescue" in req and (not isinstance(pr, dict) or set(pr) != {"min_failures", "max_p_permille"}
                           or not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in pr.values())
                           or pr["max_p_permille"] > 1000):
        raise RegistryError("pair_rescue needs integers min_failures and max_p_permille (permille: 0..1000)")
    prules = req.get("paired_contributor_eligibility")
    if "paired_contributor_eligibility" in req and (not isinstance(prules, dict)
                               or set(prules) != {"min_discordant", "max_p_permille", "min_operators"}
                               or not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0
                                          for v in prules.values())
                               or prules["max_p_permille"] > 1000):
        raise RegistryError("paired_contributor_eligibility needs integers min_discordant, max_p_permille "
                            "(permille: 0..1000) and min_operators")
    rules = req.get("reviewer_eligibility")
    if "reviewer_eligibility" in req and (not isinstance(rules, dict)
                                          or set(rules) != {"min_reviews", "max_missed_permille",
                                                            "max_false_rejection_permille"}
                              or not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0
                                         for v in rules.values())
                              or max(rules["max_missed_permille"], rules["max_false_rejection_permille"]) > 1000):
        raise RegistryError("reviewer_eligibility needs integers min_reviews, max_missed_permille and "
                            "max_false_rejection_permille (permille: 0..1000)")


class RoleRules:
    """The rules for task-scoped roles, mixed into the state machine."""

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
        result = selection.draw(self._pool_now(wf), seed["value"], workflow_id, wf.requirements,
                                self.stopped_nodes(wf.pool), self._on_trial(wf),
                                self.barred_by_validators(wf.pool))
        body = {
            "network_id": self.network_id,
            "workflow_id": workflow_id,
            "selection_protocol": selection.SELECTION_PROTOCOL,
            "pool_height": wf.height,
            "pool_hash": wf.pool_hash,
            "seed": seed if self.beacon is not None else {
                "source": selection.RANDOMNESS_SOURCE, "round": seed["round"], "height": seed["height"],
                "value": seed["value"]},
            "independence_evidence": evidence_level(self.state, [a["operator_id"] for a in result["assignments"]]),
            "mode": wf.requirements["mode"],
            "insufficient_policy": wf.requirements["insufficient_policy"],
            **result,
        }
        proof = hash_value(body)
        grants, _ = self._issue(wf, body["assignments"], proof, suffix="")
        return {**body, "grants": grants}

    def could_draw(self, requirements: dict[str, Any], without: frozenset[str]) -> bool:
        """Would a draw for a workflow registered now meet what it asks for, if the nodes ``without`` were not there?
        For the dependency report (ADR 0014 §3.2 item 8): a weaker draw doesn't count."""
        pool = [e for e in self._pool_snapshot(requirements) if e["node_id"] not in without]
        result = selection.draw(pool_now(self.state, self.params, pool, self.counting(self.params)), "", "", requirements,  # type: ignore[attr-defined]
                                on_trial=frozenset(e["node_id"] for e in pool if e.get("on_trial")),
                                barred=self.barred_by_validators(pool))
        return result["outcome"] == "assigned"

    def _pool_now(self, wf: WorkflowState) -> list[dict[str, Any]]:
        return pool_now(self.state, self.params_at(wf.height), wf.pool, self.counting_in(wf))  # type: ignore[attr-defined]

    def prepare_withdrawal(self, request: dict[str, Any]) -> dict[str, Any]:
        """Complete a signed withdrawal request with its deterministic replacement and grant."""
        body = request["body"]
        wf = self.workflow(body["workflow_id"])
        excluded = wf.withdrawn_operators | {self._operator_of(wf, body)}
        if body["role"] == selection.CORROBORATION:
            result = selection.corroborator(self._pool_now(wf), wf.assignment["seed"]["value"], wf.workflow_id, wf.requirements,
                                            wf.current, excluded, self.stopped_nodes(wf.pool), self._on_trial(wf),
                                            self.barred_by_validators(wf.pool))
        else:
            result = selection.replacement(self._pool_now(wf), wf.assignment["seed"]["value"], wf.workflow_id, wf.requirements,
                                           wf.current, body["role"], excluded,
                                           self.stopped_nodes(wf.pool), self._on_trial(wf),
                                           self.barred_by_validators(wf.pool))
        new = next((a for a in result["assignments"] if a["role"] == body["role"]), None)
        proof = hash_value({"request": request, "result": result})
        grants, _ = self._issue(wf, [new] if new else [], proof, suffix=f".r{len(wf.withdrawals) + 1}")
        return {**request, "result": result, "grants": grants}

    def prepare_corroboration(self, workflow_id: str, signature: str) -> dict[str, Any]:
        """The ``assignCorroboration`` record: the third independent solver for an agreed answer
        (ADR 0005), computed from the ledger alone; the registry recomputes it. ``signature`` is
        the requester's, on its claim that the answers agree (ADR 0005 §6)."""
        wf = self.workflow(workflow_id)
        if wf.assignment is None:
            raise RegistryError(f"workflow {workflow_id} has no role assignment")
        result = selection.corroborator(self._pool_now(wf), wf.assignment["seed"]["value"], wf.workflow_id, wf.requirements,
                                        wf.current, wf.withdrawn_operators,
                                        self.stopped_nodes(wf.pool), self._on_trial(wf),
                                        self.barred_by_validators(wf.pool))
        body = {"network_id": self.network_id, "workflow_id": workflow_id, "signature": signature,
                "result": result}
        grants, _ = self._issue(wf, result["assignments"], hash_value(body), suffix="")
        return {**body, "grants": grants}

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
        if role_checkpoint:
            self.check_storage(wf_state.grants[grant_id], cp)
        elif "storage" in cp:
            raise RegistryError("a checkpoint under no grant carries no storage receipts")

        def commit() -> None:
            self.state.checkpoints[cp_id] = cp
            first = cp["participants"][0]
            self.state.checkpoints_by_workflow.setdefault(wf["workflow_id"], {}) \
                .setdefault(f"{first['role']}/{first['node_id']}", cp_id)
            if role_checkpoint:
                wf_state.checkpoint_ids.append(cp_id)
                wf_state.grant_status[grant_id] = "used"
                self.state.open_grants.pop(grant_id, None)
                wf_state.contributed[first["role"]] = self._exec_height()
                self._was_possible(wf_state, first["role"])
                self._role_delivered(wf_state, first["role"])  # type: ignore[attr-defined]  (ADR 0019 §3.3 item 12)
                if set(selection.ROLES) <= set(wf_state.contributed):  # the last role closes, or the third solver's
                    wf_state.independence = self._independence_now(wf_state)
                if first["role"] == selection.CORROBORATION:
                    self._claim_due(wf_state)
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
        self.still_running(wf)
        p = participants[0]
        if grant["subject"]["node_id"] != p["node_id"]:
            raise RegistryError(f"grant {grant_id} was issued to {grant['subject']['node_id']}, not {p['node_id']}")
        if grant["capability"]["action"] != f"contribute:{p['role']}":
            raise RegistryError(f"grant {grant_id} allows {grant['capability']['action']}, not contribute:{p['role']}")
        if status != "active":
            raise RegistryError(f"grant {grant_id} is {status}")
        if grant_id in wf.authority_revoked:
            raise RegistryError(f"grant {grant_id} was revoked by the validators (ADR 0007 §36.3 item 5)")
        if open_work_stopped(self.state.nodes[p["node_id"]], p["role"], self._exec_height()):
            raise RegistryError(f"node {p['node_id']} is contained: the validators stop its open work in {p['role']} "
                                "(ADR 0012 §3.2 item 7)")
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
        turn = self._turn(wf, role, node_id)
        return None if turn is None else turn[1]

    def _turn(self, wf: WorkflowState, role: str, node_id: str) -> tuple[int, int] | None:
        """The first and last height of the turn of ``role``'s holder, or None if it holds no active grant."""
        gid = self.active_grant(wf, role, node_id)
        if gid is None:
            return None
        constraints = wf.grants[gid]["constraints"]
        start = constraints["valid_from"]
        if role == "review":
            start = max([start] + [wf.contributed[r] for r in ("hypothesis", "derivation") if r in wf.contributed])
        if "deadline" not in wf.requirements:
            return start, constraints["expires_at"]
        return start, min(start + wf.requirements["deadline"], constraints["expires_at"])

    def _liveness_event(self, wf: WorkflowState, role: str, node_id: str, grant_id: str, reason: str) -> str | None:
        """What a withdrawal counts as against the node, or None: not if the validators barred it from the role at
        any height of its turn. Its operator suspending it, or taking it out, since the pool was frozen is a
        withdrawal like any other (ADR 0012 §3.1 items 2 and 3)."""
        start, last = self._turn(wf, role, node_id)
        last = min(last, self._exec_height())
        if grant_id in wf.authority_revoked or self.stopped_by_validators(node_id, start, last) \
                or work_stopped_between(self.state.nodes[node_id], role, start, last):
            return None
        return "withdrawn" if reason in LEDGER_REASONS else reason

    def _was_possible(self, wf: WorkflowState, role: str) -> None:
        """A node has done ``role``: each that gave it up as ``unavailable`` before gave no answer (ADR 0013 §3.1
        item 5)."""
        for held_role, node_id in wf.unavailable:
            if held_role == role:
                self._count_silence(wf, role, node_id, "no_answer")
        wf.unavailable = [e for e in wf.unavailable if e[0] != role]

    def _count_silence(self, wf: WorkflowState, role: str, node_id: str, event: str) -> None:
        if role != selection.CORROBORATION:
            records.apply_liveness(self.state.records, node_id=node_id, reason=event, height=self._exec_height())
        elif wf.claim["outcome"] is None:
            # Counted once the claim it was drawn on is proved: it may never have been asked (ADR 0005 §6).
            wf.claim["held"].append([node_id, event])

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

    def _mark_trials(self, pool: list[dict[str, Any]], requirements: dict[str, Any], liveness: dict[str, Any]) -> None:
        """Mark in a new pool each node over the liveness gate that may be tried: it holds no open grant, and has
        rested since its last event (ADR 0012 §3.1 item 4)."""
        over = {e["node_id"]: e for e in pool if selection.live_excluded(e, requirements)}
        if not over:
            return
        busy = {self.state.workflows[wid].grants[gid]["subject"]["node_id"] for gid, wid in self.state.open_grants.items()}
        for nid, entry in over.items():
            if nid not in busy and self._exec_height() >= liveness[nid].get(records.LAST_EVENT, 0) + selection.LIVENESS_REST:
                entry["on_trial"] = True

    def _on_trial(self, wf: WorkflowState) -> frozenset[str]:
        """The nodes marked in the pool that no workflow has given a role since. Once the pool is frozen nothing
        its operator does puts a node here, or keeps it here."""
        liveness = self.state.records.get("liveness", {})
        return frozenset(e["node_id"] for e in wf.pool if e.get("on_trial")
                         and liveness[e["node_id"]]["assigned"] == e["liveness_records"]["assigned"])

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
        for entry in pool:  # a group is drawn as one (ADR 0014 §3.1 item 3); pools without any are unchanged
            if group := self.state.validator_affiliations.get(entry["operator_id"], {}).get("group"):
                entry["group"] = group
        if self.params.guests:  # all guests are drawn as one (ADR 0020 §3.2 item 8)
            counts = self.counting(self.params)  # type: ignore[attr-defined]
            for entry in pool:
                if counts(entry["operator_id"]) == GUESTS:
                    entry["guest"] = True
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
                entry["liveness_records"] = {k: v for k, v in rec.items() if k != records.LAST_EVENT}
        for entry in pool:  # what its operator keeps it out of, as it is now (ADR 0012 §3.2 item 6)
            barred = barred_from(self.state.nodes[entry["node_id"]], BY_OPERATOR, self._exec_height())
            if barred:
                entry["barred"] = list(barred)
        self._mark_trials(pool, requirements, liveness)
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
        if not isinstance(body, dict) or set(body) - {"checks_commitment", "pay_at_most"} != keys \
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
        # Each is read when the registration is applied: a task hash that was not checked here stopped
        # every validator in the block (ADR 0007 §41).
        th, tid = body["task_hash"], body["task_id"]
        if not isinstance(th, str) or not _SHA256.match(th):
            raise RegistryError("task_hash is a sha256: hash of 64 lowercase hexadecimal digits")
        if not isinstance(tid, str) or not _IDENTIFIER.match(tid):
            raise RegistryError("task_id is not a valid identifier")
        if not isinstance(body["workflow_type"], str):
            raise RegistryError("workflow_type is text")
        rid, rkey = body["requester_id"], body["requester_public_key"]
        if not isinstance(rid, str) or not _IDENTIFIER.match(rid) or rid in self.state.nodes:
            raise RegistryError("requester_id must be an identifier that is not a node id")
        if self.state.requesters.get(rid, rkey) != rkey:
            raise RegistryError(f"requester {rid} is bound to a different key")
        self.not_a_former_key(rkey)  # type: ignore[attr-defined]  (its operator pays, ADR 0019 §3.4)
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
        probation: list[Any] = []  # the records in which this workflow is the operator's one at a time (§44)
        if acceptance.needs_third(acceptance.policy_of(body["requirements"])) and self._check_claims(body):
            probation.append(self.state.claim_records)
        checked = not check_is_derivable(comparison)
        if checked:
            if self._check_checked_registration(body):
                probation.append(self.state.reveal_records)
        elif "checks_commitment" in body:
            raise RegistryError("a task without a real check commits to no checks")
        cost = self._check_payment(body)  # type: ignore[attr-defined]  (ADR 0019 §3.3 item 11)
        by_guest = self._asked_by_guest(rid)  # type: ignore[attr-defined]  (ADR 0020 §3.2 item 11)
        pool = self._pool_snapshot(body["requirements"])

        def commit() -> None:
            if by_guest:
                self.state.guest_work[wid] = None
            self.state.requesters.setdefault(rid, rkey)
            self._lock_payment(body, cost)  # type: ignore[attr-defined]
            for kept in probation:
                kept[self.state.requester_operators[rid]]["probation"] = wid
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

    def _validate_role_assignment(self, payload: dict[str, Any]):
        if not isinstance(payload, dict):
            raise RegistryError("malformed role assignment")
        request = set(payload) == REQUEST_FIELDS["roleAssignment"]
        if request and payload["network_id"] != self.network_id:
            raise RegistryError("role assignment for a different network")
        wf = self.workflow(str(payload.get("workflow_id", "")))
        self.still_running(wf)
        if wf.assignment is not None:
            raise RegistryError(f"workflow {wf.workflow_id} already has a role assignment")
        deadline = self.assignment_deadline(wf)
        if wf.outcome == "unassigned" or (deadline is not None and self._exec_height() >= deadline):
            raise RegistryError(f"workflow {wf.workflow_id}: its assignment window has passed at height "
                                f"{self.assignment_deadline(wf)} (ADR 0007 §32.3 item 1)")
        full = self.prepare_role_assignment(wf.workflow_id)
        if not request and canonical_bytes(payload) != canonical_bytes(full):  # true is not 1 (ADR 0007 §38)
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
            self._work_drawn(wf.workflow_id)  # type: ignore[attr-defined]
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
        self._policy_used(grants)  # type: ignore[attr-defined]  (ADR 0011 §3.1 item 2)

    def _independence_now(self, wf: WorkflowState) -> dict[str, Any]:
        done = [r for r in (*selection.ROLES, selection.CORROBORATION) if r in selection.ROLES or r in wf.contributed]
        return independence_now(self.state, self.params_at(wf.height), {r: self.node(wf.holder(r)["node_id"]) for r in done},
                                self.counting_in(wf))  # type: ignore[attr-defined]

    def independence_of(self, wf: WorkflowState) -> dict[str, Any]:
        """How its contributors are related, for its status: as it was when its last role closed, or as it is
        while one is open (ADR 0014 §3.1 item 4)."""
        return wf.independence or self._independence_now(wf)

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
        if not isinstance(payload, dict) or not request and set(payload) != {"network_id", "workflow_id", "signature",
                                                                            "result", "grants"}:
            raise RegistryError("malformed corroboration assignment")
        if payload["network_id"] != self.network_id:
            raise RegistryError("corroboration assignment for a different network")
        wf = self.workflow(str(payload["workflow_id"]))
        self.still_running(wf)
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
        if not check_is_derivable(wf.body["comparison"]):
            raise RegistryError("the task has an objective check: its answers cannot be 'agreed', so no third "
                                "solver is drawn")
        # What the registry can see of 'agreed' it checks now, so that the claim is only about the contents,
        # and nothing another party does later makes it false (ADR 0005 §7).
        if wf.weakened or not self.independence_of(wf)["solvers"]["established"]:
            raise RegistryError("the hypothesis and derivation are not established as independent, or the assignment "
                                "was weakened: their answers cannot be 'agreed', so no third solver is drawn")
        # The requester claims that the answers agree, without showing them to the node drawn; its first
        # synthesis proves it (ADR 0005 §6.2).
        claim = {"network_id": self.network_id, "workflow_id": wf.workflow_id}
        if not verify(wf.body["requester_public_key"], self.network_id, "assignCorroboration", claim,
                      payload["signature"]):
            raise RegistryError("only the workflow's requester may claim that its answers agree: invalid signature "
                                "(ADR 0005 §6.2 item 2)")
        full = self.prepare_corroboration(wf.workflow_id, payload["signature"])
        if not request and canonical_bytes(payload) != canonical_bytes(full):  # true is not 1 (ADR 0007 §38)
            raise RegistryError("corroboration assignment does not match the one recomputed from the ledger")
        self._validate_grants(full["grants"])
        self._check_cap(len(full["grants"]))
        if full["grants"] and wf.workflow_id in self.state.guest_work:
            self._guest_room(len(full["grants"]))  # type: ignore[attr-defined]
        payload = full

        def commit() -> None:
            wf.corroboration = payload["result"]
            wf.current += [dict(a) for a in payload["result"]["assignments"]]
            self._commit_grants(wf, payload["grants"])
            operator = self._requester_operator(wf)
            self.state.claim_records.setdefault(operator, {"made": 0, "bad": 0})["made"] += 1
            wf.claim = {"operator_id": operator, "deadline": 0, "held": [], "outcome": None}
            self._claim_due(wf)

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
        from ..workflow import (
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
                parsed[role] = parse_json(text)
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
        self.still_running(wf)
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
                   UNAVAILABLE: ("node", body["node_id"]),
                   "missed_deadline": ("ledger", ""), "suspended": ("ledger", ""), "exited": ("ledger", ""),
                   "revoked": ("ledger", ""), "contained": ("ledger", "")}
        if (body["signer_kind"], body["signer_id"]) != signers[body["reason"]]:
            raise RegistryError("a withdrawal is signed by the node's operator; 'no_answer' by the node itself, as is 'unavailable'; "
                                "'missed_deadline' by no one (signer_kind 'ledger', empty signer_id), as the "
                                "registry checks it against the grant's expiry")
        if body["reason"] == "missed_deadline":
            expires = self.role_deadline(wf, body["role"], body["node_id"])
            if self._exec_height() <= expires:
                raise RegistryError(f"the deadline has not passed: the role is open until height {expires}")
            if payload["signature"] != "":
                raise RegistryError("a missed deadline carries no signature")
        elif body["reason"] in LEDGER_REASONS:  # Amendment 19, §36.3 items 4 to 6
            self.ledger_withdrawal_allowed(wf, body["reason"], body["role"], body["node_id"], grant_id)
            if payload["signature"] != "":
                raise RegistryError(f"a {body['reason']!r} withdrawal is signed by the ledger: no signature")
        else:
            if body["reason"] == UNAVAILABLE and not copies_needed(self.state, wf.grants[grant_id]):
                raise RegistryError("the grant's policy asks for no copies: a node says 'no_answer' (ADR 0013 §3.1 item 5)")
            if body["reason"] in ("no_answer", UNAVAILABLE) and not self.is_active(body["node_id"]):
                raise RegistryError(f"node {body['node_id']} is not Active: it signs nothing (ADR 0007 §36.3 item 1)")
            key = self.signing_key(operator) if body["reason"] == "withdrawn" else self.state.nodes[body["node_id"]].public_key  # type: ignore[attr-defined]
            if not verify(key, self.network_id, "recordWithdrawal", body, payload["signature"]):
                raise RegistryError("invalid withdrawal signature")
        full = self.prepare_withdrawal({"body": body, "signature": payload["signature"]})
        if not request and canonical_bytes(payload) != canonical_bytes(full):  # true is not 1 (ADR 0007 §38)
            raise RegistryError("withdrawal replacement does not match the one recomputed from the ledger")
        self._validate_grants(full["grants"])
        payload = full  # a replacement closes a role as it opens one: never refused at the cap

        event = self._liveness_event(wf, body["role"], body["node_id"], grant_id, body["reason"])

        def commit() -> None:
            result = payload["result"]
            wf.grant_status[grant_id] = "revoked"
            self.state.open_grants.pop(grant_id, None)
            wf.withdrawn_operators.add(operator)
            wf.withdrawals.append({"role": body["role"], "node_id": body["node_id"], "operator_id": operator,
                                   "reason": body["reason"], "signer_kind": body["signer_kind"],
                                   "height": self._exec_height(), "outcome": result["outcome"]})
            self.state.withdrawals_by_operator[operator] = self.state.withdrawals_by_operator.get(operator, 0) + 1
            if event == UNAVAILABLE:
                wf.unavailable = [*wf.unavailable, [body["role"], body["node_id"]]]
            elif event is not None:
                self._count_silence(wf, body["role"], body["node_id"], event)
            if body["role"] == selection.CORROBORATION:
                # No third solver left is not too few participants: the agreed answer is simply not
                # corroborated, and the workflow still records its synthesis (ADR 0005).
                wf.current = [a for a in wf.current if a["role"] != body["role"]]
                wf.current += [dict(a) for a in result["assignments"]]
                self._commit_grants(wf, payload["grants"])
                self._claim_due(wf)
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
        self.still_running(wf)
        if operation_id("recordSynthesis", payload) in wf.synthesis_ids:
            raise RegistryError(f"this synthesis is already recorded for workflow {wf.workflow_id}")
        if wf.assignment is None or wf.outcome == "insufficient":
            raise RegistryError(f"workflow {wf.workflow_id} has no active role assignment")
        if wf.claim is not None and wf.claim["outcome"] == "unproved":
            raise RegistryError(f"workflow {wf.workflow_id} ended with no status: its claim of agreement was not proved "
                                f"by height {wf.claim['deadline']} (ADR 0005 §6.2 item 5)")
        if wf.claim is not None and wf.claim["outcome"] is None and self._exec_height() >= wf.claim["deadline"]:
            raise RegistryError(f"the claim of workflow {wf.workflow_id} was not proved by height {wf.claim['deadline']}")
        if wf.holder(selection.CORROBORATION) is not None and selection.CORROBORATION not in wf.contributed:
            raise RegistryError(f"the third solver of workflow {wf.workflow_id} may still answer: a synthesis would "
                                "show it the answers (ADR 0005 §6.2 item 3)")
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
            cid = ref.get("checkpoint_id") if isinstance(ref, dict) else None
            cp = self.state.checkpoints.get(cid) if isinstance(cid, str) else None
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
            if first and wf.claim is not None:  # the record was recomputed from what the nodes signed
                record = payload["record"]
                holds = record["derivation_agrees"] is True and record["review"]["verdict"] != "reject"
                self._settle_claim(wf, "proved" if holds else "false")
            if first:  # the workflow ends, at the end of the block (Amendment 4, §15.2 item 1)
                self._ending.setdefault(wf.workflow_id, False)
            if first and cr is not None:  # the solvers were counted at settlement (§11.5.2 item 3)
                records.apply_review(self.state.records, task_kind=wf.requirements["task_kind"],
                                     reviewer=holders["review"], record=payload["record"])
            elif first:  # a repeat submission (other environment, or a fault) is recorded but not counted twice
                records.apply_synthesis(self.state.records, task_kind=wf.requirements["task_kind"],
                                        holders=holders, record=payload["record"])

        return commit

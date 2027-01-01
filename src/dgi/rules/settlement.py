"""What happens at a height with no operation (ADR 0007 §11.5.2) and settlement (ADR 0007 §7.3, §7.4,
§11.5.2 items 2 and 3): the schedule of deadlines, missed answers, closing workflows, the bounded
comparison and attested outcomes. :class:`SettlementRules` is mixed into
:class:`dgi.registry.StateMachine`; its methods were moved here from it, unchanged."""

from __future__ import annotations

from typing import Any

from .. import acceptance, records, selection
from ..beacon import DRAW, POINTS
from ..canonical import hash_value, parse_json
from ..operations import _result, check_result_dict
from ..state import WorkflowState
from ..verification import CheckResult, bounded
from . import GRANT_TTL, MIN_ATTESTATIONS, RegistryError

# No identity test under the stand-in beacon (§11.5.1 item 9): a network that names the stand-in has
# no beacon round r* to draw points from, so a comparison of expressions with variables is not
# covered and falls back to attestation. A network whose genesis names drand runs the test on the
# round r* its reveal named (ADR 0009 §3 item 7; :meth:`StateMachine._points_beacon`).
IDENTITY_TEST_BEACON = None


class SettlementRules:
    """The rules for deadlines without an operation and for settlement, mixed into the state machine."""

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

    def _unschedule(self, height: int, kind: str, wid: str) -> None:
        """Take back a workflow's entry of this kind, if its height has not come."""
        entries = self.state.schedule.get(str(height))
        if entries is None:
            return
        rest = [e for e in entries if e[:2] != [kind, wid]]
        if rest:
            self.state.schedule[str(height)] = rest
        else:
            del self.state.schedule[str(height)]

    def _run_schedule(self, height: int) -> None:
        """At ``height``, before any operation of its block: record the answers missed at their
        deadline (§11.5.2 item 1, Revision 7), and count the reveal deadlines that passed for the
        missed-reveal gate (§11.4 item 3). Neither needs an operation, and none can prevent it."""
        self._change_rules(height)  # type: ignore[attr-defined]  (ADR 0016 §3.2 item 13: for the whole block)
        self._run_treasury(height)  # type: ignore[attr-defined]  (a coin or a period of the treasury begins, ADR 0019 §3.2)
        for kind, wid, *extra in self.state.schedule.pop(str(height), []):
            if kind == "calibration":  # its reveal window passed (Amendment 14, §31.3 item 5)
                cset = self.state.calibration_sets[wid]
                if cset["revealed"] is None:
                    cset["missed"] = True
                    self._close_calibration(wid)
                    self.touched["calibration_sets"].add(wid)
                continue
            if kind == "claim":  # a claim of agreement not proved in time (ADR 0005 §6.2 item 5)
                wf = self.state.workflows.get(wid)
                if wf is not None and wf.claim["outcome"] is None and wf.claim["deadline"] == height:
                    self._settle_claim(wf, "unproved")
                    self._ending.setdefault(wid, False)  # it ends with no status
                    self.touched["workflows"].add(wid)
                continue
            if kind == "reveal":  # counted for the operator it names, read when scheduled (Amendment 16)
                rec = self.state.reveal_records.setdefault(extra[0], {"due": 0, "missed": 0})
                rec["due"] += 1
                continue
            if kind == "validatorProposal":  # an open proposal to change the set expires (Amendment 17)
                self._expire_proposal(wid, height)
                continue
            if kind == "validatorApplication":  # so does an application to become one (ADR 0015)
                self._expire_application(wid)
                continue
            if self._member_schedule(kind, wid, height):  # a membership, or a vote about one, ends (ADR 0016)
                continue
            if self._office_schedule(kind, wid):  # type: ignore[attr-defined]  (a candidacy for an office ends, ADR 0018)
                continue
            if self._rule_schedule(kind, wid, height):  # type: ignore[attr-defined]  (a vote on a change opens or is counted)
                continue
            if self._treasury_schedule(kind, wid, height):  # type: ignore[attr-defined]  (a grant is counted, or paid)
                continue
            if self._payment_schedule(kind, wid):  # type: ignore[attr-defined]  (nobody attested its answers in time, ADR 0019 §3.3)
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
                    # Gateways signed that they had it: its author held nothing back (ADR 0013 §3.1 item 4).
                    stored = "storage" in self._role_checkpoint(wf, role)  # type: ignore[attr-defined]
                    self._answer_missed(wf, role, stored)  # type: ignore[attr-defined]  (ADR 0019 §3.3 item 12)
                    if not stored:
                        records.apply_liveness(self.state.records, node_id=cr["answer_roles"][role]["node_id"],
                                               reason=records.WITHHELD_ANSWER, height=height)
            self._settle_answers(wf, height)
            self.touched["workflows"].add(wid)

    def _claim_due(self, wf: WorkflowState) -> None:
        """Set the claim's deadline, whenever the third solver's role opens, moves on or ends: the proof
        window after the role's end, or after the last height at which its holder may answer. So a role
        nobody closes does not leave the claim open for ever (ADR 0005 §6.2 item 5)."""
        if wf.claim is None or wf.claim["outcome"] is not None:
            return
        holder = wf.holder(selection.CORROBORATION)
        ends = self.role_deadline(wf, selection.CORROBORATION, holder["node_id"]) if holder else None
        wf.claim["deadline"] = (self._exec_height() if ends is None else ends) + self._window(wf, "synthesis_deadline")
        self._schedule(wf.claim["deadline"], "claim", wf.workflow_id)

    def _settle_claim(self, wf: WorkflowState, outcome: str) -> None:
        """The claim is ``proved``, ``false`` or ``unproved``. Only a proved one lets the silence of the
        third solver's holders count against them; another counts against the requester's operator
        (ADR 0005 §6.2 items 4 to 7)."""
        claim = wf.claim
        claim["outcome"] = outcome
        if outcome == "proved":
            for node_id, reason in claim["held"]:
                records.apply_liveness(self.state.records, node_id=node_id, reason=reason,
                                       height=self._exec_height())
        else:
            self.state.claim_records[claim["operator_id"]]["bad"] += 1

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

    @staticmethod
    def _pending_answers(wf: WorkflowState) -> list[str]:
        """The solving roles of a workflow with a real check whose answer is still owed: contributed,
        neither on the ledger nor missed. They count toward ``G_max`` from the contribution on, so
        a role turning from open to answer-pending never raises the count (§10.6.3 item 11)."""
        cr = wf.checks
        if cr is None or wf.outcome in ("insufficient", "stopped") or cr["settled_at"] is not None:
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
            if wf.stopped is not None:  # nothing of it is compared, and it holds up nobody (ADR 0012 §3.2 item 8)
                budget -= 1
                del queue[state.settlement_head]
                state.settlement_head += 1
                continue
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
            content = parse_json(text)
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
        return cr is not None and wf.stopped is None and cr["revealed"] is not None and bool(self._uncompared(wf))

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
        else:
            self._await_attestation(wf, height)  # type: ignore[attr-defined]

    def attestations_needed(self, wf: WorkflowState) -> int:
        return wf.requirements.get("attestations", MIN_ATTESTATIONS)

    def _settle_attested(self, wf: WorkflowState, height: int) -> None:
        """§7.4 item 2, §11.6 item 8: the outcomes that at least ``attestations_needed`` operators
        attested, and that outnumber, in operators, every other set of outcomes. A differing
        attestation is kept. Operators of one group count as one, as do all guests (ADR 0020 §3.2 item 8), and those now of a solver's group not at all
        (ADR 0014 §3.1 item 3)."""
        cr = wf.checks
        if cr["outcomes_settled_at"] is not None:
            return
        support: dict[str, set[str]] = {}
        counts = self.counting_in(wf)  # type: ignore[attr-defined]
        solving = {counts(op) for op in self.solving_operators(wf)}  # type: ignore[attr-defined]
        for a in cr["attestations"]:
            who = counts(a["operator_id"])
            if who not in solving:
                support.setdefault(hash_value(a["outcomes"]), set()).add(who)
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
        self._delivered_settled(wf)  # type: ignore[attr-defined]  (ADR 0019 §3.3 item 12)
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

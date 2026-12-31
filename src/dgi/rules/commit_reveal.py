"""Commit and reveal (ADR 0007 §7, §11.3 to §11.5, Amendment 8): requesters and checkers, published
answers, the reveal of a workflow's checks, attestations, and the missed reveals and syntheses.
:class:`CommitRevealRules` is mixed into :class:`dgi.registry.StateMachine`; its methods were moved
here from it, unchanged."""

from __future__ import annotations

import re
from typing import Any

from .. import records
from ..affiliations import owner_of, owners
from ..beacon import POINTS
from ..canonical import content_hash
from ..keys import verify
from ..operations import checks_commitment
from ..state import WorkflowState
from ..verification import CheckResult, comparison_task
from . import _IDENTIFIER, GRANT_TTL, RegistryError

# Commit and reveal (ADR 0007 §7, §11.3 to §11.5). A salt shorter than this is refused: a check
# on mistakes, not on entropy (§11.5.1 item 6).
MIN_SALT_HEX = 32  # 128 bits
MAX_SALT_HEX = 128
# The missed-reveal gate (§11.4 item 3): once the requesters of an operator have this many
# workflows with a real check past their reveal deadline, an operator with more than this share
# missed registers new ones one at a time (§44).
REVEAL_GATE_MIN = 20
REVEAL_GATE_PERMILLE = 100
# The outcomes a check may settle on, and the longest method or detail an attestation may give.
OUTCOMES = ("passed", "failed", "error", "not_applicable", "skipped")
MAX_ATTESTED_TEXT = 2000  # characters of an attested method or detail


class CommitRevealRules:
    """The rules for commit and reveal, mixed into the state machine."""

    def _on_probation(self, kept: str, body: dict[str, Any], total: str, bad: str, what: str) -> bool:
        """The gate on an operator's record, and its way back (ADR 0007 §44). With at least
        ``REVEAL_GATE_MIN`` counted and more than ``REVEAL_GATE_PERMILLE`` of them bad, its requesters
        register one such workflow at a time: only new ones bring the share down, so refusing every one
        would shut the operator out for good. True if this registration is that one.

        While that workflow is undecided the next waits, even if the share has fallen: its good half is
        counted before it is known to be bad."""
        operator = self.state.requester_operators[body["requester_id"]]
        rec = getattr(self.state, kept).get(operator, {total: 0, bad: 0})
        over = rec[total] >= REVEAL_GATE_MIN and rec[bad] * 1000 > REVEAL_GATE_PERMILLE * rec[total]
        wid = rec.get("probation")
        if wid is not None and self._undecided(wid):
            raise RegistryError(f"operator {operator} is over the gate, {rec[bad]} of {rec[total]} {what}, more than "
                                f"{REVEAL_GATE_PERMILLE / 10:g}%, or was when it registered workflow {wid}: its "
                                "requesters register one such workflow at a time, and that one is not decided "
                                "(ADR 0007 §44)")
        return over

    def _undecided(self, wid: str) -> bool:
        """Whether the workflow registered on probation can still turn out bad, or holds its place until
        it can. A checked one is decided by its reveal, made or recorded missed. Another is decided when
        it ends; if a node never hands over what it signed, it cannot, so without a claim it holds its
        place for ``GRANT_TTL`` heights at most (ADR 0007 §44)."""
        wf = self.state.workflows.get(wid)
        if wf is None or wf.ended_at is not None:
            return False
        if wf.checks is not None:
            return wf.checks["revealed"] is None and not wf.checks["missed_reveal"]
        return wf.claim is not None or self._exec_height() < wf.height + GRANT_TTL

    def _check_checked_registration(self, body: dict[str, Any]) -> bool:
        """A workflow with a real check (ADR 0007 §7.1 item 1, §11.4 items 2 and 3): it carries a
        commitment to its checks, its requester is tied to a registered operator, and that
        operator passes the missed-reveal gate. Returns whether it does so on probation."""
        commitment = body.get("checks_commitment")
        if not isinstance(commitment, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", commitment):
            raise RegistryError("a workflow for a task with a real check carries the salted hash of its checks "
                                "(checks_commitment, ADR 0007 §7.1 item 1)")
        operator = self.state.requester_operators.get(body["requester_id"])
        if operator is None:
            raise RegistryError(f"requester {body['requester_id']} is not registered by an operator: only such a "
                                "requester may register a workflow with a real check (ADR 0007 §11.4 item 2)")
        return self._on_probation("reveal_records", body, "due", "missed", "reveals missed")

    def _check_claims(self, body: dict[str, Any]) -> bool:
        """A workflow whose policy may ask for a third solver (ADR 0005 §6.2 items 7 and 8): its
        requester, who will claim that the answers agree, is tied to a registered operator, and that
        operator passes the gate for claims that were false or never proved. Returns whether it does so
        on probation."""
        operator = self.state.requester_operators.get(body["requester_id"])
        if operator is None:
            raise RegistryError(f"requester {body['requester_id']} is not registered by an operator: only such a "
                                "requester may ask for a third solver (ADR 0005 §6.2 item 8)")
        return self._on_probation("claim_records", body, "made", "bad", "claims of agreement false or not proved")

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
        if not isinstance(op, str) or op not in self.state.operators:
            raise RegistryError(f"operator {op} is not registered")
        if not verify(self.signing_key(op), self.network_id, "registerRequester", body,  # type: ignore[attr-defined]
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
        self.still_running(wf)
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
            raise RegistryError(f"operator {op} is not a checker operator (Amendment 10)")
        if self.checker_operators and self.key_of_operator(op) != okey:  # type: ignore[attr-defined]
            raise RegistryError(f"operator {op} is listed with a different key (Amendment 10)")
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
        left to attestation. Neither its operator nor another of its group holds a solving role in the workflow
        (§7.4 item 3, ADR 0014 §3.1 item 3)."""
        body = payload.get("body") if isinstance(payload, dict) else None
        if not isinstance(body, dict) or set(payload) != {"body", "signature"} \
                or set(body) != {"checker_id", "network_id", "outcomes", "workflow_id"}:
            raise RegistryError("malformed attestation")
        if body["network_id"] != self.network_id:
            raise RegistryError("attestation for a different network")
        wf = self.workflow(str(body["workflow_id"]))
        self.still_running(wf)
        cr = wf.checks
        if cr is None or cr["revealed"] is None or self.comparison_pending(wf):
            raise RegistryError(f"workflow {wf.workflow_id} has no compared checks to attest yet: the outcomes left "
                                "to attestation are fixed when its bounded comparisons have run (Amendment 9)")
        if not cr["attest_roles"]:
            raise RegistryError(f"the bounded comparison settled every check of workflow {wf.workflow_id}")
        if cr["outcomes_settled_at"] is not None:
            raise RegistryError(f"the outcomes of workflow {wf.workflow_id} are already settled")
        checker = self.state.checkers.get(body["checker_id"]) if isinstance(body["checker_id"], str) else None
        if checker is None:
            raise RegistryError(f"checker {body['checker_id']} is not registered (Amendment 8)")
        if self.checker_operators and checker["operator_id"] not in self.checker_operators:  # not any more (ADR 0016 §3.4)
            raise RegistryError(f"operator {checker['operator_id']} is no longer a checker operator")
        if not verify(checker["public_key"], self.network_id, "attestChecks", body, payload["signature"]):
            raise RegistryError("invalid checker signature")
        if any(a["checker_id"] == body["checker_id"] for a in cr["attestations"]):
            raise RegistryError(f"checker {body['checker_id']} already attested workflow {wf.workflow_id}")
        if owner_of(self.state, checker["operator_id"]) in owners(self.state, self.solving_operators(wf)):
            raise RegistryError(f"operator {checker['operator_id']}, or one of its group, holds a solving role in workflow "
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
        from ..workflow import synthesis_from_contents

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

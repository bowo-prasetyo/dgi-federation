"""Hidden calibration sets (ADR 0001 §17 and §18, Amendment 16): suppliers, and the commit, reveal and
scoring of a set. :class:`CalibrationRules` is mixed into :class:`dgi.registry.StateMachine`; its
methods were moved here from it, unchanged."""

from __future__ import annotations

from typing import Any

from .. import calibration, records, selection
from ..canonical import content_hash, parse_json
from ..keys import verify
from ..operations import task_key
from ..tasks import Task
from . import _IDENTIFIER, _SHA256, RegistryError

_SEALED_TASK_KEYS = {"task_id", "kind", "prompt", "answer_format", "verifier", "reference"}


class CalibrationRules:
    """The rules for hidden calibration sets, mixed into the state machine."""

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
        if not isinstance(op, str) or op not in self.state.operators:
            raise RegistryError(f"operator {op} is not registered")
        if not verify(self.signing_key(op), self.network_id, "registerSupplier", body,  # type: ignore[attr-defined]
                      payload["operator_signature"]):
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
        if not isinstance(body["commitment"], str) or not _SHA256.match(body["commitment"]):  # ADR 0007 §42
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
        cset = self.state.calibration_sets.get(body["set_id"]) if isinstance(body["set_id"], str) else None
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
        if not isinstance(hashes, list) or not all(isinstance(h, str) for h in hashes) \
                or hashes != sorted(set(hashes)) or not isinstance(body["salt"], str):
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
            pending = [wf.workflow_id for wf in wfs if not wf.syntheses and wf.outcome not in ("insufficient", "stopped")]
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
                answer = parse_json(text).get("answer")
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

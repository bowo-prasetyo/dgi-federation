"""The registry's operation payloads, as nodes, requesters, suppliers, checkers and tools build them,
and the helpers that name what they carry: workflow ids with their expiry, task keys, check
commitments, check results and the stand-in beacon's values. Moved here from :mod:`dgi.registry`,
which re-exports them."""

from __future__ import annotations

import re
from typing import Any

from . import acceptance, environment, selection
from .canonical import hash_value, parse_json
from .keys import KeyPair
from .provenance import NodeSpec, provenance_differences
from .state import NodeRecord
from .tasks import Task
from .verification import COMPARISON_KEYS, CheckResult

CHECKS_COMMITMENT = "dgi-checks-commitment-v1"


_SURROGATE = re.compile("[\ud800-\udfff]")


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and _SURROGATE.search(value) is None


def _said(text: str) -> dict[str, Any]:
    try:
        said = parse_json(text)
    except ValueError:
        return {}
    return said if isinstance(said, dict) else {}


def read_contribution(text: str) -> dict[str, Any]:
    """What a contribution says, whatever its node signed (ADR 0007 §47). A field of another kind than it should be counts
    as not given, and so does everything in a text that is not a JSON object. So every contribution can be used, and a node
    that signs nonsense holds up nobody: it gave no answer, or no verdict. A text with half a surrogate pair, which JSON can
    write (``"\\ud800"``) but UTF-8 can't, counts as not given too: in the state, it stopped every node (§48).

    Nothing else reads one, in the state machine or outside it: a report that reads an answer otherwise differs from the
    ledger where nothing is wrong (§48.5)."""
    said = _said(text)
    out = {k: v if _is_text(v := said.get(k)) else None for k in ("answer", "error", "own_answer", "served_model")}
    concerns = said.get("concerns")
    return {**out, "verdict": said.get("verdict") if said.get("verdict") in acceptance.VERDICTS else "unclear",
            "concerns": [c for c in concerns if _is_text(c)] if isinstance(concerns, list) else []}


def shown_to_reviewer(data: bytes) -> dict[str, Any]:
    """What a reviewer is shown of a hypothesis: the answer as the ledger has it, and the rationale. Whatever its solver stored,
    there is something to review, and a reviewer doesn't look silent for what another has signed (ADR 0007 §48.5)."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:  # never on the ledger, so there is no answer
        text = ""
    rationale = _said(text).get("rationale")
    return {"answer": read_contribution(text)["answer"], "rationale": rationale if _is_text(rationale) else ""}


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


# \Z, not $: in Python, $ also matches before a final newline (ADR 0007 §42).
_EXPIRY_SUFFIX = re.compile(r"\.r(0|[1-9][0-9]*)\Z")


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
                                register_by: int | None = None, pay_at_most: int | None = None) -> dict[str, Any]:
    """``comparison``: how two answers to the task are compared (``verification.comparison_spec``),
    fixed before any answer exists, so the registry can recompute agreement (ADR 0006).
    ``checks_commitment``: for a task with a real check, the salted hash of its checks (ADR 0007
    §7.1 item 1, :func:`checks_commitment`); required for such a task, and only for one.
    ``register_by``: the last height at which the registration is valid (Amendment 14); by default,
    the one ``workflow_id`` carries (:func:`expiring_workflow_id`).
    ``pay_at_most``: where there is a coin, what the requester pays at most for the workflow, in millionths of one
    (ADR 0019 §3.3; ``StateMachine.work_cost`` says what it costs now)."""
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
    if pay_at_most is not None:
        body["pay_at_most"] = pay_at_most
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


def build_agreement_claim(network_id: str, *, workflow_id: str, requester_key: KeyPair) -> dict[str, Any]:
    """The request of ``assignCorroboration`` (ADR 0005 §6.2 item 2): the requester's claim that the
    answers agree, which asks for a third solver. It shows neither answer."""
    body = {"network_id": network_id, "workflow_id": workflow_id}
    return {**body, "signature": requester_key.sign(network_id, "assignCorroboration", body)}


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
    ``method``, ``detail`` and ``complete``. Refused, and nothing signed, if this process doesn't check with what its release is
    made for (ADR 0016 §15): agreement between checkers counts only if they checked in the same way."""
    environment.check_checker()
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

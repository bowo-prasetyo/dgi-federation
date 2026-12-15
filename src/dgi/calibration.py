"""Hidden calibration sets: committed before they run, revealed after (ADR 0001 §17).

A *supplier* (any party with a key) prepares a set of tasks in private, for example
from a benchmark generator with a seed it does not announce. Before any of them runs,
it records a **commitment** in the ledger: a hash of the set's task hashes and a secret
salt. The tasks are then registered as ordinary workflows, by any requester, mixed
with live work; nothing in the ledger marks them. Once every one of them has run, the
supplier **reveals** the salt and the task hashes. Anyone can then check, from the
ledger alone, that

* the commitment was recorded before any workflow on those tasks was registered, and
  no workflow on them was registered earlier, so the ledger shows they were not seen
  before the commitment;
* the set was not revealed until every one of its tasks had run;
* the revealed set is the committed one.

The registry then labels those workflows with the set, so reports can name the
calibration set that built a node's records (ADR 0001 §14.8.3, item 5).

What it cannot show: that the supplier did not leak the tasks outside the ledger.

**Sealed answers** (ADR 0001 §18). A set can also seal each task's reference answer:
the commitment then covers the full tasks, answers included, and the reveal publishes
them. After the reveal, anyone holding the nodes' answers (the artifacts the ledger's
checkpoints point to) records ``scoreCalibration`` for a workflow on a task without an
objective check. The registry checks each answer against the content hash its node
signed in the ledger, scores it against the sealed reference, and counts the result in
the records, as if the task had had a complete check.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .canonical import hash_value
from .keys import KeyPair
from .tasks import Task

MAX_SET_SIZE = 10_000


def task_hash(task: Task) -> str:
    """The hash a workflow registration records for its task (``registerWorkflow.task_hash``)."""
    return hash_value(task.public_view())


def sealed_task(task: Task) -> dict[str, Any]:
    """What a sealed set reveals for one task: the task as nodes saw it, plus its checks and answer."""
    return {"task_id": task.task_id, "kind": task.kind, "prompt": task.prompt,
            "answer_format": task.answer_format, "verifier": task.verifier, "reference": task.reference}


def commitment(set_id: str, salt: str, task_hashes: Iterable[str],
               sealed_tasks: dict[str, Any] | None = None) -> str:
    value: dict[str, Any] = {"set_id": set_id, "salt": salt, "task_hashes": sorted(task_hashes)}
    if sealed_tasks is not None:  # sets without sealed answers keep the §17 commitment unchanged
        value["sealed_tasks"] = {h: hash_value(t) for h, t in sealed_tasks.items()}
    return hash_value(value)


def build_commit(network_id: str, *, set_id: str, supplier_id: str, key: KeyPair, salt: str,
                 task_hashes: list[str], sealed_tasks: dict[str, Any] | None = None) -> dict[str, Any]:
    body = {"network_id": network_id, "set_id": set_id, "supplier_id": supplier_id,
            "supplier_public_key": key.public, "commitment": commitment(set_id, salt, task_hashes, sealed_tasks),
            "count": len(set(task_hashes))}
    return {"body": body, "signature": key.sign(network_id, "commitCalibration", body)}


def build_reveal(network_id: str, *, set_id: str, supplier_id: str, key: KeyPair, salt: str,
                 task_hashes: list[str], sealed_tasks: dict[str, Any] | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {"network_id": network_id, "set_id": set_id, "supplier_id": supplier_id, "salt": salt,
                            "task_hashes": sorted(set(task_hashes))}
    if sealed_tasks is not None:
        body["sealed_tasks"] = sealed_tasks
    return {"body": body, "signature": key.sign(network_id, "revealCalibration", body)}


def seal(tasks: list[Task], *, set_id: str, supplier_id: str, sealed: bool = False) -> dict[str, Any]:
    """A new secret for a calibration set: what the supplier keeps until it reveals.

    With ``sealed``, the secret also holds every task in full, reference answers included,
    so the reveal can publish them and nodes can be scored on tasks without a check (§18).
    """
    secret: dict[str, Any] = {"set_id": set_id, "supplier_id": supplier_id, "salt": secrets.token_hex(32),
                              "task_hashes": sorted({task_hash(t) for t in tasks})}
    if sealed:
        secret["sealed_tasks"] = {task_hash(t): sealed_task(t) for t in tasks}
    return secret


def score_answer(task: Task, answer: Any) -> bool | None:
    """Is a node's answer right against the sealed reference? None when it cannot be told.

    No answer (the node's provider failed) is not scored: it says nothing about what the
    model knows. An answer is right when it matches any accepted reference answer, wrong
    when it is told apart from all of them, and unscored otherwise.
    """
    from .verification import answers_equivalent

    if not isinstance(answer, str):
        return None
    ref = task.reference
    accepted = ref.get("accepted_answers") or [ref.get("answer")]
    results = [answers_equivalent(task, answer, a) for a in accepted if isinstance(a, str)]
    if any(r is True for r in results):
        return True
    if results and all(r is False for r in results):
        return False
    return None


def build_score(network_id: str, workflow_id: str, inputs: dict[str, Any], store: Any) -> dict[str, Any]:
    """``scoreCalibration`` for one workflow: its two solvers' answers, read from the artifact store.

    ``inputs`` are the workflow's synthesis inputs; each answer is sent exactly as stored,
    so the registry can check it against the content hash in the node's checkpoint.
    """
    return {"network_id": network_id, "workflow_id": workflow_id,
            "contents": {role: store.get(inputs[role]["content_hash"]).decode("utf-8")
                         for role in ("hypothesis", "derivation")}}


def save_secret(secret: dict[str, Any], key: KeyPair, path: Path) -> None:
    """Write the secret and the supplier's key, readable by the owner only. Never publish either."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(secret, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    path.chmod(0o600)
    key.save(path.with_suffix(path.suffix + ".key"))


def load_secret(path: Path) -> tuple[dict[str, Any], KeyPair]:
    return json.loads(path.read_text(encoding="utf-8")), KeyPair.load(path.with_suffix(path.suffix + ".key"))

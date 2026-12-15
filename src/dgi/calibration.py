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


def commitment(set_id: str, salt: str, task_hashes: Iterable[str]) -> str:
    return hash_value({"set_id": set_id, "salt": salt, "task_hashes": sorted(task_hashes)})


def build_commit(network_id: str, *, set_id: str, supplier_id: str, key: KeyPair, salt: str,
                 task_hashes: list[str]) -> dict[str, Any]:
    body = {"network_id": network_id, "set_id": set_id, "supplier_id": supplier_id,
            "supplier_public_key": key.public, "commitment": commitment(set_id, salt, task_hashes),
            "count": len(set(task_hashes))}
    return {"body": body, "signature": key.sign(network_id, "commitCalibration", body)}


def build_reveal(network_id: str, *, set_id: str, supplier_id: str, key: KeyPair, salt: str,
                 task_hashes: list[str]) -> dict[str, Any]:
    body = {"network_id": network_id, "set_id": set_id, "supplier_id": supplier_id, "salt": salt,
            "task_hashes": sorted(set(task_hashes))}
    return {"body": body, "signature": key.sign(network_id, "revealCalibration", body)}


def seal(tasks: list[Task], *, set_id: str, supplier_id: str) -> dict[str, Any]:
    """A new secret for a calibration set: what the supplier keeps until it reveals."""
    return {"set_id": set_id, "supplier_id": supplier_id, "salt": secrets.token_hex(32),
            "task_hashes": sorted({task_hash(t) for t in tasks})}


def save_secret(secret: dict[str, Any], key: KeyPair, path: Path) -> None:
    """Write the secret and the supplier's key, readable by the owner only. Never publish either."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(secret, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    path.chmod(0o600)
    key.save(path.with_suffix(path.suffix + ".key"))


def load_secret(path: Path) -> tuple[dict[str, Any], KeyPair]:
    return json.loads(path.read_text(encoding="utf-8")), KeyPair.load(path.with_suffix(path.suffix + ".key"))

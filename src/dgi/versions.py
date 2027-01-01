"""The versions of the rules that this release of the software knows (ADR 0016 §3.3, §13).

The version in force is in the state, and a vote changes it. The vote names the hash of a release's source, so a node runs
a block only if it is that release, or one that names it in :data:`KNOWN`: :func:`unfit` says why it can't, and
:class:`dgi.orderer.Application` asks before every block.

**To add a version:** add its number to :data:`KNOWN` with no hash (a release can't hold its own), and let every rule that
it changes ask the state machine's ``version``. What the versions before it do must stay as it is, so that their blocks
can still be replayed.

**A later release** (a correction, or the next version) adds the hash that was voted on, or that a signed genesis names,
to that version's entry. It then
says that it gives the same results under that version. Nothing checks this but its tests.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from . import environment
from .canonical import hash_value

# Each version that this release knows, with the source hashes of the releases voted for it that this one stands in for.
KNOWN: dict[int, tuple[str, ...]] = {1: ()}
# The version of every genesis that nobody signs; one that is signed names its own (ADR 0017 §3.2, ADR 0020 §3.3). Its release and environment are the genesis's own.
FIRST: dict[str, Any] = {"number": 1, "source_hash": None, "environment": None}
EXIT_UNKNOWN = 3  # a process that stopped for another release or environment


class UnknownVersion(RuntimeError):
    """The next block needs another release of the software, or another environment. The node stops before it."""


def source_hash() -> str:
    """The hash of this release's source: of every ``.py`` and ``.json`` file of the package, by its path."""
    root = Path(__file__).resolve().parent
    files = [p for p in sorted(root.rglob("*")) if p.suffix in (".py", ".json") and p.is_file()]
    return hash_value({p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files})


# This release's own hash, taken once: files changed under a running process don't change what it runs.
RUNNING = source_hash()


def is_version(value: Any, least: int = 2) -> bool:
    """A version as a proposal names it: its number, the hash of the release's source, and the environment it needs. The
    genesis of a branch names one in the same way, which may be the first (ADR 0017 §3.2 item 8)."""
    from .consensus import is_hash

    if not isinstance(value, dict) or set(value) != set(FIRST):
        return False
    number = value["number"]
    return (isinstance(number, int) and not isinstance(number, bool) and number >= least and is_hash(value["source_hash"])
            and environment.is_environment(value["environment"]))


def unfit(version: dict[str, Any], height: int, named: dict[str, Any] | None = None) -> str | None:
    """Why this process can't run the block at ``height`` under ``version``, or None. ``named``: the genesis's
    environment, where the process has to keep to one."""
    number, voted = version["number"], version["source_hash"]
    known = number in KNOWN
    if not known or voted not in (None, RUNNING, *KNOWN[number]):
        why = (f"this release calls itself version {number} too, but its source hash is {RUNNING}, and it doesn't name the "
               "release voted on" if known else f"this release knows {', '.join(map(str, KNOWN))}")
        return (f"block {height} is the first that this node can't judge: it is under version {number} of the rules, and "
                f"{why} (ADR 0016 §3.3 item 20). Install the release with source hash {voted}, or a later one that names "
                f"it, with {environment.describe(version['environment'])}, and start this node again: it keeps its ledger")
    if named is None:
        return None
    try:
        environment.check(version["environment"] or named)
    except environment.EnvironmentMismatch as e:
        if version["environment"] is None:
            return str(e)
        return (f"block {height} is under version {version['number']} of the rules, which needs another environment "
                f"(ADR 0016 §3.3 item 18): {'; '.join(environment.differences(version['environment']))}. Start this node "
                "again in it: it keeps its ledger")
    return None

"""The versions of the rules that this release of the software knows (ADR 0016 §3.3).

The version in force is in the state, and a vote changes it. A node runs a block only if its release knows the version of
that block: :func:`unfit` says why it can't, and :class:`dgi.orderer.Application` asks before every block.

**To add a version:** append its number to :data:`KNOWN`, and let every rule that it changes ask the state machine's
``version``. What the versions before it do must stay as it is, so that their blocks can still be replayed.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from . import environment
from .canonical import hash_value

KNOWN: tuple[int, ...] = (1,)
# The version of every genesis. Its release and environment are the genesis's own.
FIRST: dict[str, Any] = {"number": 1, "source_hash": None, "environment": None}
EXIT_UNKNOWN = 3  # a process that stopped for another release or environment


class UnknownVersion(RuntimeError):
    """The next block needs another release of the software, or another environment. The node stops before it."""


def source_hash() -> str:
    """The hash of this release's source: of every ``.py`` and ``.json`` file of the package, by its path."""
    root = Path(__file__).resolve().parent
    files = [p for p in sorted(root.rglob("*")) if p.suffix in (".py", ".json") and p.is_file()]
    return hash_value({p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files})


def is_version(value: Any) -> bool:
    """A version as a proposal names it: its number, the hash of the release's source, and the environment it needs."""
    from .consensus import is_hash

    if not isinstance(value, dict) or set(value) != set(FIRST):
        return False
    number, env = value["number"], value["environment"]
    return (isinstance(number, int) and not isinstance(number, bool) and number > 1 and is_hash(value["source_hash"])
            and isinstance(env, dict) and set(env) == set(environment.KEYS)
            and all(isinstance(v, str) and 0 < len(v) <= 64 for v in env.values())
            and env["pythonhashseed"] == environment.HASH_SEED)


def unfit(version: dict[str, Any], height: int, named: dict[str, str] | None = None) -> str | None:
    """Why this process can't run the block at ``height`` under ``version``, or None. ``named``: the genesis's
    environment, where the process has to keep to one."""
    if version["number"] not in KNOWN:
        env = version["environment"]
        return (f"block {height} is the first that this node can't judge: it is under version {version['number']} of the "
                f"rules, and this release knows {', '.join(map(str, KNOWN))} (ADR 0016 §3.3 item 20). Install the release "
                f"with source hash {version['source_hash']}, or a later one that knows this version, with "
                f"{', '.join(f'{k} {env[k]}' for k in sorted(env))}, and start this node again: it keeps its ledger")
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

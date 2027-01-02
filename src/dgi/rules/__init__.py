"""What the state machine's rules share (ADR 0007 §3): the errors that refuse an operation, the
operation id, the operations that may carry only their request, the identifier rule, and the protocol
constants used by more than one set of rules. Moved here from :mod:`dgi.registry`, which re-exports
them."""

from __future__ import annotations

import re
from typing import Any

from ..canonical import canonical_bytes, hash_value

GRANT_TTL = 10_000  # ledger heights a role grant stays valid (protocol-defined expiry, ADR 0001 §5)
MAX_SEED_DELAY = 16
# Settlement (ADR 0007 §7.4, §11.5.2, §11.6 item 8). A check the bounded comparison does not settle
# is settled by checker attestations: at least this many operators agreeing, who outnumber the
# operators behind any other outcome. A workflow's requirements may ask for more.
MIN_ATTESTATIONS = 2


class RegistryError(ValueError):
    """An operation was rejected. The registry state is unchanged."""


class CapError(RegistryError):
    """A draw refused at the open-role cap (§10.6.3 item 11): rejected with ``CODE_AT_CAP``. The
    same request may be submitted again once a role closes (§11.2 item 4)."""


class Unforeseen(RegistryError):
    """A rule met something in a payload that it did not expect, and failed on it (ADR 0007 §47). The operation is refused,
    since validating it changed nothing. It is still a fault in the rule: the tests let none pass."""


# What a rule can raise on a payload of an unexpected shape, and every validator alike. Not an error of the machine it runs on
# (memory, recursion), nor a RuntimeError, by which the rules say that the state itself is wrong: those stop the node.
UNFORESEEN = (TypeError, ValueError, LookupError, AttributeError, ArithmeticError)


# Operations that may carry only their request (§11.2), and the fields of the request.
REQUEST_FIELDS = {
    "roleAssignment": {"network_id", "workflow_id"},
    "recordWithdrawal": {"body", "signature"},
    "assignCorroboration": {"network_id", "workflow_id", "signature"},
}


def operation_id(operation: Any, payload: Any) -> str:
    return hash_value({"operation": operation, "payload": payload})


# \Z, not $: in Python, $ also matches before a final newline (ADR 0007 §42).
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")
_SHA256 = re.compile(r"^sha256:[0-9a-f]{64}\Z")

# What a registration and a synthesis may say at most in the texts that no rule reads (ADR 0007 §48).
MAX_WORKFLOW_TYPE = 128  # characters
MAX_ENVIRONMENT_BYTES = 4_096  # of a checker's environment in canonical JSON


def check_environment(env: Any, who: str) -> None:
    """A checker's environment names its software and dependencies, and is no place to keep other things."""
    if not isinstance(env, dict) or not {"software_hash", "dependencies"} <= set(env):
        raise RegistryError(f"{who} names its environment (software_hash, dependencies)")
    if len(canonical_bytes(env)) > MAX_ENVIRONMENT_BYTES:
        raise RegistryError(f"a checker's environment is longer than {MAX_ENVIRONMENT_BYTES} bytes (ADR 0007 §48)")

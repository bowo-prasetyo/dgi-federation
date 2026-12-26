"""What gateways enforce, and how much of it each may allow (ADR 0010 §3 items 2, 5 and 6).

The actions and their consistency classes are the protocol's: neither a gateway nor a caller chooses
them. A :class:`GatewayPolicy` adds what may differ between networks: the gateways, in order, each
action's limit per grant, and three windows. Its hash is in every gateway's log.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..canonical import hash_value
from ..keys import decode_public_key
from ..rules import _IDENTIFIER
from ..selection import CORROBORATION

STRICT, BOUNDED, BEST_EFFORT = "strict", "bounded", "best_effort"
CALL_MODEL, READ_ARTIFACT, WRITE_ARTIFACT = "call_model", "read_artifact", "write_artifact"


@dataclass(frozen=True)
class Action:
    consistency_class: str
    roles: tuple[str, ...]  # the roles whose grant allows it


_EVERY_ROLE = ("hypothesis", "derivation", "review", CORROBORATION)
ACTIONS = {
    CALL_MODEL: Action(BOUNDED, _EVERY_ROLE),
    READ_ARTIFACT: Action(STRICT, ("review",)),
    WRITE_ARTIFACT: Action(BOUNDED, _EVERY_ROLE),
}
# Whose recorded contribution a role may read, in its own workflow. The derivation and the third solver
# are blind (ADR 0001, ADR 0005).
READABLE = {"review": ("hypothesis",)}
DEFAULT_LIMITS = {CALL_MODEL: 4, READ_ARTIFACT: 16, WRITE_ARTIFACT: 4}


class PolicyError(ValueError):
    pass


def _positive(name: str, value: Any) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise PolicyError(f"{name} must be a positive integer")


@dataclass(frozen=True)
class GatewayPolicy:
    network_id: str
    gateways: tuple[tuple[str, str], ...]  # (gateway_id, public key), in the order that fixes the shares
    limits: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_LIMITS))  # action -> uses per grant
    strict_max_age_ms: int = 10_000  # a strict action needs a view no older than this
    request_window: int = 1_000  # a request is void at most this many heights ahead
    notice_ttl: int = 1_000  # an operator's notice the ledger never records lapses after this many heights

    def __post_init__(self) -> None:
        if not isinstance(self.network_id, str) or not self.network_id:
            raise PolicyError("the policy names its network")
        ids, keys = [g for g, _ in self.gateways], [k for _, k in self.gateways]
        if not ids or len(set(ids)) != len(ids) or len(set(keys)) != len(keys):
            raise PolicyError("the policy names at least one gateway, each once, each with its own key")
        if not all(isinstance(g, str) and _IDENTIFIER.match(g) for g in ids):
            raise PolicyError("a gateway id is an identifier")
        for key in keys:
            decode_public_key(key)
        if set(self.limits) != set(ACTIONS):
            raise PolicyError(f"the policy sets a limit for each of {sorted(ACTIONS)}")
        for action, limit in self.limits.items():
            _positive(f"the limit of {action}", limit)
        for name in ("strict_max_age_ms", "request_window", "notice_ttl"):
            _positive(name, getattr(self, name))

    def key(self, gateway_id: str) -> str:
        found = dict(self.gateways).get(gateway_id)
        if found is None:
            raise PolicyError(f"the policy names no gateway {gateway_id}")
        return found

    def share(self, gateway_id: str, action: str) -> int:
        """How many uses of ``action`` per grant this gateway may allow. The shares of all gateways add
        up to the limit, so it holds with no coordination between them (§3 item 6)."""
        index, n = [g for g, _ in self.gateways].index(gateway_id), len(self.gateways)
        return self.limits[action] // n + (index < self.limits[action] % n)

    def to_dict(self) -> dict[str, Any]:
        return {"network_id": self.network_id, "gateways": [list(g) for g in self.gateways],
                "limits": dict(self.limits), "strict_max_age_ms": self.strict_max_age_ms,
                "request_window": self.request_window, "notice_ttl": self.notice_ttl,
                # The protocol's part, so that the hash also names the rules the gateway ran.
                "actions": {a: {"class": x.consistency_class, "roles": list(x.roles)} for a, x in ACTIONS.items()},
                "readable": {r: list(w) for r, w in READABLE.items()}}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> GatewayPolicy:
        policy = cls(d["network_id"], tuple((g, k) for g, k in d["gateways"]), dict(d["limits"]),
                     d["strict_max_age_ms"], d["request_window"], d["notice_ttl"])
        if policy.to_dict() != d:
            raise PolicyError("the policy was written under other actions or classes")
        return policy

    @property
    def hash(self) -> str:
        return hash_value(self.to_dict())

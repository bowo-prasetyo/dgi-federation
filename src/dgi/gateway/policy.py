"""What gateways enforce, and how much of it each may allow (ADR 0010 §3 items 2, 5 and 6).

The actions and their consistency classes are the protocol's: neither a gateway nor a caller chooses
them. A :class:`GatewayPolicy` adds what may differ between networks: the gateways, in order, each
action's limit per grant, and three windows. It is a document its users agree on, or a numbered policy the
validators approved on the ledger (ADR 0011). Every decision names its hash.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ..canonical import hash_value
from ..gateways import (
    current_version,
    gateway_of,
    ledger_policy_hash,
    policy_of,
    policy_version_at,
)
from ..keys import decode_public_key
from ..rules import _IDENTIFIER
from ..selection import CORROBORATION

if TYPE_CHECKING:  # pragma: no cover
    from ..registry import StateMachine

STRICT, BOUNDED, BEST_EFFORT = "strict", "bounded", "best_effort"
CALL_MODEL, READ_ARTIFACT, WRITE_ARTIFACT = "call_model", "read_artifact", "write_artifact"
COLLECT_ARTIFACT = "collect_artifact"


@dataclass(frozen=True)
class Action:
    consistency_class: str
    roles: tuple[str, ...]  # the roles whose grant allows it


_EVERY_ROLE = ("hypothesis", "derivation", "review", CORROBORATION)
ACTIONS = {
    CALL_MODEL: Action(BOUNDED, _EVERY_ROLE),
    READ_ARTIFACT: Action(STRICT, ("review",)),
    WRITE_ARTIFACT: Action(BOUNDED, _EVERY_ROLE),
    # The requester's, not a node's: what its own workflow's roles contributed. The grant it names is the one
    # the artifact was written under (ADR 0011 §3.2 item 12).
    COLLECT_ARTIFACT: Action(STRICT, _EVERY_ROLE),
}
# Whose recorded contribution a role may read, in its own workflow. The derivation and the third solver
# are blind (ADR 0001, ADR 0005).
READABLE = {"review": ("hypothesis",)}
DEFAULT_LIMITS = {CALL_MODEL: 4, READ_ARTIFACT: 16, WRITE_ARTIFACT: 4, COLLECT_ARTIFACT: 4}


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
    ledger_hash: str | None = None  # a policy of the ledger (ADR 0011): the hash decisions name it by
    listed: tuple[dict[str, Any], ...] = ()  # a policy of the ledger: each gateway as listed, with its address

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

    @classmethod
    def of_ledger(cls, network_id: str, version: int, policy: dict[str, Any]) -> GatewayPolicy:
        """A policy the validators approved, as a gateway enforces it."""
        return cls(network_id, tuple((g["gateway_id"], g["public_key"]) for g in policy["gateways"]),
                   {a: policy["limits"][a] for a in ACTIONS}, policy["strict_max_age_ms"], policy["request_window"],
                   policy["notice_ttl"], ledger_policy_hash(network_id, version, policy), tuple(policy["gateways"]))

    def lists(self, gateway_id: str) -> bool:
        return any(g == gateway_id for g, _ in self.gateways)

    @property
    def hash(self) -> str:
        return self.ledger_hash or hash_value(self.to_dict())


# Why a gateway may not serve a request, whatever the node's grant says (ADR 0011 §3.1).
STOPPED, UNLISTED, NO_POLICY = "gateway_stopped", "gateway_not_in_policy", "no_policy"
ON_THE_LEDGER = "policy_on_the_ledger"


class Policies:
    """Which policy governs what. A local document governs everything (ADR 0010), on a network whose ledger
    has no policy. Without one, the ledger's do: each grant keeps the policy it was issued under (ADR 0011)."""

    def __init__(self, network_id: str, document: GatewayPolicy | None = None) -> None:
        self.network_id, self.document = network_id, document
        self._of_version: dict[int, GatewayPolicy] = {}  # a version never changes once approved

    @property
    def on_ledger(self) -> bool:
        return self.document is None

    def _version(self, machine: StateMachine, version: int | None) -> GatewayPolicy | None:
        if not version:
            return None
        if version not in self._of_version:
            self._of_version[version] = GatewayPolicy.of_ledger(self.network_id, version,
                                                                policy_of(machine.state, version))
        return self._of_version[version]

    def others(self, machine: StateMachine, gateway_id: str) -> dict[str, dict[str, Any]]:
        """The other gateways of the ledger's policies still in the state, that have not been stopped, each as
        last listed."""
        state = machine.state
        return {g["gateway_id"]: g for v in sorted(state.gateway_policies) for g in policy_of(state, v)["gateways"]
                if g["gateway_id"] != gateway_id and gateway_of(state, g["gateway_id"])["stopped_at"] is None}

    def current(self, machine: StateMachine) -> GatewayPolicy | None:
        """The policy new grants come under: for what is about no grant, such as notices."""
        return self.document or self._version(machine, current_version(machine.state))

    def governing(self, machine: StateMachine, body: dict[str, Any]) -> GatewayPolicy | None:
        """The policy a request is judged by: its grant's, or for a read, that of the grant the artifact was
        written under, whose gateways hold it (§3.1 item 2). None: no such grant or artifact is known here,
        or the grant was issued before the first policy."""
        if self.document is not None:
            return self.document
        wf = machine.state.workflows.get(body["workflow_id"])
        if wf is None:
            return None
        ids: Iterable[Any] = [body["grant_id"]]
        if body["action"] == READ_ARTIFACT:
            reader = wf.grants.get(body["grant_id"])
            role = reader["capability"]["scope"]["role"] if reader is not None else None
            ids = [written_under(wf, r) for r in READABLE.get(role, ())]
        for gid in ids:
            grant = wf.grants.get(gid)
            if grant is not None:
                return self._version(machine, policy_version_at(machine.state, grant["constraints"]["valid_from"]))
        return None

    def not_serving(self, machine: StateMachine, gateway_id: str, policy: GatewayPolicy | None) -> str | None:
        """Why the gateway may allow nothing under ``policy``, in the ledger's state as it is, or None."""
        if self.document is not None:
            return ON_THE_LEDGER if machine.state.gateway_policies else None
        record = gateway_of(machine.state, gateway_id)
        if record is not None and record["stopped_at"] is not None:
            return STOPPED
        if policy is None:
            return NO_POLICY
        return None if policy.lists(gateway_id) else UNLISTED


def written_under(wf: Any, role: str) -> str | None:
    """The grant under which ``role`` made its contribution to the workflow, once recorded."""
    holder = wf.holder(role)
    if role not in wf.contributed or holder is None:
        return None
    return next((gid for gid, g in wf.grants.items() if wf.grant_status[gid] == "used"
                 and g["capability"]["scope"]["role"] == role and g["subject"]["node_id"] == holder["node_id"]), None)

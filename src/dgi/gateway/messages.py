"""Messages left at a gateway (ADR 0012 §3.3): a requester's request to the node that holds a role grant, and
that node's reply. So a node needs no address: it collects what is meant for it.

:func:`check_message` says whether the ledger knows of such a message. The gateway asks it before it holds one,
and the recipient asks it again on its own replica, since a gateway is not trusted with what a message says.
:class:`Box` holds at most one of each for a grant, in memory: messages are best effort and are not logged.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, NamedTuple

from .. import schemas
from ..canonical import canonical_bytes, hash_value, parse_json
from ..keys import KeyPair, verify
from ..selection import CORROBORATION
from ..transport import MESSAGE_PURPOSE
from .authority import (
    GRANT_OVER,
    NOT_RECORDED,
    NOT_THE_SUBJECT,
    UNKNOWN_GRANT,
    WRONG_RESOURCE,
    contribution,
)

if TYPE_CHECKING:  # pragma: no cover
    from ..registry import StateMachine

COLLECT_PURPOSE = "gatewayCollect"
REQUEST, REPLY = "request", "reply"  # which of a grant's two messages
# What the holder of each role is asked for: the kind of request, its sequence, the type of artifact it gives.
WORK = {"hypothesis": ("solve", 1, "hypothesis"), "derivation": ("solve", 2, "independent_derivation"),
        "review": ("review", 3, None), CORROBORATION: ("solve", 4, "corroboration")}
MAX_MESSAGE = 256 * 1024  # bytes, as sent
MAX_FROM_ONE = 8 * 1024 * 1024  # held for one sender, over all its grants
MAX_HELD = 256 * 1024 * 1024  # held in all
# Why a message is not taken, besides what the ledger says of its grant.
MALFORMED, MISADDRESSED, UNAUTHENTICATED = "malformed", "misaddressed", "unauthenticated"
ANOTHER_HELD, FULL, NO_MESSAGE = "another_held", "full", "no_message"


class MessageRefused(Exception):
    pass


class Slot(NamedTuple):
    """Where a message belongs."""

    grant_id: str
    which: str  # REQUEST or REPLY


def encode(envelope: dict[str, Any]) -> bytes:
    raw = canonical_bytes(envelope)
    if len(raw) > MAX_MESSAGE:
        raise ValueError(f"a message is at most {MAX_MESSAGE} bytes, and this one has {len(raw)}")
    return raw


def decode(raw: bytes) -> dict[str, Any]:
    """What a stranger, or a gateway, gives as a message. Raises :class:`MessageRefused`."""
    if len(raw) > MAX_MESSAGE:
        raise MessageRefused(MALFORMED)
    try:
        envelope = parse_json(raw.decode("utf-8"))
        schemas.validate("node_message", envelope)
        canonical_bytes(envelope)
    except (ValueError, RecursionError) as e:  # SchemaError and UnicodeError among them
        raise MessageRefused(MALFORMED) from e
    return envelope


def _grant(machine: StateMachine, workflow_id: str, grant_id: str) -> tuple[Any, dict[str, Any]]:
    wf = machine.state.workflows.get(workflow_id)
    grant = wf.grants.get(grant_id) if wf is not None else None
    if grant is None:
        raise MessageRefused(UNKNOWN_GRANT)
    return wf, grant


def held_for(machine: StateMachine, slot: Slot, workflow_id: str, height: int) -> bool:
    """Whether the ledger, at ``height``, still has a use for a grant's message. A request is of use until the
    grant is used or over. A reply is of use until the workflow ends, since its requester needs it for the next
    role (ADR 0012 §12)."""
    wf = machine.state.workflows.get(workflow_id)
    status = None if wf is None or wf.ended_at is not None else wf.grant_status.get(slot.grant_id)
    if status == "used":
        return slot.which == REPLY
    if status != "active":
        return False
    grant = wf.grants[slot.grant_id]
    last = machine.role_deadline(wf, grant["capability"]["scope"]["role"], grant["subject"]["node_id"])
    return last is not None and height + 1 <= min(last, grant["constraints"]["expires_at"])


def check_message(machine: StateMachine, envelope: dict[str, Any]) -> Slot:
    """Where a decoded message belongs, by the ledger as ``machine`` has it: between the requester of a workflow
    and the node one of its grants names, for the work that grant is for. Raises :class:`MessageRefused`."""
    body = envelope["body"]
    payload, reply = body["payload"], body["kind"].endswith(".reply")
    if body["network_id"] != machine.network_id:
        raise MessageRefused(MISADDRESSED)
    wf, grant = _grant(machine, payload["workflow_id"], payload["grant_id"])
    node_id, requester_id = grant["subject"]["node_id"], wf.body["requester_id"]
    if (body["sender"], body["recipient"]) != ((node_id, requester_id) if reply else (requester_id, node_id)):
        raise MessageRefused(NOT_THE_SUBJECT)
    key = machine.state.nodes[node_id].public_key if reply else machine.state.requesters.get(requester_id)
    if key is None or not verify(key, machine.network_id, MESSAGE_PURPOSE, body, envelope["signature"]):
        raise MessageRefused(UNAUTHENTICATED)
    slot = Slot(payload["grant_id"], REPLY if reply else REQUEST)
    if not held_for(machine, slot, wf.workflow_id, machine.state.height):
        raise MessageRefused(GRANT_OVER)
    role = grant["capability"]["scope"]["role"]
    kind, sequence, artifact_type = WORK[role]
    if body["kind"].removesuffix(".reply") != kind:
        raise MessageRefused(WRONG_RESOURCE)
    if not reply:
        _check_request(machine, wf, payload, role, sequence, artifact_type)
    return slot


def _check_request(machine: StateMachine, wf: Any, payload: dict[str, Any], role: str, sequence: int,
                   artifact_type: str | None) -> None:
    """The request says what the ledger does, so a node can do the work it asks for and have it recorded."""
    if (payload["role"], payload["sequence"], payload.get("artifact_type")) != (role, sequence, artifact_type) \
            or payload["task_id"] != payload["task"]["task_id"] or hash_value(payload["task"]) != wf.body["task_hash"]:
        raise MessageRefused(WRONG_RESOURCE)
    if role != "review":
        if "artifact" in payload or "parent" in payload:
            raise MessageRefused(WRONG_RESOURCE)
        return
    digest = contribution(machine, wf, "hypothesis")
    if digest is None:
        raise MessageRefused(NOT_RECORDED)
    artifact, holder = payload.get("artifact"), wf.holder("hypothesis")["node_id"]
    cp_id = machine.state.checkpoints_by_workflow[wf.workflow_id][f"hypothesis/{holder}"]
    if artifact is None or (artifact["signer"], artifact["body"].get("content_hash"), payload.get("parent")) \
            != (holder, digest, cp_id):
        raise MessageRefused(WRONG_RESOURCE)


# -- collecting ------------------------------------------------------------------------------------------------

def build_collection(network_id: str, *, gateway_id: str, caller_id: str, key: KeyPair, which: str, workflow_id: str,
                     grant_id: str, valid_until: int) -> dict[str, Any]:
    body = {"network_id": network_id, "gateway_id": gateway_id, "caller_id": caller_id, "message": which,
            "workflow_id": workflow_id, "grant_id": grant_id, "valid_until": valid_until}
    return {"body": body, "signature": key.sign(network_id, COLLECT_PURPOSE, body)}


def check_collection(machine: StateMachine, request: dict[str, Any]) -> Slot:
    """Whose message a well-formed request asks for: its recipient's alone."""
    body = request["body"]
    wf, grant = _grant(machine, body["workflow_id"], body["grant_id"])
    node_id, requester_id = grant["subject"]["node_id"], wf.body["requester_id"]
    asks = body["message"] == REQUEST
    if body["caller_id"] != (node_id if asks else requester_id):
        raise MessageRefused(NOT_THE_SUBJECT)
    key = machine.state.nodes[node_id].public_key if asks else machine.state.requesters.get(requester_id)
    if key is None or not verify(key, machine.network_id, COLLECT_PURPOSE, body, request["signature"]):
        raise MessageRefused(UNAUTHENTICATED)
    return Slot(body["grant_id"], body["message"])


# -- holding -----------------------------------------------------------------------------------------------------

class Box:
    """The messages a gateway holds. The first message for a slot stays: its sender has no use for another, and
    whoever saw an older one can't put it back in its place."""

    def __init__(self) -> None:
        self._held: dict[Slot, tuple[bytes, str, str, str]] = {}  # slot -> (message, its id, workflow, sender)
        self._from: Counter[str] = Counter()  # sender -> bytes held
        self.size = 0

    def __len__(self) -> int:
        return len(self._held)

    def put(self, slot: Slot, envelope: dict[str, Any], raw: bytes) -> bool:
        """Hold a checked message; False if it is held already. Raises :class:`MessageRefused`."""
        body, held = envelope["body"], self._held.get(slot)
        if held is not None:
            if held[1] == body["msg_id"]:
                return False
            raise MessageRefused(ANOTHER_HELD)
        sender = f"{slot.which}/{body['sender']}"  # a node and a requester may share an id
        if self._from[sender] + len(raw) > MAX_FROM_ONE or self.size + len(raw) > MAX_HELD:
            raise MessageRefused(FULL)
        self._held[slot] = (raw, body["msg_id"], body["payload"]["workflow_id"], sender)
        self._from[sender] += len(raw)
        self.size += len(raw)
        return True

    def get(self, slot: Slot) -> bytes | None:
        held = self._held.get(slot)
        return None if held is None else held[0]

    def drop_unless(self, keep: Callable[[Slot, str], bool]) -> None:
        for slot, (raw, _, workflow_id, sender) in list(self._held.items()):
            if not keep(slot, workflow_id):
                del self._held[slot]
                self.size -= len(raw)
                self._from[sender] -= len(raw)
                if not self._from[sender]:
                    del self._from[sender]

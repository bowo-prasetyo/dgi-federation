"""Node-to-node messaging.

Phase 1 uses an in-process bus so the workflow is reproducible and testable.
The envelope format and checks are the ones a network transport will keep:
every message is signed by the sender's key, the sender must be an Active
registered node or a workflow requester known to the ledger (ADR 0001), and each message id is accepted once (spec §6.1, §8.10).
Routine messages are never written to the registry (spec §6.1).
"""

from __future__ import annotations

import secrets
from typing import TYPE_CHECKING, Any, Callable

from .keys import KeyPair, verify
from .local_registry import LocalRegistry

if TYPE_CHECKING:  # pragma: no cover
    from .gateway import Gateway

MESSAGE_PURPOSE = "message"

Handler = Callable[[dict[str, Any]], dict[str, Any]]


class TransportError(Exception):
    pass


class LocalBus:
    def __init__(self, registry: LocalRegistry, gateway: Gateway | None = None) -> None:
        self.registry = registry
        # With a gateway, it says whose messages are taken: a node it has been told to stop is refused
        # before the ledger records it (ADR 0010 §3 item 7).
        self.senders = registry if gateway is None else gateway
        self._handlers: dict[str, Handler] = {}
        self._seen: set[str] = set()
        self.log: list[dict[str, Any]] = []  # delivered envelopes, for audit/debugging

    def attach(self, node_id: str, handler: Handler) -> None:
        self._handlers[node_id] = handler

    @staticmethod
    def envelope(network_id: str, key: KeyPair, sender: str, recipient: str, kind: str,
                 payload: dict[str, Any], sent_at: int) -> dict[str, Any]:
        body = {
            "kind": kind,
            "msg_id": secrets.token_hex(16),
            "network_id": network_id,
            "payload": payload,
            "recipient": recipient,
            "sender": sender,
            "sent_at": sent_at,
        }
        return {"body": body, "signature": key.sign(network_id, MESSAGE_PURPOSE, body)}

    def _check(self, env: dict[str, Any]) -> dict[str, Any]:
        body = env.get("body", {})
        if body.get("network_id") != self.registry.network_id:
            raise TransportError("message for another network")
        sender = body.get("sender", "")
        key = self.senders.sender_key(sender)
        if key is None:
            raise TransportError(f"sender {sender} is not an Active node or a known requester")
        if not verify(key, self.registry.network_id, MESSAGE_PURPOSE, body, env.get("signature", "")):
            raise TransportError("bad message signature")
        if body["msg_id"] in self._seen:
            raise TransportError("replayed message")
        self._seen.add(body["msg_id"])
        return body

    def request(self, env: dict[str, Any]) -> dict[str, Any]:
        """Deliver a signed request and return the recipient's signed reply envelope."""
        body = self._check(env)
        handler = self._handlers.get(body["recipient"])
        if handler is None:
            raise TransportError(f"no route to {body['recipient']}")
        self.log.append(env)
        reply = handler(body)
        reply_body = self._check(reply)
        if reply_body["recipient"] != body["sender"] or reply_body["sender"] != body["recipient"]:
            raise TransportError("reply routing mismatch")
        self.log.append(reply)
        return reply_body

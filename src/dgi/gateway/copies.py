"""Copies of artifacts, kept and checked by the gateways that signed for them (ADR 0013 §3.2 items 9 and 11).

While a workflow is open, each gateway whose storage receipt for one of its artifacts is on the ledger reads its
own copy again, asks the others that signed to prove that they still hold theirs, and replaces its own from one
of them if it is lost or damaged. Once a workflow has been over for the policy's ``retention``, its artifacts are
deleted. What was found, repaired and deleted goes into the gateway's signed log.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ..artifacts import IntegrityError
from ..canonical import content_hash
from ..gateways import RETENTION, current_policy, gateway_of
from ..keys import KeyPair, verify
from .authority import UNKNOWN_GRANT, WORKFLOW_STOPPED, WRONG_RESOURCE
from .policy import STOPPED

if TYPE_CHECKING:  # pragma: no cover
    from ..registry import StateMachine
    from .core import Gateway

COPY_PURPOSE = "gatewayCopy"
PROVE, COPY = "prove", "copy"
# What a gateway finds of its own copy, and of another's.
HELD, LOST, DAMAGED = "held", "lost", "damaged"
PROVED, REFUSED, WRONG, SILENT = "proved", "refused", "wrong", "silent"
OWN, OTHERS = (HELD, LOST, DAMAGED), (PROVED, REFUSED, WRONG, SILENT)
OVER = "workflow_over"
WINDOW = 50  # heights a request is good for
AT_ONCE = 64  # artifacts checked, or deleted, in one step: each step is one event


class CopyRefused(ValueError):
    """The gateway gives no copy and no proof for this request; the message is the reason."""


def build_copy_request(network_id: str, *, gateway_id: str, asked_by: str, key: KeyPair, action: str, workflow_id: str,
                       grant_id: str, content_hash: str, nonce: str, valid_until: int) -> dict[str, Any]:
    """``gateway_id``: the one asked. ``key``: the log key of ``asked_by``."""
    body = {"network_id": network_id, "gateway_id": gateway_id, "asked_by": asked_by, "action": action,
            "workflow_id": workflow_id, "grant_id": grant_id, "content_hash": content_hash, "nonce": nonce,
            "valid_until": valid_until}
    return {"body": body, "signature": key.sign(network_id, COPY_PURPOSE, body)}


def proof(gateway_id: str, nonce: str, data: bytes) -> str:
    """What only a holder of the content can answer. The gateway's own id is in it, so that nobody can pass the
    question on and give another's answer for its own."""
    return hashlib.sha256(f"{COPY_PURPOSE}|{gateway_id}|{nonce}|".encode() + data).hexdigest()


def stored(machine: StateMachine, wf: Any) -> Iterator[tuple[dict[str, Any], dict[str, str]]]:
    """The workflow's contributions that carry storage receipts, each with those receipts."""
    state = machine.state
    for cp_id in state.checkpoints_by_workflow.get(wf.workflow_id, {}).values():
        cp = state.checkpoints[cp_id]
        if "storage" in cp:
            yield cp, cp["storage"]["receipts"]


def signed_for(machine: StateMachine, gateway_id: str, workflow_id: str, digest: str) -> dict[str, Any] | None:
    """The contribution with this content for which the ledger has the gateway's receipt."""
    wf = machine.state.workflows.get(workflow_id)
    return None if wf is None else next((cp for cp, receipts in stored(machine, wf) if gateway_id in receipts
                                         and cp["artifact"]["content_hash"] == digest), None)


def over(machine: StateMachine, workflow_id: str, height: int) -> bool:
    """May what was written for the workflow be deleted: did it end at least the policy's ``retention`` ago? For a
    height at which the workflow had been registered: one the ledger no longer has it has let go of, which it does no
    sooner than any retention. Under a policy without one, nothing may ever be deleted."""
    policy, wf = current_policy(machine.state), machine.state.workflows.get(workflow_id)
    if policy is None or RETENTION not in policy:
        return False
    return wf is None or wf.ended_at is not None and height >= wf.ended_at + policy[RETENTION]


def check_request(machine: StateMachine, request: dict[str, Any], height: int) -> None:
    """Whether the gateway that asks may have the artifact: the ledger must hold its own receipt for it, in a
    workflow that is open. So nobody reads through this what it was never given. Raises :class:`CopyRefused`."""
    body = request["body"]
    record = gateway_of(machine.state, body["asked_by"])
    if record is None or not verify(record["public_key"], machine.network_id, COPY_PURPOSE, body, request["signature"]):
        raise CopyRefused("unauthenticated")
    if record["stopped_at"] is not None:
        raise CopyRefused(STOPPED)
    if not height <= body["valid_until"] <= height + 2 * WINDOW:
        raise CopyRefused("request_window")
    wf = machine.state.workflows.get(body["workflow_id"])
    if wf is None:
        raise CopyRefused(UNKNOWN_GRANT)
    if wf.stopped is not None:
        raise CopyRefused(WORKFLOW_STOPPED)
    if wf.ended_at is not None:
        raise CopyRefused(OVER)
    cp = signed_for(machine, body["asked_by"], body["workflow_id"], body["content_hash"])
    if cp is None or cp["authorization"]["capability_grant_id"] != body["grant_id"]:
        raise CopyRefused(WRONG_RESOURCE)


@dataclass
class _Copy:
    """One artifact this gateway signed for, while it is looked at."""

    workflow_id: str
    grant_id: str
    digest: str
    others: list[str]  # the other gateways that signed for it and haven't been stopped
    own: str = LOST
    source: str | None = None  # who gave the copy that replaced this gateway's own
    data: bytes | None = None
    found: dict[str, str] = field(default_factory=dict)  # gateway -> what it showed

    def row(self) -> dict[str, Any]:
        return {"workflow_id": self.workflow_id, "grant_id": self.grant_id, "content_hash": self.digest,
                "own": self.own, "repaired_from": self.source, "others": dict(sorted(self.found.items()))}

    @property
    def well(self) -> bool:
        return self.data is not None and all(v == PROVED for v in self.found.values())


class Copies:
    """What one gateway does for the copies it signed for. ``ask``: (gateway as listed, request) -> its answer;
    raises ``OSError`` if it gives none. ``step`` is called again and again, and does something when a height has
    passed and something is due: each copy is looked at twice in the policy's ``anchor_interval``, and sooner again
    after something was wrong."""

    def __init__(self, gateway: Gateway, ask: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]) -> None:
        self.gateway, self.ask = gateway, ask
        self._height = -1  # the last one looked at
        self._due: dict[tuple[str, str], int] = {}  # (workflow, digest) -> the height of its next look
        self._failed: dict[tuple[str, str], int] = {}  # -> looks in a row that found something wrong
        self._pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="dgi-copies")

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    def step(self) -> int:
        """Look at the copies that are due, and delete what is over; how many of both."""
        g = self.gateway
        height = g.settled_height()
        if height is None or height == self._height:
            return 0
        # Before the read: nothing takes the gateway's lock while it holds the ledger's.
        halted = {n["target"][1] for n in g.held_notices() if n["target"][0] == "workflow"}
        copies, listed, interval = g.source.read(lambda m, h, a: self._waiting(m, h, halted))
        if copies:
            self._look(copies, listed)
            g.record_copies([c.row() for c in copies])
        for c in copies:
            slot = (c.workflow_id, c.digest)
            self._failed[slot] = 0 if c.well else self._failed.get(slot, 0) + 1
            pause = max(1, interval // 2)
            self._due[slot] = height + (pause if c.well else min(pause, 2 ** min(self._failed[slot], 30)))
        gone = g.delete_ended(AT_ONCE)
        if len(copies) < AT_ONCE and gone < AT_ONCE:  # else there may be more at this height
            self._height = height
        return len(copies) + gone

    def _waiting(self, machine: StateMachine, height: int, halted: set[str]
                 ) -> tuple[list[_Copy], dict[str, dict[str, Any]], int]:
        """The copies due at this height, the longest due first; the other gateways, as listed; and the policy's
        interval between anchors. ``halted``: the workflows a notice stops here."""
        g, state = self.gateway, machine.state
        policy = current_policy(state)
        record = gateway_of(state, g.gateway_id)
        if policy is None or record is None or record["stopped_at"] is not None:
            return [], {}, 1
        listed = g.policies.others(machine, g.gateway_id)
        due, live = [], set()
        for wf in state.workflows.values():
            if wf.ended_at is not None or wf.stopped is not None or wf.workflow_id in halted:
                continue
            for cp, receipts in stored(machine, wf):
                if g.gateway_id not in receipts:
                    continue
                digest = cp["artifact"]["content_hash"]
                slot = (wf.workflow_id, digest)
                live.add(slot)
                if self._due.get(slot, 0) <= height:
                    due.append((self._due.get(slot, 0), _Copy(
                        wf.workflow_id, cp["authorization"]["capability_grant_id"], digest,
                        [gid for gid in receipts if gid in listed])))
        for table in (self._due, self._failed):
            for slot in [s for s in table if s not in live]:
                del table[slot]
        due.sort(key=lambda x: x[0])
        return [c for _, c in due[:AT_ONCE]], listed, policy["anchor_interval"]

    def _look(self, copies: list[_Copy], listed: dict[str, dict[str, Any]]) -> None:
        store, silent = self.gateway._guarded_store(), set()
        for c in copies:
            try:
                c.data, c.own = store.get(c.digest), HELD
            except (KeyError, FileNotFoundError):
                c.own = LOST
            except (IntegrityError, OSError):
                c.own = DAMAGED
            for gid in c.others if c.data is None else ():
                c.found[gid], data = (SILENT, None) if gid in silent else self._fetch(c, listed[gid])
                if c.found[gid] == SILENT:
                    silent.add(gid)
                if data is not None:
                    try:
                        store.put(data)
                    except OSError:
                        break  # this disk takes nothing: looked at again soon
                    c.data, c.source = data, gid
                    break
        todo: dict[str, list[_Copy]] = {}
        for c in copies:
            for gid in c.others if c.data is not None else ():
                if gid not in c.found:
                    todo.setdefault(gid, []).append(c)
        # Each other gateway in turn with the rest, and one that is silent is asked nothing more in this look.
        for _ in self._pool.map(lambda gid: self._prove(listed[gid], todo[gid], gid in silent), sorted(todo)):
            pass

    def _prove(self, other: dict[str, Any], copies: Iterable[_Copy], silent: bool) -> None:
        for c in copies:
            nonce = secrets.token_hex(32)
            answer = None if silent else self._asked(other, PROVE, c, nonce)
            silent = answer is None
            assert c.data is not None
            c.found[other["gateway_id"]] = SILENT if answer is None else REFUSED if answer.get("outcome") != "allowed" \
                else PROVED if answer.get("proof") == proof(other["gateway_id"], nonce, c.data) else WRONG

    def _fetch(self, c: _Copy, other: dict[str, Any]) -> tuple[str, bytes | None]:
        """Another's copy, and what that showed of it."""
        answer = self._asked(other, COPY, c, secrets.token_hex(32))
        if answer is None:
            return SILENT, None
        if answer.get("outcome") != "allowed":
            return REFUSED, None
        try:
            data = base64.b64decode(answer.get("data"), validate=True)  # type: ignore[arg-type]
        except (ValueError, TypeError):
            return WRONG, None
        return (PROVED, data) if content_hash(data) == c.digest else (WRONG, None)

    def _asked(self, other: dict[str, Any], action: str, c: _Copy, nonce: str) -> dict[str, Any] | None:
        g = self.gateway
        height = g.source.read(lambda m, h, a: h)
        try:
            return self.ask(other, build_copy_request(
                g.network_id, gateway_id=other["gateway_id"], asked_by=g.gateway_id, key=g.key, action=action,
                workflow_id=c.workflow_id, grant_id=c.grant_id, content_hash=c.digest, nonce=nonce,
                valid_until=height + WINDOW))
        except OSError:
            return None

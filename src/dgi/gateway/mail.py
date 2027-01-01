"""Requesters and nodes that reach each other through the gateways (ADR 0012 §3.3).

:class:`Mail` leaves a party's messages at every gateway of a grant's policy and collects its own. One honest
gateway that can be reached is enough. :class:`GatewayBus` is a requester's bus over it, with the ``request`` of
:class:`dgi.transport.LocalBus`. :class:`NodeService` is a node on its own: it looks on the ledger for the grants
it holds, collects each one's request, does the work and records it itself.
"""

from __future__ import annotations

import base64
import sys
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from concurrent.futures import TimeoutError as OutOfTime
from http.client import HTTPException
from typing import Any

from ..artifacts import SignedArtifact, verify_artifact
from ..keys import KeyPair
from ..orderer import SingleValidatorOrderer
from ..registry import RegistryError, build_publish_answer
from ..transport import LocalBus, TransportError
from .authority import MAY_BE_STALE
from .client import GatewayNetwork, NoAnswer, call
from .core import GatewayRefused
from .messages import (
    REPLY,
    REQUEST,
    MessageRefused,
    build_collection,
    check_message,
    decode,
    encode,
)
from .policy import CALL_MODEL, GatewayPolicy
from .server import ACCEPTED, KNOWN

TIMEOUT = 5.0  # seconds one gateway may take
VALID_FOR = 20  # heights a request to collect is good for, or half the policy's window if that is less
LEAVE_AGAIN = 10  # looks after which a gateway that had a message is given it again: it may have started anew
GRACE = 10  # looks the requester waits for a node to record what it sent, or to send what it recorded
OUTAGE = (OSError, HTTPException, RuntimeError)  # no validator took an operation, or none is known to have


def follow(registry: Any) -> bool:
    """Bring a party's ledger up to date; False if the chain can't be reached. On the single-validator orderer
    it always is."""
    orderer = registry.orderer
    if isinstance(orderer, SingleValidatorOrderer):
        return True
    try:
        orderer.follow()
    except OUTAGE + (ValueError,) as e:
        if isinstance(e, RuntimeError) and type(e) is not RuntimeError:
            raise  # the replica and the chain disagree, or the replica has stopped
        return False
    return True


class Mail:
    """One party's messages. ``which``: the message it collects, a grant's request or its reply."""

    def __init__(self, network: GatewayNetwork, registry: Any, caller_id: str, key: KeyPair, which: str, *,
                 timeout: float = TIMEOUT) -> None:
        self.network, self.registry, self.caller_id, self.key, self.which = network, registry, caller_id, key, which
        self.timeout = timeout
        self._pool = ThreadPoolExecutor(max_workers=32, thread_name_prefix="dgi-mail")
        self._busy: dict[tuple[str, str], Future[Any]] = {}  # (gateway, path) -> a call not yet answered

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _policy(self, workflow_id: str, grant_id: str) -> GatewayPolicy | None:
        return self.network.policy(self.registry, {"workflow_id": workflow_id, "grant_id": grant_id,
                                                   "action": CALL_MODEL})

    def gateways(self, workflow_id: str, grant_id: str) -> tuple[dict[str, Any], ...]:
        policy = self._policy(workflow_id, grant_id)
        return () if policy is None else policy.listed

    def _ask(self, listed: list[dict[str, Any]], path: str, body: Callable[[str], dict[str, Any]]
             ) -> Iterator[tuple[str, dict[str, Any]]]:
        """Each gateway's answer, as it comes. One that still owes an answer is not asked again, so a gateway that
        stays silent costs one thread and delays nobody."""
        asked = {}
        for g in listed:
            slot = (g["gateway_id"], path)
            if slot in self._busy and not self._busy[slot].done():
                continue
            self._busy[slot] = self._pool.submit(call, g["address"], g["tls_public_key"], path, body(g["gateway_id"]),
                                                 timeout=self.timeout)
            asked[self._busy[slot]] = g["gateway_id"]
        try:
            for done in as_completed(asked, timeout=self.timeout + 1):
                try:
                    yield asked[done], done.result()
                except NoAnswer:
                    continue
        except OutOfTime:
            return

    def leave(self, envelope: dict[str, Any], but: frozenset[str] | set[str] = frozenset()) -> dict[str, str]:
        """Leave a message at every gateway of its grant not in ``but``: gateway -> "" if it holds it now, or why not."""
        payload, data = envelope["body"]["payload"], base64.b64encode(encode(envelope)).decode()
        listed = [g for g in self.gateways(payload["workflow_id"], payload["grant_id"]) if g["gateway_id"] not in but]
        return {gid: "" if answer.get("outcome") in (ACCEPTED, KNOWN) else str(answer.get("reason"))[:200]
                for gid, answer in self._ask(listed, "/v1/leave", lambda gid: {"data": data})}

    def collect(self, workflow_id: str, grant_id: str) -> dict[str, Any] | None:
        """The message left for this party under the grant, once a gateway gives one that the ledger bears out."""
        policy = self._policy(workflow_id, grant_id)
        if policy is None:
            return None
        # Not the whole window: a gateway may be some heights behind.
        valid_until = self.registry.height + min(VALID_FOR, (policy.request_window + 1) // 2)

        def body(gid: str) -> dict[str, Any]:
            return {"request": build_collection(
                self.registry.network_id, gateway_id=gid, caller_id=self.caller_id, key=self.key, which=self.which,
                workflow_id=workflow_id, grant_id=grant_id, valid_until=valid_until)}

        for _, answer in self._ask(list(policy.listed), "/v1/collect", body):
            if answer.get("outcome") != ACCEPTED:
                continue
            try:
                envelope = decode(base64.b64decode(answer.get("data"), validate=True))
                if tuple(check_message(self.registry.machine, envelope)) == (grant_id, self.which):
                    return envelope
            except (MessageRefused, ValueError, TypeError):
                continue  # not what the ledger bears out: another gateway may have the real one
        return None


class GatewayBus:
    """A requester's bus through the gateways. A request returns once the ledger has the node's contribution, so
    what it returns is what the ledger has. It raises :class:`TransportError` once the node's turn is over on the
    ledger without one, and after ``patience`` seconds, for a chain whose heights don't pass by themselves."""

    def __init__(self, network: GatewayNetwork, registry: Any, requester_id: str, key: KeyPair, *, every: float = 0.5,
                 patience: float | None = None, sleep: Callable[[float], None] = time.sleep) -> None:
        self.registry, self.every, self.patience, self.sleep = registry, every, patience, sleep
        self.mail = Mail(network, registry, requester_id, key, REPLY)

    def request(self, envelope: dict[str, Any]) -> dict[str, Any]:
        payload = envelope["body"]["payload"]
        wid, grant_id, role = payload["workflow_id"], payload["grant_id"], payload["role"]
        if grant_id is None or not self.mail.gateways(wid, grant_id):
            raise TransportError(f"no gateway serves the grant of {envelope['body']['recipient']}: messages travel "
                                 "through the gateways of the grant's policy")
        encode(envelope)  # too long a task is the requester's own error, and no gateway's
        left: set[str] = set()
        reply: dict[str, Any] | None = None
        looks, since, waited = 0, 0, 0.0
        while True:
            follow(self.registry)
            wf = self.registry.workflow(wid)
            status = wf.grant_status[grant_id]
            if status == "active":
                if looks % LEAVE_AGAIN == 0:
                    left = set()
                left |= {g for g, why in self.mail.leave(envelope, left).items() if not why}
            if reply is None:
                found = self.mail.collect(wid, grant_id)
                reply = None if found is None else found["body"]["payload"]
            if status == "used":
                contributed = self._contributed(wf, role)
                same = reply is not None and self._is_of(reply, contributed)
                if same or since >= GRACE:
                    return self._as_recorded(contributed, reply["artifact"] if same else None)
                reply, since = None, since + 1  # another gateway may have the one that was recorded
            elif self._over(wf, role, envelope["body"]["recipient"], grant_id):
                raise TransportError(f"{envelope['body']['recipient']} gave nothing for {role} of {wid} in its turn")
            elif reply is not None:
                since += 1
                if since >= GRACE:  # the node could not: its work is as good from anyone
                    since = 0
                    self._record(reply)
            if self.patience is not None and waited >= self.patience:
                raise TransportError(f"nothing from {envelope['body']['recipient']} in {self.patience:g} s")
            looks, waited = looks + 1, waited + self.every
            self.sleep(self.every)

    def _is_of(self, reply: dict[str, Any], checkpoint: dict[str, Any]) -> bool:
        """Is the artifact in the reply the one recorded, and signed by its author?"""
        if "artifact" not in reply or reply["artifact"]["body"].get("content_hash") != checkpoint["artifact"]["content_hash"]:
            return False
        try:
            return verify_artifact(SignedArtifact(**reply["artifact"]), self.registry.public_key(reply["artifact"]["signer"]),
                                   self.registry.network_id)
        except (RegistryError, ValueError, TypeError, AttributeError):
            return False

    def _over(self, wf: Any, role: str, node_id: str, grant_id: str) -> bool:
        machine = self.registry.machine
        last = machine.role_deadline(wf, role, node_id) if wf.grant_status[grant_id] == "active" else None
        return last is None or self.registry.height >= last or machine.node_status(node_id) != "Active" \
            or grant_id in wf.authority_revoked

    def _contributed(self, wf: Any, role: str) -> dict[str, Any]:
        state = self.registry.state
        return state.checkpoints[state.checkpoints_by_workflow[wf.workflow_id][f"{role}/{wf.holder(role)['node_id']}"]]

    @staticmethod
    def _as_recorded(checkpoint: dict[str, Any], artifact: dict[str, Any] | None) -> dict[str, Any]:
        """The contribution as the ledger has it. A node that records its work and sends no reply takes only its
        artifact's own signature with it, and the ledger's checkpoint stands for that."""
        if artifact is None:
            first = checkpoint["participants"][0]
            artifact = {"body": {"artifact_type": checkpoint["artifact"]["artifact_type"],
                                 "content_hash": checkpoint["artifact"]["content_hash"],
                                 "network_id": checkpoint["network_id"], "producer": {"node_id": first["node_id"]},
                                 "workflow_id": checkpoint["workflow"]["workflow_id"]},
                        "signer": first["node_id"], "signature": ""}
        return {"payload": {"artifact": artifact, "checkpoint": checkpoint}}

    def _record(self, reply: dict[str, Any]) -> None:
        try:
            if "no_answer" in reply:
                self.registry.record_withdrawal(self.registry.prepare_withdrawal(reply["no_answer"]))
            else:
                self.registry.record_checkpoint(reply["checkpoint"])
        except (RegistryError, KeyError, TypeError, ValueError, *OUTAGE):
            pass  # what the ledger does not take is as good as silence


class _Work:
    """What a node did for one grant."""

    def __init__(self, workflow_id: str, reply: dict[str, Any]) -> None:
        self.workflow_id, self.reply = workflow_id, reply
        self.recorded = False
        self.left: set[str] = set()
        self.looks = 0


class NodeService:
    """One node, reached through the gateways. ``registry``: its own ledger, over its own full node."""

    def __init__(self, node: Any, network: GatewayNetwork, registry: Any, *,
                 say: Callable[[str], None] = lambda line: print(line, file=sys.stderr, flush=True)) -> None:
        self.node, self.registry, self.say = node, registry, say
        node.keep = {}
        self.mail = Mail(network, registry, node.node_id, node.key, REQUEST)
        self.done: dict[str, _Work] = {}  # grant -> what was done, until its workflow ends
        self.stopping = threading.Event()
        self._said: set[tuple[str, str]] = set()

    def grants(self) -> list[tuple[int, str, str, str]]:
        """(last height, workflow, role, grant) of each grant the node holds and may still use, soonest first."""
        machine, out = self.registry.machine, []
        for wf in machine.state.workflows.values():
            if wf.ended_at is not None or wf.stopped is not None:
                continue
            for gid, grant in wf.grants.items():
                if grant["subject"]["node_id"] == self.node.node_id and wf.grant_status[gid] == "active":
                    role = grant["capability"]["scope"]["role"]
                    last = machine.role_deadline(wf, role, self.node.node_id)
                    if last is not None and self.registry.height < last:
                        out.append((last, wf.workflow_id, role, gid))
        return sorted(out)

    def step(self) -> int:
        """Look once: do the work of each grant whose request has come, and see to what was done before. How many
        requests were worked on."""
        follow(self.registry)
        worked, before = 0, list(self.done)
        for _, wid, _, gid in self.grants():
            if self.stopping.is_set():
                break
            if gid not in self.done:
                request = self.mail.collect(wid, gid)
                if request is not None:
                    self._work(wid, gid, request)
                    worked += 1
        for gid in before:
            self._see_to(gid)
        return worked

    def _work(self, wid: str, gid: str, request: dict[str, Any]) -> None:
        try:
            reply = self.node.handle(request["body"])
        except Exception as e:  # noqa: BLE001  (what others wrote must not stop the node, or leave it silent)
            why = f"{type(e).__name__}: {e}"
            self._tell(gid, f"could not do what it was asked for {gid}: {why}")
            reply = self.node.give_up(request["body"], why)
        else:
            if "no_answer" in (said := reply["body"]["payload"]):  # its operator may have to see to its model
                self._tell(gid, f"gave no answer for {gid}: {said.get('error')}")
        self.done[gid] = _Work(wid, reply)
        self._see_to(gid)

    def _see_to(self, gid: str) -> None:
        """Record the work, and leave the reply at each gateway that does not have it, until the workflow ends."""
        work = self.done[gid]
        follow(self.registry)
        wf = self.registry.state.workflows.get(work.workflow_id)
        if wf is None or wf.ended_at is not None or wf.grant_status.get(gid) not in ("active", "used"):
            del self.done[gid]
            self.node.keep.pop(gid, None)
            return
        self._publish(wf, gid)
        # The reply first: a requester that has it can go on at the block that records the work.
        if work.looks % LEAVE_AGAIN == 0:
            work.left = set()
        work.looks += 1
        answers = self.mail.leave(work.reply, work.left)
        work.left |= {g for g, why in answers.items() if not why or why not in MAY_BE_STALE}
        if work.recorded or wf.grant_status[gid] == "used":
            work.recorded = True
            return
        reply = work.reply["body"]["payload"]
        try:
            if "no_answer" in reply:
                self.registry.record_withdrawal(self.registry.prepare_withdrawal(reply["no_answer"]))
            else:
                self.registry.record_checkpoint(reply["checkpoint"])
            work.recorded = True
        except RegistryError as e:
            # Its requester may have recorded it first. Anything else is final: the ledger would refuse it again. But
            # if a gateway was stopped since it signed for the work, others can.
            follow(self.registry)
            work.recorded = True
            if self.registry.workflow(work.workflow_id).grant_status.get(gid) == "active":
                if self._store_again(work, gid):
                    work.recorded, work.left = False, set()  # recorded at the next look
                self._tell(gid, f"the ledger refused its work for {gid}: {e}")
        except OUTAGE as e:
            self._tell(gid, f"no validator took its work for {gid} yet: {type(e).__name__}: {e}")

    def _store_again(self, work: _Work, gid: str) -> bool:
        """Write the work to other gateways, if it was refused because one that had signed for it was stopped (ADR 0013
        §3.2 item 6). Whether there is something new to record."""
        body, content = work.reply["body"], self.node.keep.get(gid)
        payload = body["payload"]
        if "checkpoint" not in payload or content is None:
            return False
        try:
            checkpoint = self.node.store_again(payload["checkpoint"], content)
            if checkpoint is None:
                return False
            payload = {**payload, "checkpoint": checkpoint}
        except GatewayRefused as e:
            if not e.unavailable:
                return False
            role = payload["checkpoint"]["participants"][0]["role"]
            payload = {"no_answer": self.node._withdrawal(work.workflow_id, role, "unavailable"), "error": f"gateway: {e}",
                       "workflow_id": work.workflow_id, "grant_id": gid}
        work.reply = LocalBus.envelope(self.registry.network_id, self.node.key, self.node.node_id, body["recipient"],
                                       body["kind"], payload, self.node.clock())
        return True

    def _publish(self, wf: Any, gid: str) -> None:
        """Publish the node's own answer, if nobody has by the middle of the window for it (ADR 0013 §3.2 item 10)."""
        cr, content = wf.checks, self.node.keep.get(gid)
        if cr is None or cr["closed_at"] is None or content is None:
            return
        role = next((r for r, a in cr["answer_roles"].items() if a["grant_id"] == gid), None)
        middle = (cr["closed_at"] + cr["answer_deadline"]) // 2
        if role is None or role in cr["answers"] or role in cr["missed"] or self.registry.height < middle:
            return
        try:
            self.registry.publish_answer(build_publish_answer(self.registry.network_id, workflow_id=wf.workflow_id, role=role,
                                                              text=content.decode()))
        except RegistryError as e:
            follow(self.registry)
            if role not in self.registry.workflow(wf.workflow_id).checks["answers"]:
                self._tell(gid, f"the ledger refused its answer for {gid}: {e}")
        except OUTAGE as e:
            self._tell(gid, f"no validator took its answer for {gid} yet: {type(e).__name__}: {e}")

    def _tell(self, gid: str, line: str) -> None:
        if (gid, line) not in self._said:
            self._said.add((gid, line))
            self.say(f"node {self.node.node_id} {line}")

    def run(self, every: float = 1.0) -> None:
        """Until ``stopping`` is set."""
        while not self.stopping.is_set():
            self.step()
            self.stopping.wait(every)
        self.mail.close()


def connect_messages(federation: Any, network: GatewayNetwork, **bus: Any) -> None:
    """Have a federation's requester reach its nodes through the ledger's gateways alone. The nodes then run as
    :class:`NodeService`, here or anywhere else. Its artifacts are :func:`dgi.gateway.client.connect`'s part."""
    requester = federation.workflow.requester
    federation.bus = requester.bus = GatewayBus(network, federation.registry, requester.requester_id, requester.key, **bus)


def open_node(node_id: str, config: Any, *, genesis: Any, rpc: str, key: KeyPair, tasks: Any = ()) -> NodeService:
    """A registered node as a process of its own (item 17). ``config``: the federation's, whose entry for the node
    names its model. ``tasks``: for the mock provider alone, whose answers are written in them."""
    from ..cometbft.app import load_genesis
    from ..cometbft.net import FullNode
    from ..cometbft.orderer import NetworkOrderer
    from ..config import build_provider, effective_spec
    from ..local_registry import LocalRegistry
    from ..node import FederationNode

    entry = next((n for n in config.nodes if n.spec.node_id == node_id), None)
    if entry is None:
        raise ValueError(f"the config names no node {node_id}")
    provider = build_provider(entry.spec.model.model_id, entry.spec.model.family, entry.provider)
    spec = effective_spec(entry.spec, provider, config)
    orderer = NetworkOrderer(FullNode(rpc), load_genesis(genesis))
    orderer.follow()
    registry = LocalRegistry(orderer.network_id, orderer=orderer)
    record = registry.state.nodes.get(node_id)
    if record is None:
        raise ValueError(f"node {node_id} is not registered on network {registry.network_id}")
    if record.public_key != key.public:
        raise ValueError(f"the ledger names another key for node {node_id}")
    if (record.model_provenance_id, record.runtime_provenance_id) != (spec.model.provenance_id, spec.runtime.provenance_id):
        raise ValueError(f"node {node_id} is registered with another model or runtime than this one would run: its "
                         "operator records the change first (updateProvenance)")
    network = GatewayNetwork(registry.network_id)
    node = FederationNode(spec, key, provider, registry=registry, store=None, bus=None,
                          tasks={t.task_id: t for t in tasks}, clock=lambda: int(time.time()), gateway=network)
    return NodeService(node, network, registry)

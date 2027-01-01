"""Messages through the gateways (ADR 0012 §3.3, §6 checks 13 to 16): real TLS servers on the loopback address,
over the ledger ordered in process of ``test_gateway_network``. The nodes run as services, one look each
time the requester waits. Check 17 is in ``test_cometbft_messages``."""

from __future__ import annotations

import base64
import copy
import json
import threading
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_containment import WHY, contain, stop
from test_gateway import INTERVAL, ROOT
from test_gateway_network import Net, _rows
from test_incident_faults import _pass

from dgi.artifacts import SignedArtifact
from dgi.canonical import canonical_bytes
from dgi.gateway import messages
from dgi.gateway.client import NoAnswer, call, connect
from dgi.gateway.mail import GRACE, GatewayBus, Mail, NodeService, connect_messages
from dgi.gateway.messages import (
    MAX_MESSAGE,
    REPLY,
    REQUEST,
    Box,
    MessageRefused,
    Slot,
    build_collection,
    check_message,
    encode,
)
from dgi.gateways import LIMITED_ACTIONS
from dgi.keys import KeyPair
from dgi.nodes import build_revoke
from dgi.tasks import Task, load_tasks
from dgi.transport import LocalBus, TransportError

EIGHT = dict.fromkeys(LIMITED_ACTIONS, 8)
KINDS = {"hypothesis": ("solve", 1, "hypothesis"), "derivation": ("solve", 2, "independent_derivation"),
         "review": ("review", 3, None)}


class Mailed(Net):
    """``Net``, whose requester and nodes reach each other through the gateways alone."""

    def __init__(self, monkeypatch, n: int = 1, **kw) -> None:
        super().__init__(monkeypatch, n, limits=kw.pop("limits", EIGHT), **kw)
        self.said: list[str] = []
        connect(self.fed, self.network())
        self.services = {i: NodeService(node, self.network(), self.registry, say=self.said.append)
                         for i, node in self.fed.nodes.items()}
        self.asleep: set[str] = set()  # nodes that don't look
        connect_messages(self.fed, self.network(), sleep=self.pause)
        self.fed.bus.mail.timeout = 2.0
        self.looks = 0

    @property
    def requester(self):
        return self.fed.workflow.requester

    def pause(self, _: float) -> None:
        self.looks += 1
        for i, s in self.services.items():
            if i not in self.asleep:
                s.step()
        self.blocks()

    def envelope(self, held: str, /, *, wid: str | None = None, nth: int = 1, signer: KeyPair | None = None,
                 sender: str | None = None, recipient: str | None = None, kind: str | None = None, **over) -> dict:
        """The requester's request to the holder of ``role``, as it should be but for what is given."""
        wid = wid or self.wid
        node, grant = self.role(held, wid)
        view, (what, sequence, artifact_type) = self.tasks[nth].public_view(), KINDS[held]
        payload = {"task_id": view["task_id"], "task": view, "workflow_id": wid, "grant_id": grant, "role": held,
                   "sequence": sequence}
        if artifact_type:
            payload["artifact_type"] = artifact_type
        else:
            cp = self.registry.state.checkpoints[f"{wid}.cp1"]
            payload.update(parent=cp["checkpoint_id"], artifact={
                "body": {"content_hash": cp["artifact"]["content_hash"]}, "signer": self.role_holder("hypothesis"),
                "signature": ""})
        payload = {k: v for k, v in {**payload, **over}.items() if v is not None}
        return LocalBus.envelope(self.net, signer or self.requester.key, sender or self.requester.requester_id,
                                 recipient or node, kind or what, payload, 1)

    def role_holder(self, role: str) -> str:
        return self.registry.workflow(self.wid).holder(role)["node_id"]

    def leave(self, envelope: dict, gw: int = 0) -> str:
        try:
            return "accepted" if self.gateways[gw].leave(encode(envelope)) else "known"
        except MessageRefused as e:
            return str(e)

    def collection(self, role: str, side: str = REQUEST, *, gw: int = 0, caller: str | None = None,
                   signer: KeyPair | None = None, **over) -> dict:
        node, grant = self.role(role)
        by_node = side == REQUEST
        return build_collection(self.net, **{
            "gateway_id": f"gw-{gw}", "caller_id": caller or (node if by_node else self.requester.requester_id),
            "key": signer or (self.fed.nodes[node].key if by_node else self.requester.key), "which": side,
            "workflow_id": self.wid, "grant_id": grant, "valid_until": self.registry.height + 20, **over})

    def collect(self, *args, gw: int = 0, **kw):
        return self.ask_for(self.collection(*args, gw=gw, **kw), gw)

    def ask_for(self, request: dict, gw: int = 0):
        try:
            return json.loads(self.gateways[gw].collect_message(request))
        except MessageRefused as e:
            return str(e)

    def reply_of(self, role: str) -> dict:
        """The holder does the work, and nothing is recorded or left: its reply."""
        node, _ = self.role(role)
        return self.fed.nodes[node].handle(self.envelope(role)["body"])


@pytest.fixture
def make(monkeypatch):
    made = []

    def build(*args, **kw) -> Mailed:
        made.append(Mailed(monkeypatch, *args, **kw))
        return made[-1]

    yield build
    for w in made:
        w.close()


# -- check 13: who may leave and collect what -------------------------------------------------------------------

def test_a_message_goes_from_the_requester_to_the_holder_of_the_grant_and_back(make):
    w = make()
    env = w.envelope("hypothesis")
    assert w.collect("hypothesis") == "no_message"
    assert [w.leave(env), w.leave(env)] == ["accepted", "known"]
    assert w.collect("hypothesis") == env
    assert w.collect("hypothesis", REPLY) == "no_message"
    reply = w.reply_of("hypothesis")
    assert w.leave(reply) == "accepted" and w.collect("hypothesis", REPLY) == reply
    assert w.leave(w.envelope("hypothesis")) == "another_held"  # the first stays
    assert w.collect("hypothesis") == env


def test_nobody_else_leaves_anything(make):
    w = make()
    stranger = KeyPair.from_seed(b"s" * 32)
    node, _ = w.role("hypothesis")
    other, other_grant = w.role("derivation")
    nk = w.fed.nodes[other].key
    for env, why in (
            (w.envelope("hypothesis", signer=stranger), "unauthenticated"),
            (w.envelope("hypothesis", signer=stranger, sender="stranger"), "not_the_subject"),
            (w.envelope("hypothesis", signer=nk, sender=other), "not_the_subject"),  # a node asks another
            (w.envelope("hypothesis", recipient=other), "not_the_subject"),
            (w.envelope("hypothesis", grant_id=other_grant), "not_the_subject"),
            (w.envelope("hypothesis", grant_id="g-none"), "unknown_grant"),
            (w.envelope("hypothesis", workflow_id="wf-none"), "unknown_grant"),
            (w.envelope("hypothesis", nth=0), "wrong_resource"),
            (w.envelope("hypothesis", task_id="other"), "wrong_resource"),
            (w.envelope("hypothesis", role="derivation"), "wrong_resource"),
            (w.envelope("hypothesis", sequence=2), "wrong_resource"),
            (w.envelope("hypothesis", artifact_type="corroboration"), "wrong_resource"),
            (w.envelope("hypothesis", artifact_type=None), "wrong_resource"),
            (w.envelope("hypothesis", kind="review"), "wrong_resource"),
            (w.envelope("hypothesis", parent="x"), "wrong_resource"),
            (w.envelope("hypothesis", artifact={"body": {}, "signer": node, "signature": ""}), "wrong_resource"),
            (w.envelope("hypothesis", extra=1), "malformed"),
            (w.envelope("hypothesis", kind="chat"), "malformed"),
            (w.envelope("hypothesis", task_id=7), "malformed")):
        assert w.leave(env) == why, env["body"]
    away = w.envelope("hypothesis")
    away["body"]["network_id"] = "another-net"
    assert w.leave(away) == "misaddressed"
    changed = w.envelope("hypothesis")
    changed["body"]["sent_at"] += 1
    assert w.leave(changed) == "unauthenticated"
    good = w.reply_of("hypothesis")
    for key, sender in ((stranger, node), (nk, node), (nk, other)):
        body = {**good["body"], "sender": sender}
        env = {"body": body, "signature": key.sign(w.net, "message", body)}
        assert w.leave(env) == ("unauthenticated" if sender == node else "not_the_subject")
    assert len(w.gw.box) == 0 and w.gw.box.size == 0 and not w.gw.box._from


def test_nobody_else_collects_anything(make):
    w = make(2)
    assert w.leave(w.envelope("hypothesis")) == "accepted" and w.leave(w.reply_of("hypothesis")) == "accepted"
    node, _ = w.role("hypothesis")
    other, _ = w.role("derivation")
    nk, rk = w.fed.nodes[other].key, w.requester.key
    h = w.registry.height
    for which, over, why in (
            (REQUEST, {"signer": nk}, "unauthenticated"),
            (REQUEST, {"signer": nk, "caller": other}, "not_the_subject"),
            (REQUEST, {"signer": rk, "caller": w.requester.requester_id}, "not_the_subject"),
            (REPLY, {"signer": nk}, "unauthenticated"),
            (REPLY, {"signer": w.fed.nodes[node].key, "caller": node}, "not_the_subject"),
            (REQUEST, {"grant_id": "g-none"}, "unknown_grant"),
            (REQUEST, {"workflow_id": "wf-none"}, "unknown_grant"),
            (REQUEST, {"gateway_id": "gw-1"}, "misaddressed"),  # so one gateway can't use it at another
            (REQUEST, {"valid_until": h - 1}, "request_window"),
            (REQUEST, {"valid_until": h + 100_000}, "request_window"),
            (REQUEST, {"which": "both"}, "malformed"),
            (REQUEST, {"valid_until": "soon"}, "malformed")):
        kw = {k: over.pop(k) for k in ("signer", "caller") if k in over}
        assert w.ask_for(w.collection("hypothesis", which, **kw, **over)) == why
    for bad in (None, [], {}, {"body": 1, "signature": ""}, "x"):
        assert w.ask_for(bad) == "malformed"
    assert isinstance(w.collect("hypothesis"), dict)
    assert w.collect("hypothesis", gw=1) == "no_message"


@pytest.mark.parametrize("notice", [False, True])
@pytest.mark.parametrize("by", ["suspendNode", "revokeCapability", "containNodes", "stopWorkflow"])
def test_a_stopped_node_neither_leaves_nor_collects(make, by, notice):
    w = make()
    node, grant = w.role("hypothesis")
    reply, h = w.reply_of("hypothesis"), w.registry.height
    assert w.leave(w.envelope("hypothesis")) == w.leave(w.envelope("derivation")) == "accepted"
    asks, wants = w.collection("hypothesis"), w.collection("derivation", REPLY)
    left = w.reply_of("derivation")
    assert w.leave(left) == "accepted"
    from test_gateway import OKEYS, REASON
    payload = {"suspendNode": lambda: w.by_validators(node),
               "revokeCapability": lambda: build_revoke(
                   w.net, workflow_id=w.wid, grant_id=grant, operator_id="val-op-0", operator_key=OKEYS[0],
                   reason_hash=REASON, valid_until=h + 30),
               "containNodes": lambda: contain(w, [node], ["hypothesis"], open_work=True),
               "stopWorkflow": lambda: stop(w)}[by]()
    if notice:
        w.cut()
        w.gw.accept_notice(by, payload, w.approvals(by, payload, 0, 1, 2))
    else:
        _pass(w, by, payload)
        w.gw.sync()
    why = "restricted_by_notice" if notice else {
        "suspendNode": "node_inactive", "revokeCapability": "grant_revoked", "containNodes": "node_contained",
        "stopWorkflow": "workflow_stopped"}[by]
    if by == "stopWorkflow" and not notice:
        assert w.leave(reply) == "grant_over"  # it has ended, and so has every grant
    else:
        assert w.leave(reply) == why
    assert w.ask_for(asks) == why
    # The others go on, unless their workflow was stopped too.
    assert w.ask_for(wants) == (why if by == "stopWorkflow" else left)


def test_what_a_node_left_before_it_was_stopped_is_still_the_requesters(make):
    w = make()
    reply = w.reply_of("hypothesis")
    assert w.leave(reply) == "accepted"
    wants = w.collection("hypothesis", REPLY)
    w.registry.record_checkpoint(reply["body"]["payload"]["checkpoint"])
    _pass(w, "suspendNode", w.by_validators(reply["body"]["sender"]))
    w.gw.sync()
    assert w.ask_for(wants) == reply


def test_a_review_is_asked_for_only_of_the_recorded_hypothesis(make):
    w = make()
    reply = w.reply_of("hypothesis")
    cp = reply["body"]["payload"]["checkpoint"]
    node, grant = w.role("review")
    artifact = reply["body"]["payload"]["artifact"]
    early = {"task_id": w.tasks[1].task_id, "task": w.tasks[1].public_view(), "workflow_id": w.wid, "grant_id": grant,
             "role": "review", "sequence": 3, "parent": cp["checkpoint_id"], "artifact": artifact}

    def leave(**over) -> str:
        return w.leave(LocalBus.envelope(w.net, w.requester.key, w.requester.requester_id, node, "review",
                                         {k: v for k, v in {**early, **over}.items() if v is not None}, 1))
    assert leave() == "not_recorded"
    w.registry.record_checkpoint(cp)
    w.gw.sync()
    for over in ({"parent": "cp-other"}, {"parent": None}, {"artifact": None}, {"artifact_type": "hypothesis"},
                 {"artifact": {**artifact, "signer": node}},
                 {"artifact": {**artifact, "body": {**artifact["body"], "content_hash": "sha256:" + "0" * 64}}}):
        assert leave(**over) == "wrong_resource", over
    assert leave() == "accepted"


def test_malformed_too_large_and_repeated_messages_stop_nobody_else(make, monkeypatch):
    w = make()
    at, tls = w.listed[0]["address"], w.listed[0]["tls_public_key"]

    def post(path: str, body: dict):
        try:
            a = call(at, tls, path, body, timeout=5)
            return a["outcome"], a["reason"]
        except NoAnswer as e:
            return str(e).rsplit(" ", 1)[-1]

    def data(raw: bytes) -> dict:
        return {"data": base64.b64encode(raw).decode()}
    good = encode(w.envelope("hypothesis"))
    deep = b'{"body":' * 40 + b"1" + b"}" * 40
    def reply(body: dict) -> bytes:  # a node's own signature is no reason to believe what is in it can be read
        r = w.reply_of("hypothesis")
        r["body"]["payload"]["artifact"]["body"] = body
        return json.dumps(r).encode()
    for raw in (reply({"x": 1.5}), reply({"x": "\ud800"}), b"", b"\xff", b"null", b"[]", b"{}", b"NaN", deep, b"[" * 100_000, good[:-1], good.replace(b'"sent_at":1', b'"sent_at":1.5'),
                good.replace(b'"sent_at":1', b'"sent_at":' + b"9" * 5000), good.replace(b'"solve"', b'"\\ud800"')):
        assert post("/v1/leave", data(raw)) == ("refused", "malformed"), raw[:50]
    for body in ({}, {"data": None}, {"data": 5}, {"data": "é"}, {"data": "a"}, {"data": ["x"]}):
        assert post("/v1/leave", body) == "400"
    assert post("/v1/leave", data(b" " * (MAX_MESSAGE + 1))) == "413"
    assert post("/v1/leave", data(b" " * MAX_MESSAGE)) == ("refused", "malformed")  # one of full size is read
    assert post("/v1/collect", {}) == post("/v1/collect", {"request": [1]}) == ("refused", "malformed")
    assert len(w.gw.box) == 0 and w.servers[0].failed is None
    assert [post("/v1/leave", data(good))[0] for _ in range(3)] == ["accepted", "known", "known"]
    with pytest.raises(ValueError, match="a message is at most"):
        encode(w.envelope("hypothesis", task={**w.tasks[1].public_view(), "prompt": "x" * MAX_MESSAGE}))
    events = len(w.gw.log.lines)
    assert w.collect("hypothesis") and len(w.gw.log.lines) == events  # and none of it was logged
    # One sender fills its own share, and no one else's.
    monkeypatch.setattr(messages, "MAX_FROM_ONE", w.gw.box.size + 10)
    assert w.leave(w.envelope("derivation")) == "full"
    reply = w.reply_of("hypothesis")
    monkeypatch.setattr(messages, "MAX_FROM_ONE", len(encode(reply)))
    assert w.leave(reply) == "accepted"
    monkeypatch.setattr(messages, "MAX_FROM_ONE", 10 ** 9)
    monkeypatch.setattr(messages, "MAX_HELD", w.gw.box.size + 10)
    assert w.leave(w.envelope("derivation")) == "full"


def test_a_box_counts_what_it_holds():
    box, keep = Box(), {Slot("a", REQUEST)}
    env = {"body": {"msg_id": "1", "sender": "x", "payload": {"workflow_id": "w"}}}
    for slot, n in ((Slot("a", REQUEST), 5), (Slot("a", REPLY), 7), (Slot("b", REQUEST), 11)):
        assert box.put(slot, env, b"." * n)
    assert box.size == 23 and dict(box._from) == {"request/x": 16, "reply/x": 7}
    box.drop_unless(lambda slot, wid: slot in keep and wid == "w")
    assert box.size == 5 and dict(box._from) == {"request/x": 5} and len(box) == 1


def test_messages_go_when_the_ledger_has_no_more_use_for_them(make):
    w = make()
    assert w.leave(w.envelope("hypothesis")) == w.leave(w.envelope("derivation")) == "accepted"
    reply = w.reply_of("hypothesis")
    assert w.leave(reply) == "accepted"
    wants = w.collection("hypothesis", REPLY)
    w.registry.record_checkpoint(reply["body"]["payload"]["checkpoint"])
    w.blocks()
    assert {(s.which) for s in w.gw.box._held} == {REQUEST, REPLY} and len(w.gw.box) == 2  # the request is done with
    assert w.leave(reply) == "known"
    last = w.registry.role_deadline(w.registry.workflow(w.wid), "derivation", w.role("derivation")[0])
    late = w.envelope("derivation")
    w.blocks(last - w.registry.height - 2)
    assert len(w.gw.box) == 2
    w.blocks()
    assert len(w.gw.box) == 2 and w.leave(late) == "another_held"
    w.blocks()
    assert len(w.gw.box) == 1 and w.leave(late) == "grant_over"
    assert w.ask_for({**wants, **w_signed(w, wants)}) == reply  # until its workflow ends
    _pass(w, "stopWorkflow", stop(w))
    w.blocks()
    assert len(w.gw.box) == 0


def w_signed(w: Mailed, request: dict) -> dict:
    """The same request, made again now."""
    b = {**request["body"], "valid_until": w.registry.height + 5}
    return build_collection(w.net, gateway_id=b["gateway_id"], caller_id=b["caller_id"], key=w.requester.key,
                            which=b["message"], workflow_id=b["workflow_id"], grant_id=b["grant_id"],
                            valid_until=b["valid_until"])


def test_a_gateway_without_a_view_it_can_trust_takes_and_gives_nothing(make):
    w = make()
    env, asks = w.envelope("hypothesis"), w.collection("hypothesis")
    assert w.leave(env) == "accepted"
    w.now -= 3_600_000
    assert [w.leave(env), w.ask_for(asks)] == ["clock_set_back"] * 2
    w.now += 3_600_000
    assert w.leave(env) == "known"
    w.gw.caught_up, w.gw._sync = False, lambda now: False
    assert [w.leave(env), w.ask_for(asks)] == ["not_caught_up"] * 2


def test_messages_pass_in_an_outage_and_not_through_a_gateway_that_was_stopped(make):
    w = make(2)
    w.cut()
    w.now += 20 * INTERVAL
    env = w.envelope("hypothesis")
    assert w.leave(env) == "accepted" and w.collect("hypothesis") == env
    w.cut(False)
    w.stop("gw-1")
    w.blocks()
    assert w.leave(env, gw=1) == "gateway_stopped" and w.collect("hypothesis", gw=1) == "gateway_stopped"
    assert w.leave(env) == "known"
    old = {"wid": w.before, "nth": 0}
    assert w.leave(w.envelope("hypothesis", **old)) == "no_policy"  # its grants came before the first policy


# -- check 14: one gateway is enough --------------------------------------------------------------------------

def _hiding(gateway):
    """A gateway that takes every message and gives none."""
    return SimpleNamespace(leave=lambda raw: True, collect_message=lambda request: (_ for _ in ()).throw(
        MessageRefused("no_message")), **{k: getattr(gateway, k) for k in ("gateway_id", "store", "log", "source", "standing",
                                                                          "use", "accept_notice", "holds_notice")})


def _lying(gateway, other: bytes):
    """One that gives everyone somebody else's message."""
    return SimpleNamespace(**{**vars(_hiding(gateway)), "collect_message": lambda request: other})


@pytest.mark.parametrize("honest", [0, 1, 2])
def test_a_workflow_completes_with_one_gateway_that_answers(make, honest):
    w = make(3, limits=dict.fromkeys(LIMITED_ACTIONS, 30))
    bad = [i for i in range(3) if i != honest]
    w.down(bad[0])
    w.servers[bad[1]].gateway = _lying(w.gateways[bad[1]], encode(w.envelope("derivation")))
    [(roles, record, answer, withdrawals)] = _rows(w, w.tasks[2:])
    assert withdrawals == [] and len(roles) == 3 and record["status"] and answer is not None and w.said == []
    w.servers[bad[1]].gateway = w.gateways[bad[1]]


def test_a_gateway_that_started_anew_is_given_the_messages_again(make):
    w = make()
    mail = w.fed.bus.mail
    env = w.envelope("hypothesis")
    bus, seen = GatewayBus(w.network(), w.registry, w.requester.requester_id, w.requester.key, patience=9.0), []
    bus.mail = SimpleNamespace(gateways=mail.gateways, collect=lambda *a: None,
                               leave=lambda e, but: seen.append(set(but)) or mail.leave(e, but))
    bus.sleep = lambda s: w.blocks()
    with pytest.raises(TransportError, match="in 9 s"):
        bus.request(env)
    assert len(seen) == 19 and [i for i, but in enumerate(seen) if not but] == [0, 10]


@pytest.mark.parametrize("window", [1, 2, 7])
def test_a_request_to_collect_fits_a_short_window(make, window):
    w = make(request_window=window)
    node, grant = w.role("hypothesis")
    env = w.envelope("hypothesis")
    assert w.leave(env) == "accepted" and w.services[node].mail.collect(w.wid, grant) == env


def test_a_silent_gateway_is_not_asked_twice_at_once_and_holds_nothing_up(make):
    w = make(2)
    node, grant = w.role("hypothesis")
    mail, env, asked = w.services[node].mail, w.envelope("hypothesis"), []
    assert w.leave(env, gw=1) == "accepted"
    free, came = threading.Event(), threading.Event()
    collect = w.gateways[0].collect_message
    w.gateways[0].collect_message = lambda request: asked.append(1) or came.set() or free.wait(20) and collect(request)
    slot = (w.gateways[0].gateway_id, "/v1/collect")
    try:
        assert mail.collect(w.wid, grant) == env
        owed = mail._busy[slot]
        assert came.wait(20)  # the other gateway's answer can be here before this one is even asked
        assert [mail.collect(w.wid, grant) for _ in range(2)] == [env] * 2
        assert mail._busy[slot] is owed and not owed.done() and asked == [1]
    finally:
        free.set()


# -- check 15: a node records its own work ----------------------------------------------------------------------

def test_a_node_records_its_work_whatever_its_requester_does(make):
    w = make()
    node, grant = w.role("hypothesis")
    assert w.leave(w.envelope("hypothesis")) == "accepted"  # and the requester does nothing more
    assert w.services[node].step() == 1
    wf = w.registry.workflow(w.wid)
    assert wf.grant_status[grant] == "used" and "hypothesis" in wf.contributed
    assert w.services[node].step() == 0 and w.said == []


def test_a_node_with_no_answer_says_so_on_the_ledger_itself(make):
    w = make()
    node, _ = w.role("hypothesis")
    w.fed.nodes[node].provider.solve = lambda task, sample=0: (_ for _ in ()).throw(_provider_error())
    assert w.leave(w.envelope("hypothesis")) == "accepted"
    w.services[node].step()
    wf = w.registry.workflow(w.wid)
    assert [(x["node_id"], x["reason"]) for x in wf.withdrawals] == [(node, "no_answer")]
    assert w.role("hypothesis")[0] != node
    w.services[node].step()
    assert w.services[node].done == {}


def _provider_error():
    from dgi.providers import ProviderError

    return ProviderError("the model is down")


def test_a_node_that_can_not_do_the_work_gives_its_role_up_and_goes_on(make):
    w = make()
    node, _ = w.role("hypothesis")
    w.fed.nodes[node].provider.solve = lambda task, sample=0: [].pop()
    assert w.leave(w.envelope("hypothesis")) == "accepted"
    assert w.services[node].step() == 1
    assert [x["reason"] for x in w.registry.workflow(w.wid).withdrawals] == ["no_answer"] and "IndexError" in w.said[0]


def test_a_node_records_its_work_once_the_validators_are_back(make, monkeypatch):
    w = make()
    node, grant = w.role("hypothesis")
    assert w.leave(w.envelope("hypothesis")) == "accepted"
    record, tries = w.registry.record_checkpoint, []

    def down(cp):
        tries.append(cp)
        if len(tries) < 3:
            raise RuntimeError("no validator could be reached")
        return record(cp)
    monkeypatch.setattr(w.registry, "record_checkpoint", down)
    calls = []
    solve = w.fed.nodes[node].provider.solve
    w.fed.nodes[node].provider.solve = lambda *a, **kw: calls.append(1) or solve(*a, **kw)
    for _ in range(4):
        w.services[node].step()
    assert len(tries) == 3 and calls == [1] and len({canonical_bytes(t) for t in tries}) == 1
    assert w.registry.workflow(w.wid).grant_status[grant] == "used" and len(w.said) == 1


def test_a_reply_the_node_keeps_back_costs_nothing_but_time(make, monkeypatch):
    w = make()
    monkeypatch.setattr(Mail, "leave", _no_replies(Mail.leave))
    [(roles, _, _, withdrawals)] = _rows(w, w.tasks[2:])
    assert withdrawals == [] and len(roles) == 3 and w.looks >= 3 * GRACE
    wf = w.registry.all_workflows()[-1]
    assert "review" in wf.contributed  # by a reviewer that saw the ledger's record and no signature of the artifact


def _no_replies(leave):
    def kept(self, envelope, but=frozenset()):
        return {} if envelope["body"]["kind"].endswith(".reply") else leave(self, envelope, but)
    return kept


def test_a_reply_with_a_worthless_signature_is_not_passed_on(make, monkeypatch):
    w = make()
    author = {}
    for node in w.fed.nodes.values():
        def handle(body, node=node, orig=node.handle):
            out = orig(body)
            p = copy.deepcopy(out["body"]["payload"])
            if "artifact" in p:
                author[node.node_id] = p["artifact"]["signature"] = "00" * 64
            body = {**out["body"], "payload": p}
            return {"body": body, "signature": node.key.sign(w.net, "message", body)}
        monkeypatch.setattr(node, "handle", handle)
    request, sent = w.fed.bus.request, []
    w.fed.bus.request = lambda env: sent.append(env) or request(env)
    [(roles, _, _, withdrawals)] = _rows(w, w.tasks[2:])
    assert withdrawals == [] and set(author) == set(roles.values()) and w.said == []
    [asked] = [e["body"]["payload"]["artifact"] for e in sent if e["body"]["kind"] == "review"]
    assert asked["signature"] == "" and asked["signer"] == roles["hypothesis"]


def test_work_a_node_could_not_record_is_recorded_by_its_requester(make, monkeypatch):
    w = make()
    monkeypatch.setattr(NodeService, "_see_to", lambda self, gid: self.mail.leave(self.done[gid].reply))
    [(roles, _, _, withdrawals)] = _rows(w, w.tasks[2:])
    assert withdrawals == [] and len(roles) == 3


def test_a_reply_that_is_not_the_recorded_work_gives_way_to_the_one_that_is(make):
    w = make()
    env, reply = w.envelope("hypothesis"), w.reply_of("hypothesis")
    p = reply["body"]["payload"]
    other = copy.deepcopy(reply)
    other["body"]["payload"]["artifact"]["body"]["content_hash"] = "sha256:" + "0" * 64
    w.registry.record_checkpoint(p["checkpoint"])
    w.fed.bus.mail.collect = lambda wid, grant, left=[other, reply]: left.pop(0)
    assert w.fed.bus.request(env)["payload"] == {"artifact": p["artifact"], "checkpoint": p["checkpoint"]}


def test_a_node_does_not_submit_again_what_its_requester_recorded(make, monkeypatch):
    w = make()
    node, _ = w.role("hypothesis")
    s, record, sent = w.services[node], w.registry.record_checkpoint, []

    def down(cp):
        sent.append(cp)
        raise RuntimeError("no validator could be reached")
    assert w.leave(w.envelope("hypothesis")) == "accepted"
    monkeypatch.setattr(w.registry, "record_checkpoint", down)
    s.step()
    record(sent[0])
    s.step()
    s.step()
    assert len(sent) == 1 and next(iter(s.done.values())).recorded


def test_an_artifact_that_is_not_the_recorded_one_still_needs_its_signature(make):
    w = make()
    p = w.reply_of("hypothesis")["body"]["payload"]
    w.registry.record_checkpoint(p["checkpoint"])
    node, grant = w.role("review")
    art = SignedArtifact(**p["artifact"])
    for bad in (replace(art, body={**art.body, "content_hash": "sha256:" + "0" * 64}), replace(art, signer=node)):
        with pytest.raises(ValueError, match="invalid signature"):
            w.fed.nodes[node].review(w.tasks[1], bad, w.wid, 3, p["checkpoint"]["checkpoint_id"], grant_id=grant)


def test_a_silent_node_loses_its_role_at_its_deadline(make):
    w = make()
    wid = w.assign(2)
    node, _ = w.role("hypothesis", wid)
    w.asleep = {node}
    view = w.tasks[2].public_view()
    before = w.registry.height
    got = w.fed.workflow._contribute(wid, "hypothesis", "solve", {
        "task_id": view["task_id"], "task": view, "sequence": 1, "artifact_type": "hypothesis"})
    wf = w.registry.workflow(wid)
    assert got is not None and [(x["node_id"], x["reason"]) for x in wf.withdrawals] == [(node, "missed_deadline")]
    assert w.registry.height > before + 50 and wf.holder("hypothesis")["node_id"] != node


@pytest.mark.parametrize("by", ["suspendNode", "stopWorkflow"])
def test_a_run_moves_on_when_what_it_waits_for_is_stopped(make, by):
    w = make()
    wid = w.assign(2)
    node, _ = w.role("hypothesis", wid)
    w.asleep, pause, height = {node}, w.fed.bus.sleep, w.registry.height

    def then(s: float) -> None:
        pause(s)
        if w.looks == 2:
            _pass(w, by, w.by_validators(node) if by == "suspendNode" else stop(w, wid))
    w.fed.bus.sleep = then
    view = w.tasks[2].public_view()
    got = w.fed.workflow._contribute(wid, "hypothesis", "solve", {
        "task_id": view["task_id"], "task": view, "sequence": 1, "artifact_type": "hypothesis"})
    wf = w.registry.workflow(wid)
    if by == "stopWorkflow":
        assert got is None and wf.stopped["incident_id"] == WHY["incident_id"]
    else:
        assert got is not None and [x["reason"] for x in wf.withdrawals] == ["suspended"]
    assert w.registry.height < height + 30  # long before the deadline


def test_a_request_with_no_gateway_for_its_grant_is_refused_at_once(make):
    w = make()
    with pytest.raises(TransportError, match="no gateway serves the grant"):
        w.fed.bus.request(w.envelope("hypothesis", wid=w.before, nth=0))


# -- item 15: the task --------------------------------------------------------------------------------------------

def test_a_node_works_on_the_task_the_ledger_names_and_no_other(make):
    w = make()
    node = w.fed.nodes[w.role("hypothesis")[0]]
    seen = []
    solve = node.provider.solve
    node.provider.solve = lambda task, sample=0: seen.append(task) or solve(task, sample=sample)
    body = w.envelope("hypothesis")["body"]
    node.tasks = {}
    node.handle(body)
    assert seen[-1] == Task.from_public_view(w.tasks[1].public_view()) and seen[-1].public_view() == w.tasks[1].public_view()
    assert seen[-1].mock == seen[-1].reference == {} and seen[-1].verifier == {"type": "none"}
    node.tasks = {w.tasks[1].task_id: w.tasks[0]}  # another task under the same id
    node.handle(body)
    assert len(seen) == 2 and seen[-1].prompt == w.tasks[1].prompt
    n = len(seen)
    other = w.envelope("hypothesis", nth=0)["body"]
    with pytest.raises(ValueError, match="is not the one workflow"):
        node.handle(other)
    assert len(seen) == n
    with pytest.raises(MessageRefused, match="wrong_resource"):  # and its service would not have taken it
        check_message(w.registry.machine, w.envelope("hypothesis", nth=0))


def test_the_tests_shown_with_a_code_task_reach_the_node():
    t = Task("c1", "code", "write f", "python", {"type": "pytest", "tests": "def test(): pass"}, {"answer": "x"})
    assert Task.from_public_view(t.public_view()).public_view() == t.public_view()


# -- check 16: the same results ------------------------------------------------------------------------------------

def _but_heights(rows: list) -> list:
    """Blocks pass while a requester waits for its nodes, so a check is revealed and settled later."""
    for _, record, _, withdrawals in rows:
        for o in (record.get("outcomes") or {}).values():
            o.update(revealed_at=0, settled_at=0)
        for x in withdrawals:
            x.pop("height", None)
    return rows


@pytest.mark.parametrize(("name", "acceptance", "third"), [("math-120", "default", False),
                                                           ("nocheck-explore", "high_stakes", True)])
def test_results_are_the_same_as_on_the_bus_in_one_process(monkeypatch, name, acceptance, third):
    tasks = load_tasks(ROOT / "benchmarks" / f"{name}.jsonl")[3:11]

    def rows(kind) -> list:
        w = kind(monkeypatch, 2, limits=EIGHT)
        try:
            for t in tasks:
                for n in w.fed.nodes.values():
                    n.tasks[t.task_id] = t
            w.fed.workflow.selection = replace(w.fed.workflow.selection, acceptance=acceptance)
            out = _but_heights(_rows(w, tasks))
            if kind is Mailed:
                w.settled()
                assert w.said == [] and len(w.gateways[0].box) == len(w.gateways[1].box) == 0  # each has ended
            return out
        finally:
            w.close()
    got, expected = rows(Mailed), rows(Net)
    assert got == expected and any("corroboration" in roles for roles, *_ in got) == third


def test_a_node_takes_one_look_in_a_thread_of_its_own_and_stops_when_told(make):
    w = make()
    node, _ = w.role("hypothesis")
    s = w.services[node]
    t = threading.Thread(target=s.run, args=(0.05,))
    t.start()
    s.stopping.set()
    t.join(timeout=10)
    assert not t.is_alive()

"""Authorization gateways (ADR 0010, §5 checks 1 to 9).

A federation's ledger is ordered in process, with four genesis validators on four operators. Each
gateway follows it through a replica of its own, which a test can cut off from the chain, and reads a
clock the test sets. The same on CometBFT validators: ``test_cometbft_gateway``.
"""

from __future__ import annotations

import copy
import importlib
import json
import threading
from dataclasses import replace
from pathlib import Path

import pytest
from test_validators import key, raw

from dgi import config as config_module
from dgi.artifacts import ArtifactStore
from dgi.canonical import canonical_bytes, content_hash, hash_value
from dgi.config import _key, build_federation, load_config
from dgi.consensus import ConsensusParams, Genesis, Validator
from dgi.gateway import (
    ACTIONS,
    ALLOWED,
    CALL_MODEL,
    COLLECT_ARTIFACT,
    PENDING,
    READ_ARTIFACT,
    REFUSED,
    WRITE_ARTIFACT,
    Gateway,
    GatewayPolicy,
    GatewayRefused,
    LogError,
    NodeAccess,
    NoticeRefused,
    OrdererSource,
    PolicyError,
    ReconcileError,
    build_request,
    reconcile,
)
from dgi.gateway.log import EVENT_PURPOSE, EventLog
from dgi.nodes import (
    BY_VALIDATORS,
    build_exit_node,
    build_reinstate,
    build_revoke,
    build_rotate_key,
    build_suspend,
)
from dgi.orderer import Application, Block, BlockStore
from dgi.registry import build_withdrawal_request
from dgi.rules import operation_id
from dgi.tasks import load_tasks
from dgi.validators import build_approval, build_exit, proposal_id

gateway_reconcile = importlib.import_module("dgi.gateway.reconcile")  # the package's name is the function
ROOT = Path(__file__).resolve().parent.parent
REASON = "sha256:" + "ab" * 32
START = 1_800_000_000_000
INTERVAL = 1_000  # block_interval_ms, the genesis default
DEADLINE = 60
VKEYS = [key(f"validator-{i}") for i in range(4)]
OKEYS = [key(f"operator-{i}") for i in range(4)]
SEQUENCE = {"hypothesis": 1, "derivation": 2, "review": 3}


class Follower:
    """A replica that runs the chain's blocks when asked, as ``NetworkOrderer`` does, unless cut off."""

    def __init__(self, chain, genesis: Genesis, app: Application | None = None) -> None:
        self.chain, self.genesis, self.network_id = chain, genesis, genesis.chain_id
        self.app = app or Application(genesis.chain_id, BlockStore(None, genesis.chain_id, "application"), None,
                                      genesis=genesis)
        self.down = False

    def follow(self) -> None:
        if self.down:
            raise ConnectionRefusedError("cut off")
        while self.app.info()[0] < self.chain.app.info()[0]:
            self.app.finalize_block(Block.from_dict(self.chain.engine.get(self.app.info()[0] + 1)))
            self.app.commit()

    def submit(self, tx: str):
        if self.down:
            raise ConnectionRefusedError("cut off")
        return self.chain.submit(tx)


class World:
    """A chain with a workflow assigned, and gateways following it."""

    clock = True  # blocks come only when asked for; else one for each operation

    def __init__(self, monkeypatch, n: int = 1, *, params: ConsensusParams | None = None, **policy) -> None:
        cfg = load_config(ROOT / "configs" / "pool-mock.toml")
        self.cfg = replace(cfg, selection=replace(cfg.selection, deadline=DEADLINE))
        made = {}

        def genesis(chain_id, **kw):
            kw = kw if params is None else {**kw, "params": params}
            made["it"] = Genesis(chain_id, tuple(Validator(raw(k), 10) for k in VKEYS), validator_operators=tuple(
                (raw(k).hex(), f"val-op-{i}", OKEYS[i].public) for i, k in enumerate(VKEYS)), **kw)
            return made["it"]

        monkeypatch.setattr(config_module, "Genesis", genesis)
        self.tasks = load_tasks(ROOT / "benchmarks" / "math-120.jsonl")[:3]
        self.fed = build_federation(self.cfg, self.tasks, clock=self.clock)
        self.genesis = made["it"]
        self.registry, self.chain, self.net = self.fed.registry, self.fed.registry.orderer, self.fed.registry.network_id
        self.wid = self.assign(0)
        self.now = START
        self.keys = [key(f"gateway-{i}") for i in range(n)]
        self.policy = GatewayPolicy(self.net, tuple((f"gw-{i}", k.public) for i, k in enumerate(self.keys)), **policy)
        self.store = ArtifactStore()
        self.followers = [Follower(self.chain, self.genesis) for _ in range(n)]
        self.gateways = [self.gateway(i) for i in range(n)]
        # A gateway does not know how old the first height it sees is: it allows nothing until the next.
        for g in self.gateways:
            g.sync()
        self.blocks()

    def gateway(self, i: int = 0, **kw) -> Gateway:
        return Gateway(self.policy, f"gw-{i}", self.keys[i], OrdererSource(self.followers[i]), store=self.store,
                       clock=lambda: self.now, **kw)

    @property
    def gw(self) -> Gateway:
        return self.gateways[0]

    def assign(self, task: int) -> str:
        wid = self.fed.workflow._workflow_id(self.tasks[task])
        self.fed.workflow._assign(self.tasks[task], wid)
        return wid

    def role(self, role: str, wid: str | None = None) -> tuple[str, str]:
        wf = self.registry.workflow(wid or self.wid)
        node = wf.holder(role)["node_id"]
        return node, self.registry.active_grant(wf, role, node)

    def task_hash(self, task: int = 0) -> str:
        return hash_value(self.tasks[task].public_view())

    def request(self, role: str = "hypothesis", action: str = CALL_MODEL, resource: str | None = None, *, gw: int = 0,
                signer=None, wid: str | None = None, **over) -> dict:
        node, grant = self.role(role, wid)
        gateway = self.gateways[gw]
        view = gateway.view()
        fields = {"gateway_id": gateway.gateway_id, "node_id": node, "workflow_id": wid or self.wid, "grant_id": grant,
                  "action": action, "resource": resource or self.task_hash(),
                  "sequence": gateway.next_sequence(over.get("node_id", node)),
                  "authorization_epoch": view.epoch, "valid_until": (view.upper or view.height) + 50, **over}
        return build_request(over.pop("network_id", self.net), key=signer or self.fed.nodes[fields["node_id"]].key,
                             **{k: v for k, v in fields.items() if k != "network_id"})

    def ask(self, role: str = "hypothesis", action: str = CALL_MODEL, resource: str | None = None, **kw):
        d = self.gateways[kw.get("gw", 0)].decide(self.request(role, action, resource, **kw))
        return d.outcome, d.reason

    def contribute(self, role: str, wid: str | None = None) -> str:
        """Record the role's checkpoint on the ledger; its content hash."""
        wid = wid or self.wid
        node, grant = self.role(role, wid)
        out = self.fed.nodes[node].produce(workflow_id=wid, artifact_type=role, content={"answer": f"{role} of {wid}"},
                                           sequence=SEQUENCE[role], parents=[], role=role, grant_id=grant)
        self.registry.record_checkpoint(out.checkpoint)
        self.store.put(canonical_bytes(out.content))
        return out.artifact.content_hash

    def okey(self, node: str):
        op = self.registry.node(node).operator_id
        return op, _key(self.cfg, None, f"operator-{op}")

    def suspend(self, node: str, **kw) -> dict:
        op, okey = self.okey(node)
        return build_suspend(self.net, node_id=node, operator_id=op, operator_key=okey, reason_hash=REASON,
                             version=self.registry.node(node).operator_version, **kw)

    def by_validators(self, node: str, until: int = 40, valid: int = 30) -> dict:
        h = self.registry.height
        return build_suspend(self.net, node_id=node, operator_id="val-op-0", operator_key=OKEYS[0], reason_hash=REASON,
                             version=self.registry.node(node).validators_version, authority=BY_VALIDATORS,
                             until=h + until, valid_until=h + valid)

    def approvals(self, operation: str, payload: dict, *who: int) -> list[dict]:
        pid = proposal_id(operation, payload["body"])
        return [build_approval(self.net, proposal_id=pid, validator_key=VKEYS[i]) for i in who]

    def cut(self, down: bool = True) -> None:
        for f in self.followers:
            f.down = down

    def blocks(self, n: int = 1) -> None:
        """Blocks, at the pace of the genesis, each seen by every gateway that is not cut off."""
        for _ in range(n):
            self.now += INTERVAL
            self.registry.advance(1)
            for g in self.gateways:
                g.sync()

    def report(self, **kw) -> dict:
        logs = {g.gateway_id: g.log.lines for g in self.gateways}
        return reconcile(self.genesis, self.chain.app.store.records(), self.policy, kw.pop("logs", logs), **kw)


@pytest.fixture
def world(monkeypatch):
    return World(monkeypatch)


# -- check 1: grants --------------------------------------------------------------------------------

def test_a_use_is_allowed_only_under_an_active_grant_of_its_subject_for_its_task(world):
    w = world
    assert w.ask() == (ALLOWED, "authorized")
    assert w.ask(grant_id="no-such-grant") == (REFUSED, "unknown_grant")
    assert w.ask(workflow_id="no-such-workflow") == (REFUSED, "unknown_grant")
    assert w.ask(resource=w.task_hash(1)) == (REFUSED, "wrong_resource")
    other = w.role("derivation")[0]
    assert w.ask(node_id=other) == (REFUSED, "not_the_subject")  # the hypothesis's grant, signed by another node
    request = w.request()
    w.contribute("hypothesis")
    assert w.gw.decide(request).reason == "grant_over"  # used: the contribution is recorded


def test_a_grant_ends_when_its_role_moves_to_another_node(world):
    w = world
    node, grant = w.role("hypothesis")
    assert w.ask() == (ALLOWED, "authorized")
    w.registry.record_withdrawal(w.registry.prepare_withdrawal(build_withdrawal_request(
        network_id=w.net, workflow_id=w.wid, role="hypothesis", node_id=node, reason="no_answer", signer_kind="node",
        signer_id=node, key=w.fed.nodes[node].key)))
    w.blocks()
    assert w.role("hypothesis")[0] != node
    assert w.ask(node_id=node, grant_id=grant) == (REFUSED, "grant_over")
    assert w.ask() == (ALLOWED, "authorized")  # the node the role moved to


def test_a_request_that_is_not_the_nodes_or_not_for_now_is_refused(world):
    w = world
    good = w.request()
    for change in ({"extra": 1}, {"sequence": True}, {"sequence": 1.0}, {"resource": good["body"]["resource"] + "\n"},
                   {"action": "delete_artifact"}):
        bad = {**good, "body": {**good["body"], **change}}
        assert w.gw.decide(bad).outcome == REFUSED and w.gw.decide(bad).receipt is None
    for bad in (None, [], {}, {"body": {}}, {**good, "signature": 7}, {**good, "signature": "x"}):
        assert w.gw.decide(bad).outcome == REFUSED
    assert w.ask(signer=key("someone")) == (REFUSED, "unauthenticated")
    assert w.ask(gateway_id="gw-9") == (REFUSED, "misaddressed")
    assert len(w.gw.log.lines) == 1  # nothing is logged for what no node signed
    first = w.gw.decide(good)
    assert first.outcome == ALLOWED
    # The last request again gets its receipt, and counts for nothing (ADR 0011 §3.2 item 11); an older one, nothing.
    assert w.gw.decide(good) == first and len(w.gw.log.lines) == 2
    assert w.ask() == (ALLOWED, "authorized")
    assert w.gw.decide(good).reason == "replayed" and len(w.gw.log.lines) == 3
    top = w.gw.view().upper
    assert w.ask(valid_until=top) == (REFUSED, "request_expired")
    assert w.ask(valid_until=top + w.policy.request_window + 1) == (REFUSED, "request_window")


def test_the_receipt_is_the_signed_event_and_no_later_change_reaches_the_log(world):
    request = world.request()
    receipt = world.gw.decide(request).receipt
    assert receipt == world.gw.log.lines[-1]
    from dgi.keys import verify
    assert verify(world.keys[0].public, world.net, EVENT_PURPOSE, receipt["event"], receipt["signature"])
    request["body"]["action"] = READ_ARTIFACT
    assert world.gw.log.lines[-1]["event"]["body"]["request"]["body"]["action"] == CALL_MODEL


def test_what_is_stored_or_run_is_what_was_asked_for(world):
    w = world
    data = b"an answer"
    with pytest.raises(GatewayRefused, match="another action or resource"):
        w.gw.write_artifact(w.request(action=WRITE_ARTIFACT, resource=content_hash(b"else")), data)
    with pytest.raises(GatewayRefused, match="another action"):
        w.gw.call_model(w.request(action=WRITE_ARTIFACT, resource=content_hash(data)), lambda: 1)
    assert w.gw.write_artifact(w.request(action=WRITE_ARTIFACT, resource=content_hash(data)), data) == content_hash(data)
    ran = []
    with pytest.raises(GatewayRefused):
        w.gw.call_model(w.request(resource=w.task_hash(1)), lambda: ran.append(1))
    assert ran == [] and w.gw.call_model(w.request(), lambda: "said") == "said"


# -- check 2: blindness -------------------------------------------------------------------------------

def test_only_the_review_reads_and_only_its_own_workflows_hypothesis(world):
    w = world
    assert w.ask("review", READ_ARTIFACT, content_hash(b"x")) == (REFUSED, "not_recorded")
    hypothesis = w.contribute("hypothesis")
    w.blocks()
    assert w.ask("derivation", READ_ARTIFACT, hypothesis) == (REFUSED, "role_not_allowed")
    derivation = w.contribute("derivation")
    other = w.assign(1)
    elsewhere = w.contribute("hypothesis", other)
    w.blocks()
    assert w.ask("review", READ_ARTIFACT, derivation) == (REFUSED, "wrong_resource")
    assert w.ask("review", READ_ARTIFACT, elsewhere) == (REFUSED, "wrong_resource")
    assert w.ask("review", READ_ARTIFACT, hypothesis) == (ALLOWED, "authorized")
    assert ACTIONS[READ_ARTIFACT].roles == ("review",)  # so the third solver reads nothing either
    request = w.request("review", READ_ARTIFACT, hypothesis)
    assert json.loads(w.gw.read_artifact(request))["answer"] == f"hypothesis of {w.wid}"


# -- check 3: outage ----------------------------------------------------------------------------------

def test_in_an_outage_bounded_uses_continue_strict_ones_wait_and_a_grant_still_ends(monkeypatch):
    w = World(monkeypatch, limits={CALL_MODEL: 100, READ_ARTIFACT: 100, WRITE_ARTIFACT: 100, COLLECT_ARTIFACT: 4})
    hypothesis = w.contribute("hypothesis")
    w.blocks()
    w.cut()
    height = w.gw.view().height
    assert w.ask("review", READ_ARTIFACT, hypothesis) == (ALLOWED, "authorized")  # still recent
    w.now += w.policy.strict_max_age_ms + 1
    assert w.ask("review", READ_ARTIFACT, hypothesis) == (PENDING, "view_too_old")
    assert w.ask("derivation") == (ALLOWED, "authorized")
    # The last height at which the derivation could be recorded: nothing under its grant after it.
    wf = w.registry.workflow(w.wid)
    last = w.registry.role_deadline(wf, "derivation", w.role("derivation")[0])
    seen_at = w.gw.view().observed_at
    w.now = seen_at + (last - height - 2) * INTERVAL - 1
    assert w.gw.view().upper + 1 == last - 1 and w.ask("derivation") == (ALLOWED, "authorized")
    w.now = seen_at + (last - height - 1) * INTERVAL - 1
    assert w.gw.view().upper + 1 == last and w.ask("derivation") == (ALLOWED, "authorized")
    w.now += 1
    assert w.ask("derivation") == (REFUSED, "grant_over") and w.gw.view().height == height
    # What the ledger is known to refuse stays refused, not pending, however old the view.
    assert w.ask("derivation", READ_ARTIFACT, hypothesis) == (REFUSED, "grant_over")


def test_the_upper_height_is_never_below_the_chain(world):
    """Blocks at the genesis's pace while the gateway is cut off: U stays at or above the real height."""
    w = world
    w.blocks()
    w.cut()
    for _ in range(12):
        w.now += INTERVAL
        w.registry.advance(1)
        assert w.gw.view().upper >= w.registry.height


def test_a_node_that_has_seen_a_later_epoch_makes_a_strict_use_wait(world):
    w = world
    hypothesis = w.contribute("hypothesis")
    w.blocks()
    ahead = w.gw.view().epoch + 1
    assert w.ask("review", READ_ARTIFACT, hypothesis, authorization_epoch=ahead) == (PENDING, "view_behind_request")
    assert w.ask("derivation", authorization_epoch=ahead) == (ALLOWED, "authorized")


def test_a_view_of_unknown_age_allows_nothing(world):
    """A gateway started during an outage doesn't know how long its replica has been behind."""
    w = world
    w.blocks()
    w.cut()
    late = w.gateway()
    request = w.request()
    assert late.decide(request).outcome == PENDING and late.view().upper is None
    w.cut(False)
    w.blocks()
    late.sync()
    fresh = build_request(w.net, key=w.fed.nodes[request["body"]["node_id"]].key, **{
        **{k: v for k, v in request["body"].items() if k != "network_id"}, "sequence": 2})
    assert late.decide(fresh).outcome == ALLOWED


# -- check 4: limits ----------------------------------------------------------------------------------

def test_the_shares_add_up_to_the_limit():
    for n in range(1, 8):
        gateways = tuple((f"g{i}", key(f"g{i}").public) for i in range(n))
        for limit in range(1, 20):
            p = GatewayPolicy("net", gateways, {a: limit for a in ACTIONS})
            shares = [p.share(g, CALL_MODEL) for g, _ in gateways]
            assert sum(shares) == limit and max(shares) - min(shares) <= 1


@pytest.mark.parametrize(("n", "limit"), [(1, 3), (3, 7), (4, 2)])
def test_gateways_cut_off_from_each_other_never_exceed_the_limit(monkeypatch, n, limit):
    w = World(monkeypatch, n=n, limits={CALL_MODEL: limit, READ_ARTIFACT: 1, WRITE_ARTIFACT: 1, COLLECT_ARTIFACT: 4})
    w.blocks()
    w.cut()
    allowed, errors = set(), []

    def hammer(i: int) -> None:
        try:
            for _ in range(6):  # two threads a gateway: one request made twice is one use, with one receipt
                d = w.gateways[i].decide(w.request(gw=i))
                if d.outcome == ALLOWED:
                    allowed.add((i, d.receipt["event"]["seq"]))
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=hammer, args=(i,)) for i in range(n) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and len(allowed) == limit
    assert {i: sum(g == i for g, _ in allowed) for i in range(n)} == {i: w.policy.share(f"gw-{i}", CALL_MODEL) for i in range(n)}
    w.cut(False)
    w.blocks(3)
    assert w.report()["limits_exceeded"] == []


# -- check 5: notices -----------------------------------------------------------------------------------

def _operator_notice(w: World, operation: str, node: str) -> dict:
    op, okey = w.okey(node)
    version = w.registry.node(node).operator_version
    if operation == "suspendNode":
        return w.suspend(node)
    if operation == "exitNode":
        return build_exit_node(w.net, node_id=node, operator_id=op, operator_key=okey, version=version)
    return build_rotate_key(w.net, node_id=node, operator_id=op, operator_key=okey, new_key=key("rotated"),
                            version=version)


@pytest.mark.parametrize("operation", ["suspendNode", "exitNode", "rotateKey"])
def test_an_operators_restriction_holds_before_the_chain_has_it(world, operation):
    w = world
    w.blocks()
    w.cut()
    node, _ = w.role("hypothesis")
    payload = _operator_notice(w, operation, node)
    assert w.ask() == (ALLOWED, "authorized") and w.gw.sender_key(node) is not None
    request = w.request()
    nid = w.gw.accept_notice(operation, payload)
    assert w.gw.decide(request).reason == "restricted_by_notice" and w.gw.sender_key(node) is None
    if operation == "rotateKey":  # the new key is not taken either, until its block
        assert w.ask(signer=key("rotated")) == (REFUSED, "unauthenticated")
    assert w.ask("derivation") == (ALLOWED, "authorized")  # no one else is touched
    with pytest.raises(NoticeRefused, match="already"):
        w.gw.accept_notice(operation, payload)
    assert w.gw.relay() == 0  # nowhere to send it yet
    w.cut(False)
    assert w.gw.relay() == 1
    w.blocks()
    assert w.gw.notices == {} and w.gw.log.lines[-1]["event"]["body"]["outcome"] == "answered"
    if operation == "rotateKey":
        assert w.ask(signer=key("rotated")) == (ALLOWED, "authorized")
    else:
        assert w.ask() == (REFUSED, "node_inactive")
    row = w.report()["notices"][0]
    assert row["id"] == nid and row["settled"] == "answered" and row["recorded_at"] == w.registry.height


def test_a_suspension_by_the_validators_needs_more_than_two_thirds(world):
    w = world
    w.blocks()
    w.cut()
    node, _ = w.role("hypothesis")
    payload = w.by_validators(node)
    good = w.approvals("suspendNode", payload, 0, 1, 2)
    with pytest.raises(NoticeRefused, match="more than two thirds"):
        w.gw.accept_notice("suspendNode", payload, good[:2])
    with pytest.raises(NoticeRefused, match="more than two thirds"):  # one validator three times is one
        w.gw.accept_notice("suspendNode", payload, [good[0]] * 3)
    forged = {**good[2], "signature": good[1]["signature"]}
    with pytest.raises(NoticeRefused, match="not signed by an active validator"):
        w.gw.accept_notice("suspendNode", payload, [*good[:2], forged])
    elsewhere = w.approvals("suspendNode", w.by_validators(node, until=41), 2)
    with pytest.raises(NoticeRefused, match="not one of this proposal"):
        w.gw.accept_notice("suspendNode", payload, good[:2] + elsewhere)
    assert w.ask() == (ALLOWED, "authorized")
    w.gw.accept_notice("suspendNode", payload, good)
    assert w.ask() == (REFUSED, "restricted_by_notice")
    w.cut(False)
    for _ in range(3):  # the proposal, then its approvals
        w.gw.relay()
        w.blocks()
    assert w.registry.machine.node_status(node) == "Suspended" and w.gw.notices == {}
    assert w.ask() == (REFUSED, "node_inactive")


def test_approvals_the_ledger_holds_count_and_a_revocation_stops_one_grant(world):
    w = world
    node, grant = w.role("hypothesis")
    payload = build_revoke(w.net, operator_id="val-op-0", operator_key=OKEYS[0], workflow_id=w.wid, grant_id=grant,
                           reason_hash=REASON, valid_until=w.registry.height + 30)
    approvals = w.approvals("revokeCapability", payload, 0, 1, 2)
    w.registry._append("revokeCapability", payload)
    w.registry._append("approveValidatorChange", approvals[0])
    w.registry._append("approveValidatorChange", approvals[1])
    w.blocks()
    w.cut()
    unsigned = {**payload, "operator_signature": approvals[0]["signature"]}
    with pytest.raises(NoticeRefused, match="not signed by its proposer"):
        w.gw.accept_notice("revokeCapability", unsigned, approvals[2:])
    w.gw.accept_notice("revokeCapability", payload, approvals[2:])
    assert w.ask() == (REFUSED, "restricted_by_notice")
    assert w.gw.sender_key(node) is not None  # the grant, not the node
    w.cut(False)
    w.gw.relay()
    w.blocks()
    assert w.gw.notices == {} and w.ask(grant_id=grant, node_id=node) == (REFUSED, "grant_revoked")


def test_what_the_ledger_would_not_apply_is_no_notice(world):
    w = world
    node, _ = w.role("hypothesis")
    op, okey = w.okey(node)
    good = w.suspend(node)
    lift = build_reinstate(w.net, node_id=node, operator_id=op, operator_key=okey, reason_hash=REASON, version=0)
    stale = build_suspend(w.net, node_id=node, operator_id=op, operator_key=okey, reason_hash=REASON, version=1)
    foreign = build_suspend("another-net", node_id=node, operator_id=op, operator_key=okey, reason_hash=REASON,
                            version=0)
    for operation, payload, match in (
            ("reinstateNode", lift, "does not restrict"), ("registerNode", good, "does not restrict"),
            ("suspendNode", stale, "version"), ("suspendNode", foreign, "different network"),
            ("suspendNode", {**good, "operator_signature": "x"}, "signature"), ("suspendNode", None, "malformed"),
            ("suspendNode", {"body": {"a": 1.5}}, "malformed"), ("suspendNode", {"body": {}}, "malformed"),
            ("exitNode", good, "malformed")):
        with pytest.raises(NoticeRefused, match=match):
            w.gw.accept_notice(operation, payload)
    with pytest.raises(NoticeRefused, match="takes no approvals"):
        w.gw.accept_notice("suspendNode", good, [{}])
    assert w.ask() == (ALLOWED, "authorized") and w.gw.notices == {}


def test_a_notice_settles_when_the_operator_did_something_else_and_lapses_if_nothing_comes(monkeypatch):
    w = World(monkeypatch, notice_ttl=5)
    node, _ = w.role("hypothesis")
    w.gw.accept_notice("suspendNode", w.suspend(node))
    w.registry._append("rotateKey", _operator_notice(w, "rotateKey", node))  # at the same version
    w.blocks()
    assert w.gw.log.lines[-1]["event"]["body"]["outcome"] == "answered"
    assert w.ask(signer=key("rotated")) == (ALLOWED, "authorized")
    w.gw.accept_notice("suspendNode", w.suspend(node))
    w.blocks(4)
    assert w.ask(signer=key("rotated")) == (REFUSED, "restricted_by_notice")
    w.blocks(1)
    assert w.gw.log.lines[-1]["event"]["body"]["outcome"] == "lapsed"
    assert w.ask(signer=key("rotated")) == (ALLOWED, "authorized")
    assert [n["recorded_at"] for n in w.report()["notices"]] == [None, None]


def test_no_heights_no_end_to_a_restriction(world):
    """A notice and a suspension end at committed heights: an outage ends neither."""
    w = world
    node, _ = w.role("hypothesis")
    payload = w.by_validators(node, until=8, valid=5)
    w.gw.accept_notice("suspendNode", payload, w.approvals("suspendNode", payload, 0, 1, 2))
    w.blocks()
    w.cut()
    w.now += 1000 * INTERVAL
    assert w.ask() == (REFUSED, "restricted_by_notice")
    w.cut(False)
    w.blocks(6)
    assert w.gw.notices == {}


# -- check 6: the log -------------------------------------------------------------------------------------

def _restart(w: World, path: Path, **kw) -> Gateway:
    w.gateways[0].close()
    w.gateways[0] = w.gateway(log_path=path, **kw)
    w.gateways[0].sync()
    return w.gateways[0]


def test_a_restart_remembers_counters_sequences_notices_and_the_view(monkeypatch, tmp_path):
    w = World(monkeypatch, limits={CALL_MODEL: 3, READ_ARTIFACT: 1, WRITE_ARTIFACT: 1, COLLECT_ARTIFACT: 4})
    path = tmp_path / "log.jsonl"
    _restart(w, path)
    w.blocks()
    old = w.request()
    assert w.gw.decide(old).outcome == ALLOWED
    last = w.request()
    receipt = w.gw.decide(last).receipt
    node, _ = w.role("derivation")
    nid = w.gw.accept_notice("suspendNode", w.suspend(node))
    w.cut()
    before = w.gw.view()
    w.now += 3 * INTERVAL
    _restart(w, path)
    assert w.gw.decide(old).reason == "replayed" and list(w.gw.notices) == [nid]
    assert w.gw.decide(last).receipt == receipt  # the last one, again: the same receipt, and no other use
    # The age of the view goes on from where it was: the restart does not make it new.
    assert w.gw.view().observed_at == before.observed_at and w.gw.view().upper == before.upper + 3
    assert w.ask() == (ALLOWED, "authorized") and w.ask() == (REFUSED, "share_used")
    assert w.ask("derivation") == (REFUSED, "restricted_by_notice")


def test_a_torn_last_line_is_dropped_and_any_other_damage_is_refused(world, tmp_path):
    w = world
    path = tmp_path / "log.jsonl"
    _restart(w, path)
    w.blocks()
    for _ in range(3):
        w.ask()
    w.gw.close()
    whole = path.read_bytes()
    path.write_bytes(whole + b'{"event":{"torn')
    assert len(_restart(w, path).log.lines) == 4 and path.read_bytes() == whole
    w.gw.close()
    lines = whole.splitlines(keepends=True)
    damaged = {
        "edited": whole.replace(b'"outcome":"allowed"', b'"outcome":"refused"', 1),
        "reordered": b"".join([lines[0], lines[2], lines[1], lines[3]]),
        "missing": b"".join([lines[0], lines[2], lines[3]]),
        "not json": lines[0] + b"garbage\n" + lines[1],
        "another spelling": whole.replace(b'{"event"', b'{ "event"', 1),
    }
    for what, data in damaged.items():
        path.write_bytes(data)
        with pytest.raises(LogError):
            w.gateway(log_path=path)
        assert path.read_bytes() == data, what  # left as it was found


def test_a_log_has_one_process_and_one_policy(world, tmp_path):
    w = world
    path = tmp_path / "log.jsonl"
    _restart(w, path)
    with pytest.raises(LogError, match="another process"):
        w.gateway(log_path=path)
    w.gw.close()
    w.policy = replace(w.policy, notice_ttl=7)
    with pytest.raises(PolicyError, match="another policy"):
        w.gateway(log_path=path)
    with pytest.raises(PolicyError, match="another key"):
        Gateway(w.policy, "gw-0", key("x"), OrdererSource(w.followers[0]))


def test_a_log_older_than_its_witness_is_refused(world, tmp_path):
    w = world
    path, witness = tmp_path / "log.jsonl", tmp_path / "elsewhere" / "head"
    _restart(w, path, witness_path=witness)
    w.blocks()
    w.ask()
    old = path.read_bytes()
    w.ask()
    w.gw.close()
    path.write_bytes(old)  # restored from a copy: one use fewer
    with pytest.raises(LogError, match="rolled back"):
        w.gateway(log_path=path, witness_path=witness)
    w.gateway(log_path=path).close()  # without the witness, only a receipt shows it (check 8)


def test_a_write_that_fails_allows_nothing_and_stops_the_gateway(world, tmp_path, monkeypatch):
    w = world
    _restart(w, tmp_path / "log.jsonl")
    w.blocks()
    ran = []
    monkeypatch.setattr("os.fsync", lambda fd: (_ for _ in ()).throw(OSError("no space left on device")))
    with pytest.raises(LogError, match="no space"):
        w.gw.call_model(w.request(), lambda: ran.append(1))
    monkeypatch.undo()
    with pytest.raises(LogError, match="stopped"):
        w.gw.call_model(w.request(), lambda: ran.append(1))
    assert ran == []


# -- check 7: rollback of the view ---------------------------------------------------------------------------

def test_a_replica_behind_the_log_or_on_another_chain_allows_nothing(monkeypatch, tmp_path):
    w = World(monkeypatch)
    path = tmp_path / "log.jsonl"
    _restart(w, path)
    w.blocks(3)
    assert w.ask() == (ALLOWED, "authorized")
    node, _ = w.role("hypothesis")
    held = w.gw.view().height
    behind = Follower(w.chain, w.genesis)
    for h in range(1, held):  # restored from a copy one block old, and cut off
        behind.app.finalize_block(Block.from_dict(w.chain.engine.get(h)))
        behind.app.commit()
    behind.down = True
    w.followers[0] = behind
    _restart(w, path)
    assert w.ask() == (PENDING, "view_behind") and w.gw.sender_key(node) is None
    behind.down = False
    w.blocks()
    assert w.ask() == (ALLOWED, "authorized")

    # The same genesis, with other operations in its blocks: another chain.
    fork = World(monkeypatch)
    fork.assign(1)
    fork.blocks(20)
    w.followers[0] = fork.followers[0]
    _restart(w, path)
    lines = len(w.gw.log.lines)
    assert w.ask() == (REFUSED, "view_disputed") and w.gw.sender_key(node) is None
    with pytest.raises(NoticeRefused, match="view_disputed"):
        w.gw.accept_notice("suspendNode", w.suspend(node))
    assert len(w.gw.log.lines) == lines


def test_a_clock_set_back_allows_nothing_until_it_catches_up(world):
    w = world
    w.blocks()
    w.now -= 500  # a small step is taken as no time passing
    assert w.ask() == (ALLOWED, "authorized")
    w.now -= 60_000
    assert w.ask() == (PENDING, "clock_set_back")
    w.now += 61_000
    assert w.ask() == (ALLOWED, "authorized")


# -- check 8: reconciliation -----------------------------------------------------------------------------------

def _outcomes(report: dict) -> dict:
    return {k: v for k, v in report["outcomes"].items() if v}


def test_an_honest_log_is_reaffirmed_and_a_use_the_blocks_do_not_reach_is_unsettled(world):
    w = world
    w.blocks()
    w.ask()
    assert _outcomes(w.report()) == {"unsettled": 1}
    w.blocks(2)
    report = w.report()
    assert _outcomes(report) == {"reaffirmed": 1} and report["findings"] == []


@pytest.mark.parametrize("operation", ["suspendNode", "rotateKey"])
def test_a_restriction_the_gateway_could_not_see_is_overtaken_not_a_violation(world, operation):
    w = world
    w.blocks()
    w.cut()
    node, _ = w.role("hypothesis")
    w.registry._append(operation, _operator_notice(w, operation, node))  # the chain runs on without the gateway
    at = w.registry.height
    w.now += 5 * INTERVAL
    assert w.ask() == (ALLOWED, "authorized") and w.ask("derivation") == (ALLOWED, "authorized")
    w.cut(False)
    w.blocks(10)
    report = w.report()
    assert _outcomes(report) == {"reaffirmed": 1, "overtaken": 1}
    assert report["findings"][0]["node_id"] == node and report["findings"][0]["height"] == at


def _forge(w: World, change) -> dict[str, list[dict]]:
    """The gateway's log as a dishonest gateway would write it: ``change`` edits the events' bodies, and
    every line is numbered, chained and signed again."""
    out, prev = [], "sha256:" + "0" * 64
    bodies = [(e["event"]["kind"], copy.deepcopy(e["event"]["body"])) for e in w.gw.log.lines]
    for n, (kind, body) in enumerate(change(bodies), start=1):
        event = {"network_id": w.net, "gateway_id": "gw-0", "seq": n, "prev": prev, "kind": kind, "body": body}
        out.append({"event": event, "signature": w.keys[0].sign(w.net, EVENT_PURPOSE, event)})
        prev = hash_value(out[-1])
    return {"gw-0": out}


def test_what_a_faulty_gateway_allowed_is_a_violation(world):
    w = world
    hypothesis = w.contribute("hypothesis")
    w.blocks()
    w.ask("derivation", READ_ARTIFACT, hypothesis)  # refused: the derivation is blind
    w.ask("derivation")
    w.blocks(3)

    def allow(bodies):
        for _, b in bodies[1:]:
            b.update(outcome=ALLOWED, use=1)
        return bodies

    report = w.report(logs=_forge(w, allow))
    assert _outcomes(report) == {"reaffirmed": 1, "violation": 1}
    assert report["findings"][0]["reason"] == "role_not_allowed"

    def with_last(**view):
        def change(bodies):
            bodies[2][1]["view"].update(view)
            return [bodies[0], bodies[2]]
        return change

    def twice(bodies):
        return [bodies[0], bodies[2], copy.deepcopy(bodies[2])]

    def requested(**over):
        def change(bodies):
            bodies[2][1]["request"]["body"].update(over)
            return [bodies[0], bodies[2]]
        return change

    held = w.gw.log.lines[2]["event"]["body"]["view"]
    for change, outcome, reason in (
            (with_last(upper=held["height"]), "violation", "upper_height_too_low"),
            (with_last(observed_at=w.now + 10**6), "violation", "view_age_unknown"),
            (with_last(app_hash="sha256:" + "0" * 64), "disputed", "another_chain"),
            (requested(valid_until=9999), "violation", "unauthenticated"),
            (twice, "violation", "replayed")):
        finding = w.report(logs=_forge(w, change))["findings"][0]
        assert (finding["outcome"], finding["reason"]) == (outcome, reason)


def test_a_use_allowed_against_the_gateways_own_notice_is_a_violation(world):
    w = world
    w.blocks()
    node, _ = w.role("hypothesis")
    w.gw.accept_notice("suspendNode", w.suspend(node))
    w.ask()
    w.blocks(3)

    def allow(bodies):
        bodies[2][1].update(outcome=ALLOWED, use=1)
        return bodies

    finding = w.report(logs=_forge(w, allow))["findings"][0]
    assert (finding["outcome"], finding["reason"]) == ("violation", "allowed_against_a_notice")


def test_the_report_shows_limits_exceeded_missing_logs_and_lost_receipts(monkeypatch):
    w = World(monkeypatch, n=2, limits={CALL_MODEL: 2, READ_ARTIFACT: 1, WRITE_ARTIFACT: 1, COLLECT_ARTIFACT: 4})
    w.blocks()
    assert w.ask(gw=0) == (ALLOWED, "authorized") and w.ask(gw=1) == (ALLOWED, "authorized")
    receipt = w.gateways[1].log.lines[-1]
    second = w.request(gw=0)
    monkeypatch.setattr(GatewayPolicy, "share", lambda self, g, a: 5)  # a gateway that ignores its share
    assert w.gw.decide(second).outcome == ALLOWED
    monkeypatch.undo()
    w.blocks(3)
    whole = {g.gateway_id: g.log.lines for g in w.gateways}
    report = w.report(receipts=[receipt])
    assert [(x["limit"], x["uses"]) for x in report["limits_exceeded"]] == [(2, {"gw-0": 2, "gw-1": 1})]
    assert report["missing_logs"] == [] and report["receipts_not_in_a_log"] == []
    cut = {**whole, "gw-1": whole["gw-1"][:-1]}
    lost = w.report(logs=cut, receipts=[receipt])
    assert [(r["gateway_id"], r["seq"]) for r in lost["receipts_not_in_a_log"]] == [("gw-1", 2)]
    assert w.report(logs={"gw-0": whole["gw-0"]})["missing_logs"] == ["gw-1"]
    # The same report, whatever the order of the logs.
    backwards = dict(reversed(list(whole.items())))
    assert w.report(logs=backwards, receipts=[receipt]) == report
    with pytest.raises(ReconcileError, match="another policy"):
        reconcile(w.genesis, [], replace(w.policy, notice_ttl=3), whole)
    broken = [{**b, "txs": []} if b["txs"] else b for b in w.chain.app.store.records()]
    with pytest.raises(ReconcileError):
        reconcile(w.genesis, broken, w.policy, whole)


# -- check 9: the workflow -------------------------------------------------------------------------------------

def _run(cfg, tasks, **kw):
    fed = build_federation(cfg, tasks, **kw)
    return fed, [fed.workflow.run(t).record for t in tasks]


def test_a_federation_gives_the_same_records_through_a_gateway_and_its_log_is_reaffirmed(tmp_path):
    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    tasks = load_tasks(ROOT / "benchmarks" / "math-120.jsonl")[:6]
    _, plain = _run(cfg, tasks)
    fed, gated = _run(replace(cfg, gateway=True), tasks, state_dir=tmp_path)
    assert gated == plain
    gw = fed.gateway
    actions = [e["event"]["body"]["request"]["body"]["action"] for e in gw.log.lines[1:]]
    # Each of three roles calls its model and writes; the review also reads the hypothesis, and the requester
    # collects what the three wrote.
    assert {a: actions.count(a) for a in ACTIONS} == {CALL_MODEL: 18, WRITE_ARTIFACT: 18, READ_ARTIFACT: 6,
                                                      COLLECT_ARTIFACT: 18}
    report = reconcile(Genesis(cfg.network_id), fed.registry.orderer.app.store.records(), gw.policy,
                       {gw.gateway_id: gw.log.lines})
    assert _outcomes(report) == {"reaffirmed": 60} and report["limits_exceeded"] == []


def test_a_node_the_gateway_refuses_gives_no_answer_and_the_role_moves_on(tasks):
    cfg = replace(load_config(ROOT / "configs" / "pool-mock.toml"), gateway=True)
    fed = build_federation(cfg, tasks)
    real, stopped = fed.gateway.decide, []

    def decide(request):  # the first node to ask has used its share
        node = request["body"]["node_id"]
        if not stopped:
            stopped.append(node)
        if node in stopped:
            from dgi.gateway import Decision
            return Decision(REFUSED, "share_used")
        return real(request)

    fed.gateway.decide = decide
    result = fed.workflow.run(tasks[0])
    wf = fed.registry.any_workflow(result.workflow_id)
    assert wf.withdrawals[0]["node_id"] == stopped[0] and wf.withdrawals[0]["reason"] == "no_answer"
    assert stopped[0] not in result.roles.values()


def test_a_message_from_a_node_the_gateway_was_told_to_stop_is_refused(tasks):
    from dgi.transport import LocalBus, TransportError

    cfg = replace(load_config(ROOT / "configs" / "pool-mock.toml"), gateway=True)
    fed = build_federation(cfg, tasks)
    node = fed.nodes["node-a"]
    rec = fed.registry.node("node-a")
    env = LocalBus.envelope(node.network_id, node.key, "node-a", "node-b", "solve", {}, 1)
    fed.bus._check(env)
    fed.gateway.accept_notice("suspendNode", build_suspend(
        node.network_id, node_id="node-a", operator_id=rec.operator_id,
        operator_key=fed.operator_keys[rec.operator_id], reason_hash=REASON, version=0))
    assert fed.registry.is_active("node-a")  # the ledger does not have it yet
    env = LocalBus.envelope(node.network_id, node.key, "node-a", "node-b", "solve", {}, 1)
    with pytest.raises(TransportError, match="not an Active node"):
        fed.bus._check(env)


def test_the_command_reconciles_a_state_directory(tmp_path, capsys):
    from dgi.cli import main

    cfg = replace(load_config(ROOT / "configs" / "pool-mock.toml"), gateway=True)
    args = ["gateway-reconcile", "--state-dir", str(tmp_path), "--network-id", cfg.network_id]
    assert main(args) == 2
    _fed, _ = _run(cfg, load_tasks(ROOT / "benchmarks" / "math-120.jsonl")[:1], state_dir=tmp_path)
    capsys.readouterr()
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["outcomes"]["reaffirmed"] == 10
    path = tmp_path / "gateway" / "gateway-1.jsonl"
    path.write_bytes(path.read_bytes().replace(b"allowed", b"refused", 1))
    assert main(args) == 1
    # A log opened on the ledger's policies, beside a ledger that has none (ADR 0011).
    path.unlink()
    EventLog(cfg.network_id, "gateway-1", key("some-gateway-key"), path).append(
        "open", {"policy": None, "policy_hash": None})
    capsys.readouterr()
    assert main(args) == 1 and "the ledger has no gateway gateway-1" in capsys.readouterr().err


def test_the_gateway_table_takes_only_enabled(tmp_path):
    text = (ROOT / "configs" / "pool-mock.toml").read_text()
    for table, ok in (("enabled = true", True), ("enabled = 1", False), ("on = true", False)):
        path = tmp_path / "c.toml"
        path.write_text(f"{text}\n[gateway]\n{table}\n")
        if ok:
            assert load_config(path).gateway is True
        else:
            with pytest.raises(ValueError, match="gateway"):
                load_config(path)
    assert load_config(ROOT / "configs" / "pool-mock.toml").gateway is False


def test_node_access_is_a_store_for_one_grant(world):
    w = world
    w.blocks()
    node, grant = w.role("hypothesis")
    access = NodeAccess(w.gw, node, w.fed.nodes[node].key, w.wid, grant, epoch=w.gw.view().epoch)
    digest = access.put(b"mine")
    assert w.store.get(digest) == b"mine"
    with pytest.raises(GatewayRefused, match="role_not_allowed"):
        access.get(digest)


def test_a_node_asks_again_while_the_answer_is_pending_and_gives_up_in_the_end(world):
    """A gateway that has just started allows nothing until the next block: the node waits for it."""
    w = world
    w.gateways[0] = w.gateway()
    node, grant = w.role("hypothesis")
    pauses, ran = [], []

    def access(sleep, **kw):
        return NodeAccess(w.gw, node, w.fed.nodes[node].key, w.wid, grant, epoch=w.gw.view().epoch, sleep=sleep, **kw)

    def next_block(pause):
        pauses.append(pause)
        if len(pauses) == 3:
            w.blocks()

    assert access(next_block).call_model(w.task_hash(), lambda: ran.append(1) or "said") == "said"
    assert ran == [1] and pauses == [0.1, 0.2, 0.4]
    outcomes = [e["event"]["body"]["outcome"] for e in w.gw.log.lines[1:]]
    assert outcomes == [PENDING] * 3 + [ALLOWED]

    w.gateways[0] = w.gateway()  # and no block comes
    pauses.clear()
    with pytest.raises(GatewayRefused, match="pending: view_age_unknown"):
        access(pauses.append, patience=10.0).call_model(w.task_hash(), lambda: ran.append(2))
    assert ran == [1] and sum(pauses) == pytest.approx(10.0) and max(pauses) == 2.0


# -- Amendment 1 (ADR 0010 §10): a notice's authority is asked again on every height ----------------------------

def _exit_validator(w: World, i: int) -> None:
    rec = w.registry.machine.state.validators[VKEYS[i].public]
    w.registry._append("exitValidator", build_exit(w.net, operator_id=f"val-op-{i}", operator_key=OKEYS[i],
                                                   validator_key=VKEYS[i].public, last_change=rec["last_change"]))


def _row(report: dict) -> tuple:
    (row,) = report["notices"]
    return row["outcome"], row["reason"], row["settled"], row["applied_at"]


@pytest.mark.parametrize("operation", ["suspendNode", "revokeCapability"])
@pytest.mark.parametrize("left", [2, 0], ids=["an approver", "the proposer"])
def test_a_notice_whose_validators_have_left_the_set_ends_once_the_gateway_sees_it(world, operation, left):
    """Taken in an outage on the set the gateway last saw. The chain had moved on: caught up, it lets go."""
    w = world
    node, grant = w.role("hypothesis")
    if operation == "suspendNode":
        payload = w.by_validators(node, until=60, valid=50)
    else:
        payload = build_revoke(w.net, operator_id="val-op-0", operator_key=OKEYS[0], workflow_id=w.wid,
                               grant_id=grant, reason_hash=REASON, valid_until=w.registry.height + 50)
    # With the proposer gone, the three others still approve with all the power: only its own absence counts.
    approvals = w.approvals(operation, payload, *((0, 1, 2) if left else (0, 1, 2, 3)))
    w.cut()
    _exit_validator(w, left)
    w.registry.advance(4)
    w.now += 5 * INTERVAL
    w.gw.accept_notice(operation, payload, approvals)
    assert w.ask() == (REFUSED, "restricted_by_notice")  # it cannot know better yet
    w.cut(False)
    w.blocks()
    assert w.gw.notices == {} and w.gw.log.lines[-1]["event"]["body"]["outcome"] == "unauthorized"
    assert w.ask() == (ALLOWED, "authorized")
    with pytest.raises(NoticeRefused):
        w.gw.accept_notice(operation, payload, approvals)
    w.blocks(8)
    assert _row(w.report()) == ("overtaken", "unauthorized", "unauthorized", None)


def test_a_notice_needs_its_proposer_only_until_the_ledger_has_the_proposal(world):
    """All four approve. The proposer leaves: the other three are enough, if the proposal is recorded."""
    w = world
    node, _ = w.role("hypothesis")
    payload = w.by_validators(node, until=60, valid=50)
    approvals = w.approvals("suspendNode", payload, 0, 1, 2, 3)
    w.gw.accept_notice("suspendNode", payload, approvals)
    w.registry._append("suspendNode", payload)
    _exit_validator(w, 0)
    w.blocks(3)
    assert w.ask() == (REFUSED, "restricted_by_notice")
    for _ in range(3):
        w.gw.relay()
        w.blocks()
    assert w.registry.machine.node_status(node) == "Suspended" and w.gw.notices == {}
    outcome, _, settled, applied = _row(w.report())
    assert (outcome, settled) == ("reaffirmed", "answered") and applied > w.report()["notices"][0]["recorded_at"]


def test_another_open_proposal_for_the_node_does_not_end_a_notice(world):
    """The ledger takes any number for a subject (ADR 0012 §3.1 item 1), and one at a time from a proposer."""
    w = world
    node, _ = w.role("hypothesis")
    payload = w.by_validators(node, until=60, valid=50)
    w.gw.accept_notice("suspendNode", payload, w.approvals("suspendNode", payload, 0, 1, 2))
    other = build_suspend(w.net, node_id=node, operator_id="val-op-1", operator_key=OKEYS[1], reason_hash=REASON,
                          version=0, authority=BY_VALIDATORS, until=w.registry.height + 20,
                          valid_until=w.registry.height + 5)
    w.registry._append("suspendNode", other)
    w.blocks(3)
    assert w.registry.machine.check("suspendNode", payload, keep=False).applied
    assert w.ask() == (REFUSED, "restricted_by_notice")


def test_an_old_suspension_replayed_in_an_outage_ends_when_the_gateway_catches_up(world):
    """A suspension the operator has lifted since is on the ledger for anyone to replay."""
    w = world
    node, _ = w.role("hypothesis")
    payload = w.suspend(node)
    op, okey = w.okey(node)
    w.cut()
    w.registry._append("suspendNode", payload)
    w.registry._append("reinstateNode", build_reinstate(w.net, node_id=node, operator_id=op, operator_key=okey,
                                                        reason_hash=REASON, version=1))
    w.now += 3 * INTERVAL
    w.gw.accept_notice("suspendNode", payload)
    assert w.ask() == (REFUSED, "restricted_by_notice")
    w.cut(False)
    w.blocks()
    assert w.ask() == (ALLOWED, "authorized") and w.gw.notices == {}
    w.blocks(6)
    assert _row(w.report())[:3] == ("overtaken", "lifted", "answered")


def test_a_proposal_recorded_but_never_approved_is_not_reported_as_having_taken_effect(world):
    w = world
    node, _ = w.role("hypothesis")
    payload = w.by_validators(node, until=20, valid=6)
    w.gw.accept_notice("suspendNode", payload, w.approvals("suspendNode", payload, 0, 1, 2))
    w.registry._append("suspendNode", payload)  # and no approval is relayed
    w.blocks(10)
    row = w.report()["notices"][0]
    assert row["recorded_at"] is not None and row["applied_at"] is None and row["settled"] == "lapsed"


def test_a_notice_taken_or_dropped_against_the_ledger_is_a_violation(world):
    w = world
    node, _ = w.role("hypothesis")
    payload = w.by_validators(node)
    w.gw.accept_notice("suspendNode", payload, w.approvals("suspendNode", payload, 0, 1, 2))
    w.blocks(3)
    view = w.gw.view().record()
    w.blocks(3)

    def too_few(bodies):
        bodies[1][1]["notice"]["approvals"].pop()
        return bodies

    def longer(bodies):
        bodies[1][1]["notice"]["ends_at"] += 1
        return bodies

    def dropped(how):
        return lambda bodies: [*bodies, ("notice_settled", {"id": bodies[1][1]["notice"]["id"], "outcome": how,
                                                            "view": view, "at": w.now})]

    assert _row(w.report())[0] == "reaffirmed"
    for change, reason in ((too_few, "not_authorized"), (longer, "other_terms"), (dropped("answered"), "settled_wrongly"),
                           (dropped("lapsed"), "settled_wrongly"), (dropped("unauthorized"), "settled_wrongly")):
        assert _row(w.report(logs=_forge(w, change)))[:2] == ("violation", reason)


# -- fixes to Amendment 1's build (ADR 0010 §10.6) -----------------------------------------------------------------

@pytest.mark.parametrize("approved", [False, True])
def test_a_revocation_whose_workflow_has_retired_is_reconciled(monkeypatch, approved):
    """The owner's case: the proposal is recorded, the workflow ends and retires before the proposal does."""
    w = World(monkeypatch, params=ConsensusParams(workflow_retention=5, registration_window=3))
    machine, real, seen = w.registry.machine, w.registry.record_checkpoint, {}

    def record(checkpoint):
        if not seen:  # the workflow's roles are drawn, and nothing is contributed yet
            seen["wid"] = wid = next(i for i in machine.state.workflows if i != w.wid)
            _, seen["grant"] = w.role("hypothesis", wid)
            payload = build_revoke(w.net, operator_id="val-op-0", operator_key=OKEYS[0], workflow_id=wid,
                                   grant_id=seen["grant"], reason_hash=REASON, valid_until=w.registry.height + 200)
            seen["approvals"] = w.approvals("revokeCapability", payload, 0, 1, 2)
            w.gw.sync()
            w.gw.accept_notice("revokeCapability", payload, seen["approvals"])
            w.registry._append("revokeCapability", payload)
        real(checkpoint)
        if approved and len(seen) == 3:  # once the grant is used, the approvals come too late to have an effect
            seen["late"] = True
            for a in seen["approvals"]:
                w.registry._append("approveValidatorChange", a)

    monkeypatch.setattr(w.registry, "record_checkpoint", record)
    w.fed.workflow.run(w.tasks[1])
    w.blocks(10)
    assert seen["wid"] not in machine.state.workflows and seen["wid"] in machine.archive
    row = w.report()["notices"][0]
    assert row["recorded_at"] < machine.archive[seen["wid"]]["retired_at"] < w.registry.height
    assert row["applied_at"] is None and row["settled"] == "answered"


def _two_gateways(monkeypatch, by_validators: bool = False) -> World:
    """gw-0's log holds an allowed use, a notice and its settlement; gw-1's one allowed use."""
    w = World(monkeypatch, n=2)
    node, _ = w.role("hypothesis")
    w.ask("derivation")
    w.ask("derivation", gw=1)
    payload = w.by_validators(node) if by_validators else w.suspend(node)
    approvals = w.approvals("suspendNode", payload, 0, 1, 2) if by_validators else []
    w.gw.accept_notice("suspendNode", payload, approvals)
    w.registry._append("suspendNode", payload)
    for a in approvals:
        w.registry._append("approveValidatorChange", a)
    w.blocks(4)
    assert [e["event"]["kind"] for e in w.gw.log.lines] == ["open", "decision", "notice", "notice_settled"]
    return w


def test_a_notice_that_is_not_its_payloads_is_a_violation(monkeypatch):
    w = _two_gateways(monkeypatch)

    def edited(**fields):
        def change(bodies):
            bodies[2][1]["notice"].update(fields)
            bodies[3][1]["id"] = bodies[2][1]["notice"]["id"]
            return bodies
        return change

    assert _row(w.report())[0] == "reaffirmed"
    for fields, reason in (({"id": "sha256:" + "1" * 64}, "other_id"), ({"target": ["node", "ghost"]}, "other_terms"),
                           ({"authority": "validators"}, "other_terms"), ({"version": 7}, "other_terms")):
        assert _row(w.report(logs=_forge(w, edited(**fields))))[:2] == ("violation", reason)


@pytest.mark.parametrize("field", ["until", "valid_until", "version", "node_id"])
def test_a_payload_the_ledger_would_not_take_is_a_violation_under_its_own_id_too(monkeypatch, field):
    w = _two_gateways(monkeypatch, by_validators=True)

    def change(bodies):
        notice = bodies[2][1]["notice"]
        notice["payload"]["body"][field] = None
        notice["id"] = bodies[3][1]["id"] = operation_id("suspendNode", notice["payload"])
        if field in ("version", "node_id"):  # what the log says of it follows its payload
            notice.update({"version": None} if field == "version" else {"target": ["node", None]})
        return bodies

    report = w.report(logs=_forge(w, change))
    assert _row(report)[:2] == ("violation", "not_authorized") and report["outcomes"]["reaffirmed"] == 1


def _spoiled(value, path=()):
    """(path, copy) for every field below ``value``, removed and then replaced by each of some junk."""
    items = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    for k, v in list(items):
        for junk in (None, -1, True, "x", [], {}, [[]], {"body": {}}):
            out = copy.deepcopy(value)
            out[k] = junk
            yield (*path, k, repr(junk)), out
        out = copy.deepcopy(value)
        del out[k]
        yield (*path, k, "removed"), out
        for where, inner in _spoiled(v, (*path, k)):
            out = copy.deepcopy(value)
            out[k] = inner
            yield where, out


@pytest.mark.parametrize("by_validators", [False, True])
def test_no_event_a_gateway_signs_stops_the_judgement_of_another(monkeypatch, by_validators):
    """Every field of every kind of event, removed or replaced by junk, in a log that is signed and chained."""
    w = _two_gateways(monkeypatch, by_validators)
    honest = {"gw-1": w.gateways[1].log.lines}
    # The replay is the same each time: record it once, as (height, app hash, state machine).
    replayed = []
    for height, app_hash, machine in gateway_reconcile.replay(w.genesis, w.chain.app.store.records()):
        replayed.append((height, app_hash, copy.deepcopy(machine.state), list(machine.entries)))

    def again(genesis, records):
        for height, app_hash, state, entries in replayed:
            machine.state, machine.entries = state, entries
            yield height, app_hash, machine

    base = w.report()
    assert base["malformed_events"] == [] and base["outcomes"]["reaffirmed"] == 2
    monkeypatch.setattr(gateway_reconcile, "replay", again)
    tried = 0
    for at in (1, 2, 3):
        for where, body in _spoiled(w.gw.log.lines[at]["event"]["body"]):
            def change(bodies, at=at, body=body):
                bodies[at] = (bodies[at][0], body)
                return bodies

            report = w.report(logs={**_forge(w, change), **honest})  # raises nothing
            assert report["outcomes"]["reaffirmed"] >= 1, where
            assert not any(f["gateway_id"] == "gw-1" for f in report["findings"]), where
            tried += 1
    assert tried > 300


def test_a_malformed_event_is_reported(monkeypatch):
    w = _two_gateways(monkeypatch)

    def change(bodies):
        del bodies[2][1]["notice"]["authority"]
        return [*bodies, ("something", {"view": bodies[1][1]["view"]}), ("decision", [])]

    report = w.report(logs=_forge(w, change))
    assert [(m["seq"], m["reason"]) for m in report["malformed_events"]] == [
        (3, "malformed_notice"), (4, "settles_no_notice"), (5, "unknown_kind"), (6, "no_body")]
    assert report["outcomes"]["reaffirmed"] == 1  # the use logged before them

"""An authorization gateway through an outage of the chain, on CometBFT v0.40.1 (ADR 0010, §5 check 10).

Four validators order a federation's workflow; a gateway follows them with a follower of its own.
Every validator is killed. The gateway goes on allowing bounded uses, makes strict ones wait, and
stops a node whose operator suspends it while no chain can record that. The validators start again:
the suspension is relayed and recorded, strict uses are allowed again, and the gateway's log, one of
whose uses the chain overtook, is reconciled against the chain.

The second test takes the gateway's policy from the ledger (ADR 0011 §3.1): the validators approve it with
their consensus keys, the gateway anchors its log in a block, and an older copy of the log is refused.

Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version.
"""

from __future__ import annotations

import os
import time
from dataclasses import replace

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from test_cometbft import (  # noqa: F401  (fixtures)
    ARTIFACT,
    ROLE_SEQUENCE,
    Chain,
    cfg,
    tasks,
)

from dgi.canonical import canonical_bytes, hash_value
from dgi.cometbft.orderer import NetworkOrderer, stop_network
from dgi.config import _key, build_federation
from dgi.gateway import (
    ALLOWED,
    CALL_MODEL,
    PENDING,
    READ_ARTIFACT,
    REFUSED,
    Gateway,
    GatewayPolicy,
    LogError,
    OrdererSource,
    build_request,
    reconcile,
)
from dgi.gateways import (
    LIMITED_ACTIONS,
    build_gateway_policy,
    gateway_entry,
    gateway_of,
)
from dgi.keys import KeyPair
from dgi.nodes import build_suspend
from dgi.orderer import encode_operation
from dgi.registry import CODE_APPLIED
from dgi.validators import build_approval, proposal_id

REASON = "sha256:" + "cd" * 32
STRICT_AGE = 3_000  # ms: some ten blocks here


@pytest.fixture
def chain(cfg, tasks, tmp_path):  # noqa: F811  (the fixtures imported above)
    c = Chain(cfg, tasks, tmp_path / "net")
    try:
        yield c
    finally:
        c.close()


def _until(what: str, predicate, timeout: float = 60):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if found := predicate():
            return found
        time.sleep(0.1)
    raise AssertionError(f"no {what} in {timeout} s")


def test_a_gateway_works_through_an_outage_and_its_log_reconciles(chain, cfg, tasks, tmp_path):  # noqa: F811
    net, nid = chain.net, chain.net_id
    genesis = chain.genesis()
    gkey = KeyPair.from_seed(b"gateway-key-of-the-cometbft-test")
    policy = GatewayPolicy(nid, (("gw", gkey.public),), strict_max_age_ms=STRICT_AGE)
    gateway = Gateway(policy, "gw", gkey, OrdererSource(NetworkOrderer(net, genesis)), log_path=tmp_path / "gw.jsonl")
    held = {role: chain.role(role) for role in ("hypothesis", "derivation", "review")}

    def ask(role: str, action: str = CALL_MODEL, resource: str | None = None):
        view, node = gateway.view(), held[role]["node_id"]
        d = gateway.decide(build_request(
            nid, key=chain.fed.nodes[node].key, gateway_id="gw", node_id=node, workflow_id=chain.wid,
            grant_id=held[role]["grant_id"], action=action, resource=resource or hash_value(tasks[0].public_view()),
            sequence=gateway.next_sequence(node), authorization_epoch=view.epoch, valid_until=(view.upper or view.height) + 100))
        return d.outcome, d.reason

    # The hypothesis is recorded, so the review may read it.
    holder = chain.fed.nodes[held["hypothesis"]["node_id"]]
    out = holder.produce(workflow_id=chain.wid, artifact_type=ARTIFACT["hypothesis"], content={"answer": "42"},
                         sequence=ROLE_SEQUENCE["hypothesis"], parents=[], role="hypothesis",
                         grant_id=held["hypothesis"]["grant_id"])
    assert net.commit(encode_operation(nid, "recordCheckpoint", out.checkpoint))[2] == CODE_APPLIED
    hypothesis = out.artifact.content_hash
    gateway.store = chain.fed.store
    gateway.store.put(canonical_bytes(out.content))
    recorded = net.height(0)
    _until("view of the hypothesis", lambda: gateway.view().height > recorded and gateway.view().upper)
    assert ask("review", READ_ARTIFACT, hypothesis) == (ALLOWED, "authorized")
    assert ask("derivation", READ_ARTIFACT, hypothesis) == (REFUSED, "role_not_allowed")
    # The bound holds against the validators' own height while the gateway doesn't look at the chain.
    seen, gateway.sync_interval_ms = gateway.view().height, 10**9
    for _ in range(40):
        real = net.height(0)
        assert gateway.view().upper >= real
        time.sleep(0.1)
    assert gateway.view().height == seen and real >= seen + 5  # it was tested over some blocks
    gateway.sync_interval_ms = 0

    # The outage: every validator is killed, and nothing can be recorded.
    net.stop()
    assert not gateway.sync()
    stopped_at = gateway.view().height
    time.sleep(STRICT_AGE / 1000 + 0.2)
    assert ask("review", READ_ARTIFACT, hypothesis) == (PENDING, "view_too_old")
    assert ask("derivation") == (ALLOWED, "authorized")
    suspended = held["derivation"]["node_id"]
    rec = chain.fed.registry.node(suspended)
    notice = gateway.accept_notice("suspendNode", build_suspend(
        nid, node_id=suspended, operator_id=rec.operator_id, operator_key=_key(cfg, None, f"operator-{rec.operator_id}"),
        reason_hash=REASON, version=0))
    assert ask("derivation") == (REFUSED, "restricted_by_notice")
    assert ask("review") == (ALLOWED, "authorized")
    assert gateway.relay() == 0 and gateway.view().height == stopped_at

    # A gateway restarted during the outage knows what the last one did, from its log alone. Its new
    # follower has nothing to run: it is behind the log, and allows nothing.
    gateway.close()
    gateway = Gateway(policy, "gw", gkey, OrdererSource(NetworkOrderer(net, genesis)), store=chain.fed.store,
                      log_path=tmp_path / "gw.jsonl")
    assert list(gateway.notices) == [notice] and gateway.view().problem == "view_behind"

    # The validators come back. The notice is relayed until a block holds it.
    net.start()
    net.wait_ready()
    _until("answer to the notice", lambda: gateway.relay() is not None and not gateway.notices)
    assert net.node(suspended)["status"] == "Suspended"
    assert ask("derivation") == (REFUSED, "node_inactive")
    _until("recent view", lambda: gateway.view().problem is None and gateway.view().upper)
    assert ask("review", READ_ARTIFACT, hypothesis) == (ALLOWED, "authorized")

    # Reconciled against the blocks, once they pass the last height the gateway counted on.
    top = max(e["event"]["body"]["view"]["upper"] or 0 for e in gateway.log.lines[1:])
    _until("later blocks", lambda: gateway.sync() and gateway.view().height > top + 1)
    records = list(gateway.source.orderer.app.store.records())
    report = reconcile(genesis, records, policy, {"gw": gateway.log.lines})
    print(report)
    outcomes = {k: v for k, v in report["outcomes"].items() if v}
    assert sum(outcomes.values()) == 4 and not {"violation", "disputed", "unsettled"} & set(outcomes), report
    assert report["limits_exceeded"] == [] and report["missing_logs"] == []
    (row,) = report["notices"]
    assert row["id"] == notice and row["settled"] == "answered" and row["recorded_at"] > stopped_at
    # Another replica of the same blocks makes the same report.
    again = NetworkOrderer(net, genesis)
    again.follow()
    assert reconcile(genesis, [r for r in again.app.store.records() if r["height"] <= records[-1]["height"]], policy,
                     {"gw": gateway.log.lines}) == report
    gateway.close()


def test_a_federation_on_cometbft_works_through_a_gateway_from_its_first_request(cfg, tasks, monkeypatch):  # noqa: F811
    """The gateway's first look at the chain is a node's first request, so its view has no known age: the
    node asks again and keeps its role. No role is given up in the run."""
    monkeypatch.setenv("DGI_ORDERER", "cometbft")
    try:
        fed = build_federation(replace(cfg, gateway=True), tasks[:2])
        assert not fed.gateway.source.exact
        for task in tasks[:2]:
            result = fed.workflow.run(task)
            assert fed.registry.any_workflow(result.workflow_id).withdrawals == []
        decisions = [e["event"]["body"] for e in fed.gateway.log.lines[1:]]
        assert [d["outcome"] for d in decisions].count(ALLOWED) == 20  # ten for each task: the requester collects three
        assert {d["reason"] for d in decisions if d["outcome"] != ALLOWED} <= {"view_age_unknown"}
    finally:
        stop_network()


GKEYS = tuple(KeyPair.from_seed(name.ljust(32, b"-")) for name in (b"gateway-operator", b"gateway-log", b"gateway-tls"))


class PolicyFirst(Chain):
    """The chain, with a gateway policy approved before the workflow is assigned."""

    def _replay(self):
        net = self.net
        entry = gateway_entry("gw", operator_id="gateway-operator", operator_key=GKEYS[0].public,
                              log_key=GKEYS[1].public, tls_key=GKEYS[2].public, address="gw.example:8443")
        policy = build_gateway_policy(
            self.net_id, operator_id=net.validator_operator(0), operator_key=net.operator_key(0), version=1,
            gateways=[entry], limits=dict.fromkeys(LIMITED_ACTIONS, 4), valid_until=net.committed(0) + 5000,
            new={"gw": GKEYS}, anchor_interval=5)
        self.commit("proposeGatewayPolicy", policy)
        for i in range(3):
            self.commit("approveValidatorChange", build_approval(
                self.net_id, proposal_id=proposal_id("proposeGatewayPolicy", policy["body"]),
                validator_key=net.consensus_key(i)))
        super()._replay()

    def commit(self, operation: str, payload: dict) -> None:
        found = self.net.commit(encode_operation(self.net_id, operation, payload))
        assert found[2] == CODE_APPLIED, (operation, found)


def test_the_validators_policy_an_anchor_in_a_block_and_a_log_rolled_back(cfg, tasks, tmp_path):  # noqa: F811
    chain, path = PolicyFirst(cfg, tasks, tmp_path / "net"), tmp_path / "gw.jsonl"
    try:
        nid, genesis = chain.net_id, chain.genesis()
        held = chain.role("hypothesis")
        node = chain.fed.nodes[held["node_id"]]

        def gateway() -> Gateway:
            g = Gateway(None, "gw", GKEYS[1], OrdererSource(NetworkOrderer(chain.net, genesis)), log_path=path)
            return g

        def ask(g: Gateway) -> tuple[str, str]:
            view = g.view()
            d = g.decide(build_request(
                nid, key=node.key, gateway_id="gw", node_id=held["node_id"], workflow_id=chain.wid,
                grant_id=held["grant_id"], action=CALL_MODEL, resource=hash_value(tasks[0].public_view()),
                sequence=g.next_sequence(held["node_id"]), authorization_epoch=view.epoch,
                valid_until=(view.upper or view.height) + 100))
            return d.outcome, d.reason

        g = gateway()
        _until("the first use", lambda: ask(g) == (ALLOWED, "authorized"))
        g.close()
        old = path.read_bytes()
        g = gateway()
        _until("three more uses", lambda: ask(g) == (REFUSED, "share_used"))
        assert sum(e["event"]["body"].get("outcome") == ALLOWED for e in g.log.lines) == 4

        def anchored() -> dict | None:
            g.anchor()
            return g.source.read(lambda m, h, a: gateway_of(m.state, "gw")["anchor"])

        anchor = _until("anchor", anchored)
        assert anchor["seq"] == len(g.log.lines) and anchor["head"] == g.log.head
        top = max(e["event"]["body"]["view"]["upper"] or 0 for e in g.log.lines[1:])
        _until("later blocks", lambda: g.sync() and g.view().height > top + 1)
        report = reconcile(genesis, g.source.orderer.app.store.records(), None, {"gw": g.log.lines})
        assert report["outcomes"]["reaffirmed"] == 4 and not report["findings"] and not report["anchor_faults"], report
        assert not report["limits_exceeded"] and report["unanchored_events"] == {"gw": 0}, report
        g.close()

        # The disk is restored from before the last three uses: the gateway signs nothing on top of it.
        path.write_bytes(old)
        g = gateway()
        with pytest.raises(LogError, match="rolled back"):
            _until("refusal of the old log", lambda: g.sync() and False)
        assert path.read_bytes() == old
        g.close()
    finally:
        chain.close()

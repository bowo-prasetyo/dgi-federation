"""An authorization gateway through an outage of the chain, on CometBFT v0.40.1 (ADR 0010, §5 check 10).

Four validators order a federation's workflow; a gateway follows them with a follower of its own.
Every validator is killed. The gateway goes on allowing bounded uses, makes strict ones wait, and
stops a node whose operator suspends it while no chain can record that. The validators start again:
the suspension is relayed and recorded, strict uses are allowed again, and the gateway's log, one of
whose uses the chain overtook, is reconciled against the chain.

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
    OrdererSource,
    build_request,
    reconcile,
)
from dgi.keys import KeyPair
from dgi.nodes import build_suspend
from dgi.orderer import encode_operation
from dgi.registry import CODE_APPLIED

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
        assert [d["outcome"] for d in decisions].count(ALLOWED) == 14
        assert {d["reason"] for d in decisions if d["outcome"] != ALLOWED} <= {"view_age_unknown"}
    finally:
        stop_network()

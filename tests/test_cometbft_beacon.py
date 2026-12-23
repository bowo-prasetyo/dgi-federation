"""The drand beacon on CometBFT v0.40.1 (ADR 0009 §5 check 8).

Four validators on a genesis that names a test beacon: a drand-like key of its own, signing rounds
on drand's schedule (a round is signed only once it is due, by the wall clock). A workflow's draw
names its round from the header time CometBFT gives FinalizeBlock; the naming stands at the next
block; the validators' own relays fetch the round once it is due, from a local stand-in for drand's
HTTP relays, and a proposer records it; the draw uses it. Every validator ends with the same app
hash. A second network, whose validators cannot reach a relay, is relayed by ``dgi beacon-relay``.
And ``DGI_ORDERER=cometbft`` starts its validators on the drand genesis it was asked for.

Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version.
"""

from __future__ import annotations

import base64
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from test_beacon import SEED, cfg  # noqa: F401  (fixture)
from test_settlement import number_task

from dgi.beacon import DRAND, RELAYS_ENV, TestBeacon
from dgi.cometbft.net import LocalNet
from dgi.config import build_federation
from dgi.orderer import encode_operation
from dgi.registry import (
    CODE_APPLIED,
    build_workflow_registration,
    checks_commitment,
    checks_of,
    expiring_workflow_id,
    latest_register_by,
)


class FakeRelays:
    """drand's HTTP relay API (``GET /<chain_hash>/public/<round>``) for a test beacon, on localhost: a
    round is served once it is due by the wall clock, as drand publishes it."""

    def __init__(self, tb):
        relays = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                parts = self.path.strip("/").split("/")
                ok = len(parts) == 3 and parts[0] == tb.chain.chain_hash and parts[1] == "public" and parts[2].isdigit()
                r = int(parts[2]) if ok else 0
                if not ok or time.time() * 1000 < tb.chain.due_ms(r):
                    self.send_response(404)
                    self.end_headers()
                    return
                relays.served.append(r)
                body = json.dumps({"round": r, "signature": tb.sign(r)}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.served = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


def assert_same_app_hash(net):
    """Every validator's app hash after the same height, as the next block's header carries it."""
    common = min(net.committed(i) for i in range(net.n))
    net.wait_height(common + 1)
    assert len({net.block(common + 1, i)["app_hash"] for i in range(net.n)}) == 1


def beacon_view(net, i=0):
    value = net.rpc(i, "abci_query", path="/beacon")["response"].get("value")
    return json.loads(base64.b64decode(value)) if value else None


def _commit(net, net_id, operation, payload):
    height, _, code = net.commit(encode_operation(net_id, operation, payload))
    assert code == CODE_APPLIED, (operation, net.state(0))
    return height


def registered(net, fed, task):
    net_id = fed.registry.network_id
    for record in fed.registry.orderer.engine.records():  # the nodes, operators and requester
        found = net.commit(record["txs"][0])
        assert found[2] == CODE_APPLIED, found
    wid = expiring_workflow_id(f"wf-{task.task_id}", latest_register_by(fed.registry))
    req = fed.workflow.selection.requirements(task.kind)
    h = _commit(net, net_id, "registerWorkflow", build_workflow_registration(
        net_id, workflow_id=wid, workflow_type="x", task_id=task.task_id, task_hash="sha256:" + "0" * 64,
        requirements=req, comparison={"type": "sympy_equivalent"}, seed_delay=1,
        requester_id=fed.requester.requester_id, requester_key=fed.requester.key,
        checks_commitment=checks_commitment(net_id, wid, task.task_id, checks_of(task), fed.workflow._salt(wid))))
    return wid, h


def test_a_draw_names_its_round_from_header_times_and_uses_the_verified_round(cfg, tmp_path, monkeypatch):  # noqa: F811
    tb = TestBeacon(SEED, genesis_time=int(time.time()) - 60)
    relays = FakeRelays(tb)
    monkeypatch.setenv(RELAYS_ENV, relays.url)  # the validators' relays, through their environment
    task = number_task()
    fed = build_federation(cfg, [task], clock=True, beacon=tb.chain)
    net_id = fed.registry.network_id
    net = LocalNet(tmp_path / "net", net_id, beacon=tb.chain).init()
    net.start()
    try:
        net.wait_ready()
        for record in fed.registry.orderer.engine.records():  # the nodes, operators and requester
            found = net.commit(record["txs"][0])
            assert found[2] == CODE_APPLIED, found
        wid = expiring_workflow_id(f"wf-{task.task_id}", latest_register_by(fed.registry))
        req = fed.workflow.selection.requirements(task.kind)
        h = _commit(net, net_id, "registerWorkflow", build_workflow_registration(
            net_id, workflow_id=wid, workflow_type="x", task_id=task.task_id, task_hash="sha256:" + "0" * 64,
            requirements=req, comparison={"type": "sympy_equivalent"}, seed_delay=1,
            requester_id=fed.requester.requester_id, requester_key=fed.requester.key,
            checks_commitment=checks_commitment(net_id, wid, task.task_id, checks_of(task), fed.workflow._salt(wid))))
        [use] = net.workflow(wid)["beacon_uses"].values()
        [[nh, t_h, r]] = use["namings"]
        assert nh == h and t_h == net.block(h)["time_ms"]  # the header time FinalizeBlock was given
        assert tb.chain.due_ms(r) >= t_h + 15000
        net.wait_height(h + 1)
        for _ in range(50):
            use = next(iter(net.workflow(wid)["beacon_uses"].values()))
            if use["stood_at"] is not None:
                break
            time.sleep(0.2)
        assert use["stood_at"] == h + 1 and use["stood_time_ms"] == net.block(h + 1)["time_ms"]
        assert beacon_view(net)["rounds"] == [r]
        # Nobody submits the round: the validators fetch it once it is due and a proposer records it.
        end = tb.chain.due_ms(r) / 1000 + 60
        while beacon_view(net)["rounds"] and time.time() < end:
            time.sleep(0.5)
        assert beacon_view(net)["rounds"] == [] and r in relays.served
        _commit(net, net_id, "roleAssignment", {"network_id": net_id, "workflow_id": wid})
        seed = net.workflow(wid)["seed"]
        assert seed["source"] == DRAND and seed["round"] == r and seed["chain_hash"] == tb.chain.chain_hash
        assert seed["namings"] == [[h, t_h, r]]
        assert_same_app_hash(net)
    finally:
        net.stop()
        relays.close()


def test_beacon_relay_relays_for_validators_that_reach_no_relay(cfg, tmp_path, monkeypatch, capsys):  # noqa: F811
    from dgi.cli import main

    tb = TestBeacon(SEED, genesis_time=int(time.time()) - 60)
    relays = FakeRelays(tb)
    monkeypatch.setenv(RELAYS_ENV, "http://127.0.0.1:9")  # the validators reach no relay
    task = number_task()
    fed = build_federation(cfg, [task], clock=True, beacon=tb.chain, beacon_source=tb.sign)
    net = LocalNet(tmp_path / "net", fed.registry.network_id, beacon=tb.chain).init()
    net.start()
    try:
        net.wait_ready()
        _, h = registered(net, fed, task)
        net.wait_height(h + 2)
        [r] = beacon_view(net)["rounds"]
        while time.time() * 1000 < tb.chain.due_ms(r) + 2000:
            time.sleep(0.5)
        assert beacon_view(net)["rounds"] == [r]  # nobody relayed it
        monkeypatch.setenv(RELAYS_ENV, relays.url)
        assert main(["beacon-relay", "--rpc", f"http://127.0.0.1:{net.nodes[0].rpc}"]) == 0
        assert f"round {r}: submitted" in capsys.readouterr().out
        for _ in range(50):
            if not beacon_view(net)["rounds"]:
                break
            time.sleep(0.2)
        assert beacon_view(net)["rounds"] == []
        assert_same_app_hash(net)
    finally:
        net.stop()
        relays.close()


def test_the_cometbft_orderer_starts_on_the_drand_genesis_asked_for(cfg, monkeypatch):  # noqa: F811
    from dgi.cometbft.orderer import _stop_current

    tb = TestBeacon(SEED, genesis_time=int(time.time()) - 60)
    monkeypatch.setenv("DGI_ORDERER", "cometbft")
    try:
        fed = build_federation(cfg, [number_task()], clock=True, beacon=tb.chain, beacon_source=tb.sign)
        assert fed.registry.machine.beacon == tb.chain
        assert fed.registry.orderer.genesis.beacon == tb.chain
    finally:
        _stop_current()

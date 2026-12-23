"""The drand beacon on CometBFT v0.40.1 (ADR 0009 §5 check 8).

Four validators on a genesis that names a test beacon: a drand-like key of its own, signing rounds
on drand's schedule (a round is signed only once it is due, by the wall clock). A workflow's draw
names its round from the header time CometBFT gives FinalizeBlock; the naming stands at the next
block; the round, relayed once due, is verified and recorded by every validator; the draw uses it.
Every validator ends with the same app hash.

Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version.
"""

from __future__ import annotations

import os
import time

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from test_beacon import SEED, cfg  # noqa: F401  (fixture)
from test_settlement import number_task

from dgi.beacon import DRAND, TestBeacon, build_round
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


def _commit(net, net_id, operation, payload):
    height, _, code = net.commit(encode_operation(net_id, operation, payload))
    assert code == CODE_APPLIED, (operation, net.state(0))
    return height


def test_a_draw_names_its_round_from_header_times_and_uses_the_verified_round(cfg, tmp_path):  # noqa: F811
    tb = TestBeacon(SEED, genesis_time=int(time.time()) - 60)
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
        # drand's schedule: the round exists once it is due.
        while time.time() * 1000 < tb.chain.due_ms(r):
            time.sleep(0.2)
        _commit(net, net_id, "beaconRound", build_round(net_id, r, tb.sign(r)))
        _commit(net, net_id, "roleAssignment", {"network_id": net_id, "workflow_id": wid})
        seed = net.workflow(wid)["seed"]
        assert seed["source"] == DRAND and seed["round"] == r and seed["chain_hash"] == tb.chain.chain_hash
        assert seed["namings"] == [[h, t_h, r]]
        net.wait_height(net.committed() + 1)
        assert len({net.state(i)["app_hash"] for i in range(net.n)}) == 1
    finally:
        net.stop()

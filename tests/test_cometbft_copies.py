"""Copies that are lost and replaced on CometBFT v0.40.1 (ADR 0013 §3.2, §6 check 16).

Four validators, three gateways and every node as a process of its own. One gateway is killed before a review, and
another loses its disk later. Every workflow completes, nobody is blamed, the lost copies come back, and what a
finished workflow left is deleted.

Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version.
"""

from __future__ import annotations

import os
import shutil

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from test_cometbft import cfg, tasks  # noqa: F401  (fixtures)
from test_cometbft_gateway_network import Deployment, _until
from test_cometbft_messages import Nodes

from dgi.gateway import reconcile
from dgi.gateway.availability import availability
from dgi.gateway.mail import GatewayBus, connect_messages


def test_a_killed_gateway_and_a_lost_disk_cost_no_workflow_and_blame_nobody(cfg, tasks, tmp_path, monkeypatch):  # noqa: F811
    d, nodes = Deployment(cfg, tasks, tmp_path, monkeypatch, 3, extra=4, copies=2, retention=60), None
    try:
        nodes = Nodes(d, 7)
        connect_messages(d.fed, d.network)
        registry, run, request = d.fed.registry, d.fed.workflow.run, GatewayBus.request
        lost: dict[str, int] = {}

        def store(i: int):
            return d.state_dir(i) / "artifacts" / "sha256"

        def holds(i: int, digest: str) -> bool:
            return (store(i) / digest[7:9] / digest[7:]).exists()

        def losing(bus, envelope):
            payload = envelope["body"]["payload"]
            if payload["role"] == "review" and len(lost) < 2:
                cp = registry.state.checkpoints[payload["parent"]]
                held = [d.ids.index(g) for g in cp["storage"]["receipts"]]
                if not lost:
                    lost["killed"] = held[0]
                    d.procs[held[0]].kill()
                    d.procs[held[0]].wait(timeout=20)
                else:
                    lost["disk"], lost["digest"] = held[0], cp["artifact"]["content_hash"]
                    assert lost["disk"] != lost["killed"]
                    shutil.rmtree(store(held[0]))
            return request(bus, envelope)
        monkeypatch.setattr(GatewayBus, "request", losing)

        results = [run(tasks[0]), run(tasks[1])]
        for r in results:
            wf = registry.any_workflow(r.workflow_id)
            assert r.ran and wf.withdrawals == [] and wf.syntheses, nodes.output()
        state = registry.state
        assert not any(v for r in state.records.get("liveness", {}).values() for k, v in r.items()
                       if k not in ("assigned", "last_event"))
        assert not any(r["missed"] for r in state.reveal_records.values()) and not state.missed_syntheses

        def events(i: int, kind: str) -> list[dict]:
            return [x["event"]["body"] for x in d.log(i) if x["event"]["kind"] == kind]

        # The gateway that was killed comes back, and a workflow is left open once every role has done its part.
        d.serve(lost["killed"])

        def gone(*a):
            raise KeyboardInterrupt
        monkeypatch.setattr(d.fed.workflow, "_reveal", gone)
        with pytest.raises(KeyboardInterrupt):
            run(tasks[2])
        wid = next(reversed(registry.state.workflows))
        held = {cp["artifact"]["content_hash"]: [d.ids.index(g) for g in cp["storage"]["receipts"]]
                for cp in (registry.state.checkpoints[c] for c in registry.state.checkpoints_by_workflow[wid].values())}
        assert len(held) == 3
        digest, (one, other) = next(iter(held.items()))
        shutil.rmtree(store(one))
        _until("the copy from another gateway", lambda: holds(one, digest) and any(
            c["content_hash"] == digest and c["own"] == "lost" and c["repaired_from"] == d.ids[other]
            for body in events(one, "copies") for c in body["copies"]))
        _until("proofs of every copy", lambda: any(
            all(c["own"] == "held" and set(c["others"].values()) == {"proved"} for c in body["copies"]) and
            body["view"]["height"] > events(one, "copies")[0]["view"]["height"] for body in events(other, "copies")[-1:]))
        # The finished workflows' artifacts are deleted, by each gateway that still has them, and this one's are not.
        _until("deletions", lambda: sum(len(b["artifacts"]) for i in range(3) for b in events(i, "deleted")) >= 6)
        assert all(holds(i, h) for h, who in held.items() for i in who)

        assert set(nodes.stop()) == {0} and "Error" not in nodes.output(), nodes.output()
        top = d.net.committed(0) + 3
        d.net.wait_height(top + 1, 0)
        # As they are now: once one gateway is stopped, the others find it silent.
        before = {g: d.log(i) for i, g in enumerate(d.ids)}
        assert [d.stop(i) for i in range(3)] == [0, 0, 0] and "Error" not in d.output(), d.output()
        registry.orderer.follow()
        logs, blocks = {g: d.log(i) for i, g in enumerate(d.ids)}, list(registry.orderer.app.store.records())
        report = reconcile(d.genesis, blocks, None, logs, receipts=d.receipts)
        assert registry.height >= top and {f["outcome"] for f in report["findings"]} <= {"overtaken"}, report
        assert not report["limits_exceeded"] and not report["malformed_events"] and not report["anchor_faults"]
        assert not report["receipts_not_in_a_log"], report["receipts_not_in_a_log"]
        assert {p["reason"] for p in report["broken_promises"]} <= {"not_held"}  # the disk that was lost, if it was asked
        # At the height of a last look, every copy of the open workflow has been proved.
        looks = sorted({x["event"]["body"]["view"]["height"] for x in before[d.ids[one]] if x["event"]["kind"] == "copies"})
        found = availability(d.genesis, [b for b in blocks if b["height"] <= looks[-1]], before)
        mine = [a for a in found["artifacts"] if a["workflow_id"] == wid]
        assert len(mine) == 3 and {a["state"] for a in mine if d.ids[one] in a["gateways"]} == {"available"}, found
        assert any(x["content_hash"] == digest and x["repaired_from"] == d.ids[other] for x in found["losses"])
    finally:
        if nodes is not None:
            nodes.close()
        d.close()

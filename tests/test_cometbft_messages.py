"""Messages through the gateways on CometBFT v0.40.1 (ADR 0012 §3.3, §6 check 17).

Four validators, two gateways and every node as a process of its own; each gateway has a full node of its own,
and the nodes share a third. No node listens on any port. The requester, here, reaches the nodes only through the
gateways. One workflow runs to its end. In the next the validators bar the reviewer from reviewing halfway, and
the last is stopped.

Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
from dataclasses import replace
from pathlib import Path

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from test_cometbft import cfg, tasks  # noqa: F401  (fixtures)
from test_cometbft_gateway_network import HOST, Deployment, _until
from test_containment import WHY

from dgi.gateway import reconcile
from dgi.gateway.mail import GatewayBus, connect_messages, open_node
from dgi.incidents import build_contain, build_stop
from dgi.keys import KeyPair
from dgi.nodes import BY_VALIDATORS
from dgi.validators import build_approval, proposal_id

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "configs" / "pool-mock.toml"
TASKS = ROOT / "benchmarks" / "math-120.jsonl"


def _listening(pid: int) -> list[str]:
    """The TCP sockets on which a process accepts connections."""
    held = set()
    for fd in Path(f"/proc/{pid}/fd").iterdir():
        try:
            held.add(os.readlink(fd))
        except OSError:
            continue
    tables = [p for f in ("tcp", "tcp6") if (p := Path(f"/proc/{pid}/net/{f}")).exists()]
    lines = [x.split() for p in tables for x in p.read_text().splitlines()[1:]]
    return [x[1] for x in lines if x[3] == "0A" and f"socket:[{x[9]}]" in held]


class Nodes:
    """Each node of a deployment's federation as ``dgi node serve``."""

    def __init__(self, d: Deployment, full: int) -> None:
        self.d, self.procs = d, {}
        for i, node in d.fed.nodes.items():
            node.key.save(d.dir / f"node-{i}" / "key")
            with (d.dir / f"node-{i}.out").open("ab") as out:
                self.procs[i] = subprocess.Popen(
                    [sys.executable, "-m", "dgi.cli", "node", "serve", "--node-id", i, "--config", str(CONFIG), "--tasks",
                     str(TASKS), "--genesis", str(d.genesis_file), "--rpc", f"http://{HOST}:{d.net.nodes[full].rpc}",
                     "--key", str(d.dir / f"node-{i}" / "key"), "--every", "0.5"], stdout=out, stderr=subprocess.STDOUT)
            node.handle = lambda body: pytest.fail("the requester's own process did a node's work")
        _until("nodes that follow the chain", lambda: self.output().count("follows") == len(self.procs))

    def output(self) -> str:
        return "\n".join((self.d.dir / f"node-{i}.out").read_text() for i in self.procs)

    def stop(self) -> list[int]:
        for p in self.procs.values():
            p.send_signal(signal.SIGTERM)
        return [p.wait(timeout=30) for p in self.procs.values()]

    def close(self) -> None:
        for p in self.procs.values():
            if p.poll() is None:
                p.kill()
                p.wait(timeout=20)


def test_nodes_with_no_port_open_do_the_work_and_one_is_barred_and_a_workflow_stopped(cfg, tasks, tmp_path, monkeypatch):  # noqa: F811
    d, nodes = Deployment(cfg, tasks, tmp_path, monkeypatch, 2, extra=3), None
    try:
        nodes = Nodes(d, 6)
        connect_messages(d.fed, d.network)
        net, registry, run = d.net, d.fed.registry, d.fed.workflow.run

        def passed(operation: str, payload: dict) -> None:
            d.commit(operation, payload)
            for i in range(3):
                d.commit("approveValidatorChange", build_approval(
                    d.cfg.network_id, proposal_id=proposal_id(operation, payload["body"]), validator_key=net.consensus_key(i)))

        who = {"operator_id": net.validator_operator(0), "operator_key": net.operator_key(0)}
        # What the ledger does not have a node as is not served.
        i, full = min(d.fed.nodes), {"genesis": d.genesis_file, "rpc": f"http://{HOST}:{net.nodes[6].rpc}"}
        key, entry = d.fed.nodes[i].key, next(n for n in d.cfg.nodes if n.spec.node_id == i)
        other = replace(entry, spec=replace(entry.spec, model=replace(entry.spec.model, model_id="another/model")))
        away = replace(entry, spec=replace(entry.spec, node_id="node-new"))
        for node_id, config, k, why in (
                (i, d.cfg, KeyPair.from_seed(b"x" * 32), "another key"), ("node-none", d.cfg, key, "names no node"),
                ("node-new", replace(d.cfg, nodes=[*d.cfg.nodes, away]), key, "is not registered"),
                (i, replace(d.cfg, nodes=[other]), key, "another model or runtime")):
            with pytest.raises(ValueError, match=why):
                open_node(node_id, config, key=k, **full)

        first = run(tasks[0])
        assert first.ran and registry.any_workflow(first.workflow_id).withdrawals == [], nodes.output()
        assert all(_listening(p.pid) == [] and p.poll() is None for p in nodes.procs.values())
        assert _listening(d.procs[0].pid)  # a gateway is what listens

        # The reviewer is barred once the hypothesis is asked for.
        request, barred = GatewayBus.request, []

        def bar(bus, envelope):
            payload = envelope["body"]["payload"]
            if payload["role"] == "derivation" and not barred:
                barred.append(registry.workflow(payload["workflow_id"]).holder("review")["node_id"])
                passed("containNodes", build_contain(
                    d.cfg.network_id, nodes={barred[0]: 0}, roles=["review"], authority=BY_VALIDATORS, open_work=True,
                    until=net.committed(0) + 90_000, valid_until=net.committed(0) + 5000, **who, **WHY))
            return request(bus, envelope)
        monkeypatch.setattr(GatewayBus, "request", bar)
        second = run(tasks[1])
        wf = registry.any_workflow(second.workflow_id)
        assert second.ran and [(x["role"], x["node_id"], x["reason"]) for x in wf.withdrawals] == \
            [("review", barred[0], "contained")], nodes.output()
        assert second.roles["review"] != barred[0]

        # And a workflow is stopped while its requester waits for a node.
        def halt(bus, envelope):
            payload = envelope["body"]["payload"]
            if payload["role"] == "review":
                threading.Thread(target=passed, args=("stopWorkflow", build_stop(
                    d.cfg.network_id, workflow_id=payload["workflow_id"], valid_until=net.committed(0) + 5000, **who, **WHY)),
                                 daemon=True).start()
                node = nodes.procs[envelope["body"]["recipient"]]
                node.send_signal(signal.SIGSTOP)  # so that the review isn't there first
                try:
                    return request(bus, envelope)
                finally:
                    node.send_signal(signal.SIGCONT)
            return request(bus, envelope)
        monkeypatch.setattr(GatewayBus, "request", halt)
        third = run(tasks[2])
        assert third.status == "stopped" and not third.ran, nodes.output()

        assert set(nodes.stop()) == {0} and "Error" not in nodes.output(), nodes.output()
        top = net.committed(0) + 3
        net.wait_height(top + 1, 0)
        assert [d.stop(i) for i in (0, 1)] == [0, 0] and "Error" not in d.output(), d.output()
        registry.orderer.follow()
        logs = {g: d.log(i) for i, g in enumerate(d.ids)}
        report = reconcile(d.genesis, registry.orderer.app.store.records(), None, logs, receipts=d.receipts)
        assert registry.height >= top and {f["outcome"] for f in report["findings"]} <= {"overtaken"}, report
        assert not report["limits_exceeded"] and not report["malformed_events"]
    finally:
        if nodes is not None:
            nodes.close()
        d.close()

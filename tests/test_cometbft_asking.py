"""Work asked of a network, and checked, by programs of their own (ADR 0020 §13): ``dgi ask`` and two ``dgi checker serve``, with
nodes and a gateway that are programs too. The one who asks is killed halfway and goes on with what it had begun, a checker that was
away comes back, and each keeps the blocks in a file. In the end the report on a trial reads the blocks of one validator.

Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from test_cometbft import cfg, tasks  # noqa: F401  (fixtures)
from test_cometbft_gateway_network import HOST, Deployment, _until
from test_cometbft_messages import CONFIG, TASKS, Nodes

from dgi.asking import Asker, open_registry, selection_of
from dgi.config import _key
from dgi.orderer import BlockStore
from dgi.trial_report import read_plan, trial, witness

DEADLINE = 150  # blocks that each role has


class Programs:
    def __init__(self, d: Deployment) -> None:
        self.d, self.procs = d, []
        (d.dir / "draw.toml").write_text(f'[selection]\nmode = "paired_contributors"\ndeadline = {DEADLINE}\n')
        d.fed.workflow.requester.key.save(d.dir / "asker.key")
        for checker, _ in d.cfg.checkers:
            _key(d.cfg, None, f"checker-{checker}").save(d.dir / f"{checker}.key")

    def start(self, name: str, *args: str) -> subprocess.Popen:
        with (self.d.dir / f"{name}.out").open("ab") as out:
            p = subprocess.Popen([sys.executable, "-m", "dgi.cli", *args, "--genesis", str(self.d.genesis_file), "--rpc",
                                  f"http://{HOST}:{self.d.net.nodes[5].rpc}", "--ledger", str(self.d.dir / name / "ledger.sqlite")],
                                 stdout=out, stderr=subprocess.STDOUT)
        self.procs.append(p)
        return p

    def ask(self, *ids: str) -> subprocess.Popen:
        return self.start("asker", "ask", "--requester-id", self.d.fed.workflow.requester.requester_id, "--tasks", str(TASKS), "--config",
                          str(self.d.dir / "draw.toml"), "--out", str(self.d.dir / "results.jsonl"), "--key", str(self.d.dir / "asker.key"),
                          *[x for i in ids for x in ("--task-id", i)])

    def checker(self, name: str) -> subprocess.Popen:
        return self.start(name, "checker", "serve", "--checker-id", name, "--config", str(CONFIG), "--key", str(self.d.dir / f"{name}.key"),
                          "--every", "0.3")

    def said(self, name: str) -> str:
        return (self.d.dir / f"{name}.out").read_text()

    def results(self) -> list[dict]:
        file = self.d.dir / "results.jsonl"
        return [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []

    def close(self) -> None:
        for p in self.procs:
            if p.poll() is None:
                p.kill()
                p.wait(timeout=20)


def _end(p: subprocess.Popen) -> int:
    p.send_signal(signal.SIGTERM)
    return p.wait(timeout=60)


def test_ask_and_check(cfg, tasks, tmp_path, monkeypatch):  # noqa: F811
    d, nodes, run = Deployment(cfg, tasks, tmp_path, monkeypatch, 1, extra=2), None, None
    try:
        nodes, run, registry = Nodes(d, 5), Programs(d), d.fed.registry
        first, second, third = (t.task_id for t in tasks[:3])

        def workflows() -> dict:
            registry.orderer.follow()
            return dict(registry.state.workflows.items())
        # Killed once a role has contributed, it goes on: no second workflow, no role done twice.
        asker = run.ask(first)
        wid = _until("a first contribution", lambda: next((w for w, wf in workflows().items() if wf.contributed), None))
        asker.kill()
        asker.wait(timeout=20)
        assert not run.results()
        one = run.checker("checker-1")
        asker = run.ask(first, second)
        # One checker isn't enough, and the asker waits until the other one is there.
        _until("one attestation", lambda: (c := workflows()[wid].checks) and len(c["attestations"]) == 1, 90)
        assert asker.poll() is None and not run.results()
        run.checker("checker-2")
        assert asker.wait(timeout=100) == 0, run.said("asker")
        got = run.results()
        assert [(r["task_id"], r["workflow_id"] == wid) for r in got] == [(first, True), (second, False)]
        assert all(r["record"]["accepted_answer"] for r in got if r["status"] in ("reproduced", "supported")) and len(workflows()) == 2
        assert {a["checker_id"] for wf in workflows().values() for a in wf.checks["attestations"]} == {"checker-1", "checker-2"}
        # Asked again, it has nothing to do, and reads no block twice.
        assert run.ask(first, second).wait(timeout=60) == 0 and len(run.results()) == 2 and len(workflows()) == 2
        # Nobody else may write its file of blocks meanwhile; and both go on from it after a stop.
        busy = run.start("checker-1", "checker", "serve", "--checker-id", "checker-1", "--config", str(CONFIG), "--key", str(d.dir / "checker-1.key"))
        assert busy.wait(timeout=60) == 1 and "another process keeps its blocks" in run.said("checker-1")
        assert _end(one) == 0
        kept = BlockStore(d.dir / "checker-1" / "ledger.sqlite", cfg.network_id, "application").last_height()
        assert kept > registry.workflow(wid).height
        # Too long without enough checkers, and it says so and writes no line; when they are back it goes on with the same one.
        asker = run.ask(third)
        assert asker.wait(timeout=115) == 1 and "unchecked" in run.said("asker") and len(run.results()) == 2
        run.checker("checker-1")
        assert run.ask(third).wait(timeout=90) == 0 and len(run.results()) == 3 and len(workflows()) == 3
        # Who it is for the ledger, and with which key.
        for who, why in (("nobody", "isn't registered"), (d.fed.workflow.requester.requester_id, "another key")):
            reg = open_registry(d.genesis_file, f"http://{HOST}:{d.net.nodes[5].rpc}", None)
            with pytest.raises(ValueError, match=why):
                Asker(reg, who, d.fed.operator_keys[min(d.fed.operator_keys)], selection_of(None))
            reg.orderer.close()
        # What the blocks of a validator and of another one say of all this.
        until = registry.height
        d.net.wait_height(until + 1, 1)
        d.net.stop()
        store = [d.net.nodes[i].app_home / "application.sqlite" for i in (0, 1)]
        plan = {"from_height": 1, "until_height": until, "stops": [], "exercises": {}}
        said = [witness(d.genesis, store[i], until, d.net.validator_operator(i)) for i in (0, 1)]
        assert said[0]["app_hash"] == said[1]["app_hash"] and said[0]["height"] == until
        with pytest.raises(ValueError, match="have no times"):  # a stand-in beacon's blocks
            trial(d.genesis, BlockStore(store[0], cfg.network_id, "application").records(), read_plan(plan), said)
    finally:
        for x in (run, nodes):
            if x is not None:
                x.close()
        d.close()

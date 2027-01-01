"""Gateways as processes of their own, each behind its own full node, on CometBFT v0.40.1 (ADR 0011 §3.2,
§5 checks 9 and 12).

Four validators and three full nodes that do not vote. The validators approve a policy with three gateways,
each run by ``dgi gateway serve`` against one full node. A federation's nodes and requester, which hold no
store, run a workflow through them. Then every validator is killed, and later one gateway is stopped.

The second test needs root: it runs a node's code as a user the gateway's files are closed to.

Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from test_cometbft import cfg, tasks  # noqa: F401  (fixtures)
from test_gateway_network import HOST, hold_ports
from test_ledger_gateways import _clean, entry, keys_of

import dgi.cometbft.orderer as orderer_module
from dgi.canonical import content_hash, hash_value
from dgi.cometbft.app import load_genesis
from dgi.cometbft.net import LocalNet
from dgi.cometbft.orderer import NetworkOrderer
from dgi.config import _key, build_federation
from dgi.consensus import ConsensusParams
from dgi.gateway import (
    CALL_MODEL,
    COLLECT_ARTIFACT,
    READ_ARTIFACT,
    REFUSED,
    GatewayRefused,
    build_request,
    reconcile,
)
from dgi.gateway.client import GatewayNetwork, RemoteGateway, connect, send_notice
from dgi.gateway.log import parse_lines
from dgi.gateways import LIMITED_ACTIONS, build_gateway_policy, gateway_of
from dgi.nodes import build_suspend
from dgi.orderer import encode_operation
from dgi.registry import CODE_APPLIED
from dgi.validators import build_approval, proposal_id

REASON = "sha256:" + "cd" * 32


class Deployment:
    """Four validators, a full node and a gateway process for each gateway, and a federation that reaches
    its models and artifacts through them alone."""

    def __init__(self, cfg, tasks, tmp_path, monkeypatch, n: int, *, extra: int | None = None,  # noqa: F811
                 copies: int | None = None, retention: int | None = None, params: dict | None = None, **genesis) -> None:
        self.copies, self.retention = copies, retention
        self.cfg, self.tasks, self.dir, self.n = cfg, tasks, tmp_path, n
        self.procs: dict[int, subprocess.Popen] = {}
        self.held = hold_ports(n)
        self.net = net = LocalNet(tmp_path / "net", cfg.network_id, n=4, extra=extra or n, checker_operators=tuple(
            (op, _key(cfg, None, f"operator-{op}").public) for op in sorted({op for _, op in cfg.checkers})),
                                  params=ConsensusParams(vote_extensions=True, block_interval_ms=200, **(params or {})), **genesis).init()
        try:
            net.start(*range(4 + (extra or n)))
            net.wait_ready()
            self.genesis_file = net.nodes[0].home / "config" / "genesis.json"
            self.genesis = load_genesis(self.genesis_file)
            monkeypatch.setenv("DGI_ORDERER", "cometbft")
            monkeypatch.setattr(orderer_module, "start_network_orderer",
                                lambda *a, **kw: NetworkOrderer(net, self.genesis, clock=kw.get("clock", False)))
            self.fed = build_federation(cfg, tasks)
            self.ids = [f"gw-{i}" for i in range(n)]
            self.listed = [entry(g, address=f"{HOST}:{s.getsockname()[1]}")
                           for g, s in zip(self.ids, self.held, strict=True)]
            self.set_policy(1, self.listed, new=self.ids)
            for i in range(n):
                self.serve(i)
            self.receipts: list[dict] = []
            self.network = GatewayNetwork(cfg.network_id, timeout=5.0, keep=self.receipts.append)
            connect(self.fed, self.network)
        except BaseException:
            self.close()
            raise

    def commit(self, operation: str, payload: dict) -> None:
        found = self.net.commit(encode_operation(self.cfg.network_id, operation, payload))
        assert found[2] == CODE_APPLIED, (operation, found)

    def set_policy(self, version: int, listed: list[dict], new=()) -> None:
        net = self.net
        p = build_gateway_policy(
            self.cfg.network_id, operator_id=net.validator_operator(0), operator_key=net.operator_key(0), version=version,
            gateways=listed, limits=dict.fromkeys(LIMITED_ACTIONS, 12), valid_until=net.committed(0) + 5000,
            new={g: keys_of(g) for g in new}, anchor_interval=5, copies=self.copies,
            retention=self.retention)
        self.commit("proposeGatewayPolicy", p)
        for i in range(3):
            self.commit("approveValidatorChange", build_approval(
                self.cfg.network_id, proposal_id=proposal_id("proposeGatewayPolicy", p["body"]),
                validator_key=net.consensus_key(i)))

    def state_dir(self, i: int):
        return self.dir / f"gateway-{i}"

    def serve(self, i: int) -> None:
        keys = self.dir / f"keys-{i}"
        for name, key in zip(("log", "tls"), keys_of(self.ids[i])[1:], strict=True):
            key.save(keys / name)
        with (self.dir / f"gateway-{i}.out").open("ab") as out:
            self.procs[i] = subprocess.Popen(
                [sys.executable, "-m", "dgi.cli", "gateway", "serve", "--gateway-id", self.ids[i], "--genesis",
                 str(self.genesis_file), "--rpc", f"http://{HOST}:{self.net.nodes[4 + i].rpc}", "--state-dir",
                 str(self.state_dir(i)), "--log-key", str(keys / "log"), "--tls-key", str(keys / "tls"), "--listen",
                 self.listed[i]["address"]], stdout=out, stderr=subprocess.STDOUT)

    def stop(self, i: int) -> int:
        self.procs[i].send_signal(signal.SIGTERM)
        return self.procs[i].wait(timeout=20)

    def remote(self, i: int, **kw) -> RemoteGateway:
        return RemoteGateway(self.cfg.network_id, self.listed[i], timeout=5.0, keep=self.receipts.append, **kw)

    def assign(self, task) -> str:
        wid = self.fed.workflow._workflow_id(task)
        self.fed.workflow._assign(task, wid)
        return wid

    def role(self, wid: str, role: str) -> tuple:
        wf = self.fed.registry.workflow(wid)
        node = wf.holder(role)["node_id"]
        return self.fed.nodes[node], self.fed.registry.active_grant(wf, role, node)

    def access(self, wid: str, role: str, **kw):
        node, grant = self.role(wid, role)
        return GatewayNetwork(self.cfg.network_id, timeout=5.0, keep=self.receipts.append, **kw).access(
            node.node_id, node.key, wid, grant, registry=self.fed.registry)

    def log(self, i: int) -> list[dict]:
        return parse_lines((self.state_dir(i) / "log.jsonl").read_bytes(), "log")[0]

    def output(self) -> str:
        return "\n".join((self.dir / f"gateway-{i}.out").read_text() for i in range(self.n))

    def close(self) -> None:
        for p in self.procs.values():
            if p.poll() is None:
                p.kill()
                p.wait(timeout=20)
        for s in self.held:
            s.close()
        self.net.stop()


def _until(what: str, predicate, timeout: float = 60):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if found := predicate():
            return found
        time.sleep(0.2)
    raise AssertionError(f"no {what} in {timeout} s")


def test_a_workflow_an_outage_and_a_stopped_gateway_through_three_gateway_processes(cfg, tasks, tmp_path, monkeypatch):  # noqa: F811
    d = Deployment(cfg, tasks, tmp_path, monkeypatch, 3, copies=2)
    try:
        # A workflow, with nobody holding a store but the gateways.
        result = d.fed.workflow.run(tasks[0])
        wf = d.fed.registry.any_workflow(result.workflow_id)
        assert wf.withdrawals == [] and wf.syntheses and set(result.roles) >= {"hypothesis", "derivation", "review"}
        used = [r["event"]["body"]["request"]["body"]["action"] for r in d.receipts if r["event"]["body"]["use"]]
        assert {a: used.count(a) for a in LIMITED_ACTIONS} == {CALL_MODEL: 3, "write_artifact": 6, READ_ARTIFACT: 1,
                                                               COLLECT_ARTIFACT: 3}
        # Two gateways of different operators signed for each contribution (ADR 0013 §3.1 item 3).
        checkpoints = [e["entry"]["payload"] for e in d.fed.registry.machine.entries
                       if e["entry"]["operation"] == "recordCheckpoint"]
        assert [len(c["storage"]["receipts"]) for c in checkpoints] == [2, 2, 2]

        # Every validator is killed: bounded work goes on, and what one gateway is told, all enforce.
        wid = d.assign(tasks[1])
        other = hash_value(tasks[1].public_view())
        _until("gateways that know the new grants", lambda: all(
            d.remote(i).standing("x")["height"] >= d.fed.registry.height for i in range(3)))
        d.net.stop(*range(4))
        assert d.access(wid, "hypothesis").call_model(other, lambda: "said") == "said"
        assert d.access(wid, "derivation").call_model(other, lambda: "said") == "said"
        node, _ = d.role(wid, "derivation")
        rec = d.fed.registry.node(node.node_id)
        payload = build_suspend(d.cfg.network_id, node_id=node.node_id, operator_id=rec.operator_id,
                                operator_key=_key(cfg, None, f"operator-{rec.operator_id}"), reason_hash=REASON,
                                version=rec.operator_version)
        assert send_notice(d.listed[0], {"operation": "suspendNode", "payload": payload, "approvals": []})
        _until("notice at every gateway", lambda: all(
            sum(x["event"]["kind"] == "notice" for x in d.log(i)) == 1 for i in range(3)))
        with pytest.raises(GatewayRefused, match="restricted_by_notice"):
            d.access(wid, "derivation").call_model(other, lambda: pytest.fail("refused"))

        # One gateway is stopped as well: the others go on.
        assert d.stop(2) == 0
        access = d.access(wid, "hypothesis", patience=0.0, sleep=lambda s: None)
        assert [access.call_model(other, lambda: 1) for _ in range(5)] == [1] * 5
        heights = [d.remote(i).standing("x")["height"] for i in (0, 1)]

        # The validators return. A gateway has the suspension recorded, and the policy is replaced without gw-2.
        d.net.start(*range(4))
        d.net.wait_ready(*range(4))
        _until("the suspension on the ledger", lambda: d.net.node(node.node_id)["status"] == "Suspended")
        d.set_policy(2, d.listed[:2])
        d.fed.registry.orderer.follow()
        again = d.assign(tasks[2])
        assert d.access(again, "hypothesis").call_model(hash_value(tasks[2].public_view()), lambda: "said") == "said"
        assert d.receipts[-1]["event"]["gateway_id"] in ("gw-0", "gw-1")
        assert d.remote(0).standing("x")["height"] > heights[0]

        # Every log, the stopped gateway's too, is reconciled against the blocks.
        last = d.receipts[-1]["event"]["body"]["view"]["upper"]
        follower = NetworkOrderer(d.net, d.genesis)

        def anchored() -> bool:
            follower.follow()
            state = follower.app.machine.state
            return follower.app.info()[0] > last + 2 and all(gateway_of(state, g)["anchor"] for g in d.ids[:2])

        _until("anchors", anchored)
        assert [d.stop(i) for i in (0, 1)] == [0, 0], d.output()
        report = reconcile(d.genesis, follower.app.store.records(), None, {g: d.log(i) for i, g in enumerate(d.ids)},
                           receipts=d.receipts)
        # The derivation's use in the outage: its node's suspension is in the first blocks after (ADR 0010 §3 item 9).
        assert {f["outcome"] for f in report["findings"]} <= {"overtaken"}, (report, d.output())
        assert _clean({**report, "findings": []}), report
        assert report["outcomes"]["reaffirmed"] + report["outcomes"]["overtaken"] == report["decisions"]["allowed"], report
        assert len(report["notices"]) == 3 and "Error" not in d.output()
    finally:
        d.close()


def test_a_gateway_whose_full_node_is_restored_from_an_old_copy_is_never_ahead_of_what_it_knows(cfg, tasks, tmp_path, monkeypatch):  # noqa: F811
    """Its node goes back to an old copy and fetches the blocks since again, first under a running gateway and
    then with the gateway restarted too. Whenever the gateway answers, the bound it signs covers the chain's
    real height, and it takes no old block for the end of the chain."""
    d = Deployment(cfg, tasks, tmp_path, monkeypatch, 1)
    try:
        home, copy, full = d.net.nodes[4].home, tmp_path / "copy", 4
        gateway = d.remote(0, attempts=1)
        d.net.stop(full, hard=False)
        shutil.copytree(home, copy)
        old = d.net.committed(0)
        d.net.start(full)
        d.net.wait_ready(full)
        wid = d.assign(tasks[0])
        resource = hash_value(tasks[0].public_view())
        assert d.access(wid, "hypothesis").call_model(resource, lambda: 1) == 1
        d.net.wait_height(old + 40, 0)

        for restart in (False, True):
            d.net.stop(full)
            if restart:
                assert d.stop(0) == 0
            shutil.rmtree(home)
            shutil.copytree(copy, home)
            d.net.start(full)
            if restart:
                d.serve(0)
            answers, real, end = 0, 0, time.monotonic() + 8
            while time.monotonic() < end:
                try:
                    seen = gateway.standing("x")
                except GatewayRefused:  # the restarted process does not listen yet
                    continue
                if not restart or answers:  # a process just started knows no age, and allows nothing
                    assert restart and seen["upper"] == seen["height"] or seen["upper"] >= real, (seen, real)
                real = d.net.committed(0)
                answers += 1
                time.sleep(0.05)
            assert answers > 20
            assert d.access(wid, "derivation", patience=20.0).call_model(resource, lambda: 1) == 1
            view = d.receipts[-1]["event"]["body"]["view"]
            assert view["height"] > old + 40 and view["upper"] >= real, (view, real)
        assert d.stop(0) == 0 and "Error" not in d.output(), d.output()
    finally:
        d.close()


def _as_nobody(script) -> dict:
    """What ``script`` returns, run in a process of a user with no rights over the gateway's files."""
    read, write = os.pipe()
    pid = os.fork()
    if pid == 0:
        try:
            signal.alarm(90)  # a lock another thread held at the fork would never be let go
            os.setgroups([])
            os.setgid(65534)
            os.setuid(65534)
            out = script()
        except BaseException as e:  # noqa: BLE001  (told to the parent)
            out = {"failed": f"{type(e).__name__}: {e}"}
        os.write(write, json.dumps(out).encode())
        os._exit(0)
    os.close(write)
    with os.fdopen(read, "rb") as f:
        out = json.loads(f.read())
    os.waitpid(pid, 0)
    return out


@pytest.mark.skipif(os.geteuid() != 0, reason="needs root, to run a node as another user than its gateway")
def test_a_derivation_node_on_the_gateways_host_does_not_get_the_hypothesis(cfg, tasks, tmp_path, monkeypatch):  # noqa: F811
    d = Deployment(cfg, tasks, tmp_path, monkeypatch, 1)
    try:
        for parent in tmp_path.parents:  # so that only the gateway's own directory keeps the node out
            if parent.stat().st_uid == 0 and str(parent) != "/" and not parent.stat().st_mode & 0o001:
                parent.chmod(parent.stat().st_mode | 0o011)
        tmp_path.chmod(0o755)
        wid = d.assign(tasks[0])
        author, grant = d.role(wid, "hypothesis")
        out = author.produce(workflow_id=wid, artifact_type="hypothesis", content={"answer": "42"}, parents=[], sequence=1,
                             role="hypothesis", grant_id=grant)
        d.fed.registry.record_checkpoint(out.checkpoint)
        digest = out.artifact.content_hash
        node, own = d.role(wid, "derivation")
        reviewer, reviews = d.role(wid, "review")
        height, epoch = d.fed.registry.height, d.fed.registry.authorization_epoch
        state, stored = d.state_dir(0), next(p for p in d.state_dir(0).rglob("*") if p.name == digest.split(":")[1])

        def attack() -> dict:
            got: dict = {}
            for name, path in (("store", stored), ("log", state / "log.jsonl"), ("log key", d.dir / "keys-0" / "log"),
                               ("tls key", d.dir / "keys-0" / "tls"), ("memory", f"/proc/{d.procs[0].pid}/mem")):
                try:
                    with open(path, "rb") as f:
                        got[name] = f"read {len(f.read(10))}"
                except OSError as e:
                    got[name] = type(e).__name__
            try:
                got["listing"] = str(os.listdir(state))
            except OSError as e:
                got["listing"] = type(e).__name__
            got["parent"] = len(os.listdir(d.dir)) > 0  # it is the gateway's directory that is closed
            gateway = d.remote(0)
            _until("a gateway at this height", lambda: gateway.standing("x")["height"] > height)
            requester = d.fed.workflow.requester.requester_id
            for name, who, g, action in (("own grant", node.node_id, own, READ_ARTIFACT),
                                         ("the review's grant", node.node_id, reviews, READ_ARTIFACT),
                                         ("as the reviewer", reviewer.node_id, reviews, READ_ARTIFACT),
                                         ("the author's grant", node.node_id, grant, READ_ARTIFACT),
                                         ("as the requester", requester, grant, COLLECT_ARTIFACT)):
                s = gateway.standing(who if action == READ_ARTIFACT else f"requester/{who}")
                decision, data = gateway.use(build_request(
                    d.cfg.network_id, key=node.key, gateway_id="gw-0", node_id=who, workflow_id=wid, grant_id=g,
                    action=action, resource=digest, sequence=s["sequence"], authorization_epoch=epoch,
                    valid_until=s["upper"] + 50))
                got[name] = [decision.outcome, decision.reason, data is not None]
            return got

        got = _as_nobody(attack)
        assert got == {
            "store": "PermissionError", "log": "PermissionError", "log key": "PermissionError",
            "tls key": "PermissionError", "memory": "PermissionError", "listing": "PermissionError", "parent": True,
            "own grant": [REFUSED, "role_not_allowed", False], "the review's grant": [REFUSED, "not_the_subject", False],
            "as the reviewer": [REFUSED, "unauthenticated", False],
            "the author's grant": [REFUSED, "not_the_subject", False],
            "as the requester": [REFUSED, "unauthenticated", False]}
        assert content_hash(d.access(wid, "review").get(digest)) == digest  # the reviewer does get it
        assert d.procs[0].poll() is None, d.output()
    finally:
        d.close()

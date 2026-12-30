"""Branches on real CometBFT nodes (ADR 0017 §3.2, checks 9, 14 and 15 of §6), made with the ``dgi branch`` commands. Skipped
unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version."""

from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass
from pathlib import Path

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from branches import Group, comes, federation
from test_cometbft import Chain, cfg, tasks  # noqa: F401 (fixtures)
from test_cometbft_state_sync import _events
from test_cometbft_validators import _checkpoint

from dgi.canonical import hash_value
from dgi.cli import main
from dgi.cometbft.app import ANCESTOR_SNAPSHOT, load_genesis
from dgi.cometbft.net import LocalNet
from dgi.cometbft.orderer import NetworkOrderer
from dgi.consensus import ConsensusParams
from dgi.orderer import BlockStore
from dgi.registry import CODE_APPLIED
from dgi.state import RegistryState
from dgi.statetree import canonical

INTERVAL = 10
PARAMS = ConsensusParams(vote_extensions=True, block_interval_ms=1000)  # as test_cometbft_state_sync.py needs it


def dgi(*args: object) -> None:
    assert main([str(a) for a in args]) == 0


@dataclass
class Made:
    """A branch of a stopped node's ledger, planned, signed and installed on a network of its own."""

    net: LocalNet
    group: Group
    height: int


def made(old: LocalNet, stopped: int, directory: Path, **net) -> tuple[Made, Path]:
    """From the last block that the stopped node's copy confirms. The group are the new network's validators, and five members."""
    old_genesis, blocks = old.nodes[stopped].home / "config" / "genesis.json", old.nodes[stopped].app_home / "application.sqlite"
    new, group = LocalNet(directory / "net", "a-branch", params=PARAMS, **net).init(), Group()
    said = group.choices(params={"block_interval_ms": PARAMS.block_interval_ms})
    for i, v in enumerate(said["validators"]):
        v["public_key"] = json.loads((new.nodes[0].home / "config" / "genesis.json").read_text())[
            "app_state"]["dgi"]["validator_operators"][i]["public_key"]
    (directory / "choices.json").write_text(json.dumps(said))
    genesis = load_genesis(old_genesis)
    height = BlockStore(blocks, genesis.chain_id, "application", genesis.start).last_height() - 1
    mine, out = ["--genesis", old_genesis, "--blocks", blocks], directory / "plan"
    dgi("branch", "plan", *mine, "--height", height, "--choices", directory / "choices.json", "--out", out)
    for o, k in group.keys.items():
        k.save(directory / f"{o}.key")
        dgi("branch", "sign", *mine, "--branch", out / "genesis.json", "--operator-id", o, "--key", directory / f"{o}.key")
    dgi("branch", "check", *mine, "--branch", out / "genesis.json")
    return Made(new, group, height), out


def plain(value):
    return json.loads(canonical(value))


def test_a_branch_of_a_running_network_and_both_finish_work(cfg, tasks, tmp_path, monkeypatch):  # noqa: F811
    old = Chain(cfg, tasks, tmp_path / "old")
    new = None
    try:
        _checkpoint(old, "hypothesis")  # its other two roles are still open
        old.net.wait_height(old.net.committed(0) + 2, 0)
        old.net.stop(3)
        (tmp_path / "b").mkdir()
        branch, plan = made(old.net, 3, tmp_path / "b", extra=1, snapshot_interval=INTERVAL, snapshot_keep=10)
        old.net.start(3)
        new = branch.net.install(plan, 4)
        new.start()
        new.wait_ready()
        new.wait_height(branch.height + 3)
        assert int(new.rpc(0, "status")["sync_info"]["earliest_block_height"]) == branch.height + 1
        genesis = load_genesis(new.nodes[0].home / "config" / "genesis.json")
        assert genesis.start == branch.height

        # Both go on. In the branch, all have come but one operator, and nothing of what that one runs changes.
        orderer = NetworkOrderer(new, genesis)
        monkeypatch.setenv("DGI_ORDERER", "cometbft")
        monkeypatch.setattr("dgi.cometbft.orderer.start_network_orderer", lambda *a, **k: orderer)
        fed = federation(monkeypatch, cfg, tasks[:2], genesis)
        s: RegistryState = fed.registry.state
        requester = s.requester_operators[fed.requester.requester_id]
        stays = min({r.operator_id for r in s.nodes.values()} - {requester})
        theirs = [n for n, r in s.nodes.items() if r.operator_id == stays]

        def recorded() -> dict:
            return {n: (plain(s.nodes[n]), plain(s.records["liveness"].get(n))) for n in theirs}
        before = recorded()
        for op in sorted((set(s.operators) & set(fed.operator_keys)) - {stays}):
            r = fed.registry.submit(*comes(genesis, s, op, fed.operator_keys[op]))
            assert r.code == CODE_APPLIED, r.log
        done = fed.workflow.run(tasks[1])
        assert done.ran, done
        assert recorded() == before and theirs
        for role in ("derivation", "review"):
            _checkpoint(old, role)
        assert old.wid not in s.workflows
        said = json.loads(base64.b64decode(new.rpc(0, "abci_query", path="/validators")["response"]["value"]))
        assert said["network_id"] == genesis.chain_id and said["branch_of"]["chain_id"] == old.net_id

        # A new node without the ancestor's snapshot doesn't start from the first block. It does by state sync.
        with pytest.raises(RuntimeError, match="exited"):
            new.start(4)
        assert ANCESTOR_SNAPSHOT in (new.nodes[4].home / "app.out").read_text()
        new.wait(lambda: new.height(0) >= branch.height + 2 * INTERVAL + 3, timeout=120, what="two snapshots")
        new.state_sync(4, servers=(0, 1), trust_height=branch.height + 2)
        new.start(4)
        new.wait(lambda: _events(new, 4, "restored"), timeout=120, what="the snapshot restored")

        def level(*nodes: int) -> None:
            top = new.committed(0)
            new.wait(lambda: all(new.committed(i) >= top for i in nodes), timeout=120, what="the nodes to catch up")
            assert len({new.block(top, i)["app_hash"] for i in (0, *nodes)}) == 1
        level(4)
        # A restart of each sort, and a node that lost its ledger and replays the whole branch.
        new.stop(1, 4)
        new.start(1, 4)
        level(1, 4)
        assert len(_events(new, 4, "restored")) == 1
        new.stop(2)
        new.wipe(2)
        new.start(2)
        level(2)
        orderer.follow()
        assert orderer.check_agreement() > 5
        orderer.close()
    finally:
        old.close()
        if new is not None:
            new.stop()


def test_a_network_that_has_stopped_goes_on_as_a_branch(tmp_path):
    old = LocalNet(tmp_path / "old", "net-that-stops", validator_criteria=hash_value("asked")).init()
    new = None
    try:
        old.start()
        old.wait_ready()
        old.wait_height(6)
        old.stop(2, 3)  # half of the power is gone for good, and nothing inside brings it back
        at = old.committed(0)
        old.stop(0)
        (tmp_path / "b").mkdir()
        branch, plan = made(old, 0, tmp_path / "b")
        assert branch.height >= at - 1
        new = branch.net.install(plan)
        new.start()
        new.wait_ready()
        new.wait_height(branch.height + 4)
        assert len({new.block(branch.height + 3, i)["app_hash"] for i in range(4)}) == 1
        assert load_genesis(new.nodes[0].home / "config" / "genesis.json").validator_criteria is None
    finally:
        old.stop()
        if new is not None:
            new.stop()

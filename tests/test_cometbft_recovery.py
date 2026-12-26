"""Recovery on CometBFT when no validator holds the last extended commit (ADR 0007 §21,
Amendment 7, the CometBFT side of Amendment 5).

Four validators order a federation's operations; every one then loses its CometBFT store, and
with it the extended commit of its last height. They cannot restart. The operators establish
the stop point, publish the restart configuration, each validator signs its recovery vote over
the operations clients sent again, and the certificate is assembled. Restarted under it,
CometBFT starts the chain at H + 1 with the same chain id, and the first block forces from the
certificate. Skipped unless ``DGI_COMETBFT_BIN`` is set.
"""

from __future__ import annotations

import json
import os
from collections import Counter

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set", allow_module_level=True)

import test_cometbft
from test_cometbft import Chain, _all_lazy

from dgi.cometbft.app import GenesisMismatch, load_genesis
from dgi.cometbft.net import LocalNet
from dgi.cometbft.recovery import (
    RecoveryRefused,
    load_package,
    package,
    recovery_vote,
    restart_genesis,
    stop_point,
)
from dgi.consensus import ReportsError, genesis_hash
from dgi.registry import CODE_APPLIED

cfg, tasks = test_cometbft.cfg, test_cometbft.tasks  # the same fixtures


def _halt(net):
    """Stop the chain cleanly: every application exits just after committing the same height
    (a crash point of the tests), and the validators stop with it. Returns that height.

    A validator a moment behind the others can be left without the votes for that height: those who
    have them are gone, and it waits for ever. The chain is then started again, to stop at a later one."""
    for _ in range(5):
        height = net.height(0) + 4
        for i in range(net.n):
            net.crash(i, "committed", height)
        net.wait(lambda: any(node.app.poll() is not None for node in net.nodes), timeout=60, what="the crash")
        try:
            net.wait(lambda: all(node.app.poll() is not None for node in net.nodes), timeout=10, what="the last crash")
            break
        except TimeoutError:
            net.stop()
            for i in range(net.n):  # far off, until the chain runs and the next height is chosen
                net.crash(i, "committed", height + 10**6)
            net.start()
            net.wait_ready()
            net.wait_height(height + 1)
    else:
        raise AssertionError("the validators never stopped at one height")
    net.stop()
    for node in net.nodes:
        (node.app_home / "crash.json").unlink()
    return height


def test_a_validator_a_moment_behind_does_not_keep_the_chain_from_halting(tmp_path, monkeypatch):
    """The harness's own race, made certain: one validator is away while the others commit and are gone."""
    net = LocalNet(tmp_path / "net", "late-net").init()
    late, crash, heights = net.n - 1, net.crash, []

    def hold(i: int, point: str, height: int) -> None:
        crash(i, point, height)
        if i == late and not heights:
            heights.append(height)
            net.wait(lambda: net.committed(late) >= height - 1, what="the height before the crash")
            net.stop(late)
            net.wait(lambda: any(node.app.poll() is not None for node in net.nodes[:late]), what="another's crash")
            for node in net.nodes[:late]:  # one of these can be left behind in the same way: end them all
                for proc in (node.cmt, node.app):
                    proc.kill()
                    proc.wait()
            net.start(late)

    monkeypatch.setattr(net, "crash", hold)
    try:
        net.start()
        net.wait_ready()
        net.wait_height(2)
        height = _halt(net)
        assert height > heights[0] and [stop_point(n.app_home, load_genesis(n.home / "config" / "genesis.json"))["height"]
                         for n in net.nodes] == [height] * net.n
    finally:
        net.stop()


def test_a_chain_no_validator_can_continue_recovers_under_a_certificate(cfg, tasks, tmp_path):
    chain = Chain(cfg, tasks, tmp_path / "net")
    net = chain.net
    try:
        cp = chain.checkpoint("hypothesis")  # sent after the stop: it reaches the chain through the certificate
        genesis_path = net.nodes[0].home / "config" / "genesis.json"
        genesis_doc, genesis = json.loads(genesis_path.read_text()), chain.genesis()
        halted = _halt(net)

        points = [stop_point(node.app_home, genesis) for node in net.nodes]
        point, count = Counter(json.dumps(p, sort_keys=True) for p in points).most_common(1)[0]
        point = json.loads(point)
        assert 3 * count > 2 * net.n  # more than two thirds of the power share the stop point (§16.2 item 1)
        at_point = [i for i, p in enumerate(points) if p == point]
        assert point["height"] == halted and at_point == list(range(net.n))
        restart_doc = restart_genesis(genesis_doc, point)
        restart_path = tmp_path / "restart.json"
        restart_path.write_text(json.dumps(restart_doc))
        restart = load_genesis(restart_path)
        assert restart.chain_id == genesis.chain_id and restart.recovery.height == point["height"]
        assert restart_doc["initial_height"] == str(point["height"] + 1)

        # Revision 1, step 0: a validator that kept its CometBFT store does not sign.
        with pytest.raises(RecoveryRefused, match="CometBFT store is present"):
            recovery_vote(net.nodes[at_point[0]].home, net.nodes[at_point[0]].app_home, restart, [cp])
        for i in range(net.n):  # every validator loses its store, the extended commit with it
            net.lose_engine(i)

        votes = [recovery_vote(net.nodes[i].home, net.nodes[i].app_home, restart, [cp]) for i in at_point]
        again = recovery_vote(net.nodes[at_point[0]].home, net.nodes[at_point[0]].app_home, restart, [])
        assert again == votes[0]  # one vote per recovery number, kept
        other = load_genesis(_write(tmp_path / "other.json", restart_genesis(
            genesis_doc, {**point, "block_hash": "sha256:" + "0" * 64})))
        with pytest.raises(RecoveryRefused, match="already signed"):
            recovery_vote(net.nodes[at_point[0]].home, net.nodes[at_point[0]].app_home, other, [cp])

        pkg = package(restart, votes)
        assert pkg["config_hash"] == genesis_hash(restart)
        with pytest.raises(ReportsError, match="another restart configuration"):
            _write(net.nodes[0].app_home / "recovery.json", pkg)
            load_package(net.nodes[0].app_home, other)
        for i in at_point:
            net.install_restart(i, restart_doc, pkg)
        _all_lazy(chain, cp)  # no proposer includes the checkpoint unless it is forced
        net.start(*at_point)
        net.wait_ready(*at_point)
        first = point["height"] + 1
        # No client sends the checkpoint again: the validators that reported it kept it with their
        # votes, and propose it (§21.2 item 5), as a validator that reported an operation holds it.
        net.wait_height(first + 2, *at_point, timeout=120)
        block = net.block(first, at_point[0])
        reports = json.loads(block["txs"][0])
        assert reports["operation"] == "inclusionReports" and reports["payload"] == pkg["certificate"]
        assert block["txs"][1] == cp  # forced from the certificate, at position 1 (§16.2 item 5)
        assert net.results(first, at_point[0])[:2] == [CODE_APPLIED, CODE_APPLIED]
        assert net.rpc(at_point[0], "status")["node_info"]["network"] == genesis.chain_id  # the chain id is kept
        assert len({net.block(first + 2, i)["app_hash"] for i in at_point}) == 1
    finally:
        net.stop()


def test_an_application_refuses_a_restart_it_cannot_serve(cfg, tasks, tmp_path):
    """A validator whose store ends below the stop point, or with a package for another
    configuration, does not start under the restart configuration."""
    chain = Chain(cfg, tasks, tmp_path / "net")
    net = chain.net
    try:
        genesis_doc, genesis = json.loads((net.nodes[0].home / "config" / "genesis.json").read_text()), chain.genesis()
        net.stop()
        point = stop_point(net.nodes[0].app_home, genesis)
        ahead = {**point, "height": point["height"] + 5}
        doc = restart_genesis(genesis_doc, ahead)
        restart = load_genesis(_write(tmp_path / "ahead.json", doc))
        net.lose_engine(0)
        net.install_restart(0, doc, {"config_hash": genesis_hash(restart), "certificate": {}})
        with pytest.raises(RuntimeError, match="exited"):
            net.start(0)
        assert "needs the blocks up to" in (net.nodes[0].home / "app.out").read_text()
        with pytest.raises(GenesisMismatch, match="initial_height"):
            load_genesis(_write(tmp_path / "bad.json", {**doc, "initial_height": "1"}))
    finally:
        net.stop()


def _write(path, doc):
    path.write_text(json.dumps(doc))
    return path

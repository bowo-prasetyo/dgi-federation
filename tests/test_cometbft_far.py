"""Four validators on CometBFT that are far from each other, lose packets and are cut apart (ADR 0020 §3.4 item 21).

Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

import test_cometbft
from far import Lines
from faulty import FaultyNet
from test_cometbft import Chain, cfg, tasks  # noqa: F401  (fixtures)

from dgi.cometbft.net import Node
from dgi.consensus import ConsensusParams
from dgi.registry import CODE_APPLIED

ALL = range(4)
DELAY, JITTER, LOSS = 0.08, 0.04, 0.01  # seconds each way, as between continents, and one packet in a hundred


@dataclass
class FarNet(FaultyNet):
    """A network whose nodes reach each other over ``lines`` alone: each pair has one connection, which the first of the two opens."""

    lines: Lines = field(default_factory=Lines)

    def _configure(self, node: Node, peers: str, extra: dict[tuple[str, str], str] | None = None) -> None:
        super()._configure(node, peers, extra)
        if extra is None:
            far = ",".join(f"{self._node_id(o)}@127.0.0.1:{self.lines.between(node.index, o.index, o.p2p)}"
                           for o in self.nodes if o.index > node.index)
            super()._configure(node, "", {("p2p", "persistent_peers"): f'"{far}"',
                                          ("p2p", "pex"): "false",  # else they tell each other their real addresses
                                          ("consensus", "peer_gossip_sleep_duration"): '"100ms"'})  # as between machines

    def close(self) -> None:
        super().close()
        self.lines.close()


def _heights(net) -> list[int]:
    return [net.committed(i) for i in ALL]


def _on(net, more: int, *nodes: int, timeout: float = 60) -> float:
    """Wait until these nodes are ``more`` blocks past the highest of now: how long it took."""
    began, top = time.monotonic(), max(net.committed(i) for i in nodes)
    net.wait_height(top + more, *nodes, timeout=timeout)
    return time.monotonic() - began


def test_far_apart_with_loss_and_cuts(cfg, tasks, tmp_path, monkeypatch):  # noqa: F811
    lines = Lines(DELAY, JITTER, LOSS)
    monkeypatch.setattr(test_cometbft, "FaultyNet", FarNet)
    try:
        chain = Chain(cfg, tasks, tmp_path / "net", lines=lines, params=ConsensusParams(vote_extensions=True, block_interval_ms=1000))
    except BaseException:
        lines.close()
        raise
    net = chain.net
    try:
        # The registrations, the beacon and the draw went over these lines already.
        assert lines.lost > 0
        waiting = {r: chain.role(r)["grant_id"] for r in ("derivation", "review")}

        # Two and two: neither half may decide, and each takes another result for one role.
        lines.cut([0, 1], [2, 3])
        time.sleep(3)  # what had arrived already may still complete a block
        stood, began = _heights(net), time.monotonic()
        one, other = chain.checkpoint("hypothesis"), chain.checkpoint("hypothesis")
        assert net.submit(one, 0, 1) == [0, 0] and net.submit(other, 2, 3) == [0, 0]
        time.sleep(15)
        assert _heights(net) == stood, "a half went on alone"
        lines.heal()
        print(f"cut for {time.monotonic() - began + 3:.0f} s, and three blocks {_on(net, 3, *ALL):.1f} s after it")
        net.wait(lambda: net.find(one) or net.find(other), what="one of the two results")
        _on(net, 3, *ALL)
        for i in ALL:  # one of the two counts, and the same one everywhere
            found = [net.find(tx, i) for tx in (one, other)]
            assert sum(f is not None and f[2] == CODE_APPLIED for f in found) == 1
            assert found == [net.find(tx, 0) for tx in (one, other)]
        # Deadlines are in blocks, so nobody lost a role while there were none.
        assert {r: chain.role(r)["grant_id"] for r in waiting} == waiting

        # One alone: the three go on, and it doesn't. What only it was given isn't lost.
        lines.cut([0, 1, 2], [3], broken=True)
        time.sleep(3)
        alone = net.committed(3)
        only = chain.checkpoint("derivation")
        assert net.submit(only, 3) == [0]
        _on(net, 8, 0, 1, 2)
        assert net.committed(3) == alone and net.find(only) is None
        lines.heal()
        net.wait(lambda: net.committed(3) >= net.committed(0), timeout=60, what="the one that was alone to catch up")
        assert net.wait(lambda: net.find(only), timeout=60, what="the result that only it had")[2] == CODE_APPLIED

        # Short cuts, each along another line, some of them in the middle of a vote.
        for groups in (([0, 2], [1, 3]), ([0], [1, 2, 3]), ([0, 3], [1, 2]), ([0], [1], [2], [3]), ([0, 1], [2, 3]), ([0, 1, 3], [2])):
            lines.cut(*groups)
            time.sleep(4)
            lines.heal()
            time.sleep(2.5)
        _on(net, 3, *ALL, timeout=90)
        assert net.commit(chain.checkpoint("review"), timeout=90)[2] == CODE_APPLIED

        # Never did two nodes disagree on a block, and nobody was taken for a liar.
        _on(net, 2, *ALL)
        top = min(_heights(net))
        blocks = [[net.block(h, i) for h in range(1, top + 1)] for i in ALL]
        for of_one in blocks[1:]:
            assert [(b["app_hash"], b["txs"]) for b in of_one] == [(b["app_hash"], b["txs"]) for b in blocks[0]]
        assert not any(net.rpc(0, "block", height=h)["block"]["evidence"]["evidence"] for h in range(1, top + 1))
        assert all(v["status"] == "active" for v in net.report()["validators"]), net.report()
        print(f"{top} blocks, {sum(b['last_commit_round'] > 0 for b in blocks[0])} of them after more than one round, {lines.lost} lost")
    finally:
        chain.close()
        lines.close()

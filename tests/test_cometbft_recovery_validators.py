"""Recoveries in the very blocks that change the validators, on CometBFT v0.40.1 (ADR 0007 §45.4, checks 1, 2, 4 and 6).

One chain with four seats. It stops, and recovers, in each of the three blocks of a seat's change: the trial begins, the
new one gets its full power, the old one leaves. The third is the first block after the second recovery. It stops once
more in the block of an exit. Then a node joins by state sync. At every height, the validators that CometBFT had are
compared with the ledger's, worked out again from the blocks.

Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version.
"""

from __future__ import annotations

import contextlib
import json
import os

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from test_cometbft import Chain, cfg, tasks  # noqa: F401  (fixtures)
from test_cometbft_seats import NOTICE, Seats
from test_cometbft_state_sync import _agree, _events

from dgi.cometbft.app import load_genesis
from dgi.cometbft.recovery import (
    package,
    recovery_vote,
    restart_genesis,
    set_at,
    stop_point,
)
from dgi.consensus import ConsensusParams
from dgi.orderer import Application, Block, BlockStore, encode_operation
from dgi.validators import build_exit

ALL, NEW, JOINS = (0, 1, 2, 3, 4), 4, 5
# Long enough for a newcomer that comes up some seconds after the others at the restart: it has to sign more than half.
TRIAL = 20


@pytest.fixture
def seats(cfg, tasks, tmp_path):  # noqa: F811  (the fixtures imported above)
    params = ConsensusParams(vote_extensions=True, block_interval_ms=500, beacon_margin_ms=1200, beacon_skew_ms=100,
                             application_notice=NOTICE, validator_trial=TRIAL, validator_seats=4, validator_term=160)
    c = Chain(cfg, tasks, tmp_path / "net", extra=2, params=params, powers=[10] * 4, snapshot_interval=5, snapshot_keep=10)
    try:
        yield Seats(c)
    finally:
        c.close()


class Stops:
    """Stops the chain at a height given in advance, and recovers it. Keeps what CometBFT said of each height."""

    def __init__(self, net, directory) -> None:
        self.net, self.directory, self.count, self.there = net, directory, 0, {}
        self.genesis = json.loads((net.nodes[0].home / "config" / "genesis.json").read_text())

    def at_the_next_change(self) -> None:
        for i in ALL:
            self.net.crash(i, "committed", None, linger=600)  # it holds there, and gives its votes to slower ones

    def keep(self) -> None:
        """Before CometBFT's stores go."""
        first = int(self.genesis["initial_height"]) or 1
        for h in range(max(first, max(self.there, default=0) + 1), self.net.height(0) + 1):
            rows = self.net.rpc(0, "validators", height=h)["validators"]
            self.there[h] = {v["address"]: int(v["voting_power"]) for v in rows}

    def recover(self, *, again: bool = False) -> int:
        """Once every node holds in a block that changes the validators. Returns its height."""
        net = self.net

        def stopped() -> bool:
            with contextlib.suppress(OSError, RuntimeError):
                self.keep()
            return all(len(_events(net, i, "crash")) == self.count + 1 for i in ALL)

        net.wait(stopped, timeout=90, what="the stop at the next change")
        net.stop(*ALL)
        points = [stop_point(net.nodes[i].app_home, load_genesis(net.nodes[i].home / "config" / "genesis.json")) for i in ALL]
        assert all(p == points[0] for p in points)
        self.genesis = restart_genesis(self.genesis, points[0])
        self.count += 1
        path = self.directory / f"restart-{self.count}.json"
        path.write_text(json.dumps(self.genesis))
        restart = load_genesis(path)
        for i in ALL:
            (net.nodes[i].app_home / "crash.json").unlink()
            net.lose_engine(i)
        there = {v.address: i for i in ALL for v in set_at(points[0]).validators if v.address == net.validator_address(i)}
        votes = [recovery_vote(net.nodes[i].home, net.nodes[i].app_home, restart, []) for i in there.values()]
        made = package(restart, votes, set_at(points[0]))
        for i in ALL:
            net.install_restart(i, self.genesis, made)
        if again:
            self.at_the_next_change()
        net.start(*ALL)
        return points[0]["height"]

    def goes_on(self, height: int, blocks: int = 10) -> None:
        self.net.wait_height(height + blocks, *ALL, timeout=90)


def ledger(net, genesis) -> tuple[dict[int, dict[str, int]], list[str]]:
    """The validators of each height, and the app hashes, from a node's blocks alone."""
    store = BlockStore(net.nodes[0].app_home / "application.sqlite", genesis.chain_id, "application")
    app = Application(genesis.chain_id, BlockStore(None, genesis.chain_id, "application"), None, genesis=genesis)
    out, hashes = {}, []
    for record in store.records():
        _, app_hash = app.finalize_block(Block.from_dict(record))
        app.commit()
        assert app_hash == record["app_hash"]
        hashes.append(app_hash)
        out[record["height"]] = {v.address: v.power for v in app.validator_set(record["height"]).validators}
    return out, hashes


def test_a_recovery_in_each_block_that_changes_the_validators(seats, tmp_path):
    net, stops = seats.net, Stops(seats.net, tmp_path)
    old = next(i for i in range(4) if seats.holds(0, i))
    net.start(NEW)
    net.wait(lambda: net.committed(NEW) >= net.committed(0), timeout=60, what="node 4 to catch up")
    seats.up.append(NEW)
    seats.accept(NEW, net.consensus_key(NEW))

    # The trial begins in the block that has the round. The chain stops in it.
    net.wait(lambda: seats.rows()[0]["changing"], timeout=120, what="seat 0 to come up")
    stops.at_the_next_change()
    seats.draw(0, wait=False)
    begins = stops.recover(again=True)
    # Full power, and in the first block after that recovery, the old one leaves. In force at once, the trial ends one
    # height sooner than usual.
    full = stops.recover(again=True)
    left = stops.recover()
    assert (full, left) == (begins + TRIAL + 1, full + 1)
    stops.goes_on(left)
    assert seats.holds(0, NEW)
    stops.keep()

    # An exit.
    stops.at_the_next_change()
    leaving = next(i for i in range(4) if i != old)
    rec = next(r for r in net.report()["validators"] if r["address"] == net.validator_address(leaving))
    tx = encode_operation(seats.id, "exitValidator", build_exit(
        seats.id, operator_id=rec["operator_id"], operator_key=net.operator_key(leaving), validator_key=rec["validator_key"],
        last_change=rec["last_change"]))
    net.submit(tx, *ALL)
    height = stops.recover()
    stops.goes_on(height)

    # A node that joins now, by a snapshot made after all that. It has the chain's first genesis: under a restart
    # configuration a node needs the blocks up to the stop.
    net.wait_height(height + 12, 0)
    net.state_sync(JOINS, servers=(0, 1), trust_height=height + 2)
    net.start(JOINS)
    net.wait(lambda: _events(net, JOINS, "restored"), timeout=90, what="the snapshot restored")
    net.wait(lambda: net.committed(JOINS) >= net.committed(0), timeout=90, what="the new node to catch up")
    _agree(net, (*ALL, JOINS))
    stops.keep()
    net.stop()

    mine, _ = ledger(net, load_genesis(net.nodes[0].home / "config" / "genesis.json"))
    assert {h: v for h, v in mine.items() if h in stops.there} == {h: stops.there[h] for h in stops.there if h in mine}
    address = net.validator_address
    assert (mine[begins].get(address(NEW)), mine[begins + 1].get(address(NEW))) == (None, 1)
    assert (mine[full].get(address(NEW)), mine[full + 1].get(address(NEW))) == (1, 10)
    assert (mine[full + 1].get(address(old)), mine[full + 2].get(address(old))) == (10, None)
    assert (mine[height].get(address(leaving)), mine[height + 1].get(address(leaving))) == (10, None)
    assert {begins - 1, begins + 1, full + 2, full + 11, height + 1, height + 10} <= set(stops.there)

"""Seats and terms on CometBFT v0.40.1 (ADR 0015 §6 check 16).

Four seats change hands completely, one after another, while a workflow runs. One of the newcomers never starts. In
between an operation is forced in, a node joins by state sync, and at the end, with none of the genesis's validators
left, every validator loses its CometBFT store and the chain recovers.

Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version.
"""

from __future__ import annotations

import hashlib
import json
import os

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from test_cometbft import CRITERIA, Chain, cfg, tasks  # noqa: F401  (fixtures)
from test_cometbft_state_sync import _agree, _events

from dgi import selection
from dgi.admission import application_id, build_application, build_vote
from dgi.canonical import hash_value
from dgi.cli import main as cli
from dgi.cometbft.app import load_genesis
from dgi.cometbft.recovery import (
    RecoveryRefused,
    package,
    recovery_vote,
    restart_genesis,
    set_at,
    stop_point,
)
from dgi.consensus import ConsensusParams, ReportsError
from dgi.keys import KeyPair
from dgi.orderer import encode_operation
from dgi.registry import CODE_APPLIED, beacon_value
from dgi.validators import build_affiliation

NOTICE, TRIAL, TERM, INTERVAL = 4, 6, 320, 10
OLD, NEW, ABSENT = (0, 1, 2, 3), (4, 5, 6, 7), 8  # operators of the harness; the last has no node


class Seats:
    """The chain, and what the test does to it over and over."""

    def __init__(self, chain: Chain) -> None:
        self.chain, self.net, self.id = chain, chain.net, chain.net_id
        self.up = list(OLD)
        self.numbers: dict[int, int] = {}
        state = chain.fed.registry.machine.state  # the federation's operations gave the first rounds
        self.rounds, self.seed = state.beacon_next - 1, state.beacon_seed

    def commit(self, operation: str, payload: dict) -> int:
        height, _, code = self.net.commit(encode_operation(self.id, operation, payload), *self.up)
        assert code == CODE_APPLIED, operation
        return height

    def rows(self) -> list[dict]:
        return self.net.report()["seats"]

    def accept(self, i: int, vkey: KeyPair) -> None:
        """Operator ``i`` applies, and every validator but the last accepts it."""
        net, op = self.net, self.net.validator_operator(i)
        self.numbers[i] = number = self.numbers.get(i, 0) + 1
        body = build_application(
            self.id, operator_id=op, operator_key=net.operator_key(i), validator_key=vkey, power=10, number=number,
            criteria_hash=CRITERIA, disclosure_hash=hash_value("disclosure"), valid_until=net.committed(0) + 400,
            affiliation=build_affiliation(self.id, operator_id=op, operator_key=net.operator_key(i), group=None,
                                          version=number))
        h, aid = self.commit("applyValidator", body), application_id(body["body"])
        net.wait_height(h + NOTICE, 0)
        holders = {s["operator_id"] for s in self.rows()}
        for v in [v for v in (*OLD, *NEW) if net.validator_operator(v) in holders][:3]:
            self.commit("voteOnApplication", build_vote(self.id, application_id=aid, number=1,
                                                        validator_key=net.consensus_key(v)))

    def draw(self, seat: int, *, wait: bool = True) -> None:
        """Wait until the seat is up and its list fixed, and give the round that draws from it."""
        if wait:
            self.net.wait(lambda: self.rows()[seat]["changing"], timeout=120, what=f"seat {seat} to come up")
        self.rounds += 1
        give = self.commit if wait else lambda op, payload: self.net.submit(encode_operation(self.id, op, payload), *self.up)
        give("beaconRound", {"beacon_seed": self.seed, "network_id": self.id, "round": self.rounds,
                                    "source": selection.RANDOMNESS_SOURCE,
                                    "value": beacon_value(self.id, self.seed, self.rounds)})

    def holds(self, seat: int, i: int) -> bool:
        return self.rows()[seat]["operator_id"] == self.net.validator_operator(i)

    def checkpoint(self, role: str, *, forced: bool = False) -> None:
        tx = self.chain.checkpoint(role)
        for i in self.up if forced else ():  # every proposer leaves it out unless it is forced
            self.net.byzantine(i, [json.loads(tx)["op_id"]])
        height, position, code = self.net.commit(tx, *self.up)
        assert code == CODE_APPLIED and (position == 1 or not forced), (height, position)
        for i in self.up if forced else ():
            self.net.byzantine(i, [])


@pytest.fixture
def seats(cfg, tasks, tmp_path):  # noqa: F811  (the fixtures imported above)
    params = ConsensusParams(vote_extensions=True, block_interval_ms=300, beacon_margin_ms=700, beacon_skew_ms=100,
                             application_notice=NOTICE, validator_trial=TRIAL, validator_seats=4, validator_term=TERM)
    c = Chain(cfg, tasks, tmp_path / "net", extra=4, params=params, powers=[10] * 4, snapshot_interval=INTERVAL,
              snapshot_keep=10)
    try:
        yield Seats(c)
    finally:
        c.close()


def test_four_seats_change_hands_and_the_chain_recovers_without_its_first_validators(seats, tmp_path):
    net = seats.net
    genesis_doc = json.loads((net.nodes[0].home / "config" / "genesis.json").read_text())
    by_seat = [next(i for i in OLD if seats.holds(s, i)) for s in range(4)]

    # A newcomer that never starts: its trial fails, and the seat stays with its holder.
    absent = KeyPair.from_seed(hashlib.sha256(f"{seats.id}/absent".encode()).digest())
    seats.accept(ABSENT, absent)
    seats.draw(0)
    net.wait(lambda: not seats.rows()[0]["changing"], timeout=60, what="the end of the trial")
    assert seats.holds(0, by_seat[0]) and seats.rows()[0]["overdue_since"] == TERM // 4

    def overdue() -> int:
        return cli(["admissions", "--genesis", str(net.nodes[0].home / "config" / "genesis.json"),
                    "--blocks", str(net.nodes[0].app_home / "application.sqlite")])
    assert overdue() == 1

    for seat, new in enumerate(NEW):
        if new == NEW[-1]:  # the last joins by state sync, across the changes before
            net.state_sync(new, servers=(0, 1), trust_height=INTERVAL // 2)
        net.start(new)
        net.wait(lambda new=new: net.committed(new) >= net.committed(0), timeout=120, what=f"node {new} to catch up")
        assert new != NEW[-1] or _events(net, new, "restored")
        seats.up.append(new)
        seats.accept(new, net.consensus_key(new))
        seats.draw(seat)
        if seat == 1:  # while the seat changes
            seats.checkpoint("hypothesis", forced=True)
        elif seat == 2:
            seats.checkpoint("derivation")
        net.wait(lambda seat=seat, new=new: seats.holds(seat, new), timeout=60, what=f"seat {seat} to change hands")
        h = net.committed(0)
        net.wait_height(h + 3, 0)
        there = net.rpc(0, "validators", height=net.height(0) - 1)["validators"]
        assert sorted((v["address"], int(v["voting_power"])) for v in there) == sorted(
            (net.validator_address(i), 10) for i in (*NEW[:seat + 1], *by_seat[seat + 1:]))
    _agree(net, seats.up)

    # None of the genesis's validators is left. The four that are lose the extended commit, and recover.
    net.stop(*OLD)
    assert overdue() == 0
    height = max(net.height(i) for i in NEW) + 6
    for i in NEW:
        net.crash(i, "committed", height)
    net.wait(lambda: all(net.nodes[i].app.poll() is not None for i in NEW), timeout=60, what="the stop")
    net.stop()
    genesis = load_genesis(net.nodes[0].home / "config" / "genesis.json")
    points = [stop_point(net.nodes[i].app_home, genesis) for i in NEW]
    assert all(p == points[0] for p in points) and points[0]["height"] == height
    restart_doc = restart_genesis(genesis_doc, points[0])
    (tmp_path / "restart.json").write_text(json.dumps(restart_doc))
    restart = load_genesis(tmp_path / "restart.json")
    for i in NEW:
        (net.nodes[i].app_home / "crash.json").unlink()
        net.lose_engine(i)
    votes = [recovery_vote(net.nodes[i].home, net.nodes[i].app_home, restart, []) for i in NEW]
    with pytest.raises(ReportsError, match="not in the validator set"):
        package(restart, votes)
    pkg = package(restart, votes, set_at(points[0]))
    # A validator of the genesis at the same stop point has no say any more.
    keep = net.nodes[NEW[0]].home / "config" / "priv_validator_key.json"
    mine = keep.read_text()
    keep.write_text((net.nodes[0].home / "config" / "priv_validator_key.json").read_text())
    (net.nodes[NEW[0]].app_home / "recovery-votes.json").unlink(missing_ok=True)
    with pytest.raises(RecoveryRefused, match="not a validator's at the stop point"):
        recovery_vote(net.nodes[NEW[0]].home, net.nodes[NEW[0]].app_home, restart, [])
    keep.write_text(mine)
    for i in NEW:
        net.install_restart(i, restart_doc, pkg)
    net.start(*NEW)
    net.wait_ready(*NEW)
    net.wait_height(height + 4, *NEW, timeout=120)
    assert net.block(height + 1, NEW[0])["txs"] and len({net.block(height + 4, i)["app_hash"] for i in NEW}) == 1
    assert sorted(net.validators(NEW[0], height + 3)) == sorted(net.validator_address(i) for i in NEW)

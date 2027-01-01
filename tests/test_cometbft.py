"""The state machine behind CometBFT v0.40.1, four validators as local processes (ADR 0007 §5.1
step 2, §17.3).

Each test starts four CometBFT validators, each with the application served over ABCI by
``dgi.cometbft.app``, and feeds them a federation's operations: node registrations and
activations, a workflow, a beacon round once the workflow's seed delay has passed, and the
role assignment as a request (the state machine draws it). The tests then submit checkpoints
signed by the role holders.

Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version, and the
protobuf runtime is installed (the ``cometbft`` extra). CI builds both in its own job.
"""

from __future__ import annotations

import base64
import json
import os
import time
from dataclasses import replace
from pathlib import Path

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from faulty import FaultyNet

from dgi.canonical import hash_value
from dgi.cometbft.app import CRASH_POINTS
from dgi.cometbft.net import LocalNet
from dgi.config import build_federation, load_config
from dgi.consensus import Genesis, decode_extension, hash_text
from dgi.orderer import Application, BlockStore, encode_operation
from dgi.registry import CODE_APPLIED, INCLUSION_REPORTS
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent
ROLE_SEQUENCE = {"hypothesis": 1, "derivation": 2, "review": 3}
ARTIFACT = {"hypothesis": "hypothesis", "derivation": "independent_derivation", "review": "adversarial_review"}
BYZ = 0
# Under CometBFT a block follows every block whose app hash changed, and the state's height is
# in the app hash, so heights advance with the clock (§17.2 item 5): deadlines get room.
DEADLINE = 400


@pytest.fixture(scope="module")
def cfg():
    c = load_config(ROOT / "configs" / "pool-mock.toml")
    return replace(c, selection=replace(c.selection, mode="paired_contributors", deadline=DEADLINE))


@pytest.fixture(scope="module")
def tasks():
    return load_tasks(ROOT / "benchmarks" / "math-120.jsonl")


CRITERIA = hash_value("what is asked of a validator")


class Chain:
    """A federation's operations, ordered by four CometBFT validators."""

    def __init__(self, cfg, tasks, directory: Path, **net):
        self.fed = build_federation(cfg, tasks[:1])
        task = tasks[0]
        self.wid = self.fed.workflow._workflow_id(task)
        self.fed.workflow._assign(task, self.wid)
        self.net_id = self.fed.registry.network_id
        self.net = FaultyNet(directory, self.net_id, **{"validator_criteria": CRITERIA, **net}).init()
        self.net.start()
        self.net.wait_ready()
        # Block 1 carries no reports (``extensions_at``): an operation sent before it is committed can
        # land in it, at position 0, and the first test below expects each one after its block's reports.
        self.net.wait_height(1)
        self.applied: list[tuple[int, int, int]] = []
        try:
            self._replay()
        except BaseException:
            self.net.stop()
            raise
        self._variant = 0

    def _replay(self):
        for record in self.fed.registry.orderer.engine.records():
            tx = record["txs"][0]
            op = json.loads(tx)["operation"]
            if op == "beaconRound":  # its height must be past the workflow's seed delay
                wf = self.net.workflow(self.wid)
                self.net.wait_height(wf["height"] + wf["seed_delay"])
            if op == "roleAssignment":  # the draw is recomputed on the chain: send the request
                tx = encode_operation(self.net_id, "roleAssignment",
                                      {"network_id": self.net_id, "workflow_id": self.wid})
            found = self.net.commit(tx)
            assert found[2] == CODE_APPLIED, (op, found)
            self.applied.append(found)

    def role(self, role):
        return self.net.workflow(self.wid)["roles"][role]

    def checkpoint(self, role):
        self._variant += 1
        held = self.role(role)
        node = self.fed.nodes[held["node_id"]]
        produced = node.produce(workflow_id=self.wid, artifact_type=ARTIFACT[role],
                                content={"answer": f"{role}-{self._variant}"}, sequence=ROLE_SEQUENCE[role],
                                parents=[], role=role, grant_id=held["grant_id"])
        return encode_operation(self.net_id, "recordCheckpoint", produced.checkpoint)

    def reports(self, height):
        """The block's inclusion reports, with each vote's extension decoded."""
        first = json.loads(self.net.block(height)["txs"][0])
        assert first["operation"] == INCLUSION_REPORTS
        payload = first["payload"]
        votes = [(v["validator"], *decode_extension(base64.b64decode(v["extension"]), self.genesis().params))
                 for v in payload["votes"]]
        return payload, votes

    def genesis(self) -> Genesis:
        from dgi.cometbft.app import load_genesis
        return load_genesis(self.net.nodes[0].home / "config" / "genesis.json")

    def close(self):
        self.net.stop()


@pytest.fixture
def chain(cfg, tasks, tmp_path):
    c = Chain(cfg, tasks, tmp_path / "net")
    yield c
    c.close()


def _op_id(tx):
    return json.loads(tx)["op_id"]


def _all_lazy(chain, tx):
    """Every proposer leaves ``tx`` out unless it is forced (an undetectable censor): it can then
    enter a block only through forced inclusion."""
    for i in range(chain.net.n):
        chain.net.byzantine(i, [_op_id(tx)])


# -- §17.3 item 1: blocks, reports and agreement --------------------------------------------


def test_four_validators_order_the_federation_with_reports_in_every_block(chain):
    net = chain.net
    assert [p for _, p, _ in chain.applied] == [1] * len(chain.applied)  # each after its block's reports
    top = net.height(0)
    net.wait_height(top)
    power = {net.validator_address(i): 1 for i in range(net.n)}
    for h in range(2, top + 1):
        block = net.block(h)
        payload, votes = chain.reports(h)
        assert payload["height"] == h - 1 and payload["round"] == block["last_commit_round"]
        previous = hash_text(bytes.fromhex(net.block(h - 1)["hash"]))
        assert all(named == previous for _, named, _ in votes)  # §12.3 item 1
        assert 3 * sum(power[v] for v, _, _ in votes) > 2 * sum(power.values())
        headers = {net.block(h, i)["app_hash"] for i in range(net.n)}
        assert len(headers) == 1  # every validator computed the same state
    states = [net.state(i) for i in range(net.n)]
    common = min(s["height"] for s in states)
    net.wait_height(common + 1)
    assert len({net.block(common + 1, i)["app_hash"] for i in range(net.n)}) == 1


def test_heights_and_so_deadlines_advance_with_no_operations_submitted(chain):
    """§17.2: the state's height is in the app hash, so CometBFT makes block after block when
    idle, and an open role's remaining blocks run down with the clock."""
    net = chain.net
    role = chain.role("hypothesis")
    start = net.state(0)["height"]
    remaining = role["deadline"] - start
    time.sleep(3)  # ten block intervals at 300 ms; nothing is submitted meanwhile
    now = net.state(0)["height"]
    assert now - start >= 3
    assert chain.role("hypothesis") == role  # still open, with the same deadline
    assert role["deadline"] - now < remaining
    for h in range(start + 1, now + 1):  # the blocks carry only their inclusion reports
        txs = net.block(h)["txs"]
        assert len(txs) == 1 and json.loads(txs[0])["operation"] == INCLUSION_REPORTS


def test_a_validator_configured_with_another_block_interval_does_not_start(tmp_path):
    """Amendment 6 (§18): the application refuses a node whose ``timeout_commit`` is not the
    genesis block interval, before it serves CometBFT."""
    net = LocalNet(tmp_path / "net", "interval-check").init()
    config = net.nodes[0].home / "config" / "config.toml"
    assert 'timeout_commit = "300ms"' in config.read_text()  # set from the genesis parameter
    config.write_text(config.read_text().replace('timeout_commit = "300ms"', 'timeout_commit = "1s"'))
    try:
        with pytest.raises(RuntimeError, match="exited"):
            net.start(0)
    finally:
        net.stop()
    assert "the genesis block interval is 300 ms" in (net.nodes[0].home / "app.out").read_text()


# -- §17.3 item 2: forced inclusion with real votes ------------------------------------------


def test_an_operation_no_proposer_wants_is_forced_in_by_the_reports(chain):
    cp = chain.checkpoint("hypothesis")
    deadline = chain.role("hypothesis")["deadline"]
    _all_lazy(chain, cp)
    height, position, code = chain.net.commit(cp)
    assert (position, code) == (1, CODE_APPLIED) and height <= deadline
    _, votes = chain.reports(height)
    naming = [v for v, _, entries in votes if any(op == _op_id(cp) for _, op in entries)]
    assert 3 * len(naming) > chain.net.n  # reported by validators with more than a third of the power


def _predecessor(net, address):
    """The validator that proposes, in round 0, the height before one ``address`` proposes in round
    0: CometBFT rotates proposers by voting power, read here from the chain's blocks."""
    top = net.height(0)
    for h in range(top - 1, 2, -1):
        # Blocks h - 1 and h both committed in round 0: their proposers are consecutive in the
        # rotation. Block h + 1's last commit gives h's round, block h's gives h - 1's.
        if net.block(h)["proposer"] == address and net.block(h + 1)["last_commit_round"] == 0 \
                and net.block(h)["last_commit_round"] == 0:
            return net.block(h - 1)["proposer"]
    raise AssertionError(f"no block proposed by {address} in round 0 yet")


def _submit_before(net, tx, proposer, timeout=60):
    """Send ``tx`` to every validator as soon as a height that ``proposer`` proposes begins, so
    that it reaches the mempools before that height's precommits and the next height is the
    one that must carry it."""
    def at():
        rs = net.rpc(0, "consensus_state")["round_state"]
        height, round_, _ = rs["height/round/step"].split("/")
        return rs["proposer"]["address"] == proposer and round_ == "0" and int(height)
    height = net.wait(at, timeout, f"a height proposed by {proposer}")
    net.submit(tx)
    return height


def test_a_proposer_that_leaves_out_a_forced_operation_is_rejected(chain):
    """Validator 0 leaves the checkpoint out even when forced; the others only when they may.
    The checkpoint is sent while the validator before validator 0 holds its height, so the height
    that must carry it is validator 0's: the others reject its proposal, and the next round
    commits the checkpoint at position 1, before its deadline. Two roles, so a send that came
    too late for its height (the checkpoint is then forced one height later, by another
    proposer) is tried once more."""
    net = chain.net
    byz = net.validator_address(BYZ)
    net.wait_height(net.height(0) + 2 * net.n)  # enough history to read the rotation
    before = _predecessor(net, byz)
    caught = []
    for role in ("hypothesis", "derivation"):
        cp = chain.checkpoint(role)
        deadline = chain.role(role)["deadline"]
        _all_lazy(chain, cp)
        net.byzantine(BYZ, [_op_id(cp)], forced_too=True)
        sent = _submit_before(net, cp, before)
        height, position, code = net.wait(lambda cp=cp: net.find(cp), 60, "the checkpoint in a block")
        assert (position, code) == (1, CODE_APPLIED) and height <= deadline
        rejections = set()
        for i in range(1, net.n):
            for line in (net.nodes[i].app_home / "abci.log").read_text().splitlines():
                event = json.loads(line)
                if event["event"] == "process_proposal" and not event["accept"]:
                    assert event["proposer"] == byz  # no honest proposal is ever refused
                    rejections.add((event["height"], event["round"]))
        if height == sent + 1:
            assert (height, 0) in rejections  # validator 0's proposal without it was refused
            net.wait_height(height + 1)
            assert net.block(height + 1)["last_commit_round"] >= 1  # and a later round committed it
            caught.append(role)
            break
    assert caught, "the checkpoint never fell due at a height validator 0 proposed"


# -- §17.3 items 3 and 4: restarts ----------------------------------------------------------


def test_a_full_restart_keeps_the_extended_commit_and_the_next_block_still_forces(chain):
    net = chain.net
    before = net.height(0)
    net.stop()  # every validator, with SIGKILL, between two heights
    net.start()
    net.wait_height(before + 1)
    payload, votes = chain.reports(before + 1)  # the first block after the restart has its reports
    assert payload["height"] == before and 3 * len(votes) > 2 * net.n
    cp = chain.checkpoint("hypothesis")
    _all_lazy(chain, cp)
    height, position, code = net.commit(cp)
    assert (position, code) == (1, CODE_APPLIED)
    # Every application's store replays from genesis to the state the chain committed (§10.4
    # item 6): CometBFT's header at height + 1 holds the app hash after height.
    net.wait_height(height + 1)
    header = hash_text(bytes.fromhex(net.block(height + 1)["app_hash"]))
    net.stop()
    genesis = chain.genesis()
    stores = [BlockStore(node.app_home / "application.sqlite", chain.net_id, "application") for node in net.nodes]
    tops = []
    for store in stores:
        app = Application(chain.net_id, store, None, genesis=genesis)
        app.load()  # checks every block's results and app hash against what was recorded
        tops.append(app.info()[0])
        assert store.get(height)["app_hash"] == header
    common = min(tops)
    assert len({store.get(common)["app_hash"] for store in stores}) == 1


def test_a_validator_that_lost_its_store_rejoins_by_block_sync(chain):
    """§12.2 item 3: a validator that lost its store catches up from its peers, its application
    replaying every block, and ends with the same state; the others never stopped."""
    net = chain.net
    net.stop(3)
    net.wipe(3)
    top = net.height(0)
    net.wait_height(top + 3, 0, 1, 2)  # the others go on without it
    net.start(3)
    target = net.height(0)
    net.wait_height(target, 3, timeout=120)
    assert net.block(target, 3)["app_hash"] == net.block(target, 0)["app_hash"]
    cp = chain.checkpoint("hypothesis")
    _all_lazy(chain, cp)
    height, position, code = net.commit(cp)
    assert (position, code) == (1, CODE_APPLIED)
    # CometBFT indexes a block's operations after it commits, so the index may lag the height.
    assert net.wait(lambda: net.find(cp, 3), 60, "the checkpoint in validator 3's index")[:2] == (height, 1)


def test_a_validator_killed_at_each_point_of_a_block_rejoins_with_the_same_state(chain):
    """§10.8 item 3 with CometBFT: validator 3's application is killed during FinalizeBlock,
    between FinalizeBlock and Commit, during the write at Commit, and after Commit. Each time the
    others go on, and validator 3, restarted from disk, replays what it lacks and reaches the
    same app hash as the others."""
    net = chain.net
    for point in CRASH_POINTS:
        height = net.height(0) + 3
        net.crash(3, point, height)
        net.wait(lambda: net.nodes[3].app.poll() is not None, 60, f"validator 3 to stop at {point}")
        net.stop(3)
        (net.nodes[3].app_home / "crash.json").unlink()
        crashed = [json.loads(line) for line in (net.nodes[3].app_home / "abci.log").read_text().splitlines()
                   if '"crash"' in line]
        assert crashed[-1]["point"] == point
        top = net.height(0)
        net.wait_height(top + 2, 0, 1, 2)  # the others go on without it
        net.start(3)
        target = net.height(0)
        net.wait_height(target, 3, timeout=120)
        assert net.block(target, 3)["app_hash"] == net.block(target, 0)["app_hash"], point


def test_a_client_sends_to_every_validator_so_one_that_keeps_an_operation_cannot_bury_it(chain):
    """With no mempool gossip, and validator 0 leaving the checkpoint out of every proposal, the
    checkpoint reaches a block only because the client sent it to the other validators too
    (§10.6.3 item 8, §19.1). A client that stopped at the first validator to admit it would
    leave it with validator 0 alone."""
    from dgi.cometbft.orderer import NetworkOrderer

    net = chain.net
    cp = chain.checkpoint("hypothesis")
    net.stop()
    for node in net.nodes:  # no validator passes on what its mempool holds
        path = node.home / "config" / "config.toml"
        text = path.read_text()
        assert text.count("\nbroadcast = true\n") == 1
        path.write_text(text.replace("\nbroadcast = true\n", "\nbroadcast = false\n"))
    net.byzantine(0, [_op_id(cp)], forced_too=True)
    net.start()
    net.wait_ready()
    orderer = NetworkOrderer(net, chain.genesis())
    assert orderer.submit(cp).applied
    height, _, code = net.wait(lambda: net.find(cp), timeout=60, what="the checkpoint in a block")
    assert code == CODE_APPLIED
    assert net.block(height)["proposer"] != net.validator_address(0)

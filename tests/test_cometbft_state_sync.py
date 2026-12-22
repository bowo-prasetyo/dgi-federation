"""State sync on CometBFT v0.40.1 (ADR 0007 Amendment 18, §35.5 checks 4, 5 and 7).

Four validators run a workflow and offer a snapshot every 10 heights. A fifth node joins by state
sync: CometBFT's light client verifies a header, the application checks the snapshot against the
app hash in it, chunk by chunk, and CometBFT block-syncs the rest. The node is then admitted as a
validator (Amendment 17), proposes with inclusion reports, and an operation every proposer leaves
out unless forced is forced in. It is stopped and restarts from its base snapshot and its blocks.

Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version.
"""

from __future__ import annotations

import json
import os
import time

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from test_cometbft import Chain, cfg, tasks  # noqa: F401  (fixtures)
from test_cometbft_validators import (
    NEW,
    _checkpoint,
    _commit,
    _register_operator,
    _signers,
)

from dgi.cometbft.app import LOG
from dgi.consensus import ConsensusParams
from dgi.registry import CODE_APPLIED, INCLUSION_REPORTS
from dgi.validators import build_approval, build_validator_proposal, proposal_id

INTERVAL = 10


def _events(net, i, event):
    path = net.nodes[i].app_home / LOG
    return [e for e in map(json.loads, path.read_text().splitlines()) if e["event"] == event] if path.exists() else []


def _agree(net, nodes, timeout=90):
    top = max(net.committed(i) for i in nodes)
    net.wait(lambda: all(net.committed(i) >= top for i in nodes), timeout=timeout, what="every node at the top")
    net.wait_height(top + 1, *nodes, timeout=timeout)
    assert len({net.block(top + 1, i)["app_hash"] for i in nodes}) == 1, "the nodes disagree"


@pytest.fixture
def synced(cfg, tasks, tmp_path):  # noqa: F811  (the fixtures imported above)
    # Blocks every second, not 300 ms: CometBFT's block sync hands over to consensus catch-up early
    # after a restore (§35.9), and at 300 ms that catch-up barely outpaces the chain. Ten snapshots
    # are kept, so the one being fetched is not dropped.
    params = ConsensusParams(vote_extensions=True, block_interval_ms=1000)
    c = Chain(cfg, tasks, tmp_path / "net", extra=1, params=params, snapshot_interval=INTERVAL, snapshot_keep=10)
    try:
        yield c
    finally:
        c.close()


def test_a_node_joins_by_state_sync_is_admitted_and_forces_an_operation(synced):
    chain, net = synced, synced.net
    _checkpoint(chain, "hypothesis")
    net.wait(lambda: net.height(0) >= 2 * INTERVAL + 3, timeout=120, what="two snapshots")

    # -- §35.5 item 4: the fifth node joins by state sync, not by replaying.
    net.state_sync(NEW, servers=(0, 1), trust_height=INTERVAL // 2)
    net.start(NEW)
    net.wait(lambda: _events(net, NEW, "restored"), timeout=120, what="the snapshot restored")
    restored = _events(net, NEW, "restored")[0]
    base = restored["height"]
    assert base % INTERVAL == 0 and base >= 2 * INTERVAL
    offered = _events(net, NEW, "offer_snapshot")
    assert offered and offered[-1]["accepted"] and offered[-1]["height"] == base
    caught = time.monotonic()
    net.wait(lambda: net.committed(NEW) >= net.committed(0), timeout=180, what="the fifth node to catch up")
    print(f"caught up in {time.monotonic() - caught:.0f} s after the restore at height {base}")
    status = net.rpc(NEW, "status")["sync_info"]
    assert int(status["earliest_block_height"]) > base  # it holds no block before its snapshot
    assert net.block(base, 0)["app_hash"] != ""  # the others do
    _agree(net, range(5))

    # -- §35.5 item 7: what it does not hold, it says.
    r = net.rpc(NEW, "abci_query", path="/workflow", data="0x" + b"wf-retired-long-ago".hex())["response"]
    assert r["code"] == 1 and f"snapshot at height {base}" in r["log"]
    held = net.rpc(NEW, "abci_query", path="/workflow", data="0x" + chain.wid.encode().hex())["response"]
    assert held["code"] == 0  # a workflow in the state it holds

    # -- It is admitted as a validator (Amendment 17) and signs.
    _register_operator(chain, NEW)
    proposal = build_validator_proposal(chain.net_id, operator_id=net.validator_operator(NEW),
                                        operator_key=net.operator_key(NEW), validator_key=net.consensus_key(NEW),
                                        power=1, valid_until=net.committed(0) + 5000)
    _commit(chain, "proposeValidator", proposal)
    pid = proposal_id("proposeValidator", proposal["body"])
    for i in (0, 1, 2):
        h = _commit(chain, "approveValidatorChange", build_approval(chain.net_id, proposal_id=pid,
                                                                    validator_key=net.consensus_key(i)))
    net.wait_height(h + 3, 0)
    me = net.validator_address(NEW)
    assert me in net.validators(0, h + 2)
    net.wait(lambda: me in _signers(chain, net.height(0) - 1), timeout=60, what="the restored validator to sign")

    # -- It proposes, with inclusion reports, and the others accept.
    def proposed():
        top = net.height(0)
        return next((k for k in range(h + 2, top + 1) if net.block(k)["proposer"] == me), None)
    k = net.wait(proposed, timeout=90, what="a block proposed by the restored validator")
    txs = net.block(k)["txs"]
    assert json.loads(txs[0])["operation"] == INCLUSION_REPORTS

    # -- An operation every proposer leaves out unless forced is forced in.
    cp = chain.checkpoint("derivation")
    op_id = json.loads(cp)["op_id"]
    for i in range(5):
        net.byzantine(i, [op_id])
    height, position, code = net.commit(cp)
    assert (position, code) == (1, CODE_APPLIED)
    _, votes = chain.reports(height)
    named = {v for v, _, entries in votes if any(op == op_id for _, op in entries)}
    assert named, "the operation entered without being reported"
    for i in range(5):
        net.byzantine(i, [])
    _agree(net, range(5))

    # -- §35.5 item 5: stopped, it restarts from its base snapshot and its blocks.
    net.stop(NEW)
    net.start(NEW)
    net.wait(lambda: not net.rpc(NEW, "status")["sync_info"]["catching_up"] and net.committed(NEW) >= net.committed(0),
             timeout=120, what="the restarted node to catch up")
    listening = _events(net, NEW, "listening")
    assert len(listening) == 2 and listening[-1]["height"] > base  # loaded from the base, then replayed
    assert len(_events(net, NEW, "restored")) == 1  # not restored again
    _checkpoint(chain, "review")
    _agree(net, range(5))

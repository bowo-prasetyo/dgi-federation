"""Three of seven CometBFT validators leave in one block with everything they run, while a workflow is under way (ADR 0017
§3.1, check 5 of §6). Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version."""

from __future__ import annotations

import os

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from test_cometbft import Chain, cfg, tasks  # noqa: F401 (fixtures)
from test_cometbft_validators import _checkpoint, _commit

from dgi.config import _key
from dgi.consensus import ConsensusParams
from dgi.keys import KeyPair
from dgi.orderer import encode_operation
from dgi.presence import JOIN, LEAVE, build_join_network, build_leave_network
from dgi.registry import CODE_APPLIED, build_withdrawal_request
from dgi.validators import build_rotation


def test_three_of_seven_leave_in_one_block_and_the_chain_and_the_work_go_on(cfg, tasks, tmp_path):  # noqa: F811
    params = ConsensusParams(vote_extensions=True, block_interval_ms=1200)
    chain = Chain(cfg, tasks, tmp_path / "net", n=7, powers=[10] * 7, params=params)
    net = chain.net
    try:
        _checkpoint(chain, "hypothesis")
        held = chain.role("derivation")
        op = chain.fed.registry.state.nodes[held["node_id"]].operator_id
        okey = _key(cfg, None, f"operator-{op}")
        _commit(chain, LEAVE, build_leave_network(chain.net_id, operator_id=op, operator_key=okey, number=1))
        view = net.node(held["node_id"])
        assert view["status"] == "Suspended" and view["operator_away_since"] and not view["suspensions"]
        _commit(chain, "recordWithdrawal", build_withdrawal_request(
            chain.net_id, workflow_id=chain.wid, role="derivation", node_id=held["node_id"], reason="suspended",
            signer_kind="ledger", signer_id="", key=None))

        # One of the three changes its key in the block in which it leaves.
        old, new = net.consensus_key(6), KeyPair.from_seed(b"n" * 32)
        rec = next(r for r in net.report()["validators"] if r["validator_key"] == old.public)
        txs = [encode_operation(chain.net_id, "rotateValidatorKey", build_rotation(
            chain.net_id, operator_id=net.validator_operator(6), operator_key=net.operator_key(6), validator_key=old.public,
            new_key=new, last_change=rec["last_change"]))]
        txs += [encode_operation(chain.net_id, LEAVE, build_leave_network(
            chain.net_id, operator_id=net.validator_operator(i), operator_key=net.operator_key(i), number=1)) for i in (6, 5, 4)]
        net.wait_height(net.committed(0) + 1, 0)
        for tx in txs:
            net.submit(tx, 0)
        found = [net.wait(lambda tx=tx: net.find(tx), 60, "a leaving in a block") for tx in txs]
        assert [f[2] for f in found] == [CODE_APPLIED] * 4 and len({f[0] for f in found}) == 1
        h = found[0][0]
        net.wait_height(h + 3, 0)
        assert (len(net.validators(0, h + 1)), len(net.validators(0, h + 2))) == (7, 4)
        net.stop(4, 5, 6)  # nothing needs them any more

        moved = chain.role("derivation")
        assert moved["node_id"] != held["node_id"]
        _checkpoint(chain, "derivation")
        _checkpoint(chain, "review")
        _commit(chain, JOIN, build_join_network(chain.net_id, operator_id=op, operator_key=okey, number=2))
        assert net.node(held["node_id"])["status"] == "Active"
        last = net.committed(0)
        net.wait(lambda: all(net.committed(i) >= last for i in range(4)), timeout=60, what="every node to have it")
        block = net.block(last)["app_hash"]
        assert all(net.block(last, i)["app_hash"] == block for i in range(4))
    finally:
        chain.close()

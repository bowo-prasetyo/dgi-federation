"""The node lifecycle on CometBFT v0.40.1 (ADR 0007 Amendment 19, §36.5 check 8).

Four validators, each on an operator of its own, order a federation's workflow. While it runs, one
role holder's key is rotated and its next checkpoint is signed with the new key; another's operator
suspends it and its role moves on by a withdrawal the ledger signs; the validators suspend a third
node until a height, at which it is Active again with no operation; a fourth exits. Every validator
ends with the same app hash.

Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version.
"""

from __future__ import annotations

import os

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from test_cometbft import Chain, cfg, tasks  # noqa: F401  (fixtures)

from dgi.config import _key
from dgi.keys import KeyPair
from dgi.nodes import BY_VALIDATORS, build_exit_node, build_rotate_key, build_suspend
from dgi.orderer import encode_operation
from dgi.registry import CODE_APPLIED, build_withdrawal_request
from dgi.validators import build_approval, proposal_id

REASON = "sha256:" + "cd" * 32


def _commit(chain: Chain, operation: str, payload: dict) -> int:
    height, _, code = chain.net.commit(encode_operation(chain.net_id, operation, payload))
    assert code == CODE_APPLIED, (operation, chain.net.state(0))
    return height


def _checkpoint(chain: Chain, role: str) -> None:
    assert chain.net.commit(chain.checkpoint(role))[2] == CODE_APPLIED


@pytest.fixture
def chain(cfg, tasks, tmp_path):  # noqa: F811  (the fixtures imported above)
    c = Chain(cfg, tasks, tmp_path / "net")
    try:
        yield c
    finally:
        c.close()


def test_rotation_suspensions_and_an_exit_with_a_workflow_running(chain, cfg):  # noqa: F811
    net, nid = chain.net, chain.net_id

    def okey(operator_id: str) -> KeyPair:
        return _key(cfg, None, f"operator-{operator_id}")

    def node(node_id: str) -> dict:
        return net.node(node_id)

    # 1. rotation, mid-workflow: the next checkpoint is signed with the new key
    holder = chain.role("hypothesis")["node_id"]
    view = node(holder)
    new = KeyPair.from_seed(b"rotated-key-of-the-hypothesis-nd")
    _commit(chain, "rotateKey", build_rotate_key(nid, node_id=holder, operator_id=view["operator_id"],
                                                 operator_key=okey(view["operator_id"]), new_key=new, version=0))
    assert node(holder)["public_key"] == new.public and len(node(holder)["key_history"]) == 2
    stale = chain.checkpoint("hypothesis")  # still signed with the old key
    with pytest.raises(RuntimeError, match="no validator admitted"):  # refused by every validator's CheckTx
        net.commit(stale)
    chain.fed.nodes[holder].key = new
    _checkpoint(chain, "hypothesis")

    # 2. an operator suspends its own node, and its role moves on
    derivation = chain.role("derivation")["node_id"]
    op = node(derivation)["operator_id"]
    _commit(chain, "suspendNode", build_suspend(nid, node_id=derivation, operator_id=op, operator_key=okey(op),
                                                reason_hash=REASON, version=0))
    assert node(derivation)["status"] == "Suspended"
    _commit(chain, "recordWithdrawal", build_withdrawal_request(
        nid, workflow_id=chain.wid, role="derivation", node_id=derivation, reason="suspended",
        signer_kind="ledger", signer_id="", key=None))
    moved = chain.net.workflow(chain.wid)["roles"].get("derivation")
    assert moved is None or moved["node_id"] != derivation

    # 3. the validators suspend a node outside the roles until a height
    held = {r["node_id"] for r in chain.net.workflow(chain.wid)["roles"].values()} | {derivation, holder}
    others = sorted(set(chain.fed.nodes) - held)
    assert len(others) >= 2, others
    target, leaving = others[0], others[1]
    until = net.committed(0) + 40
    proposal = build_suspend(nid, node_id=target, operator_id=net.validator_operator(0),
                             operator_key=net.operator_key(0), reason_hash=REASON, version=0,
                             authority=BY_VALIDATORS, until=until, valid_until=net.committed(0) + 5000)
    _commit(chain, "suspendNode", proposal)
    pid = proposal_id("suspendNode", proposal["body"])
    for i in (0, 1, 2):
        h = _commit(chain, "approveValidatorChange", build_approval(nid, proposal_id=pid,
                                                                    validator_key=net.consensus_key(i)))
    assert h < until and node(target)["status"] == "Suspended"
    assert node(target)["suspensions"]["validators"]["until"] == until

    # 4. a fourth node exits
    op = node(leaving)["operator_id"]
    _commit(chain, "exitNode", build_exit_node(nid, node_id=leaving, operator_id=op, operator_key=okey(op), version=0))
    assert node(leaving)["status"] == "Exited"

    # the validators' suspension ends at until, with no operation
    net.wait_height(until, 0, timeout=120)
    net.wait(lambda: node(target)["status"] == "Active", timeout=30, what="the suspension to end at until")
    _checkpoint(chain, "review")
    heights = [net.committed(i) for i in range(4)]
    net.wait(lambda: len({net.state(i)["app_hash"] for i in range(4) if net.committed(i) >= max(heights)}) == 1
             and all(net.committed(i) >= max(heights) for i in range(4)), timeout=60, what="agreement")

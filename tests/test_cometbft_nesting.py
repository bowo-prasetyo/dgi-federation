"""Deeply nested operations against four running CometBFT validators (ADR 0007 §43).

Before the fix, each validator that received the first test's operation stopped with a ``RecursionError``.
Skipped as ``tests/test_cometbft.py`` is.
"""

from __future__ import annotations

import json
import os

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from dgi.cometbft.app import AbciApplication, _op_id
from dgi.cometbft.net import LocalNet
from dgi.registry import CODE_REJECTED

NET = "nesting-net"
DEEP = "[" * 20_000 + "]" * 20_000
OPERATION = ('{"network_id":"' + NET + '","op_id":"sha256:' + "0" * 64 + '","operation":"registerNode","payload":'
             + DEEP + "}")


@pytest.fixture
def net(tmp_path):
    n = LocalNet(tmp_path / "net", NET).init()
    n.start()
    try:
        n.wait_ready()
        n.wait_height(2)
        yield n
    finally:
        n.stop()


def _proposals(net, i):
    for line in (net.nodes[i].app_home / "abci.log").read_text().splitlines():
        event = json.loads(line)
        if event["event"] == "process_proposal":
            yield event


def test_nested_operations_stop_no_validator_sent_or_proposed(net):
    # Anyone may send one: no signature is needed to reach a validator's CheckTx.
    for tx in (OPERATION, DEEP, "[" * 20_000):
        for i in range(net.n):
            answer = net.broadcast(tx, i)
            assert isinstance(answer, tuple), answer  # text: the validator stopped before it answered
            code, log = answer
            assert code == CODE_REJECTED and "nested deeper than 32 levels" in log
    # A Byzantine proposer puts them in its blocks: the others refuse the blocks, and the chain goes on.
    net.insert(0, [OPERATION])
    refused = net.wait(lambda: [e for e in _proposals(net, 1) if not e["accept"]], 60, "a refused proposal")
    assert {e["proposer"] for e in refused} == {net.validator_address(0)}
    assert "nested deeper" in refused[0]["reason"]
    net.wait_height(net.height(1) + 2 * net.n)
    assert all(node.running for node in net.nodes)


def test_a_block_whose_first_operation_is_nested_is_refused_and_logged(net, tmp_path):
    """The log of a refused proposal reads its first operation, which may be why it was refused."""
    from dgi.cometbft.app import load_genesis
    from dgi.cometbft.proto.tendermint.abci import types_pb2 as abci
    app = AbciApplication(tmp_path / "app", load_genesis(net.nodes[0].home / "config" / "genesis.json"))
    for tx in (OPERATION, DEEP, "{", "[]"):
        req = abci.Request(process_proposal=abci.RequestProcessProposal(
            height=1, hash=b"h" * 32, txs=[tx.encode()], proposer_address=b"p" * 20))
        assert app.process_proposal(req).process_proposal.status == abci.ResponseProcessProposal.REJECT
        assert _op_id(tx) is None or tx == OPERATION

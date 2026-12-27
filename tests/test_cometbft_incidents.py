"""An incident on CometBFT v0.40.1 (ADR 0012 §3.2, §6 check 12).

Four validators order a federation's workflow. They contain the holder of a role, whose open work stops and
moves on; then they stop the workflow. A fifth node joins by state sync. Every node ends with the same app
hash, and the report is made from one validator's genesis and stored blocks.

Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version.
"""

from __future__ import annotations

import json
import os
import shutil

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from test_cometbft import Chain, cfg, tasks  # noqa: F401  (fixtures)
from test_cometbft_nodes import _checkpoint, _commit
from test_cometbft_state_sync import INTERVAL, _agree, _events
from test_cometbft_validators import NEW
from test_containment import WHY

from dgi.cli import main
from dgi.consensus import ConsensusParams
from dgi.incidents import build_contain, build_stop
from dgi.nodes import BY_VALIDATORS
from dgi.registry import build_withdrawal_request
from dgi.validators import build_approval, proposal_id


def test_a_node_is_contained_and_a_workflow_stopped(cfg, tasks, tmp_path, capsys):  # noqa: F811
    chain = Chain(cfg, tasks, tmp_path / "net", extra=1, snapshot_interval=INTERVAL, snapshot_keep=10,
                  params=ConsensusParams(vote_extensions=True, block_interval_ms=1000))
    try:
        net, nid = chain.net, chain.net_id

        def passed(operation: str, payload: dict) -> int:
            _commit(chain, operation, payload)
            pid = proposal_id(operation, payload["body"])
            return [_commit(chain, "approveValidatorChange", build_approval(
                nid, proposal_id=pid, validator_key=net.consensus_key(i))) for i in (0, 1, 2)][-1]

        who = {"operator_id": net.validator_operator(0), "operator_key": net.operator_key(0)}
        _checkpoint(chain, "hypothesis")
        node = chain.role("derivation")["node_id"]
        at = passed("containNodes", build_contain(
            nid, nodes={node: 0}, roles=["derivation"], authority=BY_VALIDATORS, open_work=True,
            until=net.committed(0) + 90_000, valid_until=net.committed(0) + 5000, **who, **WHY))
        view = net.node(node)
        assert view["status"] == "Active" and view["containments"]["validators"]["from"] == at
        with pytest.raises(RuntimeError, match="no validator admitted"):
            net.commit(chain.checkpoint("derivation"))
        _commit(chain, "recordWithdrawal", build_withdrawal_request(
            nid, workflow_id=chain.wid, role="derivation", node_id=node, reason="contained", signer_kind="ledger",
            signer_id="", key=None))
        moved = net.workflow(chain.wid)["roles"].get("derivation")
        assert moved is None or moved["node_id"] != node
        stopped = passed("stopWorkflow", build_stop(
            nid, workflow_id=chain.wid, valid_until=net.committed(0) + 5000, **who, **WHY))
        assert net.workflow(chain.wid)["outcome"] == "stopped"
        # A fifth node restores a snapshot taken after both, and holds what the others hold.
        net.wait(lambda: net.height(0) >= (stopped // INTERVAL + 1) * INTERVAL + 3, timeout=60, what="a snapshot")
        net.state_sync(NEW, servers=(0, 1), trust_height=INTERVAL // 2)
        net.start(NEW)
        net.wait(lambda: _events(net, NEW, "restored"), timeout=120, what="the snapshot restored")
        assert _events(net, NEW, "restored")[0]["height"] > stopped
        net.wait(lambda: net.committed(NEW) >= net.committed(0), timeout=180, what="the fifth node to catch up")
        _agree(net, range(5))
    finally:
        chain.close()
    home = tmp_path / "net"
    blocks = min(home.rglob("application.sqlite"))
    genesis = min(home.rglob("genesis.json"))
    copy = tmp_path / "copy.sqlite"
    shutil.copy(blocks, copy)
    capsys.readouterr()
    assert main(["incidents", "--genesis", str(genesis), "--blocks", str(copy)]) == 0
    one = json.loads(capsys.readouterr().out)["incidents"][0]
    assert [(i["operation"], i["applied_at"]) for i in one["instructions"]] == [("containNodes", at),
                                                                                ("stopWorkflow", stopped)]

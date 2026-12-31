"""A grant of the treasury on four CometBFT validators (ADR 0019 §6 check 13): both groups vote on it while a workflow runs, a node
joins by state sync while it waits, and it is paid. Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned
version."""

from __future__ import annotations

import os

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from test_cometbft import Chain, cfg, tasks  # noqa: F401  (fixtures)
from test_cometbft_members import ASKED, KEYS, TEXT
from test_cometbft_presidium import _dgi
from test_cometbft_state_sync import _agree, _events
from test_cometbft_validators import _commit

from dgi.canonical import hash_value
from dgi.consensus import ConsensusParams, Governance
from dgi.registry import CODE_APPLIED
from dgi.treasury import build_grant, build_grant_vote, grant_id
from dgi.validators import build_affiliation

INTERVAL, NOTICE, VOTING, WAIT, SUPPLY = 10, 3, 40, 60, 1_000_000


def test_a_grant_is_voted_on_and_paid_while_a_workflow_runs(cfg, tasks, tmp_path, capsys):  # noqa: F811
    params = ConsensusParams(vote_extensions=True, block_interval_ms=200, setting_notice=NOTICE, setting_voting=VOTING, setting_wait=WAIT,
                             coin=True, coin_supply=SUPPLY, coin_new=100, coin_period=50)
    members = tuple((f"m-{i}", KEYS[f"m-{i}"].public) for i in range(5))
    chain = Chain(cfg, tasks, tmp_path / "net", extra=1, params=params, governance=Governance(members, ASKED, TEXT),
                  snapshot_interval=INTERVAL, snapshot_keep=10)
    net, nid = chain.net, chain.net_id
    keys = {**KEYS, **{net.validator_operator(i): net.operator_key(i) for i in range(4)}}
    paid = net.validator_operator(3)
    try:
        assert net.commit(chain.checkpoint("hypothesis"))[2] == CODE_APPLIED
        for op in ("m-4", paid):
            _commit(chain, "declareAffiliation", build_affiliation(nid, operator_id=op, operator_key=keys[op], group=None, version=1))
        grant = build_grant(nid, operator_id="m-0", operator_key=KEYS["m-0"], number=1, purpose="security", document_hash=hash_value("why"),
                            payments={"m-4": 60_000, paid: 40_000})
        gid, opens = grant_id(grant["body"]), _commit(chain, "proposeTreasuryGrant", grant) + NOTICE
        net.wait_height(opens, 0)
        for op in ("m-0", "m-1", "m-2", *(net.validator_operator(i) for i in range(3))):
            _commit(chain, "voteOnTreasuryGrant", build_grant_vote(nid, operator_id=op, operator_key=keys[op], grant_id=gid, number=1, vote="yes"))
        assert net.commit(chain.checkpoint("derivation"))[2] == CODE_APPLIED
        net.wait_height(opens + VOTING + INTERVAL + 2, 0)  # it was counted, and waits
        net.state_sync(4, servers=(0, 1), trust_height=net.committed(0) - INTERVAL)
        net.start(4)
        net.wait(lambda: net.committed(4) >= net.committed(0), timeout=120, what="the new node to catch up")
        assert _events(net, 4, "restored")
        assert net.commit(chain.checkpoint("review"))[2] == CODE_APPLIED
        net.wait_height(opens + VOTING + WAIT + 3, 0, timeout=120)
        _agree(net, [0, 1, 2, 3, 4])
    finally:
        chain.close()
    code, shown = _dgi(capsys, "treasury", net, 3)  # replayed to the same app hashes
    [row] = shown["grants"]
    assert code == 0 and (row["status"], row["ended_at"]) == ("paid", opens + VOTING + WAIT + 1)
    assert row["count"]["members"]["not_voted"] == ["m-3", "m-4"] and row["count"]["validators"]["would_be_paid"] == [paid]
    assert {a["operator_id"]: a["balance"] for a in shown["accounts"]} == {"m-4": 60_000, paid: 40_000}
    new = 100 * (len(shown["periods"]) - 1)
    assert new >= 200 and shown["coins"] == {"all": SUPPLY + new, "at_the_start": SUPPLY, "new": new, "treasury": SUPPLY + new - 100_000,
                                             "accounts": 100_000}
    assert _dgi(capsys, "treasury", net, 0)[1]["grants"] == shown["grants"]

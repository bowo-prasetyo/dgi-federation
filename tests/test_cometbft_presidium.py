"""An office of the Presidium on four CometBFT validators (ADR 0018 §6 check 11): it is drawn, reports, calls and is answered while
a workflow runs; a node joins by state sync; and it is lost after two missed reports. Skipped unless ``DGI_COMETBFT_BIN`` names a
``cometbft`` binary of the pinned version."""

from __future__ import annotations

import json
import os

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from test_cometbft import Chain, cfg, tasks  # noqa: F401  (fixtures)
from test_cometbft_seats import Seats
from test_cometbft_state_sync import _agree, _events
from test_cometbft_validators import _commit

from dgi.canonical import hash_value
from dgi.cli import main
from dgi.consensus import ConsensusParams, Governance
from dgi.keys import KeyPair
from dgi.offices import build_candidacy, build_candidate_vote, candidacy_id
from dgi.provenance import ModelProvenance, NodeSpec, RuntimeProvenance
from dgi.registry import build_activation, build_registration
from dgi.statements import build_statement, build_statement_answer, statement_id

NOTICE, PERIOD, INTERVAL, TEXT = 4, 50, 10, hash_value("a text")
KEYS = {f"m-{i}": KeyPair.from_seed(bytes([i + 1]) * 32) for i in range(5)}
NODE = KeyPair.from_seed(bytes([99]) * 32)


def _dgi(capsys, command: str, net, i: int) -> tuple[int, dict]:
    """Over the blocks of node ``i``, which doesn't run, replayed to the same app hashes."""
    capsys.readouterr()
    code = main([command, "--genesis", str(net.nodes[i].home / "config" / "genesis.json"), "--blocks",
                 str(net.nodes[i].app_home / "application.sqlite")])
    return code, json.loads(capsys.readouterr().out)


def test_an_office_is_drawn_reports_calls_and_is_answered(cfg, tasks, tmp_path, capsys):  # noqa: F811
    named = tuple((op, k.public) for op, k in KEYS.items())
    params = ConsensusParams(vote_extensions=True, block_interval_ms=200, beacon_margin_ms=700, beacon_skew_ms=100,
                             application_notice=NOTICE, presidium=True, office_term=14 * PERIOD, office_report_period=PERIOD)
    chain = Chain(cfg, tasks, tmp_path / "net", extra=1, params=params, governance=Governance(named, TEXT, TEXT),
                  snapshot_interval=INTERVAL, snapshot_keep=10)
    net, nid = chain.net, chain.net_id
    try:
        spec = NodeSpec(node_id="node-m-0", operator_id="m-0", role="hypothesis", model=ModelProvenance("m", "fam", "mock"),
                        runtime=RuntimeProvenance("rt", "1"))
        _commit(chain, "registerNode", build_registration(nid, spec, KEYS["m-0"], NODE))
        _commit(chain, "activateNode", build_activation(nid, "node-m-0", KEYS["m-0"]))
        stands = build_candidacy(nid, operator_id="m-0", operator_key=KEYS["m-0"], number=1, offices=["ethics"], document_hash=TEXT,
                                 valid_until=net.committed(0) + 1000)
        cid = candidacy_id(stands["body"])
        net.wait_height(_commit(chain, "standForOffice", stands) + NOTICE, 0)
        for op in ("m-1", "m-2", "m-3"):
            accepted = _commit(chain, "voteOnCandidate", build_candidate_vote(nid, operator_id=op, operator_key=KEYS[op], candidacy_id=cid,
                                                                             number=1))
        net.wait_height(accepted + 1, 0)
        seats = Seats(chain)
        seats.draw(0, wait=False)
        # The round is in one of the next blocks; who holds the office is in the state of every node.
        since = net.wait(lambda: _since(chain), timeout=60, what="the draw")

        # The office's report starts from what the blocks show, which any stopped node's copy gives.
        net.stop(3)
        code, governance = _dgi(capsys, "governance", net, 3)
        assert code == 0
        net.start(3)
        net.wait_ready(3)
        net.wait(lambda: net.committed(3) >= net.committed(0), timeout=60, what="node 3 to catch up")
        said = {"operator_id": "m-0", "operator_key": KEYS["m-0"], "node_id": "node-m-0", "node_key": NODE, "since": since,
                "office": "ethics", "document_hash": TEXT}
        report = build_statement(nid, **said, number=1, kind="report", valid_until=net.committed(0) + PERIOD - 5, basis={
            "report": "governance", "height": governance["height"], "hash": governance["report_hash"]})
        reported = _commit(chain, "publishStatement", report)
        call = build_statement(nid, **said, number=2, kind="call", call="second_thoughts", to="validators",
                               valid_until=net.committed(0) + PERIOD - 5)
        _commit(chain, "publishStatement", call)
        seats.checkpoint("hypothesis")
        sid = statement_id(call["body"])
        op = net.validator_operator(0)
        _commit(chain, "answerStatement", build_statement_answer(nid, operator_id=op, operator_key=net.operator_key(0), statement_id=sid,
                                                                 number=1, answer="disagree", reasons_hash=TEXT))
        _commit(chain, "answerStatement", build_statement_answer(nid, operator_id="m-1", operator_key=KEYS["m-1"], statement_id=sid,
                                                                 number=1, answer="agree"))
        seats.checkpoint("derivation")

        # A node joins from a snapshot that has the office in it, and goes on alike while two reports are missed.
        net.wait_height(net.committed(0) + INTERVAL + 2, 0)
        net.state_sync(4, servers=(0, 1), trust_height=net.committed(0) - INTERVAL)
        net.start(4)
        net.wait(lambda: net.committed(4) >= net.committed(0), timeout=120, what="the new node to catch up")
        assert _events(net, 4, "restored")
        net.wait_height(reported + 3 * PERIOD + 2, 0, timeout=180)
        _agree(net, [0, 1, 2, 3, 4])
    finally:
        chain.close()
    code, shown = _dgi(capsys, "presidium", net, 3)
    [term] = shown["terms"]
    assert code == 1 and (term["office"], term["operator_id"], term["since"], term["how"]) == ("ethics", "m-0", since, "missed_reports")
    assert len(term["missed"]) == 2 and term["ended_at"] == term["missed"][1] == term["missed"][0] + PERIOD
    first, second = shown["statements"]
    assert first["basis_is"] == "same" and first["published_at"] == reported and second["agrees"] == ["m-1"] and second["disagrees"] == [op]
    assert second["status"] == "time_up" and second["followed_by"] == [] and len(shown["flags"]) == 3
    assert _dgi(capsys, "presidium", net, 0)[1]["statements"] == shown["statements"]
    # Who contributed what (ADR 0019 §3.1): from two nodes' blocks, over all periods. The votes are those of a real engine.
    code, one = _dgi(capsys, "contributions", net, 0)
    total: dict = {}
    for p in one["periods"]:
        assert p["to"] - p["from"] < PERIOD and p["unknown_validators"] == {}
        for owner, row in p["owners"].items():
            for part in ("validator", "governance"):
                for what, n in row.get(part, {}).items():
                    total[owner, what] = total.get((owner, what), 0) + n
    # The first block has no reports, and the last one's votes would be in the next.
    assert code == 0 and all(total[net.validator_operator(i), "blocks"] == one["height"] - 1 for i in range(4))
    assert all(total[net.validator_operator(i), "voted"] > one["height"] / 2 for i in range(4))
    assert total["m-0", "publishStatement"] == 2 and total["m-1", "answerStatement"] == total[op, "answerStatement"] == 1
    other = _dgi(capsys, "contributions", net, 3)[1]
    n = min(sum(p["over"] for p in r["periods"]) for r in (one, other))
    assert n > 2 and [p for p in one["periods"] if p["over"]][:n] == [p for p in other["periods"] if p["over"]][:n]


def _since(chain: Chain) -> int | None:
    """The first height of the term that the draw began, from the blocks: the one after the round's."""
    if not hasattr(chain, "looked"):
        chain.looked = chain.net.committed(0) - 5
    while chain.looked <= chain.net.committed(0) - 1:
        chain.looked += 1
        if any(json.loads(tx)["operation"] == "beaconRound" for tx in chain.net.block(chain.looked)["txs"]):
            return chain.looked + 1
    return None

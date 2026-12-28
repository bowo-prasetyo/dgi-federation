"""A setting and a rule change on four CometBFT validators while a workflow runs (ADR 0016 §3.2, check 14 of §6). Skipped
unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version."""

from __future__ import annotations

import json
import os

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from test_cometbft import Chain, cfg, tasks  # noqa: F401 (fixtures)
from test_cometbft_members import ASKED, KEYS, TEXT
from test_cometbft_validators import _commit

from dgi.canonical import hash_value
from dgi.cli import main
from dgi.consensus import ConsensusParams, Governance
from dgi.registry import CODE_APPLIED
from dgi.rule_changes import (
    PROPOSE,
    REVIEW,
    VOTE,
    build_change_vote,
    build_review,
    build_rule_change,
    change_id,
)

NEW_TEXT = hash_value("a better constitution")


def test_a_setting_and_a_rule_change_while_a_workflow_runs(cfg, tasks, tmp_path, capsys):  # noqa: F811
    params = ConsensusParams(vote_extensions=True, block_interval_ms=200, setting_notice=2, setting_voting=40, setting_wait=4,
                             rule_notice=12, rule_voting=40, rule_wait=8)
    members = tuple((f"m-{i}", KEYS[f"m-{i}"].public) for i in range(5))
    chain = Chain(cfg, tasks, tmp_path / "net", params=params, governance=Governance(members, ASKED, TEXT))
    net, net_id = chain.net, chain.net_id
    signers = {**KEYS, **{net.validator_operator(i): net.operator_key(i) for i in range(4)}}

    def propose(op: str, **changes: tuple) -> tuple[str, dict]:
        payload = build_rule_change(net_id, operator_id=op, operator_key=signers[op], number=1, document_hash=hash_value("why"),
                                    changes=[{"name": n, "from": a, "to": b} for n, (a, b) in changes.items()])
        h = _commit(chain, PROPOSE, payload)
        kind = payload["body"]["kind"]
        opens = h + getattr(params, f"{kind}_notice")
        closes = opens + getattr(params, f"{kind}_voting")
        return change_id(payload["body"]), {"opens": opens, "effective_at": closes + getattr(params, f"{kind}_wait") + 1}

    try:
        assert net.commit(chain.checkpoint("hypothesis"))[2] == CODE_APPLIED  # a workflow is half done
        rule, r = propose("m-0", constitution=(TEXT, NEW_TEXT), member_term=(15000000, 9000000))
        setting, s = propose(net.validator_operator(0), workflow_retention=(10000, 5000), assignment_window=(1000, 900))
        for op in ("m-1", net.validator_operator(1)):
            _commit(chain, REVIEW, build_review(net_id, operator_id=op, operator_key=signers[op], change_id=rule,
                                                review_hash=hash_value(op)))
        net.wait_height(max(s["opens"], r["opens"]), 0)
        for op in ("m-0", "m-1", "m-2", "m-3", *(net.validator_operator(i) for i in range(3))):
            for cid in (setting, rule):
                _commit(chain, VOTE, build_change_vote(net_id, operator_id=op, operator_key=signers[op], change_id=cid, number=1,
                                                       vote="yes"))
        net.wait_height(s["effective_at"], 0)
        assert net.commit(chain.checkpoint("derivation"))[2] == CODE_APPLIED  # under the new setting
        net.wait_height(r["effective_at"], 0)
        assert net.commit(chain.checkpoint("review"))[2] == CODE_APPLIED  # and under the new rule
        last = net.committed(0) + 1
        net.wait(lambda: all(net.committed(i) >= last for i in range(4)), timeout=60, what="every node to have it")
        genesis, blocks = net.nodes[3].home / "config" / "genesis.json", net.nodes[3].app_home / "application.sqlite"
    finally:
        chain.close()
    capsys.readouterr()
    assert main(["governance", "--genesis", str(genesis), "--blocks", str(blocks)]) == 0  # replayed to the same app hashes
    report = json.loads(capsys.readouterr().out)
    assert {c["change_id"]: (c["kind"], c["status"], c["ended_at"]) for c in report["changes"]} == {
        rule: ("rule", "in_force", r["effective_at"]), setting: ("setting", "in_force", s["effective_at"])}
    for name, value, at in (("constitution", NEW_TEXT, r), ("member_term", 9000000, r), ("workflow_retention", 5000, s),
                            ("assignment_window", 900, s)):
        assert (report["rules"][name]["value"], report["rules"][name]["since"]) == (value, at["effective_at"])
    assert report["changes"][0]["count"]["members"]["not_voted"] == ["m-4"]

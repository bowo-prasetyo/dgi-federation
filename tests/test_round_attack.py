"""The round attack with real votes (ADR 0007 §10.8 item 6.8, §11.7 item 10, §20).

Validator 2 runs a CometBFT built with ``tests/cometbft/round-attack.patch``. At a height H
whose next height it proposes, it precommits nil in public in round 0 and keeps back a precommit
for the block, with its extension. One honest validator is stopped (one that does not propose
just before the attacker), so round 0 fails: two precommits for the block, one nil. A later round commits the block. Proposing H + 1 in round 0, validator 2
gives its application the round 0 extended votes in place of the commit round's, and the
application reports them, as an honest application reports what CometBFT gives it. Every
signature verifies, for round 0, with three quarters of the power. The honest validators must
reject the proposal because the reports are not from the commit round.

Skipped unless ``DGI_COMETBFT_BIN`` and ``DGI_COMETBFT_ATTACK_BIN`` (the patched binary) are set.
"""

from __future__ import annotations

import json
import os
import re
import time

import pytest

pytest.importorskip("google.protobuf")
if not (os.environ.get("DGI_COMETBFT_BIN") and os.environ.get("DGI_COMETBFT_ATTACK_BIN")):
    pytest.skip("DGI_COMETBFT_BIN or DGI_COMETBFT_ATTACK_BIN is not set", allow_module_level=True)

from dgi.cometbft.app import load_genesis
from dgi.cometbft.net import LocalNet
from dgi.consensus import ReportsError, hash_text, verify_reports

ATTACKER = 2


def _stopped(net) -> int:
    """The validator to stop: two places from the attacker in the proposer rotation. With equal
    power CometBFT rotates proposers in the order of their addresses, which come from keys made
    for each run. The attack needs the attacker to propose H + 1 in round 0, so the validator
    before it in that order must propose H and be running; the one two places away is neither
    before nor after the attacker, whichever way the rotation runs."""
    order = sorted(range(net.n), key=net.validator_address)
    return order[(order.index(ATTACKER) + 2) % net.n]
KEPT = re.compile(r"dgi round attack: kept the round 0 votes.*height=(\d+) commit_round=(\d+)")


def _log(net, i):
    return [json.loads(line) for line in (net.nodes[i].app_home / "abci.log").read_text().splitlines()]


def _kept(net, timeout=120):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        m = KEPT.search((net.nodes[ATTACKER].home / "node.out").read_text())
        if m:
            return int(m.group(1)), int(m.group(2))
        time.sleep(0.2)
    pytest.fail("the attacker never kept round 0 votes:\n" +
                "\n".join(line for line in (net.nodes[ATTACKER].home / "node.out").read_text().splitlines()
                          if "dgi round attack" in line))


def test_the_round_attack_with_real_votes_is_rejected(tmp_path):
    net = LocalNet(tmp_path / "net", "round-attack", node_binary={ATTACKER: os.environ["DGI_COMETBFT_ATTACK_BIN"]},
                   node_env={ATTACKER: {"DGI_ROUND_ATTACK_FROM": "3"}}).init()
    stopped = _stopped(net)
    running = [i for i in range(net.n) if i != stopped]
    honest = [i for i in running if i != ATTACKER]
    try:
        net.start(*running)
        height, commit_round = _kept(net)
        assert commit_round >= 1
        net.wait_height(height + 2, *running)
        attacker = net.validator_address(ATTACKER)
        genesis = load_genesis(net.nodes[0].home / "config" / "genesis.json")
        block_h = hash_text(bytes.fromhex(net.block(height, honest[0])["hash"]))

        # The honest validators rejected the attacker's proposal for H + 1, for the round alone.
        for i in honest:
            rejected = [e for e in _log(net, i) if e["event"] == "process_proposal" and e["height"] == height + 1
                        and e["proposer"] == attacker and not e["accept"]]
            assert rejected, f"validator {i} did not reject the attacker's proposal at {height + 1}"
            entry = rejected[0]
            assert entry["round"] == commit_round  # the commit round CometBFT gives (§11.7 item 10)
            assert f"from round 0, not the commit round {commit_round}" in entry["reason"]
            payload = entry["reports"]
            assert payload["round"] == 0
            # Nothing else is wrong with them: every signature verifies for round 0, every extension
            # names block H, and they carry three quarters of the power.
            votes = verify_reports(genesis, payload, height=height, commit_round=0, block_hash=block_h)
            assert len(votes) == 3 and attacker in {v.validator.address for v in votes}
            with pytest.raises(ReportsError, match="not the commit round"):
                verify_reports(genesis, payload, height=height, commit_round=commit_round, block_hash=block_h)
            with pytest.raises(ReportsError, match="does not verify"):  # signed for round 0, not the commit round
                verify_reports(genesis, {**payload, "round": commit_round}, height=height,
                               commit_round=commit_round, block_hash=block_h)

        # H + 1 was then committed in a later round, with the commit round's reports.
        block = net.block(height + 1, honest[0])
        reports = json.loads(block["txs"][0])
        assert reports["operation"] == "inclusionReports" and reports["payload"]["round"] == commit_round
        assert int(block["last_commit_round"]) == commit_round
        heights = {net.block(height + 1, i)["app_hash"] for i in running}
        assert len(heights) == 1
    finally:
        net.stop()

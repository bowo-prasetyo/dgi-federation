"""Members on four CometBFT validators (ADR 0016 §3.1): the genesis names them, one is admitted, one leaves, and too few
are left. Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version."""

from __future__ import annotations

import json
import os

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from test_cometbft import Chain, cfg, tasks  # noqa: F401 (fixtures)
from test_cometbft_validators import _commit

from dgi.admission import build_vote
from dgi.canonical import hash_value
from dgi.cli import main
from dgi.consensus import ConsensusParams, Governance
from dgi.keys import KeyPair
from dgi.membership import (
    build_leave,
    build_member_application,
    build_member_vote,
    member_application_id,
)
from dgi.validators import build_affiliation

ASKED, TEXT, NOTICE = hash_value("what is asked of a member"), hash_value("the constitution"), 4
KEYS = {f"m-{i}": KeyPair.from_seed(bytes([i + 1]) * 32) for i in range(7)}


def _asks(chain: Chain, op: str) -> tuple[str, int]:
    net = chain.net
    said = build_affiliation(chain.net_id, operator_id=op, operator_key=KEYS[op], group=None, version=1)
    payload = build_member_application(
        chain.net_id, operator_id=op, operator_key=KEYS[op], number=1, criteria_hash=ASKED, disclosure_hash=hash_value("d"),
        valid_until=net.committed(0) + 3000, affiliation=said)
    return member_application_id(payload["body"]), _commit(chain, "applyMember", payload)


def test_a_member_is_admitted_and_the_validators_help_when_too_few_are_left(cfg, tasks, tmp_path, capsys):  # noqa: F811
    named = tuple((f"m-{i}", KEYS[f"m-{i}"].public) for i in range(5))
    params = ConsensusParams(vote_extensions=True, block_interval_ms=200, application_notice=NOTICE)
    chain = Chain(cfg, tasks, tmp_path / "net", params=params, governance=Governance(named, ASKED, TEXT))
    net = chain.net
    try:
        aid, h = _asks(chain, "m-5")
        net.wait_height(h + NOTICE, 0)
        for op in ("m-0", "m-1", "m-2"):
            joined = _commit(chain, "voteAsMember", build_member_vote(chain.net_id, operator_id=op, operator_key=KEYS[op],
                                                                     ballot_id=aid, number=1))
        for op, since in (("m-5", joined), ("m-0", 0)):  # it is one: only a member can leave
            _commit(chain, "leaveMembership", build_leave(chain.net_id, operator_id=op, operator_key=KEYS[op], since=since))
        aid, h = _asks(chain, "m-6")
        net.wait_height(h + NOTICE, 0)
        for i in range(3):
            joined = _commit(chain, "voteOnApplication", build_vote(chain.net_id, application_id=aid, number=1,
                                                                    validator_key=net.consensus_key(i)))
        last = net.committed(0) + 1
        net.wait(lambda: all(net.committed(i) >= last for i in range(4)), timeout=60, what="every node to have it")
        genesis, blocks = net.nodes[3].home / "config" / "genesis.json", net.nodes[3].app_home / "application.sqlite"
    finally:
        chain.close()
    capsys.readouterr()
    assert main(["governance", "--genesis", str(genesis), "--blocks", str(blocks)]) == 0  # replayed to the same app hashes
    report = json.loads(capsys.readouterr().out)
    assert {m["operator_id"]: (m["how"], m.get("counts")) for m in report["members"]} == {
        "m-0": ("left", None), "m-5": ("left", None), **{f"m-{i}": (None, True) for i in (1, 2, 3, 4, 6)}}
    assert [(a["status"], a["count"]["decided_by"]) for a in report["applications"]] == [
        ("admitted", "members"), ("admitted", "validators")]
    assert report["members"][-1]["since"] == joined and report["count"]["counting"] == 5

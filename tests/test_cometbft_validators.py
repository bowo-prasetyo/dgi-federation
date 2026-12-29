"""The validator set on CometBFT v0.40.1 (ADR 0007 Amendment 17, §34.5 checks 2, 7 and 8).

Four validators, each on an operator of its own, and a fifth node that is not a validator at the
genesis. A workflow runs throughout, as in ``test_cometbft``: its role holders' checkpoints are
committed before, between and after the changes.

Skipped unless ``DGI_COMETBFT_BIN`` names a ``cometbft`` binary of the pinned version.
"""

from __future__ import annotations

import hashlib
import json
import os

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set: no CometBFT binary to run", allow_module_level=True)

from test_cometbft import CRITERIA, Chain, cfg, tasks  # noqa: F401  (fixtures)

from dgi.admission import application_id, build_application, build_vote
from dgi.canonical import hash_value
from dgi.consensus import ConsensusParams
from dgi.keys import KeyPair
from dgi.orderer import encode_operation
from dgi.registry import CODE_APPLIED
from dgi.validators import address_of, build_affiliation, build_exit

NOTICE, TRIAL = 5, 12
NEW = 4  # the node that is not a validator at the genesis


def _commit(chain: Chain, operation: str, payload: dict) -> int:
    height, _, code = chain.net.commit(encode_operation(chain.net_id, operation, payload))
    assert code == CODE_APPLIED, (operation, chain.net.state(0))
    return height


def _apply(chain: Chain, i: int, vkey: KeyPair, power: int) -> tuple[str, int]:
    """Operator ``i`` of the harness, which needs no node of the federation, applies with this key (ADR 0015)."""
    net, op = chain.net, chain.net.validator_operator(i)
    number = net.applications = getattr(net, "applications", 0) + 1
    payload = build_application(
        chain.net_id, operator_id=op, operator_key=net.operator_key(i), validator_key=vkey, power=power, number=number,
        criteria_hash=CRITERIA, disclosure_hash=hash_value("disclosure"), valid_until=net.committed(0) + 5000,
        affiliation=build_affiliation(chain.net_id, operator_id=op, operator_key=net.operator_key(i), group=None,
                                      version=number))
    return application_id(payload["body"]), _commit(chain, "applyValidator", payload)


def _vote(chain: Chain, aid: str, i: int) -> int:
    return _commit(chain, "voteOnApplication", build_vote(chain.net_id, application_id=aid, number=1,
                                                          validator_key=chain.net.consensus_key(i)))


def _checkpoint(chain: Chain, role: str) -> None:
    found = chain.net.commit(chain.checkpoint(role))
    assert found[2] == CODE_APPLIED


def _signers(chain: Chain, height: int) -> set[str]:
    commit = chain.net.rpc(0, "commit", height=height)["signed_header"]["commit"]
    return {s["validator_address"] for s in commit["signatures"] if s["block_id_flag"] == 2}


@pytest.fixture
def five(cfg, tasks, tmp_path):  # noqa: F811  (the fixtures imported above)
    params = ConsensusParams(vote_extensions=True, block_interval_ms=300, application_notice=NOTICE, validator_trial=TRIAL)
    c = Chain(cfg, tasks, tmp_path / "net", extra=1, params=params, powers=[10] * 4)
    try:
        yield c
    finally:
        c.close()


def test_a_fifth_validator_is_admitted_then_one_exits_with_a_workflow_running(five):
    chain, net = five, five.net
    _checkpoint(chain, "hypothesis")
    net.start(NEW)  # a full node: it follows the chain, and is no validator
    net.wait(lambda: net.height(NEW) >= net.height(0), timeout=90, what="the fifth node to catch up")
    genesis_set = net.validators(0, net.height(0))
    assert len(genesis_set) == 4 and net.validator_address(NEW) not in genesis_set

    # A newcomer that never starts (ADR 0015 §6 check 5): out after its trial, and the chain goes on.
    absent = KeyPair.from_seed(hashlib.sha256(f"{chain.net_id}/absent".encode()).digest())
    aid, h = _apply(chain, NEW, absent, power=10)
    net.wait_height(h + NOTICE, 0)
    for i in (0, 1, 2):
        h = _vote(chain, aid, i)
    net.wait_height(h + TRIAL + 5, 0)
    out = next(r for r in net.report()["validators"] if r["address"] == address_of(absent.public))
    assert out["status"] == "exited" and out["trial"]["result"] == "failed" and out["trial"]["signed"] == 0
    assert address_of(absent.public) in net.validators(0, h + 2)
    assert net.validators(0, net.height(0)) == genesis_set

    vkey = net.consensus_key(NEW)
    aid, h = _apply(chain, NEW, vkey, power=10)
    net.wait_height(h + NOTICE, 0)
    for i in (0, 1):  # two of four: not more than two thirds, so nothing changes
        _vote(chain, aid, i)
    assert not [r for r in net.report()["validators"] if r["address"] == net.validator_address(NEW)]
    h = _vote(chain, aid, 2)
    net.wait_height(h + 3, 0)
    assert net.validators(0, h + 1) == genesis_set  # the update returned at h is CometBFT's from h + 2
    assert net.validators(0, h + 2) == sorted(genesis_set + [net.validator_address(NEW)])
    net.wait(lambda: net.validator_address(NEW) in _signers(chain, net.height(0) - 1), timeout=60,
             what="the admitted validator to sign a commit")

    def judged():
        return next(r for r in net.report()["validators"] if r["address"] == net.validator_address(NEW))["trial"]["result"]
    assert net.wait(judged, timeout=60, what="the end of the trial") == "passed"
    net.wait_height(net.height(0) + 3, 0)
    report = net.report()
    assert {r["power"] for r in report["validators"] if r["status"] == "active"} == {10}
    powers = net.rpc(0, "validators", height=net.height(0) - 1)["validators"]
    assert sorted(int(v["voting_power"]) for v in powers) == [10] * 5
    assert {r["operator_id"] for r in report["validators"] if r["power"]} == {net.validator_operator(i)
                                                                             for i in range(5)}
    assert report["flags"] == []
    from dgi.cli import main as cli

    assert cli(["validators", "--rpc", f"http://127.0.0.1:{net.nodes[0].rpc}"]) == 0  # nothing to flag
    _checkpoint(chain, "derivation")

    leaving = 3
    rec = next(r for r in report["validators"] if r["address"] == net.validator_address(leaving))
    h = _commit(chain, "exitValidator", build_exit(chain.net_id, operator_id=net.validator_operator(leaving),
                                                   operator_key=net.operator_key(leaving),
                                                   validator_key=rec["validator_key"],
                                                   last_change=rec["last_change"]))
    net.wait_height(h + 3, 0)
    assert net.validator_address(leaving) in net.validators(0, h + 1)
    assert net.validator_address(leaving) not in net.validators(0, h + 2)
    _checkpoint(chain, "review")
    heights = [net.committed(i) for i in range(5)]
    net.wait(lambda: len({net.state(i)["app_hash"] for i in range(5) if net.committed(i) >= max(heights)}) == 1
             and all(net.committed(i) >= max(heights) for i in range(5)), timeout=60, what="agreement")


def test_a_double_sign_suspends_the_validator_in_the_block_that_carries_the_evidence(five):
    chain, net = five, five.net
    signer = 3
    net.twin(NEW, of=signer)  # a second copy of validator 3: both sign, and both propose its turns
    net.start(NEW)
    address = net.validator_address(signer)
    app_log = net.nodes[0].app_home / "abci.log"

    def evidence():
        for line in app_log.read_text().splitlines():
            event = json.loads(line)
            if event["event"] == "misbehaviour" and address in event["validators"]:
                return event["height"]
        return None

    h = net.wait(evidence, timeout=240, what="double-sign evidence for validator 3")
    net.stop(NEW)
    net.wait_height(h + 3, 0)
    report = net.report()
    rec = next(r for r in report["validators"] if r["address"] == address)
    assert rec["status"] == "suspended" and rec["power"] == 0
    assert rec["last_change"] == h  # in the block that carries the evidence
    assert address in net.validators(0, h + 1) and address not in net.validators(0, h + 2)
    _checkpoint(chain, "hypothesis")  # the three left go on
    assert address_of(rec["validator_key"]) == address
    assert net.block(h)["misbehaviour"] == [address]  # as a follower reads it from the block
    # It exits. CometBFT has it no more, so it must not be told to remove it: every node stopped here before §46.
    gone = _commit(chain, "exitValidator", build_exit(
        chain.net_id, operator_id=net.validator_operator(signer), operator_key=net.operator_key(signer),
        validator_key=rec["validator_key"], last_change=rec["last_change"]))
    net.wait_height(gone + 3, 0)
    assert next(r for r in net.report()["validators"] if r["address"] == address)["status"] == "exited"
    _checkpoint(chain, "derivation")

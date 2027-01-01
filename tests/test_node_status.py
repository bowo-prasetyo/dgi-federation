"""``dgi status`` (ADR 0020 §3.1 item 4, check 5 of §6): it notices each problem that it names, and is silent without one. What it
asks of a running node is tested with the guide (``test_cometbft_guide.py``)."""

from __future__ import annotations

import pytest
from test_members import Members
from test_rule_changes import Voting
from test_validators import NET

from dgi import environment
from dgi.node_status import needs, summary
from dgi.operator_view import outlook, standing
from dgi.validators import build_affiliation_proposal

KEY, OTHER = "ed25519:" + "A" * 43, "ed25519:" + "B" * 43
WELL = {"network_id": "n", "height": 1000, "catching_up": False, "peers": 3, "now_ms": 1_000_000, "block_ms": 1000.0, "last_block_ms": 999_000,
        "signed": [20, 20], "disk_free": 2**40, "versions_ahead": [], "member_term": 10_000, "validator_term": 10_000,
        "validators": {KEY: 1, OTHER: 1}, "validator_key": KEY, "operator": None}
OPERATOR = {"operator_id": "op-a", "left_at": None, "coins": 0, "nodes": {"node-a": "Active"}, "gateways": {}, "office": None, "waiting": [],
            "validators": {KEY: {"status": "active", "power": 1, "trial": False, "last_change": 0, "term_ends": None}},
            "member": {"since": 1, "until": 9_000, "rests": None}}


def said(**changes) -> list[str]:
    return needs({**WELL, **changes})


def of(**changes) -> list[str]:
    return said(operator={**OPERATOR, **changes})


def test_a_node_and_an_operator_that_are_well_need_nothing():
    assert said() == of() == [] and "op-a" in summary({**WELL, "operator": OPERATOR})
    assert said(last_block_ms=None, block_ms=None, signed=None, disk_free=None, validator_key=None) == []
    assert said(peers=0, validators={KEY: 1}) == []  # alone in its network
    assert said(signed=[18, 20]) == said(last_block_ms=1_004_000) == said(last_block_ms=945_000) == []


@pytest.mark.parametrize("changes, words", [
    ({"last_block_ms": 1_020_000}, "clock is about 20 seconds behind"), ({"last_block_ms": 900_000}, "the chain stands still"),
    ({"catching_up": True, "last_block_ms": 0}, "still catching up"), ({"peers": 0}, "connected to no other"),
    ({"signed": [17, 20]}, "Only 17 of this validator's votes"), ({"disk_free": 2**30}, "1.0 GB left")])
def test_each_problem_of_a_node_is_noticed_alone(changes, words):
    assert len(said(**changes)) == 1 and words in said(**changes)[0]


@pytest.mark.parametrize("changes, words", [
    ({"left_at": 5}, "left the network"), ({"guest": True, "vouched_by": ["op-b"]}, "(1 so far; vouchFor)"), ({"nodes": {"node-a": "Suspended"}}, "reinstateNode"), ({"nodes": {"node-a": "Registered"}}, "activateNode"),
    ({"member": {"since": 1, "until": 2_000, "rests": None}}, "renewMembership"),
    ({"validators": {KEY: {**OPERATOR["validators"][KEY], "status": "suspended"}}}, "is suspended"),
    ({"validators": {KEY: {**OPERATOR["validators"][KEY], "term_ends": 2_000}}}, "applyValidator")])
def test_each_problem_of_an_operator_is_noticed_alone(changes, words):
    assert len(of(**changes)) == 1 and words in of(**changes)[0]


def test_a_slow_chain_isnt_called_still():
    assert said(block_ms=6_000.0, last_block_ms=900_000) == [] and len(said(block_ms=6_000.0, last_block_ms=800_000)) == 1


def test_a_vote_that_waits_is_named_until_it_is_given():
    c = Members()
    aid = c.ask("m-9")
    assert standing(c.m, "m-0")["waiting"] == []  # there is time to look first
    while c.height + 1 <= c.m.state.member_applications[aid]["applied_at"] + c.params.application_notice:
        c.block()
    for op in ("m-0", "m-1"):
        assert [(w["id"], w["operation"], w["about"]) for w in standing(c.m, op)["waiting"]] == [(aid, "voteAsMember", "m-9")]
        told = needs({**WELL, **outlook(c.m), "height": c.height, "operator": {**OPERATOR, "waiting": standing(c.m, op)["waiting"]}})
        assert len(told) == 1 and aid in told[0] and "voteAsMember" in told[0]
    assert standing(c.m, "op-0")["waiting"] == standing(c.m, "m-9")["waiting"] == []  # neither votes on it
    c.say(aid, 0)
    assert standing(c.m, "m-0")["waiting"] == [] and standing(c.m, "m-1")["waiting"]


def test_changes_of_the_rules_and_validators_proposals_wait_too():
    c = Voting()
    cid = c.moves(application_notice=c.params.application_notice + 1)
    c.to_vote(cid)
    assert [w["operation"] for w in standing(c.m, "m-1")["waiting"]] == ["voteOnRuleChange"]
    assert [w["operation"] for w in standing(c.m, "op-1")["waiting"]] == ["voteOnRuleChange"]
    c.votes(cid, "op-1", vote="abstain")
    assert standing(c.m, "op-1")["waiting"] == []
    c.ok(("proposeAffiliation", build_affiliation_proposal(
        NET, operator_id="op-0", operator_key=c.okeys[0], subject="m-1", group="one", version=1, evidence_hash="sha256:" + "0" * 64,
        valid_until=c.height + 50)))
    for op in ("op-0", "op-1"):  # the proposer's own validator too: a proposal approves nothing
        assert any(w["operation"] == "approveValidatorChange" for w in standing(c.m, op)["waiting"])
    assert all(w["operation"] != "approveValidatorChange" for w in standing(c.m, "m-1")["waiting"])


def test_a_version_that_this_release_doesnt_know_is_announced():
    ahead = {"change_id": "rc-1", "effective_at": 2_000, "ready_by": 3_000,
             "version": {"number": 99, "source_hash": "sha256:" + "0" * 64, "environment": environment.pinned()}}
    (line,) = said(versions_ahead=[ahead])
    assert "Version 99" in line and "about 17 minutes" in line and "Install the release" in line
    assert needs({**WELL, "versions_ahead": [ahead]}, unfit=lambda *a: None) == []


def test_an_unknown_operator_is_none():
    assert standing(Voting().m, "nobody") is None

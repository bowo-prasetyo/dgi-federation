"""How an operator becomes a validator (ADR 0015 §3.1, checks 1 to 9 of §6)."""

from __future__ import annotations

import copy
from dataclasses import replace
from itertools import pairwise

import pytest
from test_validators import CRITERIA, NET, NOTICE, TRIAL, Chain, key

from dgi.admission import (
    ANSWER,
    APPLY,
    CHALLENGE,
    VOTE,
    WITHDRAW,
    application_id,
    build_answer,
    build_challenge,
    build_vote,
    build_withdrawal_of_application,
)
from dgi.admissions_report import admissions
from dgi.canonical import hash_value
from dgi.cli import main
from dgi.consensus import (
    ConsensusParams,
    Genesis,
    GenesisError,
    check_params,
    genesis_hash,
    genesis_validators,
)
from dgi.orderer import Application, Block, BlockStore
from dgi.registry import BlockContext, Context, StateMachine
from dgi.snapshot import encode_metadata
from dgi.state import RegistryState
from dgi.validators import (
    REMOVAL_CODES,
    address_of,
    build_affiliation,
    build_affiliation_proposal,
    build_exit,
    build_power_proposal,
    build_removal_proposal,
    build_rotation,
    latest_power,
    proposal_id,
    validator_report,
)

PROOF = hash_value("evidence")
WIDE = ConsensusParams(max_operator_power_permille=330)  # an owner of one in four may have a little more
NEW, V4 = key("operator-new"), key("newcomer")


def addresses(*keys) -> tuple[str, ...]:
    return tuple(address_of(k.public) for k in keys)


def record(c: Chain, k) -> dict:
    return copy.deepcopy(dict(c.m.state.validators[k.public]))


def rec_change(c: Chain, k) -> int:
    return c.m.state.validators[k.public]["last_change"]


def challenge(aid: str, operator: str, okey, reason_code: str = "undisclosed", evidence_hash: str = PROOF):
    return build_challenge(NET, operator_id=operator, operator_key=okey, application_id=aid, reason_code=reason_code,
                           evidence_hash=evidence_hash)


def answer(aid: str, number: int, operator: str = "new", okey=NEW, evidence_hash: str = PROOF) -> dict:
    return build_answer(NET, operator_id=operator, operator_key=okey, application_id=aid, number=number,
                        evidence_hash=evidence_hash)


def withdraw(aid: str, operator: str = "new", okey=NEW) -> dict:
    return build_withdrawal_of_application(NET, operator_id=operator, operator_key=okey, application_id=aid)


def opened(c: Chain, operator: str = "new", okey=NEW, vkey=V4, power: int = 10, **kw) -> str:
    """An application that can be voted on."""
    aid = c.apply(operator, okey, vkey, power, **kw)
    c.pass_until(c.height + NOTICE)
    return aid


def on_trial(c: Chain, operator: str = "new", okey=NEW, vkey=V4, power: int = 10, voters=(0, 1, 2)) -> str:
    aid = opened(c, operator, okey, vkey, power)
    c.vote(aid, *voters)
    assert c.m.state.validator_on_trial == vkey.public
    return aid


# -- check 1: who can apply -------------------------------------------------------------------------------------------

def test_an_operator_without_a_node_applies_and_is_admitted():
    c = Chain()
    aid = opened(c)
    assert c.m.state.operators["new"] == NEW.public and not c.m.state.nodes
    c.vote(aid, 0, 1, 2)
    h = c.height
    assert aid not in c.m.state.validator_applications
    assert c.power(V4, h + 1) == 0 and c.power(V4, h + 2) == 1  # on trial
    c.pass_until(h + 1 + TRIAL)
    assert c.power(V4, c.height + 2) == 1
    c.ok()  # the block that carries the last commit of the trial
    h = c.height
    assert c.power(V4, h + 1) == 1 and c.power(V4, h + 2) == 10
    trial = record(c, V4)["trial"]
    assert trial == {"application_id": aid, "power": 10, "blocks": TRIAL, "signed": TRIAL, "result": "passed", "ended": h}
    assert c.m.state.validator_applicants["new"] == {"number": 1, "open": None}


def test_an_operator_that_said_nothing_about_its_owner_is_refused():
    c = Chain()
    op = c.new_operator("quiet")
    silent = c.application("quiet", op, V4)
    del silent["body"]["affiliation"]
    c.refused(APPLY, signed(silent, op, V4), "hasn't said who controls it")
    # Said earlier, or found by the validators: it needs no declaration.
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id="quiet", operator_key=op, group=None, version=1)))
    assert "affiliation" not in c.application("quiet", op, V4)["body"]
    c.apply("quiet", op, V4)
    c = Chain()
    op = c.new_operator("quiet")
    found = build_affiliation_proposal(NET, operator_id="op-0", operator_key=c.okeys[0], subject="quiet", group=None,
                                       version=1, evidence_hash=PROOF, valid_until=c.until())
    c.ok(("proposeAffiliation", found))
    c.approve(proposal_id("proposeAffiliation", found["body"]), 0, 1, 2)
    c.apply("quiet", op, V4)


def test_nobody_applies_where_no_criteria_are_published():
    c = Chain(5)
    c.m = StateMachine(NET, c.params, (), genesis_validators(c.genesis))
    for named in (CRITERIA, None, ""):
        c.refused(APPLY, c.application("new", NEW, V4, criteria_hash=named), "the genesis names no validator_criteria")
    c.ok(("exitValidator", build_exit(NET, operator_id="op-1", operator_key=c.okeys[1], validator_key=c.vkeys[1].public,
                                      last_change=0)))  # the validators it has may still leave


def test_an_application_names_the_published_criteria_and_the_record_keeps_them():
    c = Chain()
    for wrong in (PROOF, None, "", 7, [CRITERIA], CRITERIA + "\n"):
        c.refused(APPLY, c.application("new", NEW, V4, criteria_hash=wrong), "criteria_hash is not the genesis's")
    without = c.application("new", NEW, V4)
    del without["body"]["criteria_hash"]
    assert not c.m.check(APPLY, signed(without, NEW, V4), keep=False).applied
    other = c.application("new", NEW, V4)  # the signature covers it
    other["operator_signature"] = c.application("new", NEW, V4, criteria_hash=PROOF)["operator_signature"]
    c.refused(APPLY, other, "invalid operator signature")
    aid = c.apply("new", NEW, V4)
    assert c.m.state.validator_applications[aid]["criteria_hash"] == CRITERIA


def test_every_way_to_start_an_application_knows_the_criteria():
    """A node that restored a snapshot has to judge the next application as those do that replayed every block."""
    genesis = replace(Chain().genesis, params=ConsensusParams())
    app = Application(NET, BlockStore(None, NET, "application"), None, genesis=genesis)
    assert app.machine.validator_criteria == CRITERIA
    app.finalize_block(Block(NET, 1, app.last_block_hash, app.info()[1], 0, ()))
    app.commit()
    (meta, chunks), (height, trusted) = app.take_snapshot(), app.info()
    new = Application(NET, BlockStore(None, NET, "application"), None, genesis=genesis)
    assert new.offer_snapshot(encode_metadata(meta), height, trusted) is None
    for i, chunk in enumerate(chunks):
        assert new.apply_snapshot_chunk(i, chunk, "peer")[0] == "accept"
    assert new.info() == (height, trusted) and new.machine.validator_criteria == CRITERIA


def signed(payload: dict, okey, vkey) -> dict:
    """The body signed again by both."""
    body = payload["body"]
    return {"body": body, "operator_signature": okey.sign(NET, APPLY, body),
            "validator_signature": vkey.sign(NET, f"{APPLY}/proof-of-possession", body)}


def test_an_application_brings_a_declaration_of_the_applicant_and_nobody_else():
    c = Chain()
    lent = build_affiliation(NET, operator_id="new", operator_key=NEW, group="acme", version=1,
                             dependencies={"hosting": ["cloud.example"]})
    aid = c.apply("new", NEW, V4, affiliation=lent)
    said = c.m.state.validator_affiliations["new"]
    assert (said["group"], said["dependencies"]) == ("acme", {"hosting": ["cloud.example"]})
    c.ok((WITHDRAW, withdraw(aid)))
    other = build_affiliation(NET, operator_id="op-1", operator_key=c.okeys[1], group=None, version=1)
    c.refused(APPLY, c.application("new", NEW, V4, affiliation=other), "the applicant's own")
    c.refused(APPLY, c.application("new", NEW, V4, affiliation=lent), "a declaration is version 2")
    forged = build_affiliation(NET, operator_id="late", operator_key=key("somebody"), group=None, version=1)
    c.refused(APPLY, c.application("late", key("late"), V4, affiliation=forged), "invalid operator signature")
    assert "late" not in c.m.state.operators


def test_an_owner_has_one_application_at_a_time():
    c = Chain()
    aid = c.apply("new", NEW, V4)
    c.refused(APPLY, c.application("new", NEW, key("v5")), "has an application open")
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id="new", operator_key=NEW, group="acme", version=2)))
    sister = key("sister")
    joins = build_affiliation(NET, operator_id="sister", operator_key=sister, group="acme", version=1,
                              member=("new", NEW))
    c.refused(APPLY, c.application("sister", sister, key("v5"), affiliation=joins), "operator new has an application open")
    c.apply("sister", sister, key("v5"))  # another owner, as far as anybody has said
    c.ok((WITHDRAW, withdraw(aid)))
    c.apply("new", NEW, V4)  # its key was never a validator's
    c = Chain()  # nor another while its validator is on trial
    on_trial(c)
    c.refused(APPLY, c.application("new", NEW, key("v5")), "has an application open")
    c.pass_until(c.height + TRIAL + 3)
    assert c.power(V4, c.height + 1) == 10
    c.apply("new", NEW, key("v5"), power=1)


def test_a_malformed_application_is_refused():
    c = Chain()
    c.ok(("registerNode", node_of(c, "op-0", c.okeys[0], "n-1")))
    good = c.application("new", NEW, V4)
    for field, bad, match in (
            ("power", 0, "positive integer"), ("power", True, "positive integer"), ("number", 2, "number is 1"),
            ("number", True, "number is 1"), ("disclosure_hash", "sha256:x", "disclosure_hash"),
            ("operator_id", "a/b", "an identifier"), ("valid_until", c.height + 1 + NOTICE, "valid_until must be"),
            ("valid_until", c.height + 1 + 61, "valid_until must be"), ("network_id", "other", "network")):
        c.refused(APPLY, signed({"body": {**good["body"], field: bad}}, NEW, V4), match)
    c.refused(APPLY, {**good, "operator_signature": key("x").sign(NET, APPLY, good["body"])}, "invalid operator signature")
    c.refused(APPLY, {**good, "validator_signature": key("x").sign(NET, f"{APPLY}/proof-of-possession", good["body"])},
              "proof of possession")
    c.refused(APPLY, c.application("op-0", NEW, V4), "bound to a different key")
    c.refused(APPLY, c.application("new", NEW, c.vkeys[1]), "used before")
    c.refused(APPLY, c.application("new", NEW, NEW), "its operator's key")
    c.refused(APPLY, c.application("new", c.vkeys[1], V4), "is a validator key")
    c.refused(APPLY, c.application("new", key("node-n-1"), V4), "a node's key")
    c.apply("new", NEW, V4)
    c.refused(APPLY, c.application("late", key("late"), V4), "used before")
    c.refused("registerNode", node_of(c, "late", key("late"), "n-2", V4), "is a validator key")


def test_an_operator_of_the_genesiss_checkers_keeps_its_key():
    c = Chain()
    c.m = StateMachine(NET, c.params, (("chk", key("chk").public),), genesis_validators(c.genesis),
                       validator_criteria=CRITERIA)
    c.refused(APPLY, c.application("chk", NEW, V4), "bound to a different key by the genesis")
    c.apply("chk", key("chk"), V4)


def node_of(c: Chain, operator: str, okey, node_id: str, node_key=None) -> dict:
    from dgi.provenance import ModelProvenance, NodeSpec, RuntimeProvenance
    from dgi.registry import build_registration

    spec = NodeSpec(node_id=node_id, operator_id=operator, role="hypothesis", model=ModelProvenance("m", "fam", "mock"),
                    runtime=RuntimeProvenance("rt", "1"))
    return build_registration(NET, spec, okey, node_key or key(f"node-{node_id}"))


def test_an_application_that_would_break_the_rules_is_refused_with_the_group_it_declares():
    c = Chain()
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id="op-0", operator_key=c.okeys[0], group="g",
                                                  version=1)))
    joins = build_affiliation(NET, operator_id="new", operator_key=NEW, group="g", version=1, member=("op-0", c.okeys[0]))
    c.refused(APPLY, c.application("new", NEW, V4, affiliation=joins), "group g would hold 20 of 50")
    assert not c.m._declaring and not c.m._admitting
    c.apply("new", NEW, V4)


def test_an_application_ends_and_can_be_made_again():
    c = Chain()
    payload = c.application("new", NEW, V4, valid_until=c.height + 1 + NOTICE + 2)
    c.ok((APPLY, payload))
    aid = application_id(payload["body"])
    c.pass_until(payload["body"]["valid_until"] - 2)
    c.vote(aid, 0)
    assert aid in c.m.state.validator_applications
    c.ok()
    s = c.m.state
    assert not s.validator_applications and not s.validator_applying and not s.validator_supported
    c.refused(VOTE, build_vote(NET, application_id=aid, validator_key=c.vkeys[1], number=1), "no open application")
    c.refused(APPLY, payload, "a declaration is version 2")
    del payload["body"]["affiliation"]
    c.refused(APPLY, signed(payload, NEW, V4), "number is 2")
    c.admit("new", NEW, V4)
    assert c.power(V4, c.height + 1) == 10


def test_only_the_applicant_withdraws_its_application():
    c = Chain()
    aid = c.apply("new", NEW, V4)
    c.refused(WITHDRAW, withdraw(aid, "op-0", c.okeys[0]), "is operator new's")
    c.ok((WITHDRAW, withdraw(aid)))
    c.refused(WITHDRAW, withdraw(aid), "no open application")
    c.pass_until(c.height + 60)  # what was scheduled for it finds nothing


# -- check 2: time to look -----------------------------------------------------------------------------------------------

def test_nobody_votes_before_the_notice_ends():
    c = Chain()
    aid = c.apply("new", NEW, V4)
    end = c.height + NOTICE
    while c.height < end:
        c.refused(*c.ballot(aid, c.vkeys[0]), f"after height {end}")
        c.ok()
    c.vote(aid, 0)


def test_a_challenge_and_its_answer_are_recorded_and_block_nothing():
    c = Chain()
    other = c.new_operator("other")
    aid = c.apply("new", NEW, V4)
    before = copy.deepcopy(dict(c.m.state.validator_applications[aid]))
    c.ok((CHALLENGE, challenge(aid, "other", other)), (CHALLENGE, challenge(aid, "op-1", c.okeys[1], "other")))
    assert c.m.state.validator_applications[aid] == before
    c.refused(CHALLENGE, challenge(aid, "other", other, "other"), "has challenged")
    c.refused(CHALLENGE, challenge(aid, "new", NEW), "its own application")
    c.refused(CHALLENGE, challenge(aid, "op-2", c.okeys[2], "boring"), "reason_code")
    c.refused(CHALLENGE, challenge(aid, "op-2", c.okeys[2], evidence_hash="x"), "evidence_hash")
    c.refused(CHALLENGE, challenge("va-x", "op-2", c.okeys[2]), "no open application")
    c.refused(CHALLENGE, challenge(aid, "nobody", key("nobody")), "not registered")
    c.refused(ANSWER, answer(aid, 2), "number is 1")
    c.refused(ANSWER, answer(aid, 1, "other", other), "is operator new's")
    c.refused(ANSWER, answer(aid, 1, evidence_hash="x"), "evidence_hash")
    c.ok((ANSWER, answer(aid, 1)), (ANSWER, answer(aid, 2)))
    c.pass_until(before["applied_at"] + NOTICE)
    c.vote(aid, 0, 1, 2)
    assert c.m.state.validator_on_trial == V4.public
    again = c.apply("later", key("later"), key("v5"))
    c.ok((CHALLENGE, challenge(again, "other", other)))
    assert c.m.state.validator_challenges["other"] == [again]  # those of ended applications are dropped


# -- check 3: the votes ---------------------------------------------------------------------------------------------------

def test_a_vote_can_be_changed_and_the_last_one_counts():
    c = Chain()
    aid = opened(c)
    c.vote(aid, 0, 1)
    c.vote(aid, 0, reason_code="not_independent")
    c.vote(aid, 2)  # 20 of 40 say yes
    assert c.m.state.validator_on_trial is None
    c.refused(VOTE, build_vote(NET, application_id=aid, validator_key=c.vkeys[0], number=2), "number is 3")
    c.vote(aid, 0)
    assert c.m.state.validator_on_trial == V4.public
    c.refused(VOTE, build_vote(NET, application_id=aid, validator_key=c.vkeys[0], number=4), "no open application")


def test_a_vote_is_yes_or_no_with_a_reason_by_an_active_validator():
    c = Chain()
    aid = opened(c)

    def vote(who=c.vkeys[0], signer=None, **kw) -> dict:
        body = {**build_vote(NET, application_id=aid, validator_key=who, number=1)["body"], **kw}
        return {"body": body, "signature": (signer or who).sign(NET, VOTE, body)}

    c.refused(VOTE, vote(vote="maybe"), "yes, or no with a reason")
    c.refused(VOTE, vote(vote="no"), "reason_code")
    c.refused(VOTE, vote(vote="no", reason_code="other"), "evidence_hash")
    c.refused(VOTE, vote(reason_code="other"), "yes, or no with a reason")
    c.refused(VOTE, vote(evidence_hash=PROOF), "yes, or no with a reason")
    c.refused(VOTE, vote(signer=c.okeys[0]), "invalid signature")
    c.refused(VOTE, vote(who=V4), "only an active validator")
    c.block(misbehaviour=addresses(c.vkeys[3]))
    c.refused(VOTE, vote(who=c.vkeys[3]), "only an active validator")


def test_nobody_votes_on_its_own_owners_application_and_its_power_is_not_counted():
    c = Chain(params=WIDE)
    aid = opened(c, "op-0", c.okeys[0], key("second"), power=1)
    c.refused(*c.ballot(aid, c.vkeys[0]), "never on its own owner's application")
    c.vote(aid, 1, 2)  # 20 of 30: exactly two thirds
    assert c.m.state.validator_on_trial is None
    c.vote(aid, 3)
    assert c.m.state.validator_on_trial == key("second").public
    # The same through another operator of the group. A vote given before it joined stops counting.
    c = Chain(5)
    aid = opened(c)
    c.vote(aid, 0, 1, 2)  # 30 of 50
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id="op-0", operator_key=c.okeys[0], group="g", version=1)))
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id="new", operator_key=NEW, group="g", version=2,
                                                  member=("op-0", c.okeys[0]))))
    assert c.m.voters("new", c.height) == {k.public: 10 for k in c.vkeys[1:]}
    assert c.m.state.validator_on_trial is None  # 20 of 40


# -- check 4: how many -------------------------------------------------------------------------------------------------------

def test_exactly_two_thirds_is_not_enough():
    c = Chain(6)
    aid = opened(c)
    c.vote(aid, 0, 1, 2, 3)
    c.ok()
    assert c.m.state.validator_on_trial is None and aid in c.m.state.validator_applications
    c.vote(aid, 4)
    assert c.m.state.validator_on_trial == V4.public


# -- check 5: newcomers that never start -----------------------------------------------------------------------------------------

def test_three_newcomers_that_never_start_and_the_chain_goes_on():
    c = Chain()
    new = [(f"new-{i}", key(f"new-{i}"), key(f"new-z-{i}")) for i in range(3)]
    aids = [c.apply(*n) for n in new]
    assert aids != sorted(aids)
    c.pass_until(c.height + NOTICE)
    c.ok(*[c.ballot(aid, k) for aid in aids for k in c.vkeys[:3]])  # all three are accepted in one block
    signers, tried = addresses(*c.vkeys), []
    for _ in range(5 * TRIAL + 20):
        c.block(signers=signers)
        now = c.m.validator_set(c.height + 1)
        assert 3 * 40 > 2 * now.total_power and now.total_power <= 41
        if (k := c.m.state.validator_on_trial) is not None and k not in tried:
            tried.append(k)
    assert tried == [n[2].public for n in new]  # one after the other, in the order in which they applied
    assert [record(c, n[2])["trial"]["result"] for n in new] == ["failed"] * 3
    assert all(record(c, n[2])["status"] == "exited" for n in new) and now.total_power == 40
    c.apply(*new[0][:2], key("another"))  # it can apply again, with a new key
    c.refused(APPLY, c.application(*new[1]), "used before")


# -- check 6: the trial ------------------------------------------------------------------------------------------------------------

def run_trial(signs) -> tuple[Chain, dict]:
    """``signs(i)``: does the newcomer's signature get into the commit of block i of its trial?"""
    c = Chain()
    on_trial(c)
    everyone, i = addresses(*c.vkeys), 0
    while c.m.state.validator_on_trial is not None:
        there = c.m.validator_set(c.height).validator(address_of(V4.public)) is not None
        c.block(signers=everyone + (addresses(V4) if there and signs(i) else ()))
        i += there
    c.ok()
    return c, record(c, V4)


def test_a_newcomer_passes_with_more_than_half_of_the_blocks_and_not_with_half():
    c, rec = run_trial(lambda i: i < TRIAL // 2 + 1)
    assert rec["trial"]["signed"] == 3 and rec["trial"]["blocks"] == 4
    assert rec["trial"]["result"] == "passed" and c.power(V4, c.height + 1) == 10
    c, rec = run_trial(lambda i: i < TRIAL // 2)
    assert rec["trial"]["signed"] == 2 and rec["trial"]["result"] == "failed" and rec["status"] == "exited"
    assert c.power(V4, c.height + 1) == 0


def test_an_honest_newcomer_passes_though_almost_a_third_leave_out_its_signatures():
    c = Chain(13)
    c.m.params = replace(c.params, validator_trial=100)
    on_trial(c, voters=tuple(range(9)))
    everyone = addresses(*c.vkeys)
    while c.m.state.validator_on_trial is not None:
        there = c.m.validator_set(c.height).validator(address_of(V4.public)) is not None
        hostile = c.height % 13 < 4  # the proposer of the commit's block: 4 of 13
        c.block(signers=everyone + (addresses(V4) if there and not hostile else ()))
    trial = record(c, V4)["trial"]
    assert trial["blocks"] == 100 and 65 <= trial["signed"] <= 72 and trial["result"] == "passed"


def test_a_validator_on_trial_has_no_say_and_its_power_and_key_do_not_change():
    c = Chain()
    on_trial(c)
    c.ok(), c.ok()
    assert c.power(V4, c.height) == 1
    last = rec_change(c, V4)
    c.refused("rotateValidatorKey", build_rotation(NET, operator_id="new", operator_key=NEW, validator_key=V4.public,
                                                   new_key=key("v4b"), last_change=last), "is on trial")
    c.refused("proposeValidatorPower", build_power_proposal(
        NET, operator_id="op-0", operator_key=c.okeys[0], validator_key=V4.public, power=5, last_change=last,
        valid_until=c.until()), "is on trial")
    assert V4.public not in c.m.voters("later", c.height)
    # And it doesn't make up the number of operators: it may be gone soon.
    v3 = c.vkeys[3]
    remove = build_removal_proposal(NET, operator_id="op-0", operator_key=c.okeys[0], validator_key=v3.public,
                                    action="remove", last_change=rec_change(c, v3), valid_until=c.until(),
                                    reason_code="other", evidence_hash=PROOF)
    c.refused("proposeValidatorRemoval", remove, "only 3 operators would hold power")
    while c.m.state.validator_on_trial is not None:
        c.ok()
    assert c.m.check("proposeValidatorRemoval", remove, keep=False).applied


@pytest.mark.parametrize("how", ["left", "removed", "double_sign"])
def test_a_trial_that_is_cut_short_leaves_the_validator_out(how):
    c = Chain()
    aid = on_trial(c)
    c.ok()
    if how == "left":
        c.ok(("exitValidator", build_exit(NET, operator_id="new", operator_key=NEW, validator_key=V4.public,
                                          last_change=rec_change(c, V4))))
    elif how == "double_sign":
        c.block(misbehaviour=addresses(V4))
    else:
        remove = build_removal_proposal(NET, operator_id="op-0", operator_key=c.okeys[0], validator_key=V4.public,
                                        action="remove", last_change=rec_change(c, V4), valid_until=c.until(),
                                        reason_code="false_statement", evidence_hash=PROOF)
        c.ok(("proposeValidatorRemoval", remove))
        c.approve(proposal_id("proposeValidatorRemoval", remove["body"]), 0, 1, 2)
    rec = record(c, V4)
    assert rec["status"] == "exited" and "suspended_power" not in rec and latest_power(rec) == 0
    assert (rec["trial"]["result"], rec["trial"]["ended"], rec["trial"]["application_id"]) == (how, c.height, aid)
    assert c.m.state.validator_on_trial is None and c.m.state.validator_applicants["new"]["open"] is None
    c.apply("new", NEW, key("v5"))


def test_a_trial_ends_without_power_if_the_rules_no_longer_allow_it():
    c = Chain()
    on_trial(c)
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id="op-0", operator_key=c.okeys[0], group="g", version=1)))
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id="new", operator_key=NEW, group="g", version=2,
                                                  member=("op-0", c.okeys[0]))))
    c.pass_until(c.height + TRIAL + 2)
    rec = record(c, V4)
    assert rec["trial"]["result"] == "rules" and rec["status"] == "exited" and c.power(V4, c.height + 2) == 0


def test_a_trial_waits_a_block_if_it_is_only_that_blocks_other_changes_that_forbid_its_power():
    c = Chain(5)
    on_trial(c, power=10, voters=(0, 1, 2, 3))
    while c.m.state.validators[V4.public]["trial"]["blocks"] < TRIAL - 1:
        c.ok()
    leave = [("exitValidator", build_exit(NET, operator_id=f"op-{i}", operator_key=c.okeys[i],
                                          validator_key=c.vkeys[i].public, last_change=0)) for i in (0,)]
    c.ok(*leave)  # 10 of 51 leave in this block: with 9 more, more than a third would change
    assert c.m.state.validator_on_trial == V4.public
    c.ok()
    assert record(c, V4)["trial"]["result"] == "passed"


def test_an_accepted_application_waits_until_the_rules_allow_it():
    c = Chain()
    aid = opened(c)
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id="op-0", operator_key=c.okeys[0], group="g", version=1)))
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id="new", operator_key=NEW, group="g", version=2,
                                                  member=("op-0", c.okeys[0]))))
    c.vote(aid, 1, 2, 3)
    assert c.m.state.validator_on_trial is None and aid in c.m.state.validator_applications
    c.ok(("exitValidator", build_exit(NET, operator_id="op-0", operator_key=c.okeys[0], validator_key=c.vkeys[0].public,
                                      last_change=0)))
    assert c.m.state.validator_on_trial is None  # in the same block, more than a third would change
    c.ok()
    assert c.m.state.validator_on_trial == V4.public


# -- check 7: reasons, and one's own case ------------------------------------------------------------------------------------------------

def removal(c: Chain, i: int, action: str = "remove", by: int = 0, **kw) -> dict:
    return build_removal_proposal(NET, **{
        "operator_id": f"op-{by}", "operator_key": c.okeys[by], "validator_key": c.vkeys[i].public, "action": action,
        "last_change": rec_change(c, c.vkeys[i]), "valid_until": c.until(), "reason_code": "other",
        "evidence_hash": PROOF, **kw})


def test_a_removal_and_a_return_need_a_reason():
    c = Chain(5)
    for kw in ({"reason_code": None}, {"reason_code": "because"}, {"reason_code": "resolved"}, {"reason_code": ["other"]}):
        c.refused("proposeValidatorRemoval", removal(c, 4, **kw), "reason_code")
    c.refused("proposeValidatorRemoval", removal(c, 4, evidence_hash=None), "evidence_hash")
    without = removal(c, 4)
    body = {k: v for k, v in without["body"].items() if k != "reason_code"}
    c.refused("proposeValidatorRemoval", {"body": body, "operator_signature": c.okeys[0].sign(
        NET, "proposeValidatorRemoval", body)}, "malformed")
    c.block(misbehaviour=addresses(c.vkeys[4]))
    c.refused("proposeValidatorRemoval", removal(c, 4, "reinstate", reason_code="compromise"), "reason_code")
    for code in REMOVAL_CODES["reinstate"]:
        assert c.m.check("proposeValidatorRemoval", removal(c, 4, "reinstate", reason_code=code), keep=False).applied


def test_an_owners_approval_of_its_own_power_or_return_counts_for_nothing():
    c = Chain(7, params=WIDE)
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id="op-0", operator_key=c.okeys[0], group="g", version=1)))
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id="op-1", operator_key=c.okeys[1], group="g", version=1,
                                                  member=("op-0", c.okeys[0]))))
    down = build_power_proposal(NET, operator_id="op-0", operator_key=c.okeys[0], validator_key=c.vkeys[0].public,
                                power=9, last_change=0, valid_until=c.until())
    c.ok(("proposeValidatorPower", down))
    pid = proposal_id("proposeValidatorPower", down["body"])
    c.approve(pid, 0, 1, 2, 3, 4, 5)  # 40 of 70 by others
    assert latest_power(record(c, c.vkeys[0])) == 10
    c.approve(pid, 6)
    assert latest_power(record(c, c.vkeys[0])) == 9
    # A return, approved through another validator of the same owner.
    c = Chain(6, params=WIDE)
    c.admit("op-5", c.okeys[5], V4, voters=(0, 1, 2, 3))
    c.block(misbehaviour=addresses(c.vkeys[5]))
    c.ok(), c.ok()
    back = removal(c, 5, "reinstate", reason_code="resolved")
    c.ok(("proposeValidatorRemoval", back))
    pid = proposal_id("proposeValidatorRemoval", back["body"])
    c.vkeys.append(V4)
    c.approve(pid, 0, 1, 2, 3, 6)  # 40 of 60 by others
    assert record(c, c.vkeys[5])["status"] == "suspended"
    c.approve(pid, 4)
    assert record(c, c.vkeys[5])["status"] == "active"


def test_a_removal_is_carried_by_more_than_two_thirds_of_all_power():
    c = Chain(6)
    gone = removal(c, 5)
    c.ok(("proposeValidatorRemoval", gone))
    pid = proposal_id("proposeValidatorRemoval", gone["body"])
    c.approve(pid, 0, 1, 2, 3)  # 40 of 60
    assert record(c, c.vkeys[5])["status"] == "active"
    c.approve(pid, 5)  # it may agree to go
    assert record(c, c.vkeys[5])["status"] == "exited"
    c.apply("op-5", c.okeys[5], key("v5-again"))


# -- check 8: missed blocks --------------------------------------------------------------------------------------------------------------------

def test_missed_blocks_stay_through_changes_of_key():
    c = Chain()
    others = addresses(*c.vkeys[1:])
    keys, missed = [c.vkeys[0], key("v0-b"), key("v0-c")], 0
    c.ok()
    for old, new in pairwise(keys):
        for _ in range(3):
            c.block(signers=others)
            missed += 1
        assert c.m.state.validators[old.public]["missed"] == missed
        h = c.height + 1
        rotate = ("rotateValidatorKey", build_rotation(NET, operator_id="op-0", operator_key=c.okeys[0],
                                                         validator_key=old.public, new_key=new, last_change=rec_change(c, old)))
        assert c.block(rotate, signers=others)[0].applied
        missed += 1
        for _ in range(2):  # the old key is still in the set of the two heights whose commits come now
            c.block(signers=others)
            missed += 1
        assert c.height == h + 2 and c.m.state.validators[new.public]["missed"] == missed
    rows = {r["validator_key"]: r["missed"] for r in validator_report(c.m.state, c.params, c.height)["validators"]}
    assert rows[keys[-1].public] == missed == 12


def test_missed_blocks_stay_through_two_changes_of_key_at_once():
    c = Chain()
    others, chain = addresses(*c.vkeys[1:]), [c.vkeys[0], key("v0-b"), key("v0-c")]
    c.ok()
    for old, new in pairwise(chain):
        assert c.block(("rotateValidatorKey", build_rotation(
            NET, operator_id="op-0", operator_key=c.okeys[0], validator_key=old.public, new_key=new,
            last_change=rec_change(c, old))), signers=others)[0].applied
    for _ in range(4):
        c.block(signers=others)
    assert c.m.state.validators[chain[-1].public]["missed"] == 6


# -- check 9: the report ------------------------------------------------------------------------------------------------------------------------

def replayed(c: Chain, blocks: list) -> dict:
    """``dgi admissions`` over the operations of ``blocks``, run again on a machine of its own."""
    from dgi import admissions_report

    def replay(genesis, records):
        m = StateMachine(NET, c.params, (), c.genesis_records(), validator_criteria=CRITERIA)
        for ctx, ops in records:
            m.begin_block(ctx)
            for i, (op, payload) in enumerate(ops):
                m.apply(op, payload, Context(ctx, i))
            m.end_block()
            yield ctx.height, None, m

    before, admissions_report.replay = admissions_report.replay, replay
    try:
        return admissions(c.genesis, blocks)
    finally:
        admissions_report.replay = before


class Recorded(Chain):
    """A chain that keeps its blocks."""

    def __init__(self, *a, **kw) -> None:
        super().__init__(*a, **kw)
        self.blocks: list = []

    def genesis_records(self):
        return genesis_validators(self.genesis)

    def block(self, *ops, misbehaviour=(), signers=None):
        h = self.height + 1
        self.blocks.append((BlockContext(height=h, network_id=NET, block_hash=f"b{h}", last_commit_round=0,
                                         misbehaviour=misbehaviour, signers=signers), copy.deepcopy(ops)))
        return super().block(*ops, misbehaviour=misbehaviour, signers=signers)


def test_the_report_lists_what_happened_and_nothing_else():
    c = Recorded(params=WIDE)
    c.ok()
    r = replayed(c, c.blocks)
    assert r["applications"] == [] and r["voters"] == {} and r["criteria"] == CRITERIA
    other = c.new_operator("other")
    first = c.apply("new", NEW, V4, affiliation=build_affiliation(
        NET, operator_id="new", operator_key=NEW, group="acme", version=1, dependencies={"dns": [], "hosting": ["h"]}))
    at = c.height
    row = replayed(c, c.blocks)["applications"][0]
    assert row["status"] == "notice" and row["count"] is None and row["ended_at"] is None and row["trial"] is None
    c.ok((CHALLENGE, challenge(first, "other", other)))
    c.ok((ANSWER, answer(first, 1)))
    row = replayed(c, c.blocks)["applications"][0]  # the last block in which nobody can vote
    assert c.height == at + NOTICE and row["status"] == "notice" and row["count"] is None
    c.vote(first, 0, reason_code="undisclosed")
    row = replayed(c, c.blocks)["applications"][0]
    assert row["status"] == "voting" and row["count"]["yes"] == 0 and row["count"]["no"] == 10
    assert [v["operator_id"] for v in row["count"]["not_voted"]] == sorted(
        ("op-1", "op-2", "op-3"), key=lambda o: c.vkeys[int(o[-1])].public)
    c.vote(first, 0, 1)
    c.vote(first, 2)
    second = c.apply("late", key("late"), key("v5"))
    c.ok((WITHDRAW, withdraw(second, "late", key("late"))))
    third = c.apply("op-1", c.okeys[1], key("v6"), power=1, valid_until=c.height + 1 + NOTICE + 1)
    c.pass_until(c.height + NOTICE + 1)
    while c.m.state.validator_on_trial:
        c.ok()
    r = replayed(c, c.blocks)
    one, two, three = r["applications"]
    assert [a["application_id"] for a in r["applications"]] == [first, second, third]
    assert [a["status"] for a in r["applications"]] == ["accepted", "withdrawn", "expired"]
    assert (one["group"], one["evidence"], one["dependencies"]) == ("acme", "declared", {"dns": [], "hosting": ["h"]})
    assert "hosting" not in one["undisclosed"] and "software" in one["undisclosed"]
    assert one["challenges"] == [{"height": at + 1, "operator_id": "other", "reason_code": "undisclosed",
                                  "evidence_hash": PROOF}]
    assert one["answers"] == [{"height": at + 2, "evidence_hash": PROOF}]
    assert [(v["operator_id"], v["vote"], v["height"]) for v in one["votes"]] == [
        ("op-0", "no", at + 3), ("op-0", "yes", at + 4), ("op-1", "yes", at + 4), ("op-2", "yes", at + 5)]
    assert one["votes"][0]["reason_code"] == "undisclosed" and "reason_code" not in one["votes"][1]
    assert one["ended_at"] == at + 5 and one["count"]["yes"] == 30 and one["count"]["power"] == 40
    assert [v["operator_id"] for v in one["count"]["not_voted"]] == ["op-3"]
    trial = record(c, V4)["trial"]
    assert one["trial"] == {k: trial[k] for k in ("blocks", "signed", "result", "ended")} and trial["result"] == "passed"
    assert {a["criteria_hash"] for a in r["applications"]} == {CRITERIA}
    assert two["count"] is None and two["trial"] is None and two["ended_at"] == two["applied_at"] + 1
    assert three["count"]["power"] == 31  # op-1's own isn't counted, and the newcomer's is since it passed
    assert {v["operator_id"] for v in three["count"]["not_voted"]} == {"op-0", "op-2", "op-3", "new"}
    assert r["voters"]["op-0"] == {"yes": 1, "no": 0, "not_voted": 1, "on": [
        {"application_id": first, "vote": "yes", "height": at + 4},
        {"application_id": third, "vote": "not_voted", "height": None}]}
    assert r["voters"]["op-1"]["not_voted"] == 0 and r["voters"]["op-3"]["not_voted"] == 2
    assert set(r["voters"]) == {"op-0", "op-1", "op-2", "op-3", "new"}


def test_an_operator_with_two_validators_has_voted_if_one_of_them_has():
    c = Recorded(6, params=WIDE)
    c.admit("op-5", c.okeys[5], V4, voters=(0, 1, 2, 3))
    aid = opened(c, vkey=key("v5"))
    c.vote(aid, 5)
    r = replayed(c, c.blocks)
    assert {v["validator_key"] for v in r["applications"][1]["count"]["not_voted"]} == {
        k.public for k in (*c.vkeys[:5], V4)}
    assert [(v["vote"], v["application_id"]) for v in r["voters"]["op-5"]["on"]] == [("yes", aid)]


def test_the_command_prints_the_report(tmp_path, capsys):
    from test_role_assignment import ROOT

    from dgi.config import build_federation, load_config

    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    build_federation(cfg, [], state_dir=tmp_path)
    capsys.readouterr()
    assert main(["admissions", "--state-dir", str(tmp_path), "--network-id", cfg.network_id]) == 0
    out = capsys.readouterr().out
    assert '"applications": []' in out and '"report_hash"' in out


# -- the genesis, and the state ----------------------------------------------------------------------------------------------------------------------

def test_the_genesis_holds_the_hash_of_the_criteria():
    c = Chain()
    without = replace(c.genesis, validator_criteria=None)  # its validators are fixed, and it needs none
    assert "validator_criteria" not in without.to_dict()
    named = replace(c.genesis, validator_criteria=PROOF)
    assert named.to_dict()["validator_criteria"] == PROOF
    assert len({genesis_hash(g) for g in (named, without, c.genesis)}) == 3
    for bad in ("", "sha256:x", PROOF + "\n", 7):
        with pytest.raises(GenesisError, match="validator_criteria"):
            replace(c.genesis, validator_criteria=bad)
    assert isinstance(named, Genesis)


@pytest.mark.parametrize("change", [{"application_notice": 0}, {"application_life": 0}, {"validator_trial": 0},
                                    {"application_notice": 5, "application_life": 5}])
def test_parameters_under_which_nobody_gets_in_are_refused(change):
    with pytest.raises(GenesisError):
        check_params(replace(ConsensusParams(), **change), 4)


def test_a_state_in_the_middle_of_it_all_is_restored_and_goes_on_alike():
    from dgi.statetree import full_root

    c = Chain()
    waiting = c.apply("late", key("late"), key("v5"), power=1)
    c.ok((CHALLENGE, challenge(waiting, "op-0", c.okeys[0])))
    on_trial(c)
    c.vote(waiting, 0, 1, 2)
    state = c.m.state
    data = {k: copy.deepcopy(v) for k, v in vars(state).items()}
    twin = Chain()
    twin.m.state = RegistryState(**{k: v for k, v in data.items() if k in RegistryState.__dataclass_fields__})
    for _ in range(3 * TRIAL + 8):
        c.ok(), twin.ok()
        assert full_root(c.m.state.leaves()) == full_root(twin.m.state.leaves())
        assert c.m.state.scalars() == twin.m.state.scalars()
    assert record(twin, key("v5"))["trial"]["result"] == "passed"

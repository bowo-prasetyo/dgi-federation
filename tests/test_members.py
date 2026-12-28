"""The members, the second group beside the validators (ADR 0016 §3.1, checks 1 to 5, 20 and 21 of §6)."""

from __future__ import annotations

import copy
import random
from dataclasses import replace

import pytest
from test_admissions import PROOF, Recorded, challenge
from test_validators import CRITERIA, LIFE, NET, NOTICE, TRIAL, key

from dgi import governance_report
from dgi.admission import (
    ANSWER,
    CHALLENGE,
    REASON_CODES,
    WITHDRAW,
    build_answer,
    build_vote,
    build_withdrawal_of_application,
)
from dgi.admission import VOTE as VALIDATOR_VOTE
from dgi.admissions_report import admissions
from dgi.affiliations import silent
from dgi.canonical import hash_value
from dgi.cli import main
from dgi.consensus import (
    ConsensusParams,
    Genesis,
    GenesisError,
    Governance,
    check_params,
    genesis_hash,
    genesis_validators,
)
from dgi.membership import (
    APPLY,
    HAS_VALIDATOR,
    KEEP_CODES,
    LEAVE,
    REMOVAL_CODES,
    REMOVE,
    RENEW,
    SAME_OWNER,
    VOTE,
    build_leave,
    build_member_application,
    build_member_removal,
    build_member_vote,
    build_renewal,
    member_application_id,
    removal_id,
)
from dgi.orderer import Application, Block, BlockStore
from dgi.registry import Context, StateMachine
from dgi.snapshot import encode_metadata
from dgi.state import RegistryState
from dgi.statetree import full_root
from dgi.validators import (
    build_affiliation,
    build_affiliation_proposal,
    build_approval,
    build_exit,
    proposal_id,
)

ASKED = hash_value("what is asked of a member")
TEXT = hash_value("the constitution")
TERM = 40


class Members(Recorded):
    """A chain with four validators and ``m`` members of the genesis, ``m-0`` and on, each on an owner of its own."""

    def __init__(self, m: int = 6, term: int = TERM, minimum: int = 5, n: int = 4) -> None:
        super().__init__(n)
        self.params = replace(self.params, member_term=term, min_members=minimum, max_operator_power_permille=330)
        self.keys = {f"m-{i}": key(f"member-{i}") for i in range(m)} | {f"op-{i}": k for i, k in enumerate(self.okeys)}
        self.genesis = replace(self.genesis, params=self.params, governance=Governance(
            tuple((f"m-{i}", self.keys[f"m-{i}"].public) for i in range(m)), ASKED, TEXT))
        self.m = self.machine()

    def machine(self) -> StateMachine:
        return StateMachine(NET, self.params, (), self.genesis_records(), validator_criteria=CRITERIA,
                            governance=self.genesis.governance)

    @property
    def held(self) -> dict:
        return self.m.state.governance_members

    def counted(self) -> list[str]:
        return sorted(self.m.counted_members(self.height + 1))

    def okey(self, op: str):
        return self.keys.setdefault(op, key(f"operator-{op}"))

    def asks(self, op: str, group: str | None = None, member: str | None = None, **kw) -> dict:
        s = self.m.state
        kw = {"number": s.member_applicants.get(op, {"number": 0})["number"] + 1, "criteria_hash": ASKED,
              "disclosure_hash": PROOF, "valid_until": self.height + 50, **kw}
        if "affiliation" not in kw and silent(s, op):
            kw["affiliation"] = self.says(op, group, member)[1]
        return build_member_application(NET, operator_id=op, operator_key=self.okey(op), **kw)

    def ask(self, op: str, **kw) -> str:
        payload = self.asks(op, **kw)
        self.ok((APPLY, payload))
        return member_application_id(payload["body"])

    def open(self, op: str, **kw) -> str:
        """An application that can be voted on."""
        aid = self.ask(op, **kw)
        self.pass_until(self.height + NOTICE)
        return aid

    def says(self, op: str, group: str | None, member: str | None = None) -> tuple[str, dict]:
        version = self.m.state.validator_affiliations.get(op, {"version": 0})["version"] + 1
        return "declareAffiliation", build_affiliation(NET, operator_id=op, operator_key=self.okey(op), group=group, version=version,
                                                       member=member and (member, self.okey(member)))

    def one_owner(self, first: str, *others: str) -> None:
        self.ok(self.says(first, f"of-{first}"))
        for op in others:
            self.ok(self.says(op, f"of-{first}", first))

    def member_ballot(self, bid: str, op: str, reason_code: str | None = None, **kw) -> tuple[str, dict]:
        s = self.m.state
        last = (s.member_applications.get(bid) or s.member_removals[bid])["votes"].get(op, {"number": 0})["number"]
        return VOTE, build_member_vote(NET, **{"operator_id": op, "operator_key": self.okey(op), "ballot_id": bid, "number": last + 1,
                                              "reason_code": reason_code, "evidence_hash": reason_code and PROOF, **kw})

    def say(self, bid: str, *ops: int | str, no: str | None = None) -> None:
        self.ok(*[self.member_ballot(bid, f"m-{o}" if isinstance(o, int) else o, no) for o in ops])

    def validator_ballot(self, aid: str, i: int, number: int = 1) -> tuple[str, dict]:
        return VALIDATOR_VOTE, build_vote(NET, application_id=aid, validator_key=self.vkeys[i], number=number)

    def renewal(self, op: str, until: int | None = None) -> tuple[str, dict]:
        return RENEW, build_renewal(NET, operator_id=op, operator_key=self.okey(op),
                                    until=self.held[op]["until"] if until is None else until)

    def leaving(self, op: str, since: int | None = None) -> tuple[str, dict]:
        return LEAVE, build_leave(NET, operator_id=op, operator_key=self.okey(op), since=self.held[op]["since"] if since is None else since)

    def removal(self, subject: str, by: str = "m-0", **kw) -> dict:
        return build_member_removal(NET, **{
            "operator_id": by, "operator_key": self.okey(by), "subject": subject, "since": self.held.get(subject, {"since": 0})["since"],
            "reason_code": "misbehaviour", "evidence_hash": PROOF, "valid_until": self.height + 30, **kw})

    def propose(self, subject: str, by: str = "m-0", **kw) -> str:
        payload = self.removal(subject, by, **kw)
        self.ok((REMOVE, payload))
        return removal_id(payload["body"])

    def found(self, subject: str, group: str | None) -> None:
        """The validators find who controls this operator."""
        p = build_affiliation_proposal(
            NET, operator_id="op-0", operator_key=self.okeys[0], subject=subject, group=group, evidence_hash=PROOF,
            version=self.m.state.validator_affiliations.get(subject, {"findings": 0})["findings"] + 1, valid_until=self.until())
        self.ok(("proposeAffiliation", p))
        self.ok(*[("approveValidatorChange", build_approval(NET, proposal_id=proposal_id("proposeAffiliation", p["body"]),
                                                            validator_key=self.vkeys[i])) for i in (0, 1, 2)])

    def exits(self, i: int) -> tuple[str, dict]:
        k = self.vkeys[i]
        return "exitValidator", build_exit(NET, operator_id=f"op-{i}", operator_key=self.okeys[i], validator_key=k.public,
                                           last_change=self.m.state.validators[k.public]["last_change"])

    def report(self, what=None) -> dict:
        """``dgi governance`` over the blocks so far, run again on a machine of its own."""
        def replay(genesis, records):
            m = self.machine()
            yield 0, None, m
            for ctx, ops in records:
                m.begin_block(ctx)
                for i, (op, payload) in enumerate(ops):
                    m.apply(op, payload, Context(ctx, i))
                m.end_block()
                yield ctx.height, None, m

        with pytest.MonkeyPatch.context() as mp:
            mp.setattr("dgi.governance_report.replay", replay)
            mp.setattr("dgi.admissions_report.replay", replay)
            return (what or governance_report.governance)(self.genesis, self.blocks)


# -- check 1: who can apply, vote, renew, leave and be removed ----------------------------------------------------------

def test_an_operator_becomes_a_member_with_more_than_half_of_them():
    c = Members(6)
    aid = c.open("new")
    c.say(aid, 0, 1, 2)
    assert "new" not in c.held  # exactly half
    c.say(aid, 3)
    assert c.held["new"] == {"since": c.height, "until": c.height + TERM}
    s = c.m.state
    assert not s.member_applications and not s.member_supported and s.member_applicants["new"] == {"number": 1, "open": None}
    assert s.operators["new"] == c.okey("new").public and not s.nodes  # it runs nothing
    c.refused(*(VOTE, build_member_vote(NET, operator_id="m-4", operator_key=c.okey("m-4"), ballot_id=aid, number=1)), "no open")
    later = c.open("later")
    c.say(later, "new", 0, 1)
    assert "later" not in c.held  # three of seven
    c.say(later, 2)
    assert c.counted() == ["later", "m-0", "m-1", "m-2", "m-3", "m-4", "m-5", "new"]


def test_silence_is_not_a_yes_and_a_vote_can_be_changed():
    c = Members(5)
    aid = c.open("new")
    c.say(aid, 4, no="other")
    assert not c.m.state.member_supported  # nothing to look at in each block
    c.say(aid, 0, 1)
    c.say(aid, 0, no="conflict_of_interest")
    c.say(aid, 2)
    assert "new" not in c.held
    c.refused(VOTE, c.member_ballot(aid, "m-0", number=2)[1], "number is 3")
    c.say(aid, 0)
    assert "new" in c.held


def test_nobody_votes_before_the_notice_ends_nor_after_the_application_does():
    c = Members()
    payload = c.asks("new", valid_until=c.height + 1 + NOTICE + 2)
    c.ok((APPLY, payload))
    aid, end = member_application_id(payload["body"]), c.height + NOTICE
    while c.height < end:
        c.refused(*c.member_ballot(aid, "m-0"), f"the members vote on {aid} after height {end}")
        c.ok()
    c.say(aid, 0)
    c.ok()
    s = c.m.state
    assert not s.member_applications and not s.member_supported and s.member_applicants["new"] == {"number": 1, "open": None}
    c.refused(APPLY, payload, "a declaration is version 2")
    c.ask("new")


def test_what_an_application_needs():
    c = Members()

    def signed(**change) -> dict:
        body = {**c.asks("new")["body"], **change}
        return {"body": body, "operator_signature": c.okey("new").sign(NET, APPLY, body)}

    for wrong in (CRITERIA, None, "", 7, [ASKED]):
        c.refused(APPLY, signed(criteria_hash=wrong), "criteria_hash is not that of the member_criteria")
    for field, bad, match in (
            ("number", 2, "number is 1"), ("number", True, "number is 1"), ("disclosure_hash", "x", "disclosure_hash"),
            ("operator_id", "a/b", "an identifier"), ("valid_until", c.height + 1 + NOTICE, "valid_until must be"),
            ("valid_until", c.height + 2 + LIFE, "valid_until must be"), ("network_id", "other", "network")):
        c.refused(APPLY, signed(**{field: bad}), match)
    c.refused(APPLY, {**signed(), "operator_signature": key("x").sign(NET, APPLY, signed()["body"])}, "invalid operator signature")
    without = c.asks("new")["body"]
    del without["affiliation"]
    c.refused(APPLY, {"body": without, "operator_signature": c.okey("new").sign(NET, APPLY, without)}, "hasn't said who controls it")
    c.refused(APPLY, c.asks("new", affiliation=c.says("m-1", None)[1]), "the applicant's own")
    c.keys["taken"], c.keys["vk"] = key("member-0"), c.vkeys[0]
    c.refused(APPLY, c.asks("taken"), "operator m-0 has the same key")
    c.refused(APPLY, c.asks("vk"), "is a validator key")
    c.keys["op-1"] = key("not op-1")
    c.refused(APPLY, c.asks("op-1"), "bound to a different key")


def test_an_owner_has_one_membership_and_one_application():
    c = Members()
    c.refused(APPLY, c.asks("m-0"), "operator m-0 is a member")
    c.ok(c.says("m-1", "g"))
    c.refused(APPLY, c.asks("sister", group="g", member="m-1"), "operator m-1 is a member")
    aid = c.ask("new", group="h")
    c.refused(APPLY, c.asks("new"), "operator new has an application open")
    c.refused(APPLY, c.asks("other", group="h", member="new"), "operator new has an application open")
    c.ok((WITHDRAW, build_withdrawal_of_application(NET, operator_id="new", operator_key=c.okey("new"), application_id=aid)))
    assert not c.m.state.member_applications and c.m.state.member_applicants["new"] == {"number": 1, "open": None}
    c.ask("other", group="h", member="new")


def test_two_accepted_applications_of_one_owner_make_one_member():
    c = Members()
    c.ok((APPLY, c.asks("one")), (APPLY, c.asks("two")))
    first, second = (c.m.state.member_applicants[o]["open"] for o in ("one", "two"))
    c.pass_until(c.height + NOTICE)
    c.one_owner("one", "two")
    c.ok(*[c.member_ballot(a, f"m-{i}") for a in (first, second) for i in range(4)])
    assert len({"one", "two"} & set(c.held)) == 1
    (waits,) = c.m.state.member_applications
    assert waits in (first, second)  # it waits, until the other leaves or its own end
    c.ok(c.leaving(next(iter({"one", "two"} & set(c.held)))))
    assert len({"one", "two"} & set(c.held)) == 1 and not c.m.state.member_applications


def test_a_challenge_and_an_answer_are_recorded_and_block_nothing():
    c = Members()
    aid = c.ask("new")
    before = copy.deepcopy(dict(c.m.state.member_applications[aid]))
    c.ok((CHALLENGE, challenge(aid, "m-1", c.okey("m-1"))), (CHALLENGE, challenge(aid, "op-1", c.okeys[1], "other")))
    assert c.m.state.member_applications[aid] == before
    c.refused(CHALLENGE, challenge(aid, "m-1", c.okey("m-1"), "other"), "has challenged")
    c.refused(CHALLENGE, challenge(aid, "new", c.okey("new")), "its own application")
    c.ok((ANSWER, build_answer(NET, operator_id="new", operator_key=c.okey("new"), application_id=aid, number=1, evidence_hash=PROOF)))
    assert c.m.state.member_applications[aid]["answers"] == 1
    c.refused(WITHDRAW, build_withdrawal_of_application(NET, operator_id="m-1", operator_key=c.okey("m-1"), application_id=aid),
              "is operator new's")
    c.pass_until(c.height + NOTICE)
    c.say(aid, 0, 1, 2, 3)
    assert "new" in c.held


def test_who_votes_and_how():
    c = Members()
    aid = c.open("new")
    for who, match in (("op-0", "only a member"), ("stranger", "not registered")):
        c.refused(VOTE, build_member_vote(NET, operator_id=who, operator_key=c.okey(who), ballot_id=aid, number=1), match)

    def vote(bid=aid, **kw) -> dict:
        body = {**build_member_vote(NET, operator_id="m-0", operator_key=c.okey("m-0"), ballot_id=bid, number=1)["body"], **kw}
        return {"body": body, "operator_signature": c.okey("m-0").sign(NET, VOTE, body)}

    c.refused(VOTE, vote(vote="maybe"), "yes, or no with a reason")
    c.refused(VOTE, vote(vote="abstain"), "yes, or no with a reason")  # silence is one, and counts the same
    c.refused(VOTE, vote(vote="no"), "reason_code")
    c.refused(VOTE, vote(vote="no", reason_code="unfounded", evidence_hash=PROOF), "reason_code")
    c.refused(VOTE, vote(vote="no", reason_code="other"), "evidence_hash")
    c.refused(VOTE, vote(reason_code="other"), "yes, or no with a reason")
    c.refused(VOTE, vote("ma-x"), "no open application or removal")
    c.refused(VOTE, {**vote(), "operator_signature": key("x").sign(NET, VOTE, vote()["body"])}, "invalid operator signature")
    rid = c.propose("m-5")
    c.refused(VOTE, vote(rid, vote="no", reason_code="not_operational", evidence_hash=PROOF), "reason_code")
    for bid, codes in ((aid, REASON_CODES), (rid, KEEP_CODES)):
        assert all(c.m.check(VOTE, vote(bid, vote="no", reason_code=r, evidence_hash=PROOF), keep=False).applied for r in codes)


def test_validators_do_not_admit_members_while_there_are_enough():
    c = Members(5)
    aid = c.open("new")
    c.refused(*c.validator_ballot(aid, 0), "the members decide who becomes one")
    # and members have no say on who becomes a validator
    vid = c.apply("late", key("operator-late"), key("v5"))
    c.pass_until(c.height + NOTICE)
    c.refused(VOTE, build_member_vote(NET, operator_id="m-0", operator_key=c.okey("m-0"), ballot_id=vid, number=1), "no open application")


def test_a_member_leaves_at_any_time():
    c = Members()
    c.refused(*c.leaving("m-0", since=1), "since height 0")
    c.refused(*c.leaving("op-0", since=0), "is not a member")
    c.ok(c.leaving("m-0"))
    assert "m-0" not in c.held and c.counted() == [f"m-{i}" for i in range(1, 6)]
    c.refused(*c.leaving("m-0", since=0), "is not a member")
    aid = c.open("m-0")
    c.say(aid, 1, 2, 3)
    assert c.held["m-0"]["since"] == c.height
    c.refused(*c.leaving("m-0", since=0), "since height")  # what it signed then can't be used now
    c.pass_until(TERM + 3)  # nothing was left in the schedule of its first term
    assert "m-0" in c.held


def test_a_removal_needs_more_than_two_thirds_of_the_others():
    c = Members(7)
    rid = c.propose("m-6")
    c.refused(VOTE, build_member_vote(NET, operator_id="m-6", operator_key=c.okey("m-6"), ballot_id=rid, number=1), "never on its own owner")
    c.say(rid, 0, 1, 2, 3)
    assert "m-6" in c.held  # four of six
    c.say(rid, 4)
    assert "m-6" not in c.held and not c.m.state.member_removals
    c.ask("m-6")  # it can ask again


def test_what_a_removal_needs():
    c = Members()
    for change, match in (({"reason_code": "because"}, "reason_code"), ({"reason_code": ["other"]}, "reason_code"),
                          ({"evidence_hash": None}, "evidence_hash"), ({"since": 3}, "since height 0"),
                          ({"valid_until": 1}, "valid_until"), ({"valid_until": LIFE + 2}, "valid_until"),
                          ({"valid_until": True}, "valid_until")):
        c.refused(REMOVE, c.removal("m-1", **change), match)
    c.refused(REMOVE, c.removal("op-1"), "is not a member")
    c.refused(REMOVE, c.removal("m-0"), "leaves by its own word")
    c.refused(REMOVE, c.removal("m-1", by="op-0"), "only a member that counts")
    assert all(c.m.check(REMOVE, c.removal("m-1", reason_code=r), keep=False).applied for r in REMOVAL_CODES)
    c.one_owner("m-0", "m-5")  # both of one owner: the first counts
    c.refused(REMOVE, c.removal("m-1", by="m-5"), "only a member that counts")
    c.propose("m-1", valid_until=c.height + 5)
    c.refused(REMOVE, c.removal("m-2"), "an owner has one at a time")
    c.propose("m-1", by="m-2")  # another member may propose the same
    c.pass_until(c.height + 6)
    assert [r["proposer"] for r in c.m.state.member_removals.values()] == ["m-2"]
    c.propose("m-2")


def test_what_ends_a_membership_ends_the_proposals_about_it():
    c = Members(7)
    one, two = c.propose("m-6"), c.propose("m-6", by="m-1")
    c.say(one, 0, 1, 2, 3)
    c.say(two, 0, 1, 2, 3)
    c.ok(c.member_ballot(one, "m-4"), c.member_ballot(two, "m-4"))  # both pass in one block
    assert "m-6" not in c.held and not c.m.state.member_removals
    c.propose("m-5")
    c.ok(c.leaving("m-5"))
    assert not c.m.state.member_removals
    aid = c.open("m-6")
    c.say(aid, 0, 1, 2)
    assert "m-6" in c.held  # what was approved about its first membership doesn't touch this one


def test_removals_of_one_block_are_judged_one_after_the_other():
    """Whoever is out has no say in the next."""
    c = Members(8, minimum=3)
    first, second = c.propose("m-7"), c.propose("m-0", by="m-1")
    c.say(first, 0, 1, 2, 3)
    c.say(second, 1, 2, 3, 7)
    c.ok(c.member_ballot(first, "m-4"), c.member_ballot(second, "m-4"))  # each has five of seven
    assert "m-7" not in c.held and "m-0" in c.held  # m-7's no longer counts: four of six
    c.say(second, 5)
    assert "m-0" not in c.held


# -- check 2: an owner is counted in one group --------------------------------------------------------------------------

def test_a_member_that_gets_a_validator_rests_while_that_has_power():
    c = Members()
    aid = c.apply("m-0", c.okey("m-0"), key("vm"), 10)
    c.pass_until(c.height + NOTICE)
    c.vote(aid, 0, 1, 2)
    h = c.height
    assert c.power(key("vm"), h + 1) == 0 and c.power(key("vm"), h + 2) == 1
    assert "m-0" in c.m.counted_members(h + 1) and "m-0" not in c.m.counted_members(h + 2)
    assert c.m.member_standing(h + 2)["m-0"] == HAS_VALIDATOR
    c.pass_until(h + TRIAL + 4)
    bid = c.open("new")
    c.refused(*c.member_ballot(bid, "m-0"), "only a member that counts")
    c.ok(c.renewal("m-0"))  # it still has its membership
    rec = c.m.state.validators[key("vm").public]
    c.ok(("exitValidator", build_exit(NET, operator_id="m-0", operator_key=c.okey("m-0"), validator_key=key("vm").public,
                                      last_change=rec["last_change"])))
    h = c.height
    assert "m-0" not in c.m.counted_members(h + 1) and "m-0" in c.m.counted_members(h + 2)
    c.ok()
    c.say(bid, 0)


def test_a_member_of_a_validators_owner_rests_from_the_block_that_says_so():
    for how in ("declared", "found"):
        c = Members(7)
        aid = c.open("new")
        c.say(aid, 0, 1, 2)
        if how == "declared":
            c.one_owner("op-3", "m-0")
        else:
            c.found("op-3", "acme")
            c.found("m-0", "acme")
        assert c.m.member_standing(c.height)["m-0"] == HAS_VALIDATOR and len(c.counted()) == 6
        c.say(aid, 3)  # three of the six count: m-0's no longer does
        assert "new" not in c.held
        c.say(aid, 4)
        assert "new" in c.held


def test_two_members_of_one_owner_have_one_vote_the_older_ones():
    c = Members(7)
    aid = c.open("m-9")
    c.say(aid, 0, 1, 2, 3)
    aid = c.open("new")
    c.one_owner("m-9", "m-1")
    assert c.m.member_standing(c.height) == {**{f"m-{i}": None for i in range(7)}, "m-9": SAME_OWNER}
    c.refused(*c.member_ballot(aid, "m-9"), "only a member that counts")
    c.ok(c.leaving("m-1"))
    c.say(aid, "m-9")
    c.one_owner("m-2", "new")  # an owner has no vote on its own newcomer
    c.refused(*c.member_ballot(aid, "m-2"), "never on its own owner")


# -- check 3: a membership ends unless it is renewed -----------------------------------------------------------------------

def test_a_membership_lapses_and_is_renewed_until_the_last_block():
    c = Members(7)
    c.pass_until(TERM - 10)
    aid = c.ask("new")
    c.pass_until(TERM - 1)
    c.say(aid, 6)  # in the last block it still has its vote
    assert c.height == TERM and c.m.counted_members(TERM + 1) == [] and len(c.m.counted_members(TERM)) == 7
    c = Members(7)
    c.pass_until(TERM - 1)
    c.ok(*[c.renewal(f"m-{i}") for i in range(5)])  # in block TERM, the last one
    assert all(c.held[f"m-{i}"]["until"] == 2 * TERM for i in range(5))
    c.refused(*c.renewal("m-6"), "is not a member")
    c.ok()
    assert sorted(c.held) == [f"m-{i}" for i in range(5)]
    c.ask("m-6")


def test_a_renewal_names_the_term_and_is_used_once():
    c = Members()
    c.ok()
    used = c.renewal("m-0")
    c.refused(*c.renewal("m-0", until=TERM + 1), f"until height {TERM}")
    c.refused(*c.renewal("m-0", until=True), f"until height {TERM}")
    c.ok(used)
    assert c.held["m-0"] == {"since": 0, "until": c.height + TERM}
    c.refused(*used, "a renewal names it")
    again = c.renewal("m-0")
    late = build_renewal(NET, operator_id="m-0", operator_key=c.okey("m-0"), until=c.height + 1 + TERM)
    results = c.block(again, (RENEW, late))
    assert results[0].applied and "lasts longer than a renewal would give it" in results[1].log
    for _ in range(20):
        c.ok(c.renewal("m-0"))
    assert sum(name == "m-0" for due in c.m.state.schedule.values() for _, name, *_ in due) == 1  # however often it renews


def test_a_lapse_during_a_vote_takes_the_voter_out_of_the_count():
    c = Members(7)
    c.pass_until(TERM - 8)
    aid = c.open("new")
    c.say(aid, 0, 1, 2)
    c.ok(*[c.renewal(f"m-{i}") for i in range(5)])
    c.pass_until(TERM)
    assert "new" not in c.held  # three of seven
    c.ok()
    assert "new" in c.held and "m-6" not in c.held  # three of five


# -- check 4: too few members ----------------------------------------------------------------------------------------------------

def test_with_too_few_members_the_validators_decide_until_there_are_enough():
    c = Members(5)
    before = c.open("new")
    c.say(before, 0, 1)
    rid = c.propose("m-4")
    c.ok(c.leaving("m-3"))
    assert len(c.counted()) == 4
    c.refused(*c.member_ballot(before, "m-2"), "4 members count, fewer than min_members (5)")
    c.refused(*c.member_ballot(rid, "m-1"), "fewer than min_members")
    c.refused(REMOVE, c.removal("m-4", by="m-1"), "fewer than min_members")
    c.ok(c.validator_ballot(before, 0), c.validator_ballot(before, 1))
    c.refused(*c.validator_ballot(before, 1), "number is 2")
    assert "new" not in c.held
    second = c.open("late")
    c.ok(c.validator_ballot(before, 2))  # three of four
    assert "new" in c.held and len(c.counted()) == 5
    c.refused(*c.validator_ballot(second, 0), "the members decide who becomes one")
    c.say(second, 0, 1, "new")
    assert "late" in c.held


def test_the_validators_need_more_than_two_thirds_and_their_own_owner_has_no_vote():
    c = Members(5, n=6)
    c.ok(c.leaving("m-0"))
    aid = c.open("new")
    c.ok(*[c.validator_ballot(aid, i) for i in range(4)])
    assert "new" not in c.held  # exactly two thirds
    c.one_owner("op-0", "new")
    c.refused(*c.validator_ballot(aid, 0, 2), "never on its own owner's")
    c.ok(c.validator_ballot(aid, 4))
    assert "new" in c.held and c.m.member_standing(c.height)["new"] == HAS_VALIDATOR  # four of five


def test_a_group_that_died_out_comes_back():
    c = Members(5)
    c.pass_until(TERM + 1)
    assert not c.held
    names = [f"n-{i}" for i in range(6)]
    aids = [c.ask(n) for n in names]
    c.pass_until(c.height + NOTICE)
    c.ok(*[c.validator_ballot(a, i) for a in aids for i in range(3)])
    assert sorted(c.held) == names  # judged by the same voters, though five were enough
    aid = c.open("next")
    c.refused(*c.validator_ballot(aid, 0), "the members decide")


def test_votes_of_the_other_group_do_not_count():
    """What the validators said while there were too few doesn't count among the members, nor the other way round."""
    c = Members(5)
    aid = c.open("new")
    c.say(aid, 0, 1)
    c.ok(c.leaving("m-3"))
    c.ok(*[c.validator_ballot(aid, i) for i in range(2)])
    other = c.open("late")
    c.ok(*[c.validator_ballot(other, i) for i in range(3)])
    assert "late" in c.held and "new" not in c.held
    tally = c.m.member_tally(c.m.state.member_applications[aid], c.m.counted_members(c.height), c.height)
    assert (tally["decided_by"], tally["yes"], tally["of"]) == ("members", 2, 5)


def test_no_removal_passes_while_too_few_count():
    c = Members(5)
    rid = c.propose("m-4")
    c.say(rid, 0, 1)
    c.ok(c.member_ballot(rid, "m-2"), c.leaving("m-3"))  # three of the three others, but four members
    assert "m-4" in c.held
    assert not c.m.removal_tally(c.m.state.member_removals[rid], c.m.counted_members(c.height))["enough"]


# -- check 5, and the genesis ---------------------------------------------------------------------------------------------------------

def test_without_members_nothing_is_different():
    c = Recorded()
    s = c.m.state
    ops = Members().keys
    for op, payload in ((APPLY, build_member_application(NET, operator_id="new", operator_key=key("new"), number=1, criteria_hash=ASKED,
                                                         disclosure_hash=PROOF, valid_until=9)),
                        (RENEW, build_renewal(NET, operator_id="op-0", operator_key=ops["op-0"], until=1)),
                        (LEAVE, build_leave(NET, operator_id="op-0", operator_key=ops["op-0"], since=0))):
        c.refused(op, payload, "the genesis names no members")
    assert "governance" not in c.genesis.to_dict()
    c.admit("new", key("operator-new"), key("v5"))
    assert not s.governance_members and not s.member_applicants
    with_them, without = Members(), Recorded()
    without.m.params = with_them.params
    for x in (with_them, without):
        x.ok()
    left = {(p, k) for p, k, _ in with_them.m.state.leaves()} - {(p, k) for p, k, _ in without.m.state.leaves()}
    assert {p for p, _ in left} == {"governance_members", "operators", "rules_in_force", "schedule"}


def test_which_genesis_is_refused():
    c = Members()
    g = c.genesis.governance
    assert len({genesis_hash(x) for x in (c.genesis, replace(c.genesis, governance=None),
                                          replace(c.genesis, governance=replace(g, member_criteria=CRITERIA)))}) == 3
    assert Governance.from_dict(c.genesis.to_dict()["governance"]) == g

    def refused(match: str, members=g.members, criteria=ASKED, text=TEXT, **kw) -> None:
        with pytest.raises(GenesisError, match=match):
            replace(c.genesis, governance=Governance(tuple(members), criteria, text), **kw)

    refused("at least min_members", g.members[:4])
    refused("named once", (*g.members, g.members[0]))
    refused("named once", (*g.members, ("other", g.members[0][1])))
    refused("not both", (*g.members, ("op-0", key("else").public)))
    refused("not both", (*g.members, ("other", c.okeys[0].public)))
    refused("validator key", (*g.members, ("other", c.vkeys[0].public)))
    refused("identifier", (*g.members, ("a/b", key("else").public)))
    refused("identifier", (*g.members, ("a", "ed25519:x")))
    refused("member_criteria", criteria="sha256:x")
    refused("constitution", text="sha256:x")
    refused("validators' operators", validator_operators=())
    refused("two keys", checker_operators=(("m-0", key("else").public), ("x", key("x").public)))
    for bad in (None, [], {"members": []}, {"members": [], "member_criteria": ASKED},
                {"members": [1], "member_criteria": ASKED, "constitution": TEXT},
                {"members": {}, "member_criteria": ASKED, "constitution": TEXT}):
        with pytest.raises(GenesisError):
            Governance.from_dict(bad)
    for change in ({"min_members": 0}, {"member_term": 0}, {"min_members": True}, {"rule_wait": 1}, {"setting_voting": 0},
                   {"rule_notice": 86399}, {"rule_voting": 604799}):
        with pytest.raises(GenesisError):
            check_params(replace(ConsensusParams(), **change), 4)
    assert isinstance(c.genesis, Genesis) and genesis_validators(c.genesis)


def test_a_node_that_restores_a_snapshot_knows_the_members_and_what_is_asked_of_one():
    genesis = replace(Members().genesis, params=ConsensusParams())
    app = Application(NET, BlockStore(None, NET, "application"), None, genesis=genesis)
    app.finalize_block(Block(NET, 1, app.last_block_hash, app.info()[1], 0, ()))
    app.commit()
    (meta, chunks), (height, trusted) = app.take_snapshot(), app.info()
    new = Application(NET, BlockStore(None, NET, "application"), None, genesis=genesis)
    assert new.offer_snapshot(encode_metadata(meta), height, trusted) is None
    for i, chunk in enumerate(chunks):
        assert new.apply_snapshot_chunk(i, chunk, "peer")[0] == "accept"
    assert new.info() == (height, trusted) and new.machine.governance == genesis.governance
    assert len(new.machine.state.governance_members) == 6


# -- a random run ---------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("seed", range(3))
def test_a_random_run_keeps_every_count_right(seed):
    """Joining, leaving, lapsing, removals, common owners and validators, in any order. After each block, who counts is
    worked out again from nothing, and whoever got in or out did so with enough votes. A copy goes on alike."""
    rng, c, twin, since = random.Random(seed), Members(6, term=60), None, 0
    admitted = removed = by_validators = 0
    for step in range(400):
        grouped = [o for o, a in c.m.state.validator_affiliations.items() if a["group"]]
        if rng.random() < 0.05 and grouped:
            c.found(rng.choice(grouped), None)  # it stands alone after all
        s, h, eager = c.m.state, c.height + 1, step % 200 < 120  # and then a time in which few renew or apply
        ops, standing = [], c.m.member_standing(h)
        everybody = [f"m-{i}" for i in range(6)] + [f"n-{i}" for i in range(8)]
        for op in rng.sample(everybody, 4):
            x = rng.random()
            if op in c.held and x < (0.5 if eager else 0.02):
                ops.append(c.renewal(op))
            elif op in c.held and x < 0.56:
                ops.append(c.leaving(op))
            elif op in c.held and x < 0.65 and standing.get(op, "") is None:
                ops.append((REMOVE, c.removal(rng.choice(sorted(c.held)), by=op, valid_until=h + 15)))
            elif op not in c.held and x < (0.9 if eager else 0.2):
                ops.append((APPLY, c.asks(op)))
        voters = [op for op, rests in standing.items() if rests is None]
        for bid in (*s.member_applications, *s.member_removals):
            for op in rng.sample(voters, min(3, len(voters))):
                ops.append(c.member_ballot(bid, op, rng.choice([None, None, None, "other"])))
            if bid in s.member_applications and len(voters) < 5:
                i = rng.randrange(4)
                number = s.member_applications[bid]["validator_votes"].get(c.vkeys[i].public, {"number": 0})["number"] + 1
                ops.append(c.validator_ballot(bid, i, number))
        if rng.random() < 0.03 and c.held:
            a, b = rng.choice([*c.held, "op-0"]), rng.choice(sorted(c.held))
            group = s.validator_affiliations.get(a, {}).get("group")
            if a != b and group and not s.validator_affiliations.get(b, {}).get("group"):
                ops.append(c.says(b, group, a))
            elif not group:
                ops.append(c.says(a, f"g-{step}"))
        rng.shuffle(ops)
        before = {op: dict(m) for op, m in c.held.items()}
        c.block(*ops)
        h = c.height
        new = [op for op in c.held if op not in before or before[op]["since"] != c.held[op]["since"]]
        decided = {e[1]: e[2] for e in c.m.member_events if e[0] == "decided"}
        out = [op for how, op, *_ in c.m.member_events if how == "removed"]
        assert len(decided) == len(new) + len(out)
        for tally in decided.values():
            half = tally.get("decided_by") == "members"  # two thirds for a removal, and where the validators decide
            assert 2 * tally["yes"] > tally["of"] if half else 3 * tally["yes"] > 2 * tally["of"]
            by_validators += tally.get("decided_by") == "validators"
        admitted, removed = admitted + len(new), removed + len(out)
        # Who counts, from nothing.
        groups = {op: a["group"] for op, a in c.m.state.validator_affiliations.items() if a["group"]}
        of = lambda op: groups.get(op, f"/{op}")  # noqa: B023
        busy = {of(r["operator_id"]) for r in c.m.state.validators.values() if r["status"] == "active"}
        by_owner: dict[str, list[str]] = {}
        for op in [o for o, m in c.held.items() if m["until"] > h]:
            by_owner.setdefault(of(op), []).append(op)
        assert sorted(c.m.counted_members(h + 1)) == sorted(
            min(ops_, key=lambda o: (c.held[o]["since"], o)) for g, ops_ in by_owner.items() if g not in busy)
        if step == 200:
            twin = c.machine()
            fields = RegistryState.__dataclass_fields__
            twin.restore(RegistryState(**{k: copy.deepcopy(v) for k, v in vars(c.m.state).items() if k in fields}))
            since = len(c.blocks)
    for ctx, ops in c.blocks[since:]:
        twin.begin_block(ctx)
        for i, (op, payload) in enumerate(ops):
            twin.apply(op, payload, Context(ctx, i))
        twin.end_block()
    assert full_root(twin.state.leaves()) == full_root(c.m.state.leaves()) and twin.state.scalars() == c.m.state.scalars()
    r = c.report()
    assert admitted > 10 and removed > 2 and by_validators and len(r["members"]) == 6 + admitted
    assert sum(m["how"] == "removed" for m in r["members"]) == removed == sum(x["status"] == "removed" for x in r["removals"])
    assert sum(a["status"] == "admitted" for a in r["applications"]) == admitted
    assert {m["operator_id"]: m["until"] for m in r["members"] if m["ended_at"] is None} == {op: m["until"] for op, m in c.held.items()}


# -- the report ---------------------------------------------------------------------------------------------------------------------------------

def test_the_report_lists_what_happened_and_nothing_else():
    c = Members(6)
    c.ok()
    r = c.report()
    assert r["applications"] == r["removals"] == [] and r["voters"] == {} and r["flags"] == []
    assert r["count"] == {"members": 6, "counting": 6, "needed": 5, "from_the_genesis": 6, "validator_owners": 4}
    aid = c.ask("new")
    at = c.height
    assert c.report()["applications"][0]["status"] == "notice"
    c.ok((CHALLENGE, challenge(aid, "op-1", c.okeys[1])))
    c.ok((ANSWER, build_answer(NET, operator_id="new", operator_key=c.okey("new"), application_id=aid, number=1, evidence_hash=PROOF)))
    c.say(aid, 0, no="other")
    row = c.report()["applications"][0]
    assert (row["status"], row["count"]["yes"], row["count"]["no"], row["count"]["of"]) == ("voting", 0, 1, 6)
    c.say(aid, 1, 2, 3)
    c.ok(c.member_ballot(aid, "m-4"))
    gone = c.ask("gone")
    c.ok((WITHDRAW, build_withdrawal_of_application(NET, operator_id="gone", operator_key=c.okey("gone"), application_id=gone)))
    c.ask("out", valid_until=c.height + 1 + NOTICE + 2)
    c.pass_until(c.height + NOTICE + 2)
    one, two = c.propose("m-0", by="m-1"), c.propose("m-0", by="m-2")
    c.say(one, 1, 2, 3, 4)
    c.say(one, "new", 5)
    three = c.propose("m-5", by="m-1", valid_until=c.height + 3)
    c.ok(c.renewal("m-1"), c.leaving("m-2"))
    c.pass_until(c.height + 2)
    r = c.report()
    new, withdrawn, ran_out = r["applications"]
    assert [a["status"] for a in r["applications"]] == ["admitted", "withdrawn", "expired"]
    assert new["count"] == {"decided_by": "members", "yes": 4, "no": 1, "of": 6, "enough": True, "not_voted": ["m-5"]}
    assert new["challenges"] == [{"operator_id": "op-1", "height": at + 1, "reason_code": "undisclosed", "evidence_hash": PROOF}]
    assert new["answers"] == [{"height": at + 2, "evidence_hash": PROOF}] and len(new["votes"]) == 5
    assert new["votes"][0] == {"operator_id": "m-0", "height": at + 3, "vote": "no", "reason_code": "other", "evidence_hash": PROOF}
    assert withdrawn["count"] is None and ran_out["count"]["yes"] == 0
    assert {x["removal_id"]: x["status"] for x in r["removals"]} == {one: "removed", two: "dropped", three: "expired"}
    ends = {m["operator_id"]: m["how"] for m in r["members"]}
    assert ends == {"m-0": "removed", "m-1": None, "m-2": "left", "m-3": None, "m-4": None, "m-5": None, "new": None}
    assert next(m for m in r["members"] if m["operator_id"] == "m-1")["renewed"] == [c.height - 2]
    assert r["never_accepted_a_newcomer"] == ["m-0", "m-5", "new"] and len(r["count"]) == 5
    assert r["voters"]["m-5"]["yes"] == 1 and r["voters"]["m-5"]["not_voted"] == 3 and r["flags"] == []
    c.ok(c.leaving("m-3"))
    c.one_owner("op-1", "m-4")
    c.ok(c.validator_ballot(c.open("last"), 0))
    r = c.report()
    assert r["flags"] == ["3 members count, fewer than the 5 needed: the validators decide who becomes one, nobody is removed, and no rule can change"]
    assert next(m for m in r["members"] if m["operator_id"] == "m-4")["rests"] == "validator"
    last = r["applications"][-1]
    assert last["count"]["decided_by"] == "validators" and last["votes"][0]["operator_id"] == "op-0"
    assert c.report(admissions)["applications"] == []  # those are the validators' own


def test_the_command_prints_the_report(tmp_path, capsys):
    from test_role_assignment import ROOT

    from dgi.config import build_federation, load_config

    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    build_federation(cfg, [], state_dir=tmp_path)
    capsys.readouterr()
    assert main(["governance", "--state-dir", str(tmp_path), "--network-id", cfg.network_id]) == 0
    out = capsys.readouterr().out
    assert '"members": []' in out and '"report_hash"' in out

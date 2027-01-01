"""Guests, and who vouches for them (ADR 0020 §3.2, checks 6 to 9 of §6)."""

from __future__ import annotations

import copy
import hashlib
import random
from collections import Counter
from dataclasses import replace

import pytest
from test_admissions import on_trial as put_on_trial
from test_affiliations import OPEN, Checked, code_task
from test_forced_inclusion import cfg  # noqa: F401  (a fixture)
from test_members import TERM
from test_role_assignment import PAIRED, _req
from test_rule_changes import Voting
from test_seats import Seats
from test_state_sync import assert_same_state
from test_third_solver_blind import Flow as Third
from test_third_solver_blind import (  # noqa: F401  (a fixture)
    federation,
    nocheck,
    right,
)
from test_validators import NET, BlockContext, Chain, Context, key

from dgi import guests, selection
from dgi.affiliations import GUESTS, pool_now
from dgi.branch import convert, copied
from dgi.consensus import (
    ConsensusParams,
    Genesis,
    GenesisError,
    Validator,
    check_params,
)
from dgi.guests import (
    PLACES,
    VOUCH,
    VOUCHES,
    WITHDRAW,
    build_vouch,
    build_vouch_withdrawal,
)
from dgi.nodes import build_exit_node
from dgi.operations import (
    build_activation,
    build_registration,
    build_requester_registration,
    build_withdrawal_request,
    build_workflow_registration,
)
from dgi.operator_keys import build_operator_key_rotation
from dgi.operator_view import missing, standing
from dgi.orderer import StateHasher
from dgi.presence import build_join_network, build_leave_network
from dgi.provenance import ModelProvenance, NodeSpec, RuntimeProvenance
from dgi.registry import CODE_APPLIED, CODE_AT_CAP, StateMachine, build_missed_deadline
from dgi.rules import RegistryError
from dgi.snapshot import Restorer, make_snapshot, restore_state
from dgi.validators import (
    build_approval,
    build_exit,
    build_removal_proposal,
    proposal_id,
)

PERIOD = 40
TASK = "sha256:" + "7" * 64


class Town(Voting):
    """Six validators and six members, where guests are told from others. ``x-…`` are strangers."""

    def __init__(self, **params) -> None:
        super().__init__(**{"term": TERM * 50, "guests": True, "guest_period": PERIOD, **params})
        self.said = 0

    # -- operations
    def vouch(self, by: str, op: str, **kw) -> tuple[str, dict]:
        number = self.m.state.vouchers.get(by, {"number": 0})["number"] + 1
        return VOUCH, build_vouch(NET, **{"operator_id": by, "operator_key": self.okey(by), "number": number, "subject": op,
                                          "subject_key": self.okey(op).public, **kw})

    def unvouch(self, by: str, op: str, **kw) -> tuple[str, dict]:
        number = self.m.state.vouchers.get(by, {"number": 0})["number"] + 1
        return WITHDRAW, build_vouch_withdrawal(NET, **{"operator_id": by, "operator_key": self.okey(by), "number": number,
                                                        "subject": op, **kw})

    def welcome(self, op: str, *by: str) -> None:
        self.ok(*[self.vouch(b, op) for b in by or ("m-0", "op-0")])

    def registers(self, op: str, nid: str, model: str = "m") -> tuple[str, dict]:
        """It claims a model of its own, as a liar would."""
        spec = NodeSpec(node_id=nid, operator_id=op, role="hypothesis", runtime=RuntimeProvenance("rt", "1"), model=ModelProvenance(
            f"{model}-{nid}", f"fam-{nid}", f"maker-{nid}", known_ancestors=(f"base-{nid}",), lineage_status="declared"))
        return "registerNode", build_registration(NET, spec, self.okey(op), key(f"node-{nid}"))

    def node(self, op: str, nid: str) -> str:
        self.ok(self.registers(op, nid))
        self.ok(("activateNode", build_activation(NET, nid, self.okey(op))))
        return nid

    def crowd(self, n: int, first: int = 0) -> None:
        """``n`` strangers, each with an operator and a node of its own."""
        self.ok(*[self.registers(f"x-{i}", f"x-node-{i}") for i in range(first, first + n)])
        self.ok(*[("activateNode", build_activation(NET, f"x-node-{i}", self.okey(f"x-{i}"))) for i in range(first, first + n)])

    def asks_for_work(self, by: str | None, requirements: dict | None = None, wid: str | None = None) -> tuple[str, dict]:
        """``by``: the operator of the requester, which registers it first if need be; None: nobody's."""
        rid, rkey = f"rq-{by}", key(f"requester-{by}")
        if by is not None and rid not in self.m.state.requester_operators:
            self.ok(("registerRequester", build_requester_registration(
                NET, requester_id=rid, requester_key=rkey, operator_id=by, operator_key=self.okey(by))))
        self.said += 1
        until = self.height + 20
        return "registerWorkflow", build_workflow_registration(
            NET, workflow_id=wid or f"wf-{self.said}.r{until}", workflow_type="solve", task_id="t", task_hash=TASK,
            requirements=requirements or _req(), seed_delay=1, requester_id=rid, requester_key=rkey)

    def work(self, by: str | None, requirements: dict | None = None) -> str:
        op = self.asks_for_work(by, requirements)
        self.ok(op)
        return op[1]["body"]["workflow_id"]

    def drawn(self, *wids: str) -> dict[str, str]:
        """The last one's roles, with their operators."""
        self.ok(("beaconRound", self.m.beacon_round("seed")))
        self.ok(*[("roleAssignment", {"network_id": NET, "workflow_id": w}) for w in wids])
        return self.holders(wids[-1])

    def status(self, nid: str) -> str:
        return self.m.node_status(nid, self.height + 1)

    def holders(self, wid: str) -> dict[str, str]:
        return {a["role"]: a["operator_id"] for a in self.m.state.workflows[wid].current}

    def gives_up(self, wid: str, role: str) -> None:
        nid = self.m.state.workflows[wid].holder(role)["node_id"]
        self.ok(("recordWithdrawal", build_withdrawal_request(
            NET, workflow_id=wid, role=role, node_id=nid, reason="no_answer", signer_kind="node", signer_id=nid, key=key(f"node-{nid}"))))

    def leaves_network(self, op: str) -> tuple[str, dict]:
        number = self.m.state.operator_presence.get(op, {"number": 0})["number"] + 1
        return "leaveNetwork", build_leave_network(NET, operator_id=op, operator_key=self.okey(op), number=number)

    def found(self, subject: str, group: str | None) -> None:
        super().found(subject, group)
        self.approve(next(iter(self.m.state.validator_proposals)), 3, 4)
        assert self.m.state.validator_affiliations[subject]["group"] == group

    def removes(self, i: int) -> None:
        """The validators vote op-``i``'s validator out."""
        p = build_removal_proposal(NET, operator_id="op-5", operator_key=self.okeys[5], validator_key=self.vkeys[i].public,
                                   action="remove", last_change=self.m.state.validators[self.vkeys[i].public]["last_change"],
                                   valid_until=self.until(), reason_code="not_signing", evidence_hash=TASK)
        self.ok(("proposeValidatorRemoval", p))
        self.approve(proposal_id("proposeValidatorRemoval", p["body"]), *[j for j in range(6) if j != i])

    def approve(self, pid: str, *who: int) -> None:
        self.ok(*[("approveValidatorChange", build_approval(NET, proposal_id=pid, validator_key=self.vkeys[i])) for i in who])


@pytest.fixture
def town() -> Town:
    return Town()


@pytest.fixture(scope="module")
def crowded() -> Town:
    """Four known operators with a node each, and 200 strangers'."""
    c = Town()
    for i in range(4):
        c.node(f"m-{i}", f"known-{i}")
    for first in range(0, PLACES, 50):
        c.crowd(50, first)
    return c


# -- check 6: strangers never confirm each other --------------------------------------------------------------------------------

@pytest.mark.parametrize("requirements", [_req(), _req(independence="strict"), PAIRED], ids=["constrained", "strict", "paired"])
def test_no_two_guests_solve_in_one_workflow_however_many_there_are(crowded, requirements):
    m = crowded.m
    both, some, third = 0, 0, 0
    frozen = m._pool_snapshot(requirements)
    assert sum(e.get("guest", False) for e in frozen) == PLACES
    pool = selection_pool(m, frozen)
    for i in range(150):
        seed = hashlib.sha256(b"%d" % i).hexdigest()
        out = selection.draw(pool, seed, f"wf-{i}", requirements)
        assert out["outcome"] == "assigned"
        solving = [a["operator_id"] for a in out["assignments"] if a["role"] != "review"]
        both += sum(op.startswith("x-") for op in solving) > 1
        some += any(op.startswith("x-") for op in solving)
        extra = selection.corroborator(pool, seed, f"wf-{i}", requirements, out["assignments"], set())
        solving += [a["operator_id"] for a in extra["assignments"]]
        third += sum(op.startswith("x-") for op in solving) > 1
    assert both == third == 0 and 20 < some < 120  # a guest gets work, as one of five owners does


def selection_pool(m: StateMachine, frozen: list) -> list:
    return pool_now(m.state, m.params, frozen, m.counting(m.params))


def test_the_same_strangers_solve_alone_where_nobody_tells_guests_from_others(crowded):
    """What the setting prevents (ADR 0020 §2.2)."""
    m, off = crowded.m, replace(crowded.m.params, guests=False)
    pool = [{k: v for k, v in e.items() if k != "guest"} for e in m._pool_snapshot(_req())]
    pool, both = pool_now(m.state, off, pool, m.counting(off)), 0
    for i in range(30):
        out = selection.draw(pool, hashlib.sha256(b"%d" % i).hexdigest(), f"wf-{i}", _req())
        both += all(a["operator_id"].startswith("x-") for a in out["assignments"] if a["role"] != "review")
    assert both > 20


def test_on_the_ledger_a_guest_works_beside_a_known_operator_and_never_beside_another_guest(town):
    town.node("m-0", "k0")
    town.node("m-1", "k1")
    town.crowd(6)
    with_a_guest = 0
    for _ in range(25):
        wid = town.work("m-2")
        who = town.drawn(wid)
        solving = [who["hypothesis"], who["derivation"]]
        assert sum(op.startswith("x-") for op in solving) <= 1
        with_a_guest += any(op.startswith("x-") for op in solving)
        guest = next((r for r in ("hypothesis", "derivation") if who[r].startswith("x-")), None)
        if guest is not None:  # and when it gives up, no other guest follows it
            town.gives_up(wid, guest)
            assert not town.m.state.workflows[wid].current or not town.holders(wid).get(guest, "").startswith("x-")
    assert with_a_guest > 5


def test_two_guests_that_had_to_work_together_are_not_independent(town):
    """With nobody else there the draw is weaker, or none, and no answer of theirs counts as agreed."""
    town.crowd(3)
    wid = town.work("m-2")
    town.drawn(wid)
    wf = town.m.state.workflows[wid]
    assert wf.outcome == "assigned_weaker" and not town.m.independence_of(wf)["solvers"]["established"]
    wid = town.work("m-2", _req(policy="cancel"))
    town.ok(("beaconRound", town.m.beacon_round("seed")))
    town.ok(("roleAssignment", {"network_id": NET, "workflow_id": wid}))
    assert town.m.state.workflows[wid].outcome == "insufficient"


def test_a_vouch_between_the_registration_and_the_draw_counts_and_so_does_its_end(town):
    town.node("m-0", "k0")
    town.crowd(2)
    wid = town.work("m-2")
    wf = town.m.state.workflows[wid]
    ticket = {e["operator_id"]: selection.ticket(e) for e in wf.pool}
    assert ticket == {"m-0": "m-0", "x-0": GUESTS, "x-1": GUESTS}
    counts = lambda: {e["operator_id"]: selection._owner(e) for e in town.m._pool_now(wf)}
    assert counts() == ticket
    town.welcome("x-0")
    assert counts() == {**ticket, "x-0": "x-0"}  # it counts as its own, and keeps the ticket: that was fixed before the seed
    town.ok(town.unvouch("m-0", "x-0"))
    assert counts() == ticket


def test_a_vouch_that_is_taken_back_ends_what_two_solvers_had(town):
    """While work is under way: the status rests on who they are when the last role closes."""
    town.node("m-0", "k0")
    town.crowd(2)
    town.welcome("x-0")
    town.welcome("x-1")
    for _ in range(40):
        wid = town.work("m-2")
        who = town.drawn(wid)
        if {who["hypothesis"], who["derivation"]} == {"x-0", "x-1"}:
            break
    wf = town.m.state.workflows[wid]
    assert town.m.independence_of(wf)["solvers"]["established"]
    town.ok(town.unvouch("m-0", "x-0"))
    assert town.m.independence_of(wf)["solvers"]["established"]  # one guest and a known one
    town.ok(town.unvouch("op-0", "x-1"))
    assert not town.m.independence_of(wf)["solvers"]["established"]


def test_whether_work_could_be_done_counts_guests_as_one(town):
    """For the dependency report (ADR 0014 §3.2)."""
    town.crowd(4)
    assert not town.m.could_draw(_req(), frozenset())
    town.node("m-0", "k0")
    town.node("m-1", "k1")
    assert town.m.could_draw(_req(), frozenset()) and not town.m.could_draw(_req(), frozenset({"k0", "k1"}))


def told_apart(reg, *guests_: str) -> None:
    """From now on, and all others are known."""
    m = reg.machine
    m.params = replace(m.params, guests=True)
    for op in m.state.operators:
        if op not in guests_:
            m.state.operators_served[op] = 1


def test_a_third_solver_for_a_guests_work_needs_room_in_their_quarter(nocheck):  # noqa: F811
    fed = federation(nocheck, right)
    reg = fed.registry
    told_apart(reg, asker := reg.state.requester_operators[fed.requester.requester_id])
    flow, m = Third(fed, nocheck[0]), reg.machine
    assert m.is_guest(asker) and flow.wid in m.state.guest_work and m.guest_load() == 0
    m.params = replace(m.params, g_max=3)
    with pytest.raises(RegistryError, match="above their share, 0 of 3"):
        flow.draw()
    m.params = replace(m.params, g_max=4)
    flow.draw()
    assert m.guest_load() == 1


def test_an_answer_that_is_still_owed_counts_as_an_open_role(cfg):  # noqa: F811
    flow = Checked(cfg, code_task(), attest=False, checker_operators=OPEN)
    m = flow.reg.machine
    told_apart(flow.reg, m.state.requester_operators[flow.fed.requester.requester_id])
    flow.contribute()
    m.state.guest_work.setdefault(flow.wid)
    assert m.guest_load() == m.open_role_count() == 2


def test_an_attestation_of_who_became_a_guest_counts_for_no_guests_answer(cfg):  # noqa: F811
    flow = Checked(cfg, code_task(), attest=False, checker_operators=OPEN)
    m = flow.reg.machine
    told_apart(flow.reg)
    flow.contribute().reveal()
    (c1, k1), (c2, k2) = flow.checkers
    who = flow.reg.state.checkers[c1]["operator_id"]
    m.state.operators_served.update({who: 1, flow.reg.state.checkers[c2]["operator_id"]: 1})
    flow.attest(c1, k1)
    for op in (who, flow.wf.holder("hypothesis")["operator_id"]):
        del m.state.operators_served[op]
    flow.attest(c2, k2)
    assert flow.cr["outcomes_settled_at"] is None


def test_guests_that_check_answers_count_as_one_too(cfg):  # noqa: F811
    """In the open mode anybody's checker attests. Without this, two strangers would settle what an answer is worth."""
    flow = Checked(cfg, code_task(), attest=False, checker_operators=OPEN)
    m = flow.reg.machine
    m.params = replace(m.params, guests=True)
    for op in {r.operator_id for r in m.state.nodes.values()}:
        m.state.operators_served[op] = 1  # the solvers are known
    flow.contribute().reveal()
    for c, k in flow.checkers:
        flow.attest(c, k)
    assert len(flow.cr["attestations"]) == 2 and flow.cr["outcomes_settled_at"] is None
    k3 = flow.add_checker("checker-3", "op-3")
    m.state.operators_served["op-3"] = 1
    flow.attest("checker-3", k3)
    assert flow.cr["outcomes"]["hypothesis"]["attestations"] == 2


def test_no_guest_checks_what_a_guest_solved(cfg):  # noqa: F811
    flow = Checked(cfg, code_task(), attest=False, checker_operators=OPEN)
    flow.reg.machine.params = replace(flow.reg.machine.params, guests=True)
    flow.contribute().reveal()
    with pytest.raises(RegistryError, match="holds a solving role"):
        flow.attest(*flow.checkers[0])


# -- check 7: vouching --------------------------------------------------------------------------------------------------------------

def test_two_of_different_owners_make_an_operator_known_and_one_does_not(town):
    town.crowd(1)
    assert town.m.is_guest("x-0") and not any(town.m.is_guest(op) for op in ("m-0", "op-0"))
    town.ok(town.vouch("m-0", "x-0"))
    assert town.m.is_guest("x-0") and town.m.vouched_by("x-0") == ["m-0"]
    town.ok(town.vouch("op-0", "x-0"))
    assert not town.m.is_guest("x-0") and town.m.state.vouches["x-0"]["op-0"] == {"key": town.okey("x-0").public, "at": town.height}
    town.ok(town.unvouch("op-0", "x-0"))
    assert town.m.is_guest("x-0")


def test_two_of_one_owner_are_one_also_when_that_comes_out_later(town):
    town.crowd(1)
    town.one_owner("op-0", "op-1")
    town.welcome("x-0", "op-0", "op-1")
    assert town.m.is_guest("x-0")
    town.ok(town.vouch("m-2", "x-0"))
    assert not town.m.is_guest("x-0")
    town.found("m-2", "of-op-0")
    assert town.m.is_guest("x-0")


def test_nobody_vouches_for_its_own_owner_also_when_that_comes_out_later(town):
    town.crowd(2)
    town.one_owner("m-0", "x-0")
    town.refused(*town.vouch("m-0", "x-0"), "own owner")
    town.refused(*town.vouch("m-0", "m-0"), "own owner")
    town.refused(*town.vouch("m-0", "new", subject_key=town.okey("x-0").public), "own owner")  # the key says it
    town.welcome("x-1", "m-2", "m-3")
    town.found("x-1", "of-m-2")
    town.found("m-2", "of-m-2")
    assert town.m.vouched_by("x-1") == ["m-3"] and len(town.m.state.vouches["x-1"]) == 2


def test_who_may_vouch(town):
    town.crowd(3)
    town.welcome("x-0")
    for op in ("x-0", "x-1"):  # one only vouched for, and a guest
        town.refused(*town.vouch(op, "x-2"), "being vouched for doesn't change that")
    town.ok(("exitValidator", build_exit(NET, operator_id="op-1", operator_key=town.okeys[1], validator_key=town.vkeys[1].public,
                                         last_change=town.m.state.validators[town.vkeys[1].public]["last_change"])))
    town.refused(*town.vouch("op-1", "x-2"), "no validator with power")
    town.ok(town.leaving("m-1"))
    town.refused(*town.vouch("m-1", "x-2"), "is no member")


def test_a_validator_on_trial_does_not_vouch_yet():
    c = Town()
    put_on_trial(c, "new", voters=(0, 1, 2, 3, 4))
    assert not c.m.is_guest("new")  # a vote admitted it
    c.pass_until(c.height + 3)  # its key has power by now
    c.refused(*c.vouch("new", "x-2"), "past its trial")
    c.pass_until(c.height + 3)
    assert c.m.state.validator_on_trial is None
    c.ok(c.vouch("new", "x-2"))


def test_a_second_member_of_an_owner_does_not_vouch(town):
    town.one_owner("m-0", "m-1")
    assert "m-1" in town.held and not town.m.is_guest("m-1")
    town.refused(*town.vouch("m-1", "x-0"), "is no member")
    town.ok(town.vouch("m-0", "x-0"))


def test_what_a_vouch_has_to_say(town):
    town.crowd(2)
    other = key("somebody else")
    for kw, why in (({"subject_key": other.public}, "has another key"), ({"subject_key": "ed25519:x"}, "Ed25519 public key"),
                    ({"subject": "no id"}, "is the id of an operator"), ({"number": 2}, "number is 1"), ({"number": True}, "number is 1"),
                    ({"operator_key": other}, "signature")):
        town.refused(*town.vouch("m-0", "x-0", **kw), why)
    town.refused(*town.unvouch("m-0", "x-0"), "doesn't vouch")
    town.ok(town.vouch("m-0", "x-0"))
    town.refused(*town.vouch("m-0", "x-0"), "already")
    town.refused(*town.unvouch("m-1", "x-0"), "doesn't vouch")


def test_an_old_vouch_cannot_be_sent_again_once_it_was_taken_back(town):
    town.crowd(1)
    first = town.vouch("m-0", "x-0")
    town.ok(first)
    town.ok(town.unvouch("m-0", "x-0"))
    town.refused(*first, "number is 3")


def test_an_owner_vouches_five_times_in_a_period_and_taking_back_gives_none_back(town):
    town.crowd(7)
    town.one_owner("op-0", "op-1")
    for i in range(VOUCHES):
        town.ok(town.vouch("op-0" if i % 2 else "op-1", f"x-{i}"))
    first = min(town.m.vouches_given("op-0", town.height + 1))
    town.ok(town.unvouch("op-0", "x-1"))
    for op in ("op-0", "op-1"):
        town.refused(*town.vouch(op, "x-6"), f"after height {first + PERIOD - 1}")
    town.pass_until(first + PERIOD - 2)
    town.refused(*town.vouch("op-0", "x-6"), "has vouched 5 times")
    town.pass_until(first + PERIOD - 1)
    (one, two) = town.block(town.vouch("op-0", "x-6"), town.vouch("op-1", "x-5"))  # one place is free, and not two
    assert one.applied and "has vouched 5 times" in two.log
    town.pass_until(town.height + PERIOD)
    town.ok(town.vouch("op-0", "x-5"))
    assert town.m.state.vouchers["op-0"]["given"] == [town.height]  # what is older than a period isn't kept


def test_a_vouch_names_the_key_and_follows_it(town):
    """A name alone is anybody's: whoever registers it first, with another key, gets nothing from the vouches."""
    town.welcome("x-0", "m-0", "m-1")
    assert "x-0" not in town.m.state.operators
    mine, thief = town.okey("x-0"), key("thief")
    town.keys["x-0"] = thief
    town.node("x-0", "n-0")
    assert town.m.is_guest("x-0") and town.m.vouched_by("x-0") == []
    town.keys["x-1"] = mine
    town.welcome("x-1", "m-0", "m-1")
    town.node("x-1", "n-1")
    assert not town.m.is_guest("x-1")
    new = key("a new one")
    town.ok(("rotateOperatorKey", build_operator_key_rotation(NET, operator_id="x-1", operator_key=mine, new_key=new)))
    assert not town.m.is_guest("x-1")  # it is the same operator
    town.refused(*town.vouch("m-2", "x-1", subject_key=mine.public), "replaced")


def test_a_group_is_known_if_one_of_it_is_and_it_is_still_one_owner(town):
    town.crowd(3)
    town.one_owner("x-0", "x-1")
    counts = town.m.counting(town.m.params)
    assert counts("x-0") == counts("x-1") == counts("x-2") == GUESTS
    town.welcome("x-0")
    counts = town.m.counting(town.m.params)
    assert counts("x-0") == counts("x-1") == "group/of-x-0" and counts("x-2") == GUESTS


# -- how a place ends, and the vouches with it ---------------------------------------------------------------------------------------

def test_who_is_voted_out_or_goes_early_takes_its_vouches_along():
    c = Town(m=9)
    c.crowd(4)
    for i, by in enumerate(("m-0", "m-1", "op-0", "m-2")):
        c.welcome(f"x-{i}", by, "op-3")
    rid = c.propose("m-0", by="m-5")
    c.say(rid, 1, 2, 3, 4, 5, 6)
    c.ok(c.leaving("m-1"))
    c.removes(0)
    c.ok(c.leaves_network("m-2"))
    assert [c.m.is_guest(f"x-{i}") for i in range(4)] == [True] * 4 and [c.m.is_guest(op) for op in ("m-0", "m-1", "op-0", "m-2")] == [True] * 4
    assert all(set(v) == {"op-3"} for v in c.m.state.vouches.values())
    # Another vote in doesn't bring them back.
    c.ok(("joinNetwork", build_join_network(NET, operator_id="m-2", operator_key=c.okey("m-2"), number=2)))
    aid = c.open_application("m-2")
    c.say(aid, 3, 4, 5, 6, 7, 8)
    assert "m-2" in c.held and not c.m.is_guest("m-2") and c.m.is_guest("x-3")


def test_who_serves_to_the_end_of_its_term_stays_known_and_so_do_those_it_vouched_for():
    c = Town(term=12)
    c.crowd(1)
    c.welcome("x-0", "m-0", "m-1")
    c.pass_until(c.held["m-0"]["until"] + 1)
    assert "m-0" not in c.held and c.m.state.operators_served["m-0"] == c.height
    assert not c.m.is_guest("m-0") and not c.m.is_guest("x-0")
    c.refused(*c.vouch("m-0", "x-9"), "is no member")
    c.ok(c.unvouch("m-0", "x-0"))  # it can still take it back
    assert c.m.is_guest("x-0")


def test_without_the_setting_only_a_term_of_who_has_vouched_is_remembered():
    c = Town(term=12, guests=False)
    c.ok(c.vouch("m-0", "x-0"))
    c.pass_until(c.held["m-0"]["until"] + 1)
    assert "m-1" not in c.held and list(c.m.state.operators_served) == ["m-0"] and c.m.state.vouches


def test_leaving_the_network_later_ends_that_too():
    c = Town(term=12)
    c.crowd(1)
    c.welcome("x-0", "m-0", "m-1")
    c.pass_until(c.held["m-0"]["until"] + 1)
    c.ok(c.leaves_network("m-0"))
    assert "m-0" not in c.m.state.operators_served and c.m.is_guest("x-0") and c.m.state.vouchers["m-0"]["for"] == []


def test_a_second_place_decides_once_the_first_has_ended():
    """Its membership ran out, and it went on as a validator, which was then voted out."""
    c = Town()
    c.crowd(1)
    c.welcome("x-0", "op-0", "m-1")
    c.m.state.operators_served["op-0"] = 1
    c.ok()
    assert "op-0" not in c.m.state.operators_served
    c.removes(0)
    assert c.m.is_guest("op-0") and c.m.is_guest("x-0")


def test_a_seat_that_ends_in_time_is_a_term_served_and_one_given_up_is_not():
    c = Seats(guests=True, guest_period=PERIOD)
    for i in range(4):
        c.okey[f"op-{i}"] = c.okeys[i]
    c.new_operator("x-0")
    say = lambda i, n=1: (VOUCH, build_vouch(NET, operator_id=f"op-{i}", operator_key=c.okeys[i], number=n, subject="x-0",
                                            subject_key=c.m.state.operators["x-0"]))
    c.ok(say(0), say(1))
    assert not c.m.is_guest("x-0")
    first = c.holder(0)
    assert first == "op-0"
    c.okey["new"] = c.new_operator("new")
    aid = c.ask("new")
    c.pass_until(c.height + 3)
    c.vote(aid, 0, 1, 2, 3)
    while c.holder(0) != "new":
        c.ok()
    assert c.m.state.operators_served == {"op-0": c.height} and not c.m.is_guest("op-0") and not c.m.is_guest("x-0")
    c.exempt = True
    k = c.seat(1)["holder"]
    c.ok(("exitValidator", build_exit(NET, operator_id="op-1", operator_key=c.okeys[1], validator_key=k,
                                      last_change=c.m.state.validators[k]["last_change"])))
    assert c.m.is_guest("op-1") and c.m.is_guest("x-0")


# -- check 8: a flood ----------------------------------------------------------------------------------------------------------------

def test_strangers_have_200_places_and_the_known_need_none(crowded):
    c = copy.deepcopy(crowded)
    c.refused(*c.registers("x-more", "x-more"), "all 200 places")
    c.refused(*c.registers("x-0", "x-second"), "all 200 places")
    c.node("m-4", "known-4")
    c.ok(c.vouch("m-0", "x-more"))
    c.refused(*c.registers("x-more", "x-more"), "all 200 places")
    c.ok(c.vouch("op-0", "x-more"))  # before it has registered anything
    c.node("x-more", "x-more")
    c.welcome("x-0", "m-1", "op-1")  # that frees its place
    c.node("x-late", "x-late")
    c.refused(*c.registers("x-later", "x-later"), "all 200 places")


def test_a_key_of_ones_own_gets_no_place_by_ones_own_vouch(crowded):
    c = copy.deepcopy(crowded)
    c.welcome("x-new", "m-0", "m-1")
    new = c.okey("x-new")
    c.ok(("rotateOperatorKey", build_operator_key_rotation(NET, operator_id="m-1", operator_key=c.okey("m-1"), new_key=new)))
    c.refused(*c.registers("x-new", "x-new"), "all 200 places")


def test_coming_and_going_makes_no_room(crowded):
    """Each time a record would be left behind for good."""
    c = copy.deepcopy(crowded)
    c.ok(("exitNode", build_exit_node(NET, node_id="x-node-7", operator_id="x-7", operator_key=c.okey("x-7"), version=0)))
    c.ok(c.leaves_network("x-8"))
    c.refused(*c.registers("x-more", "x-more"), "all 200 places")
    c.pass_until(c.m.state.nodes["x-node-7"].key_history[0][0] + PERIOD)
    c.ok(c.registers("x-more", "x-more"))
    assert c.m.state.nodes["x-node-8"].status == "Active"  # the one that had exited made room


def test_the_place_of_who_has_done_nothing_for_a_period_goes_to_who_needs_it(crowded):
    c = copy.deepcopy(crowded)
    last = max(r.key_history[0][0] for r in c.m.state.nodes.values())
    c.pass_until(last + PERIOD - 10)
    c.ok(c.says("x-0", None))  # a sign of life
    c.pass_until(last + PERIOD + 1)
    c.ok(c.registers("x-a", "x-a"), c.registers("x-b", "x-b"))
    gone = [n for n, r in c.m.state.nodes.items() if r.status == "Exited"]
    assert gone == ["x-node-1", "x-node-10"]  # the longest idle, and no more of them than needed
    assert c.m.state.nodes["x-node-0"].status == "Active"
    assert all(c.m.state.nodes[f"known-{i}"].status == "Active" for i in range(4))


def test_who_is_away_loses_its_place_first_and_the_time_before_the_rule_counts_for_nobody(monkeypatch):
    monkeypatch.setattr(guests, "PLACES", 3)
    c = Town(guests=False)
    c.crowd(3)
    cid = c.moves(guests=True)
    c.accept(cid)
    at = c.open[cid]["effective_at"]
    c.pass_until(at + PERIOD - 2)
    assert at > c.m.state.nodes["x-node-0"].key_history[0][0] + 1
    c.refused(*c.registers("x-a", "x-a"), "all 3 places")
    c.ok(*[c.says(f"x-{i}", None) for i in range(3)])
    c.refused(*c.registers("x-a", "x-a"), "all 3 places")
    c.ok(c.leaves_network("x-1"))
    c.ok(c.registers("x-a", "x-a"))
    assert [n for n, rec in c.m.state.nodes.items() if rec.status == "Exited"] == ["x-node-1"]


def test_a_place_is_free_after_exactly_one_period(monkeypatch):
    monkeypatch.setattr(guests, "PLACES", 1)
    c = Town()
    c.ok(c.registers("x-0", "n"))
    c.pass_until(c.height + PERIOD - 2)
    c.refused(*c.registers("x-1", "n-1"), "all 1 places")
    c.ok()
    c.ok(c.registers("x-1", "n-1"))


def test_what_others_say_about_a_node_is_no_sign_of_life(town):
    town.crowd(3)
    wid = town.work("m-2", _req(deadline=3))
    who = town.drawn(wid)
    seen = dict(town.m.state.operators_seen)
    nid = town.m.state.workflows[wid].holder("hypothesis")["node_id"]
    town.pass_until(town.m.role_deadline(town.m.state.workflows[wid], "hypothesis", nid))
    town.ok(("recordWithdrawal", town.m.prepare_withdrawal(build_missed_deadline(NET, workflow_id=wid, role="hypothesis", node_id=nid))))
    assert town.m.state.operators_seen[who["hypothesis"]] == seen[who["hypothesis"]]
    town.ok(town.says(who["hypothesis"], None))
    assert town.m.state.operators_seen[who["hypothesis"]] == town.height


def test_guests_have_a_quarter_of_the_open_roles_and_others_the_rest():
    c = Town(g_max=36, max_beacon_rounds_per_block=10)  # 9 roles for guests: three workflows
    for i in range(3):
        c.node(f"m-{i}", f"k{i}")
    c.crowd(1)
    mine = [c.work("x-0"), c.work(None), c.work("x-0")]
    for by in ("x-0", None):
        r = c.m.check(*c.asks_for_work(by), keep=False)
        assert r.code == CODE_AT_CAP and "above their share, 9 of 36" in r.log
    c.drawn(*mine)  # open now, and still theirs
    assert c.m.guest_load() == 9 and c.m.check(*c.asks_for_work(None), keep=False).code == CODE_AT_CAP
    known = [c.work("m-5") for _ in range(8)]
    c.drawn(*known)
    assert c.m.open_role_count() == 9 + 24
    for role in selection.ROLES:  # everybody gives up: that work ends
        for wid in mine[:1]:
            while c.m.state.workflows[wid].ended_at is None and c.m.state.workflows[wid].holder(role):
                c.gives_up(wid, role)
    assert mine[0] not in c.m.state.guest_work and c.m.check(*c.asks_for_work("x-0"), keep=False).code == CODE_APPLIED


def test_a_guest_that_is_vouched_for_asks_like_others():
    c = Town(g_max=16, max_beacon_rounds_per_block=10)
    c.crowd(1)
    c.work(None)
    assert c.m.check(*c.asks_for_work("x-0"), keep=False).code == CODE_AT_CAP
    c.welcome("x-0")
    c.work("x-0")
    assert len(c.m.state.guest_work) == 1


# -- check 9: everything else stays as it was --------------------------------------------------------------------------------------------

def test_without_the_setting_nobody_is_a_guest_and_the_state_has_nothing_of_it():
    c = Town(guests=False)
    c.node("m-0", "k0")
    c.node("m-1", "k1")
    c.crowd(3)
    wid = c.work(None)
    c.drawn(wid)
    s = c.m.state
    assert not (s.vouches or s.vouchers or s.operators_served or s.operators_seen or s.guest_work)
    assert all("guest" not in e for e in s.workflows[wid].pool) and not c.m.is_guest("x-0")
    assert standing(c.m, "x-0")["guest"] is None


def test_others_can_be_vouched_for_before_the_rule_begins_and_running_work_keeps_its_own():
    c = Town(guests=False)
    for i in range(2):
        c.node(f"m-{i}", f"k{i}")
    c.crowd(2)
    c.welcome("x-0")
    cid = c.moves(guests=True)
    c.accept(cid)
    at = c.open[cid]["effective_at"]
    c.pass_until(at - 3)
    before = c.work("m-3")
    c.pass_until(at)
    assert c.m.state.workflows[before].height == at - 1 and c.m.params.guests and c.m.is_guest("x-1") and not c.m.is_guest("x-0")
    wf = c.m.state.workflows[before]
    assert GUESTS not in {selection._owner(e) for e in c.m._pool_now(wf)}
    after = c.m.state.workflows[c.work("m-3")]
    assert [e["operator_id"] for e in after.pool if e.get("guest")] == ["x-1"]
    assert c.m._guests_since() == at  # nobody was seen before, and nobody is late for that


def test_a_snapshot_carries_it_all(town):
    town.crowd(3)
    town.welcome("x-0")
    town.work("x-1")
    town.m.state.operators_served["old"] = 3
    s = town.m.state
    assert s.vouches and s.vouchers and s.operators_seen and s.guest_work
    meta, chunks = make_snapshot(s, chain_id="c", genesis_hash="g", height=s.height, block_hash=TASK)
    r = Restorer(meta)
    for i, chunk in enumerate(chunks):
        r.apply(i, chunk)
    new = town.machine()
    new.restore(restore_state(r.leaves, meta["scalars"]))
    assert_same_state(new.state, s)
    assert [new.is_guest(f"x-{i}") for i in range(3)] == [False, True, True]
    assert StateHasher.full(new, "b") == StateHasher.full(town.m, "b")


def test_in_a_branch_the_vouches_of_who_has_a_place_there_go_on(town):
    """Its genesis says who is known. Who held a place before, and isn't named, is a guest until others vouch for it."""
    town.crowd(3)
    town.welcome("x-0", "m-0", "m-1")
    town.welcome("x-1", "m-1", "op-1")
    state = convert(town.m.state)
    assert state.vouches and not state.operators_seen and not state.operators_served
    members = tuple((op, k) for op, k in town.genesis.governance.members if op != "op-1")
    governance = replace(town.genesis.governance, members=members[:2] + members[3:])
    vals = tuple(v for v in town.genesis_records() if v[2] != "op-1")
    new = StateMachine(NET, town.params, (), vals, governance=governance, state=copied(state))
    new.check_guests()
    assert [new.is_guest(op) for op in ("x-0", "x-1", "m-0", "m-2", "op-1")] == [False, True, False, True, True]
    assert new.state.vouchers["op-1"] == {**state.vouchers["op-1"], "for": []}  # its numbers go on


def test_what_a_genesis_may_say():
    check_params(ConsensusParams(guests=True), 4)
    for kw, why in (({"guests": 1}, "true or false"), ({"guest_period": 0}, "guest_period"), ({"guest_period": True}, "guest_period"),
                    ({"guests": True, "g_max": 15, "max_beacon_rounds_per_block": 5}, "at least 16")):
        with pytest.raises(GenesisError, match=why):
            check_params(ConsensusParams(**kw), 4)
    with pytest.raises(GenesisError, match="who else could vouch"):
        Genesis("alone", (Validator(b"1" * 32, 1),), ConsensusParams(guests=True))
    assert Chain(params=ConsensusParams(guests=True)).genesis.params.guests


def test_a_checker_operator_is_known_as_long_as_it_is_one():
    c = Town()
    c.m.checker_operators["lab"] = c.okey("lab").public
    assert not c.m.is_guest("lab")
    del c.m.checker_operators["lab"]
    assert c.m.is_guest("lab")


# -- what an operator sees -------------------------------------------------------------------------------------------------------------------

def test_an_operator_sees_where_it_stands_and_its_node_fills_in_the_rest(town):
    town.crowd(1)
    town.ok(town.vouch("m-0", "x-0"))
    said = standing(town.m, "x-0")
    assert (said["guest"], said["vouched_by"]) == (True, ["m-0"]) and standing(town.m, "m-0")["vouches_for"] == ["x-0"]
    assert missing(town.m, VOUCH, {"operator_id": "m-0", "subject": "x-0"}) == {"number": 2, "subject_key": town.okey("x-0").public}
    assert missing(town.m, VOUCH, {"operator_id": "m-1", "subject": "nobody yet"}) == {"number": 1}
    assert missing(town.m, WITHDRAW, {"operator_id": "m-0", "subject": "x-0"}) == {"number": 2}


def test_the_checks_notice_what_cannot_be(town):
    town.crowd(1)
    town.ok(town.vouch("m-0", "x-0"))
    for spoil in (lambda s: s.vouches.clear(), lambda s: s.vouches.update({"y": {}}), lambda s: s.operators_served.update({"m-1": 1}),
                  lambda s: s.guest_work.update({"wf-none": None}), lambda s: s.governance_members.pop("m-0")):
        m = copy.deepcopy(town.m)
        m.check_guests()
        spoil(m.state)
        with pytest.raises(RuntimeError):
            m.check_guests()


# -- all of it at random ------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("seed", range(4))
def test_at_random_guests_never_solve_together_and_two_machines_agree(seed):
    """``check_guests`` runs after every block, with the other checks of the state (``Chain.block``)."""
    r, c = random.Random(seed), Town(m=8, term=60, guest_period=15, g_max=60, max_beacon_rounds_per_block=20)
    blocks, real = [], c.block
    c.block = lambda *ops, **kw: (blocks.append(copy.deepcopy(ops)), real(*ops, **kw))[1]
    other = c.machine()
    for i in range(5):
        c.node(f"m-{i}", f"k{i}")
    c.crowd(12)
    everybody = [*c.keys]
    running, seen, refused = [], Counter(), 0
    for _ in range(140):
        s, ops = c.m.state, []
        for _ in range(r.randrange(4)):
            by, op = r.choice(everybody), r.choice(everybody)
            kind = r.choice(["vouch"] * 5 + ["unvouch", "declare", "leave", "renew", "node", "work", "work", "work", "exit"])
            if s.operators.get(by) is None:
                continue
            if kind == "vouch":
                ops.append(c.vouch(r.choice([b for b in everybody if b[0] != "x"]), op))
            elif kind == "unvouch" and s.vouches:
                ops.append(c.unvouch(r.choice(sorted(s.vouches[(op := r.choice(sorted(s.vouches)))])), op))
            elif kind == "declare":
                ops.append(c.says(by, r.choice([None, f"of-{by}"])))
            elif kind == "leave" and by in c.held and r.random() < .3 and len(c.held) > 6:
                ops.append(c.leaving(by))
            elif kind == "renew" and by in c.held:
                ops.append(c.renewal(by))
            elif kind == "node" and by[0] == "x":
                ops.append(c.registers(by, f"more-{len(s.nodes)}"))
            elif kind == "exit" and by[0] == "x" and (mine := [n for n, rec in s.nodes.items() if rec.operator_id == by and rec.status == "Active"]):
                ops.append(("exitNode", build_exit_node(NET, node_id=mine[0], operator_id=by, operator_key=c.okey(by), version=s.nodes[mine[0]].operator_version)))
            elif kind == "work":
                ops.append(c.asks_for_work(r.choice([None, "m-5"])))
                running.append(ops[-1][1]["body"]["workflow_id"])
        if not ops or r.random() < .5:
            ops.append(("beaconRound", c.m.beacon_round("seed")))
        ops += [("roleAssignment", {"network_id": NET, "workflow_id": w}) for w in running
                if w in s.workflows and s.workflows[w].assignment is None]
        for (kind, payload), result in zip(ops, c.block(*ops), strict=True):
            seen[kind] += result.applied
            refused += not result.applied
            if kind == "roleAssignment" and result.applied and (wf := c.m.state.workflows[payload["workflow_id"]]).outcome == "assigned":
                who, counts = c.holders(wf.workflow_id), c.m.counting_in(wf)
                assert counts(who["hypothesis"]) != counts(who["derivation"])
                seen["with a guest"] += GUESTS in (counts(who["hypothesis"]), counts(who["derivation"]))
        assert c.m.guest_load() <= 60 // 4
        for wid in running:
            if (wf := c.m.state.workflows.get(wid)) is not None and wf.current and wf.ended_at is None and r.random() < .5:
                able = [a["role"] for a in wf.current if c.status(a["node_id"]) == "Active"]
                if able:
                    c.gives_up(wid, r.choice(able))
    assert seen[VOUCH] > 20 and seen[WITHDRAW] and seen["with a guest"] > 3 and refused > 10 and c.m.state.operators_served, seen
    for h, ops in enumerate(blocks, 1):
        ctx = BlockContext(height=h, network_id=NET, block_hash=f"b{h}", last_commit_round=0, misbehaviour=(), signers=None)
        other.begin_block(ctx)
        for i, (op, payload) in enumerate(ops):
            other.apply(op, payload, Context(ctx, i))
        other.end_block()
    assert_same_state(other.state, c.m.state)

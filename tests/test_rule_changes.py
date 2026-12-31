"""How the network changes its own rules (ADR 0016 §3.2, checks 6 to 13, 15, 16, 20 and 21 of §6)."""

from __future__ import annotations

import copy
import importlib.util
import random
from dataclasses import fields, replace
from pathlib import Path

import pytest
from test_beacon import backlog_flow
from test_calibration import _commit
from test_history_bounds import register
from test_members import ASKED, TEXT, Members
from test_recovery_validators import Engine
from test_retirement import pass_to, small
from test_settlement import (  # noqa: F401
    Flow,
    cfg,
    expression_task,
    flows,
    number_task,
    reveal_in_one_block,
)
from test_validators import CRITERIA, NET, NOTICE, key

from dgi.admissions_report import admissions
from dgi.affiliations import independence_now, pool_now
from dgi.beacon import DRAND, build_round
from dgi.canonical import hash_value
from dgi.config import build_federation
from dgi.consensus import ConsensusParams, Governance, genesis_validators
from dgi.gateways import current_version
from dgi.membership import APPLY
from dgi.orderer import Application, Block, BlockStore, encode_operation
from dgi.registry import Context, RegistryError, StateMachine, latest_register_by
from dgi.rule_changes import (
    CHECKERS,
    CONSTITUTION,
    EFFECT,
    FIXED,
    MEMBER_CRITERIA,
    OBJECTION_CODES,
    OTHERS,
    PERIODS,
    PROPOSE,
    REVIEW,
    RULE,
    RULES,
    SETTING,
    SETTINGS,
    VALIDATOR_CRITERIA,
    VERSION,
    VOTE,
    ChangeRules,
    build_change_vote,
    build_review,
    build_rule_change,
    change_id,
)
from dgi.rules import MAX_SEED_DELAY
from dgi.snapshot import Restorer, SnapshotError, make_snapshot, restore_state
from dgi.statetree import full_root
from dgi.validators import build_affiliation_proposal, build_power_proposal

ROOT = Path(__file__).resolve().parent.parent
DOC, NEW_TEXT = hash_value("a proposal"), hash_value("a better constitution")
TIMES = {"setting_notice": 3, "setting_voting": 5, "setting_wait": 4, "rule_notice": 6, "rule_voting": 8, "rule_wait": 9}
ALL_V, ALL_M = tuple(f"op-{i}" for i in range(6)), tuple(f"m-{i}" for i in range(6))
WHY = {"reason_code": "harmful", "evidence_hash": hash_value("why")}


class Voting(Members):
    """Six validators of equal power and six members, so that exactly half and exactly two thirds can be had in each."""

    def __init__(self, m: int = 6, n: int = 6, term: int = 1000, **params) -> None:
        super().__init__(m, term=term, n=n)
        self.params = replace(self.params, **{**TIMES, **params})
        self.genesis = replace(self.genesis, params=self.params)
        self.m = self.machine()

    open_application = Members.open

    def strangers(self, *ops: str) -> None:
        """Operators that the ledger knows, and that run no node."""
        self.ok(*[(APPLY, self.asks(op)) for op in ops])

    @property
    def open(self) -> dict:
        return self.m.state.rule_changes

    def change(self, **to) -> list[dict]:
        return [{"name": n, "from": self.m.rule(n), "to": v} for n, v in sorted(to.items())]

    def proposal(self, by: str = "m-0", changes: list | None = None, number: int | None = None, **to) -> dict:
        number = self.m.state.rule_proposers.get(by, {"number": 0})["number"] + 1 if number is None else number
        return build_rule_change(NET, operator_id=by, operator_key=self.okey(by), number=number, document_hash=DOC,
                                 changes=self.change(**to) if changes is None else changes)

    def moves(self, by: str = "m-0", **to) -> str:
        payload = self.proposal(by, **to)
        self.ok((PROPOSE, payload))
        return change_id(payload["body"])

    def review(self, cid: str, by: str) -> tuple[str, dict]:
        return REVIEW, build_review(NET, operator_id=by, operator_key=self.okey(by), change_id=cid, review_hash=hash_value(by))

    def change_ballot(self, cid: str, op: str, vote: str = "yes", number: int | None = None, **kw) -> tuple[str, dict]:
        c = self.open[cid]
        last = max(c[b].get(op, {"number": 0})["number"] for b in ("votes", "stops"))
        kw = {**(WHY if vote in ("no", "stop") else {}), **kw}
        return VOTE, build_change_vote(NET, operator_id=op, operator_key=self.okey(op), change_id=cid, vote=vote,
                                       number=last + 1 if number is None else number, **kw)

    def votes(self, cid: str, *ops: str, vote: str = "yes") -> None:
        self.ok(*[self.change_ballot(cid, op, vote) for op in ops])

    def to_vote(self, cid: str) -> None:
        """Until votes are taken, with two reviews of a rule."""
        c = self.open[cid]
        if c["kind"] == RULE:
            self.ok(*[self.review(cid, op) for op in ALL_M if op != c["proposer"]][:2])
        self.pass_until(c["opens"])

    def count(self, cid: str) -> None:
        self.pass_until(self.open[cid]["closes"] + 1)

    def accept(self, cid: str) -> int:
        """Everybody says yes. The height at which the change takes effect."""
        self.to_vote(cid)
        self.votes(cid, *[op for op in (*ALL_V, *ALL_M) if op in self.keys and self.can(cid, op)])
        self.count(cid)
        assert self.open[cid]["accepted"]
        return self.open[cid]["effective_at"]

    def can(self, cid: str, op: str) -> bool:
        return any(op in g for g in self.m.electorate(self.height + 1, self.open[cid]["proposed_at"]).values())

    def makes(self, by: str = "m-0", **to) -> int:
        """The whole way. The first height under the new rules, which is the last block."""
        at = self.accept(self.moves(by, **to))
        self.pass_until(at)
        return at

    def event(self) -> tuple:
        return self.m.rule_events[-1]


def another(name: str, now):
    """A value that a vote can bring about."""
    if isinstance(now, bool):
        return not now
    if not isinstance(now, int):
        return NEW_TEXT
    if name == "min_members":
        return now + 1
    return now * 2 if now == 1 or name.startswith("rule_") else (now + 1) // 2


def govern(machine, **params) -> None:
    """Give a federation's state machine rules that can change, before anything was done with it."""
    machine.params = replace(machine.params, **params)
    machine.governance = Governance((), ASKED, TEXT)
    machine._init_rules()


def force(machine, at: int, **to) -> None:
    """An accepted change that takes effect at ``at``, by the way that every change does."""
    cid, state = f"rc-{at}", machine.state
    state.rule_changes[cid] = {
        "proposer": "nobody", "kind": RULE, "changes": [{"name": n, "from": machine.rule(n), "to": v} for n, v in sorted(to.items())],
        "document_hash": DOC, "proposed_at": 0, "opens": 0, "closes": 0, "effective_at": at, "accepted": True, "reviews": {},
        "votes": {}, "stops": {}}
    state.rule_proposers["nobody"] = {"number": 1, "open": None}
    machine._schedule(at, EFFECT, cid)


# -- check 6: what can be changed, and as what -----------------------------------------------------------------------------------

def test_every_parameter_is_a_setting_a_rule_or_fixed():
    assert sorted((*SETTINGS, *RULES, *FIXED)) == sorted(f.name for f in fields(ConsensusParams))
    assert len(SETTINGS) == 10 and set(PERIODS) < set(RULES)


COIN = ("coin", "coin_supply", "coin_new", "coin_role_price", "coin_fee")  # not one at a time: tests/test_treasury.py


@pytest.mark.parametrize("name", [n for n in (*SETTINGS, *RULES, *OTHERS) if n not in COIN])
def test_a_change_takes_effect_in_its_block_and_no_other(name):
    c = Voting(**({"coin": True, "coin_supply": 600, "coin_role_price": 1, "coin_fee": 1} if name == "coin_transfers" else {}))
    now = c.m.rule(name)
    to = another(name, now)
    if name == CHECKERS:
        c.strangers("x", "y")
        to = [{"operator_id": o, "public_key": c.okey(o).public} for o in ("x", "y")]
    began = c.height + 1
    cid = c.moves(**{name: to})
    kind = SETTING if name in SETTINGS else RULE
    n, v, w = (TIMES[f"{kind}_{x}"] for x in ("notice", "voting", "wait"))
    assert {k: c.open[cid][k] for k in ("kind", "opens", "closes", "effective_at")} == {
        "kind": kind, "opens": began + n, "closes": began + n + v, "effective_at": began + n + v + w + 1}
    at = c.accept(cid)
    c.pass_until(at - 1)
    assert c.m.rule(name) == now and cid in c.open and c.m.params == c.m.params_at(at - 1)
    if name not in OTHERS:
        assert getattr(c.m.params, name) == now and getattr(c.m.params_next(at), name) == to
        assert c.m.params_next(at + 1) == c.m.params
    seen, begin = [], c.m.begin_block  # once the block is open, before its first operation
    c.m.begin_block = lambda ctx: begin(ctx) or seen.append(c.m.rule(name))
    c.ok()
    c.m.begin_block = begin
    assert c.height == at and seen == [to] and c.m.rule(name) == to and cid not in c.open and c.event() == ("in_force", cid, None)
    assert c.m.state.rules_in_force[name] == [[0, now], [at, to]]
    if name in OTHERS:
        held = c.m.checker_operators if name == CHECKERS else getattr(c.m, name)
        assert held == ({o["operator_id"]: o["public_key"] for o in to} if name == CHECKERS else to)
    else:
        assert c.m.params == replace(c.params, **{name: to}) and c.m.params_at(at - 1) == c.params == c.m.params_at(0)


def test_a_setting_among_rules_goes_the_way_of_a_rule():
    c = Voting()
    cid = c.moves(workflow_retention=5000, member_term=600)
    assert c.open[cid]["kind"] == RULE
    c.pass_until(c.accept(cid))
    assert (c.m.params.workflow_retention, c.m.params.member_term) == (5000, 600)
    bad = c.proposal(workflow_retention=4000)
    bad["body"]["kind"] = RULE
    c.refused(PROPOSE, resigned(c, bad), "this is a change of a setting")


def resigned(c: Voting, payload: dict) -> dict:
    body = payload["body"]
    return {**payload, "operator_signature": c.okey(body["operator_id"]).sign(NET, PROPOSE, body)}


# -- check 6: with work running before and after (item 16) ---------------------------------------------------------------------------

def test_an_open_application_keeps_its_time_to_look_and_a_new_one_has_the_new():
    c = Voting(application_notice=20)
    cid = c.moves(application_notice=40)
    at = c.accept(cid)
    c.pass_until(at - 3)
    before = c.ask("a", valid_until=c.height + 60)
    asked = c.height
    c.apply("v", c.okey("v"), key("v-v"), power=1)
    c.pass_until(at)
    after = c.ask("b", valid_until=c.height + 60)
    c.pass_until(asked + 19)
    c.refused(*c.member_ballot(before, "m-0"), "until then there is time")
    c.ok()
    c.ok(c.member_ballot(before, "m-0"))
    status = {a["application_id"]: a["status"] for a in c.report()["applications"]}
    assert (status[before], c.report(admissions)["applications"][0]["status"]) == ("voting", "notice")
    c.ok()
    assert c.report(admissions)["applications"][0]["status"] == "voting"
    c.pass_until(at + 1 + 39)
    c.refused(*c.member_ballot(after, "m-0"), "until then there is time")
    c.ok()
    c.ok(c.member_ballot(after, "m-0"))
    assert [a["status"] for a in c.report()["applications"]] == ["voting", "voting"]


def test_a_trial_keeps_its_length():
    c = Voting(validator_trial=4)
    at = c.accept(c.moves(validator_trial=8))
    c.pass_until(at - NOTICE - 6)
    aid = c.apply("late", c.okey("late"), key("v-late"), power=1)
    c.pass_until(c.height + NOTICE)
    c.vote(aid, 0, 1, 2, 3, 4)
    k = key("v-late").public
    while c.m.state.validators[k]["trial"]["result"] is None:
        c.block(signers=tuple(r["address"] for r in c.m.state.validators.values()))
    trial = c.m.state.validators[k]["trial"]
    assert c.height > at and trial["blocks"] == 4 and trial["result"] == "passed"  # it ended under the new rule


def test_a_membership_keeps_its_end_and_a_renewal_has_the_new_term():
    c = Voting(term=100)
    at = c.makes(member_term=50)
    assert c.held["m-1"]["until"] == 100
    c.refused(*c.renewal("m-1"), "lasts longer than a renewal")
    c.pass_until(60)
    c.ok(c.renewal("m-1"))
    assert at < 60 and c.held["m-1"]["until"] == 61 + 50


def test_the_criteria_in_force_are_the_ones_to_apply_under():
    c = Voting()
    open_ = c.moves(member_criteria=NEW_TEXT, validator_criteria=DOC)
    at = c.accept(open_)
    c.pass_until(at - 1)
    old = c.asks("a")
    c.refused(APPLY, c.asks("b", criteria_hash=NEW_TEXT), "member_criteria in force")
    assert c.m.check(APPLY, old).applied  # kept for the next block, and looked at again there
    assert "member_criteria in force" in c.block((APPLY, old))[0].log
    c.ok((APPLY, c.asks("b", criteria_hash=NEW_TEXT)))
    v = c.application("new", c.okey("new"), key("v-new"), power=1)
    c.refused("applyValidator", v, "validator_criteria in force")
    c.ok(("applyValidator", c.application("new", c.okey("new"), key("v-new"), power=1, criteria_hash=DOC)))
    assert c.report(admissions)["criteria"] == DOC != CRITERIA


def test_the_cap_on_power_and_the_proposal_window_are_the_new_ones():
    c = Voting(validator_proposal_window=100)
    at = c.accept(c.moves(max_operator_power_permille=200, validator_proposal_window=50))

    def power(until: int, more: int = 14) -> tuple[str, dict]:  # 14 of 64 is 219 per thousand
        k = c.vkeys[0].public
        return "proposeValidatorPower", build_power_proposal(
            NET, operator_id="op-0", operator_key=c.okeys[0], validator_key=k, power=more,
            last_change=c.m.state.validators[k]["last_change"], valid_until=c.height + 1 + until)

    c.pass_until(at - 1)
    assert c.m.check(*power(100)).applied
    old = power(100)
    assert "at most validator_proposal_window" in c.block(old)[0].log
    c.refused(*power(50), "max_operator_power_permille (200)")
    c.ok(power(50, 12))


def test_a_finished_workflow_is_kept_as_long_as_when_it_ended(mock_config, tasks):
    fed = build_federation(mock_config, tasks[:3])
    machine, reg = small(fed, registration_window=1), fed.registry
    govern(machine, workflow_retention=40)
    a = reg.workflow(fed.workflow.run(tasks[0]).workflow_id)
    force(machine, reg.height + 2, workflow_retention=8)
    pass_to(fed, reg.height + 2)
    b = reg.workflow(fed.workflow.run(tasks[1]).workflow_id)
    assert a.ended_at + 40 > b.ended_at + 8  # one is done before the other, though it ended later
    pass_to(fed, a.ended_at + 39)
    assert not machine.archive  # each at least as long as promised
    pass_to(fed, a.ended_at + 40)
    assert set(machine.archive) == {a.workflow_id, b.workflow_id}
    force(machine, reg.height + 2, workflow_retention=16)
    c = reg.workflow(fed.workflow.run(tasks[2]).workflow_id)
    pass_to(fed, c.ended_at + 15)
    assert c.workflow_id not in machine.archive
    pass_to(fed, c.ended_at + 16)
    assert c.workflow_id in machine.archive


@pytest.mark.parametrize("to", [32, 128])
def test_a_workflow_keeps_its_window_for_the_assignment_and_the_rounds_it_needs(mock_config, tasks, to):
    fed = build_federation(mock_config, tasks[:1])
    machine, reg = small(fed), fed.registry
    govern(machine, assignment_window=64)
    pass_to(fed, 60)
    wf = reg.workflow(register(fed, "wf-old", seed_delay=MAX_SEED_DELAY))
    deadline = wf.height + MAX_SEED_DELAY + 64
    force(machine, reg.height + 2, assignment_window=to)
    pass_to(fed, reg.height + 2)
    new = reg.workflow(register(fed, "wf-new", task_hash="sha256:" + "2" * 64))
    assert machine.assignment_deadline(wf) == deadline and machine.assignment_deadline(new) == new.height + 1 + to
    pass_to(fed, deadline - 1)
    assert wf.outcome is None and reg.seed_for(wf.workflow_id)["height"] == wf.height + MAX_SEED_DELAY
    pass_to(fed, deadline)
    assert wf.outcome == "unassigned"
    pass_to(fed, 200)
    kept = min(dict.__getitem__(machine.state.beacons, r)["height"] for r in range(machine.state.beacon_head, machine.state.beacon_next))
    assert kept == reg.height - to - MAX_SEED_DELAY  # and the old window holds back nothing any more


def test_the_longest_window_is_that_of_a_workflow_that_may_still_wait():
    c = Voting(assignment_window=100)
    at = c.makes(assignment_window=50)
    last = at + 100 + MAX_SEED_DELAY  # registered in the block before, with the longest delay
    assert [c.m.longest_assignment_window(h) for h in (at, last, last + 1)] == [100, 100, 50]


def test_the_registration_window_and_the_open_sets_are_the_new_ones(mock_config, tasks):
    fed = build_federation(mock_config, tasks[:3])
    machine, reg = fed.registry.machine, fed.registry
    govern(machine, registration_window=10)
    _commit(fed, tasks[:1])
    with pytest.raises(RegistryError, match="max_open_calibration_sets"):
        _commit(fed, tasks[1:2], set_id="cal-2")
    force(machine, reg.height + 1, registration_window=5, max_open_calibration_sets=2, calibration_reveal_window=77)
    pass_to(fed, reg.height + 1)
    assert latest_register_by(reg) == reg.height + 5
    _commit(fed, tasks[1:2], set_id="cal-2")
    sets = machine.state.calibration_sets
    assert [sets[s]["reveal_deadline"] - sets[s]["commit_height"] for s in ("cal-1", "cal-2")] == [100000, 77]


def test_a_revealed_set_is_scored_in_the_window_it_was_revealed_with():
    c = Voting(calibration_score_window=100)
    at = c.makes(calibration_score_window=50)

    class Wf:
        workflow_id, ended_at, height, body = "w", 1, 1, {"register_by": 1, "requester_id": "r"}
        grants, stopped, calibration_set, sealed_score, checks = {}, None, "s", None, None

    held = {}
    for revealed in (at - 1, at):
        c.m.state.calibration_sets["s"] = {"revealed": {"height": revealed}, "sealed_tasks": True}
        held[revealed] = [c.m.retirement_hold(Wf, revealed + d) is not None for d in (49, 50, 99, 100)]
    assert held == {at - 1: [True, True, True, False], at: [True, False, False, False]}


def test_as_much_work_fits_in_a_block_as_the_new_setting_says(cfg):  # noqa: F811
    a, b = flows(cfg, [number_task("num-a"), number_task("num-b")])
    machine = a.reg.machine
    govern(machine, max_comparisons_per_block=1)
    force(machine, a.reg.height + 1, max_comparisons_per_block=4)
    reveal_in_one_block([a, b])  # in the very block in which it takes effect
    assert not machine.state.queued()


def test_a_block_takes_as_many_rounds_as_the_new_setting_says(cfg):  # noqa: F811
    """The proposer and those that check what must be in the block count with the setting of that block, not of the last."""
    f = backlog_flow(cfg, cap=2, rounds=5)
    m, h = f.m, f.m.state.height + 1
    govern(m)
    force(m, h, max_beacon_rounds_per_block=4)
    waiting = list(m.waiting_rounds())
    txs = [encode_operation(f.net, "beaconRound", build_round(f.net, r, f.tb.sign(r))) for r in waiting]
    assert len(f.reg.orderer.app.prepare_proposal(txs, h)) == 4 and m.params.max_beacon_rounds_per_block == 2
    assert m._forceable_rounds(h) == waiting[:4]
    ranked = [m.role_of("beaconRound", {"network_id": f.net, "source": DRAND, "round": r, "signature": "00"}) for r in waiting]
    assert [r is not None for r in ranked] == [True] * 4 + [False]
    for tx in txs:
        assert f.reg.orderer.submit(tx).applied
    f.tick()
    assert m.state.height == h and m.waiting_rounds() == waiting[4:]


def test_a_workflow_keeps_the_rule_about_declared_operators(cfg):  # noqa: F811
    flow = Flow(cfg, number_task())
    machine, wf = flow.reg.machine, flow.wf
    govern(machine)
    force(machine, flow.reg.height + 1, declared_operators=True)
    flow.contribute()
    assert machine.params.declared_operators and wf.height < flow.reg.height
    assert machine._pool_now(wf) == pool_now(machine.state, replace(machine.params, declared_operators=False), wf.pool)
    assert machine._pool_now(wf) != pool_now(machine.state, machine.params, wf.pool)
    holders = {r: machine.node(wf.holder(r)["node_id"]) for r in ("hypothesis", "derivation", "review")}
    kept = independence_now(machine.state, replace(machine.params, declared_operators=False), holders)
    assert machine._independence_now(wf)["diversity"] == kept["diversity"]
    assert independence_now(machine.state, machine.params, holders)["diversity"] != kept["diversity"]


def test_the_checkers_of_an_operator_taken_off_the_list_attest_no_more(cfg):  # noqa: F811
    flow = Flow(cfg, expression_task(), attest=False).contribute().reveal()
    machine = flow.reg.machine
    govern(machine)
    (c1, k1), (c2, k2) = flow.checkers
    flow.attest(c1, k1)
    first, second = (machine.state.checkers[c]["operator_id"] for c in (c1, c2))
    kept = [o for o in machine.rule(CHECKERS) if o["operator_id"] != second]
    other = {"operator_id": "third", "public_key": key("third").public}
    machine.state.operators["third"] = other["public_key"]
    force(machine, flow.reg.height + 1, checker_operators=sorted([*kept, other], key=lambda o: o["operator_id"]))
    flow.reg.advance(1)
    with pytest.raises(RegistryError, match="no longer a checker operator"):
        flow.attest(c2, k2)
    flow.attest("c3", flow.add_checker("c3", "third", key("third")))
    assert flow.cr["outcomes_settled_at"] is not None and first in machine.checker_operators  # what was said before counts


def test_no_policy_outlasts_the_ledger():
    c = Voting(workflow_retention=100)
    c.m.state.gateway_policies[1] = {"from": 1, "policy": {"retention": 60, "gateways": []}}
    c.refused(PROPOSE, c.proposal(workflow_retention=59), "keeps artifacts for 60 heights")
    cid = c.moves(workflow_retention=60)
    c.accept(cid)
    # And one that was proposed before, and passes after, is dropped.
    c.m.state.gateway_policies.clear()
    c.pass_until(c.open[cid]["effective_at"])
    body = {"version": current_version(c.m.state) + 1, "retention": 61, "gateways": [], "stop": []}
    c.m._apply_gateway_policy({"policy": body}, c.height)
    assert not c.m.state.gateway_policies


# -- check 7: how many must agree ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("change", "enough"), [({"workflow_retention": 5000}, 4), ({"node_suspension_max": 90000}, 5)])
def test_exactly_the_share_is_not_enough_in_either_group(change, enough):
    for v, m, passes in ((enough, enough, True), (enough - 1, 6, False), (6, enough - 1, False)):
        c = Voting()
        cid = c.moves(**change)
        c.to_vote(cid)
        c.votes(cid, *ALL_V[:v], *ALL_M[:m])
        rest = [*ALL_V[v:], *ALL_M[m:]]
        c.votes(cid, *rest[:1], vote="abstain")
        c.votes(cid, *rest[1:2], vote="no")
        c.count(cid)
        how, _, tally = next(e for e in c.m.rule_events if e[1] == cid)
        assert how == ("accepted" if passes else "refused") and (cid in c.open) == passes
        assert (tally["validators"]["yes"], tally["validators"]["of"]) == (10 * v, 60)
        assert (tally["members"]["yes"], tally["members"]["of"]) == (m, 6)
        assert tally["validators"]["enough"] == (v >= enough) and tally["members"]["enough"] == (m >= enough)


def test_the_last_vote_counts_and_a_no_gives_a_reason():
    c = Voting()
    cid = c.moves(workflow_retention=5000)
    c.to_vote(cid)
    c.votes(cid, *ALL_V, *ALL_M)
    used = c.change_ballot(cid, "m-0", "no")
    c.ok(used)
    c.refused(*used, "number is 3")
    c.refused(*c.change_ballot(cid, "m-0", number=2), "number is 3")
    for op in ALL_M[1:3]:
        c.ok(c.change_ballot(cid, op, "abstain"))
    c.refused(*c.change_ballot(cid, "m-3", "no", reason_code=None), "reason_code is one of")
    c.refused(*c.change_ballot(cid, "m-3", "no", evidence_hash="x"), "hash of a document")
    c.refused(*c.change_ballot(cid, "m-3", "yes", **WHY), "only no and stop give a reason")
    c.refused(*c.change_ballot(cid, "m-3", "abstain", reason_code="other"), "only no and stop give a reason")
    for vote in ("stop", "keep", "maybe", None, 1):
        c.refused(*c.change_ballot(cid, "m-3", vote), "yes, no or abstain")
    c.count(cid)
    assert c.event()[0] == "refused" and c.event()[2]["members"] == {
        "yes": 3, "no": 1, "abstain": 2, "of": 6, "enough": False, "not_voted": []}
    assert len(OBJECTION_CODES) == len(set(OBJECTION_CODES))


# -- check 8: who counts -----------------------------------------------------------------------------------------------------------------

def test_a_newcomer_has_no_vote_on_what_was_proposed_before_it_came():
    c = Voting()
    aid = c.open_application("new")
    c.say(aid, 0, 1, 2)
    payload = c.proposal(workflow_retention=5000)
    c.ok(c.member_ballot(aid, "m-3"), (PROPOSE, payload))  # it becomes a member at the end of the same block
    cid = change_id(payload["body"])
    assert c.held["new"]["since"] == c.open[cid]["proposed_at"]
    c.to_vote(cid)
    c.refused(*c.change_ballot(cid, "new"), "was a member before it was proposed")
    assert c.m.change_tally(c.open[cid], c.height + 1)["members"]["of"] == 6
    later = c.moves("op-0", registration_window=500)
    c.to_vote(later)
    c.ok(c.change_ballot(later, "new"))
    assert c.m.change_tally(c.open[later], c.height + 1)["members"]["of"] == 7


def test_who_leaves_lapses_or_comes_back_during_a_vote_is_not_counted():
    c = Voting(m=8)
    cid = c.moves(workflow_retention=5000)
    c.to_vote(cid)
    c.votes(cid, "m-0", "m-1", "m-6", "m-7")
    c.ok(c.leaving("m-6"))
    c.m._set_term("m-7", c.open[cid]["closes"])  # it lapses in the block of the count
    tally = c.m.change_tally(c.open[cid], c.height + 1)["members"]
    assert (tally["yes"], tally["of"]) == (3, 7)
    c.votes(cid, *ALL_V)
    c.count(cid)
    _, _, tally = c.event()
    assert (tally["members"]["yes"], tally["members"]["of"]) == (2, 6) and "m-7" not in c.held
    # One that left and came back is new.
    c.m.state.governance_members["m-6"] = {"since": c.height, "until": c.height}
    c.m._set_term("m-6", 900)
    assert "m-6" not in c.m.electorate(c.height + 1, c.height)["members"]


def test_a_vote_goes_with_its_owner_from_one_group_to_the_other():
    c = Voting(m=7, validator_trial=2)
    aid = c.apply("m-6", c.okey("m-6"), key("v-6"), power=10)
    cid = c.moves(workflow_retention=5000)
    c.to_vote(cid)
    c.votes(cid, "m-6")
    assert c.m.change_tally(c.open[cid], c.height + 1)["members"]["yes"] == 1
    c.vote(aid, 0, 1, 2, 3, 4)
    c.ok(), c.ok()
    tally = c.m.change_tally(c.open[cid], c.height + 1)
    assert (tally["members"]["yes"], tally["members"]["of"]) == (0, 6)
    assert (tally["validators"]["yes"], tally["validators"]["of"]) == (1, 61)  # on trial, with the power that it has


def test_power_is_what_it_is_at_the_end_and_the_validators_of_one_operator_add_up():
    c = Voting()
    cid = c.moves(workflow_retention=5000)
    c.to_vote(cid)
    c.votes(cid, *ALL_V[:3], *ALL_M)
    c.m.state.validators[c.vkeys[3].public]["operator_id"] = "op-0"
    assert c.m.change_tally(c.open[cid], c.height + 1)["validators"]["yes"] == 40
    c.m.state.validators[c.vkeys[3].public]["operator_id"] = "op-3"
    c.ok(c.exits(5))
    c.count(cid)
    assert c.m.rule_events[0][2]["validators"] == {
        "yes": 30, "no": 0, "abstain": 0, "of": 50, "enough": True, "not_voted": ["op-3", "op-4"]}


def test_a_member_found_to_be_of_a_validators_owner_is_not_counted():
    c = Voting()
    cid = c.moves(workflow_retention=5000)
    c.to_vote(cid)
    c.votes(cid, *ALL_V, "m-1", "m-2", "m-3", "m-4")
    c.ok(c.says("op-0", "acme"))
    c.ok(c.says("m-1", "acme", "op-0"))
    c.count(cid)
    assert c.event()[2]["members"]["of"] == 5 and c.event()[2]["members"]["yes"] == 3 and c.event()[0] == "accepted"


def test_too_few_of_those_who_were_members_decide_nothing():
    c = Voting(m=7)
    aid = c.open_application("new")
    cid = c.moves(workflow_retention=5000)
    c.say(aid, 0, 1, 2, 3)  # seven and a newcomer
    c.to_vote(cid)
    c.votes(cid, *ALL_V, *ALL_M)
    c.ok(c.leaving("m-4"), c.leaving("m-5"), c.leaving("m-6"))
    assert len(c.counted()) == 5 and not c.m.too_few(c.counted())
    c.count(cid)
    how, _, tally = c.event()
    assert how == "refused" and tally["members"]["of"] == tally["members"]["yes"] == 4 and tally["validators"]["enough"]


def test_with_too_few_members_nothing_is_proposed():
    c = Voting(m=5)
    c.ok(c.leaving("m-4"))
    c.refused(PROPOSE, c.proposal(workflow_retention=5000), "no rule changes")
    c.refused(PROPOSE, c.proposal("op-0", workflow_retention=5000), "no rule changes")


# -- checks 9 and 11: the time to look, the reviews, the vote and the wait ------------------------------------------------------------------

def test_nobody_votes_before_the_vote_or_after_it():
    c = Voting()
    cid = c.moves(workflow_retention=5000)
    opens, closes = c.open[cid]["opens"], c.open[cid]["closes"]
    c.pass_until(opens - 1)
    c.refused(*c.change_ballot(cid, "m-0"), "until then there is time to look")
    c.ok()
    c.votes(cid, *ALL_V[:3], *ALL_M)  # in the first block
    c.pass_until(closes - 1)
    c.votes(cid, "op-3")  # and in the last
    assert c.height == closes and not c.open[cid]["accepted"]
    late = c.change_ballot(cid, "op-4", "no")
    assert "stop or keep" in c.block(late)[0].log and c.open[cid]["accepted"]
    c = Voting()
    cid = c.moves(workflow_retention=5000)
    ballot = c.change_ballot(cid, "m-0")
    c.pass_until(closes)
    assert "no open change" in c.block(ballot)[0].log and c.event()[0] == "refused"


def test_a_rule_needs_two_reviews_by_different_owners_before_the_vote():
    def together(*ops: str):
        def f(c: Voting) -> None:
            c.ok(c.says(ops[0], "acme"))
            for op in ops[1:]:
                c.ok(c.says(op, "acme", ops[0]))
        return f

    for by, later, passes in (((), None, False), (("m-1",), None, False), (("m-1", "op-0"), None, True), (("op-0", "op-1"), None, True),
                              (("m-1", "op-1"), together("m-1", "op-1"), False), (("m-1", "op-1"), together("m-0", "op-1"), False)):
        c = Voting()
        cid = c.moves(node_suspension_max=90000)
        if by:
            c.ok(*[c.review(cid, op) for op in by])
        if later:
            later(c)
        c.pass_until(c.open[cid]["opens"])
        assert cid in c.open
        c.ok()
        assert (cid in c.open) == passes
        if not passes:
            assert c.event()[0] == "unreviewed" and c.m.state.rule_proposers["m-0"] == {"number": 1, "open": None}
            c.moves("m-2", node_suspension_max=90000)  # it can be made again


def test_who_reviews_and_when():
    c = Voting()
    c.ok(c.says("m-0", "acme"))
    c.ok(c.says("m-5", "acme", "m-0"))
    cid = c.moves(node_suspension_max=90000)
    c.refused(*c.review(cid, "m-0"), "its own owner proposes")
    c.refused(*c.review(cid, "m-5"), "only a member that counts")  # it rests: one membership of an owner counts
    c.refused(*c.review("rc-none", "m-1"), "no open change")
    c.strangers("x")
    c.refused(*c.review(cid, "x"), "only a member that counts")
    bad = build_review(NET, operator_id="m-1", operator_key=c.okey("m-1"), change_id=cid, review_hash="x")
    c.refused(REVIEW, bad, "review_hash is the hash")
    c.ok(c.review(cid, "m-1"))
    c.refused(*c.review(cid, "m-1"), "has reviewed")
    c.pass_until(c.open[cid]["opens"] - 1)
    c.ok(c.review(cid, "op-0"))  # in the last block before the vote
    c.refused(*c.review(cid, "op-1"), "reviews come before the vote")
    c.ok()
    assert cid in c.open and set(c.open[cid]["reviews"]) == {"m-1", "op-0"}


@pytest.mark.parametrize("group", [ALL_V, ALL_M])
def test_more_than_half_of_one_group_stops_an_accepted_change(group):
    for who, last in ((3, True), (4, False), (4, True)):
        c = Voting()
        cid = c.moves(workflow_retention=5000)
        at = c.accept(cid)
        if last:
            c.pass_until(at - 2)
        c.votes(cid, *group[:who], vote="stop")
        if who == 4:
            assert cid not in c.open and c.event()[0] == "stopped" and not c.m.state.rule_changes_objected
        c.pass_until(at)
        assert c.m.params.workflow_retention == (5000 if who == 3 else 10000)


def test_an_objection_can_be_taken_back_and_counts_as_the_groups_are_then():
    c = Voting()
    cid = c.moves(workflow_retention=5000)
    at = c.accept(cid)
    for vote in ("yes", "no", "abstain"):
        c.refused(*c.change_ballot(cid, "m-0", vote), "stop or keep")
    c.refused(*c.change_ballot(cid, "m-0", "stop", reason_code=None), "reason_code")
    c.refused(*c.change_ballot(cid, "m-0", "keep", **WHY), "only no and stop")
    c.votes(cid, "m-0", "m-1", vote="stop")
    c.ok(c.change_ballot(cid, "m-1", "keep"), c.change_ballot(cid, "m-2", "stop"), c.change_ballot(cid, "m-3", "stop"))
    assert cid in c.open and c.m.stop_tally(c.open[cid], c.height)["members"] == {"stop": 3, "of": 6, "enough": False}
    c.ok(c.leaving("m-5"))  # three of five
    assert cid not in c.open and c.event()[0] == "stopped" and c.height < at
    assert c.m.state.rule_proposers["m-0"]["open"] is None


# -- check 10: what is refused --------------------------------------------------------------------------------------------------------------------

def test_what_a_proposal_needs():
    c = Voting()
    c.strangers("x", "y")
    ok = c.change(workflow_retention=5000)

    def refused(changes, match: str) -> None:
        payload = c.proposal(workflow_retention=5000)
        payload["body"]["changes"] = changes
        c.refused(PROPOSE, resigned(c, payload), match)

    refused([], "changes something")
    refused({}, "changes something")
    refused([1], "a change is")
    refused([{**ok[0], "why": 1}], "a change is")
    refused(ok * 2, "each named once")
    refused([*ok, *c.change(assignment_window=900)], "in the order of their names")
    for name in (*FIXED, "beacon", "members", None, 3):
        refused([{"name": name, "from": 1, "to": 2}], "is not changed by a vote on its value")
    for to in (0, -1, True, "5000", None, [5000]):
        refused([{**ok[0], "to": to}], "is a positive integer")
    for now in (9999, "10000", True, None):
        refused([{**ok[0], "from": now}], "isn't")
    refused([{**ok[0], "to": 10000}], "is 10000 already")
    for to in (4999, 20001):
        refused([{**ok[0], "to": to}], "at most doubles or halves")
    for name in (VALIDATOR_CRITERIA, MEMBER_CRITERIA, CONSTITUTION):
        for to in (None, "sha256:x", 5):
            refused([{"name": name, "from": c.m.rule(name), "to": to}], "is the hash of a document")
    refused([{"name": "declared_operators", "from": False, "to": 1}], "true or false")
    refused([{"name": "declared_operators", "from": 0, "to": True}], "isn't 0 now")
    x, y = ({"operator_id": o, "public_key": c.okey(o).public} for o in ("x", "y"))
    for to in ({}, [x, 1], [{**x, "more": 1}, y], [y, x], [{**x, "operator_id": 1}], [x] * 101):
        refused([{"name": CHECKERS, "from": [], "to": to}], "is a list of at most 100")

    def ops(*to: dict) -> dict:
        return c.proposal(checker_operators=list(to))

    c.refused(PROPOSE, ops(x), "at least two")
    c.refused(PROPOSE, ops(x, x), "twice")
    c.refused(PROPOSE, ops(x, {**y, "public_key": "ed25519:x"}), "written canonically")
    c.refused(PROPOSE, ops(x, {**y, "public_key": x["public_key"]}), "have one key")
    c.refused(PROPOSE, ops(x, {**y, "public_key": key("z").public}), "isn't known to the ledger")
    c.refused(PROPOSE, ops(x, {"operator_id": "z", "public_key": key("z").public}), "isn't known to the ledger")
    c.new_operator("runner")
    c.refused(PROPOSE, ops({"operator_id": "runner", "public_key": key("operator-runner").public}, x), "runs a node")
    c.refused(PROPOSE, c.proposal(number=2, workflow_retention=5000), "number is 1")
    bad = c.proposal(workflow_retention=5000)
    bad["body"]["document_hash"] = "x"
    c.refused(PROPOSE, resigned(c, bad), "document_hash is the hash")
    c.refused(PROPOSE, c.proposal("x", workflow_retention=5000), "only a member that counts")
    c.ok((PROPOSE, c.proposal(checker_operators=[x, y])))


@pytest.mark.parametrize(("change", "match"), [
    ({"max_operator_power_permille": 340}, "below a third"), ({"application_notice": 2 * NOTICE, "application_life": 4}, "at most doubles"),
    ({"setting_wait": 8, "rule_wait": 5}, "rule_wait must not be below"), ({"setting_voting": 9}, "rule_voting must not be below"),
    ({"min_members": 7}, "only 6 members count"), ({"max_beacon_rounds_per_block": 65}, None)])
def test_a_combination_that_a_genesis_could_not_have_is_refused(change, match):
    c = Voting()
    if match is None:
        assert c.m.check(PROPOSE, c.proposal(**change)).applied
    else:
        c.refused(PROPOSE, c.proposal(**change), match)


def test_an_owner_has_one_proposal_open_and_others_may_propose_the_same():
    """No one proposal keeps the others from theirs (§10.6 item 1): the first that is accepted wins."""
    c = Voting()
    c.ok(c.says("m-0", "acme"))
    c.ok(c.says("m-1", "acme", "m-0"))
    c.ok(c.says("op-4", "corp"))
    c.ok(c.says("op-5", "corp", "op-4"))
    first = c.moves(workflow_retention=5000)
    c.refused(PROPOSE, c.proposal(assignment_window=900), "one at a time")
    other = c.moves("op-4", validator_proposal_window=9000)
    c.refused(PROPOSE, c.proposal("op-5", assignment_window=900), "one at a time")  # also of two that both have a vote
    second = c.moves("m-2", workflow_retention=20000, assignment_window=900)
    third = c.moves("op-0", workflow_retention=9000)
    c.pass_until(c.open[third]["opens"])
    assert other in c.open
    everybody = [op for op in (*ALL_V, *ALL_M) if op != "m-1"]
    for cid in (first, second, third):
        c.votes(cid, *everybody)
    c.count(first)
    assert c.open[first]["accepted"]
    c.moves("m-0", assignment_window=900)  # it is decided, so another may follow
    c.pass_until(c.open[third]["closes"] + 1 if third in c.open else c.height)
    assert second not in c.open and third not in c.open
    c.refused(PROPOSE, c.proposal("m-3", workflow_retention=9000), "has been accepted, and waits")
    c.pass_until(c.open[first]["effective_at"])
    assert c.m.params.workflow_retention == 5000 and c.m.params.assignment_window == 1000
    ends = {x["change_id"]: (x["status"], x["why"]) for x in c.report()["changes"]}
    assert ends[second][0] == ends[third][0] == "invalid" and "was accepted before" in ends[second][1]


def test_a_value_that_changed_during_the_vote_ends_the_other_proposal():
    c = Voting()
    slow = c.moves(node_suspension_max=90000, workflow_retention=9000)
    quick = c.moves("m-2", workflow_retention=5000)
    c.ok(*[c.review(slow, op) for op in ("m-1", "op-0")])
    c.pass_until(c.open[quick]["opens"])
    c.votes(quick, *ALL_V, *ALL_M)
    c.pass_until(c.open[slow]["opens"])
    c.votes(slow, *ALL_V, *ALL_M)
    at = c.open[quick]["effective_at"]
    closes = c.open[slow]["closes"]
    assert at <= closes + 1
    c.pass_until(closes + 1)
    assert c.event() == ("invalid", slow, "workflow_retention has been changed since")
    assert c.m.params.workflow_retention == 5000 and c.m.params.node_suspension_max == c.params.node_suspension_max


def test_a_conflict_that_arises_later_ends_the_change_with_a_reason():
    # Accepted, and invalid when it is to take effect: too few members are left for the new minimum.
    c = Voting()
    cid = c.moves(min_members=6)
    at = c.accept(cid)
    c.pass_until(at - 2)
    c.ok(c.leaving("m-5"))
    assert c.height == at - 1 and c.m.params_next(at) == c.params
    c.ok()
    assert c.height == at and c.event()[:2] == ("invalid", cid) and "only 5 members count" in c.event()[2]
    assert c.m.params.min_members == 5 and c.m.params_at(at) == c.params
    # And when it is counted.
    c = Voting(m=7)
    cid = c.moves(min_members=7)
    c.to_vote(cid)
    c.votes(cid, *ALL_V, *ALL_M)
    c.ok(c.leaving("m-6"))
    c.count(cid)
    assert [e[0] for e in c.m.rule_events] == ["accepted", "invalid"] and cid not in c.open
    # Two that are fine alone, and not together: the second to take effect falls.
    c = Voting(setting_wait=5, rule_wait=9)
    a, b = c.moves(setting_wait=8), c.moves("m-2", rule_wait=7)
    c.ok(*[c.review(x, op) for x in (a, b) for op in ("m-1", "m-3")])
    c.pass_until(c.open[b]["opens"])
    c.votes(a, *ALL_V, *ALL_M)
    c.votes(b, *ALL_V, *ALL_M)
    at = c.open[b]["effective_at"]
    c.pass_until(at)
    assert (c.m.params.setting_wait, c.m.params.rule_wait) == (8, 9)
    assert c.event()[:2] == ("invalid", b) and "rule_wait must not be below" in c.event()[2]


def test_a_change_of_a_wait_is_subject_to_the_old_wait():
    c = Voting()
    a, b = c.moves(rule_wait=5), None
    at = c.accept(a)
    c.pass_until(at - 1)
    c.ok()
    assert c.height == at and at == c.report()["changes"][0]["effective_at"]
    b = c.moves(node_suspension_max=90000)
    assert c.open[b]["effective_at"] - c.open[b]["closes"] == 6
    c.refused(PROPOSE, c.proposal("m-1", rule_wait=2), "at most doubles or halves")


def test_two_changes_can_take_effect_in_one_block():
    c = Voting()
    a, b = c.proposal(workflow_retention=5000), c.proposal("m-1", max_retirements_per_block=300)
    c.ok((PROPOSE, a), (PROPOSE, b))
    a, b = change_id(a["body"]), change_id(b["body"])
    c.to_vote(a)
    c.votes(a, *ALL_V, *ALL_M)
    c.votes(b, *ALL_V, *ALL_M)
    at = c.open[a]["effective_at"]
    assert at == c.open[b]["effective_at"]
    c.pass_until(at - 1)
    want = replace(c.params, workflow_retention=5000, max_retirements_per_block=300)
    assert c.m.params_next(at) == want
    c.ok()
    assert c.m.params == want and len(c.m._params_from) == 2


# -- checks 12 and 13: every node has the same rules --------------------------------------------------------------------------------------------------

def copy_of(c: Voting) -> StateMachine:
    """A node that restores a snapshot of the state as it is."""
    meta, chunks = make_snapshot(c.m.state, chain_id="c", genesis_hash="g", height=c.height, block_hash=DOC)
    r = Restorer(meta)
    for i, chunk in enumerate(chunks):
        r.apply(i, chunk)
    m = c.machine()
    m.restore(restore_state(r.leaves, meta["scalars"]))
    m.check_indexes()
    return m


def go_on(m: StateMachine, blocks: list) -> StateMachine:
    for ctx, ops in blocks:
        m.begin_block(ctx)
        for i, (op, payload) in enumerate(ops):
            m.apply(op, payload, Context(ctx, i))
        m.end_block()
    return m


def alike(a: StateMachine, b: StateMachine) -> bool:
    return full_root(a.state.leaves()) == full_root(b.state.leaves()) and a.state.scalars() == b.state.scalars() and \
        a.params == b.params and a._params_from == b._params_from and (a.checker_operators, a.constitution) == (
            b.checker_operators, b.constitution)


def test_a_node_that_replays_restores_or_recovers_has_the_same_rules():
    c = Voting()
    c.strangers("x", "y")
    listed = [{"operator_id": o, "public_key": c.okey(o).public} for o in ("x", "y")]
    copies = []

    def note() -> None:
        copies.append((copy_of(c), len(c.blocks)))

    note()
    cid = c.moves(workflow_retention=5000, checker_operators=listed, constitution=NEW_TEXT)
    note()
    c.to_vote(cid)
    c.votes(cid, *ALL_V, *ALL_M)
    note()
    c.count(cid)
    note()
    at = c.open[cid]["effective_at"]
    c.votes(cid, "m-0", vote="stop")
    c.pass_until(at - 1)
    note()
    c.ok()
    note()
    c.pass_until(at + 3)
    assert c.m.params.workflow_retention == 5000 and c.m.constitution == NEW_TEXT and len(c.m.checker_operators) == 2
    for m, since in copies:
        assert alike(go_on(m, c.blocks[since:]), c.m)
    assert alike(go_on(c.machine(), c.blocks), c.m)
    # A recovery empties the consensus engine, not the state: before the count, during the wait, before the effect.
    r = Voting()
    e = Engine(r)
    cid = r.moves(workflow_retention=5000)
    r.to_vote(cid)
    r.votes(cid, *ALL_V, *ALL_M)
    times = (r.open[cid]["closes"], r.open[cid]["closes"] + 2, r.open[cid]["effective_at"] - 1)
    for stop in times:
        r.pass_until(stop)
        e.recover()
    r.pass_until(times[-1] + 1)
    assert r.m.params.workflow_retention == 5000


def test_a_snapshot_without_whole_rules_is_refused():
    c = Voting()
    c.pass_until(c.accept(c.moves(workflow_retention=5000)))
    app = Application(NET, BlockStore(None, NET, "application"), None, genesis=c.genesis)

    def install(spoil) -> None:
        state = copy.deepcopy(c.m.state)
        spoil(state.rules_in_force)
        meta, chunks = make_snapshot(state, chain_id="c", genesis_hash="g", height=c.height, block_hash=DOC)
        r = Restorer(meta)
        for i, chunk in enumerate(chunks):
            r.apply(i, chunk)
        app._install(meta, r.leaves)

    install(lambda rules: None)
    assert app.machine.params == c.m.params and app.machine.params.workflow_retention == 5000
    for spoil in (lambda r: r.pop("workflow_retention"), lambda r: r.pop(CONSTITUTION),
                  lambda r: r.__setitem__("workflow_retention", []), lambda r: r.__setitem__(CHECKERS, [[0, [1]]])):
        with pytest.raises(SnapshotError, match="holds no rules to work with"):
            install(spoil)


def test_a_node_with_another_parameter_is_found_out_in_its_first_block():
    genesis = Voting().genesis
    genesis = replace(genesis, params=replace(ConsensusParams(), max_operator_power_permille=330))

    def first(g) -> str:
        app = Application(NET, BlockStore(None, NET, "application"), None, genesis=g)
        _, app_hash = app.finalize_block(Block(NET, 1, app.last_block_hash, app.info()[1], 0, ()))
        return app_hash

    want = first(genesis)
    assert first(replace(genesis)) == want
    for name in (*SETTINGS, *RULES, *FIXED):
        now = getattr(genesis.params, name)
        if name in ("validator_seats", "validator_term", "vote_extensions", "g_max", "e_max", "max_deadline_operation_bytes", "coin_transfers", *COIN):
            continue  # not alone: the genesis is refused
        other = replace(genesis, params=replace(genesis.params, **{name: not now if isinstance(now, bool) else now - 1 if now > 5 else now + 1}))
        assert first(other) != want, name
    coin = replace(genesis, params=replace(genesis.params, coin=True, coin_supply=600, coin_role_price=1, coin_fee=1))
    more = replace(coin, params=replace(coin.params, coin_supply=601)), replace(coin, params=replace(coin.params, coin_new=1)), \
        replace(coin, params=replace(coin.params, coin_transfers=True))
    assert len({want, first(coin), *map(first, more)}) == 5
    for change in ({"validator_criteria": DOC}, {"governance": replace(genesis.governance, constitution=NEW_TEXT)}):
        assert first(replace(genesis, **change)) != want


def test_where_no_members_are_named_the_rules_are_fixed():
    c = Voting()
    payload = c.proposal(workflow_retention=5000)
    c.genesis = replace(c.genesis, governance=None)
    c.m = StateMachine(NET, c.params, (), genesis_validators(c.genesis), validator_criteria=CRITERIA)
    c.refused(PROPOSE, payload, "names no members")
    c.ok()
    assert not c.m.state.rules_in_force and c.m.params_at(0) == c.m.params_next(5) == c.m.params == c.params
    assert c.m.longest_assignment_window(5) == c.params.assignment_window


# -- check 15: the comparison of §2.2, with the build's own counting ---------------------------------------------------------------------------------------

def test_the_build_counts_as_the_comparison_did():
    path = ROOT / "spikes/governance/counting.py"
    spec = importlib.util.spec_from_file_location("counting", path)
    counting = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(counting)

    class Stub(ChangeRules):
        params = ConsensusParams()

        def __init__(self, v: int, m: int) -> None:
            self.groups = {"members": {f"m{i}": 1 for i in range(m)}, "validators": {f"v{i}": 7 for i in range(v)}}

        def electorate(self, height, proposed_at):
            return self.groups

        def is_away(self, operator_id):
            return False

    def built(kind: str, group: str):
        def rule(yes: int, no: int, n: int) -> bool:
            stub = Stub(n, n)
            who = list(stub.groups[group])
            votes = {op: {"vote": "yes" if i < yes else "no"} for i, op in enumerate(who[:yes + no])}
            return stub.change_tally({"kind": kind, "proposed_at": 0, "votes": votes}, 1)[group]["enough"]
        return rule

    for kind, name in ((SETTING, "more than 1/2 of all"), (RULE, "more than 2/3 of all")):
        for group, n in (("validators", 7), ("members", 24)):
            rule = built(kind, group)
            assert all(rule(y, x, n) == counting.RULES[name](y, x, n) for y in range(n + 1) for x in range(n + 1 - y))
    # Two rows of the table: 2 of 7 and 8 of 24 hostile, a harmful change.
    for kind, want in ((SETTING, "4%"), (RULE, "0.0%")):
        both = counting.passes(built(kind, "validators"), 7, 2, 1.0, 0.2, True) * \
            counting.passes(built(kind, "members"), 24, 8, 0.9, 0.2, True)
        assert want == (f"{both:.0%}" if kind == SETTING else f"{both:.1%}")


# -- check 16: a random run ---------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("seed", range(3))
def test_a_random_run_keeps_every_count_right(seed):
    """Proposals, reviews, votes and objections, with members that come, leave, lapse and turn out to have a validator. Each
    decision is worked out again from the votes, and a copy goes on alike."""
    rng, c = random.Random(seed), Voting(m=8, term=90)
    ends: dict[str, int] = {}
    votes: dict[str, dict[str, str]] = {}
    stops: dict[str, dict[str, str]] = {}
    twin, since, expected = None, 0, {n: h[-1][1] for n, h in dict(c.m.state.rules_in_force.items()).items()}
    names = [*SETTINGS, *(n for n in RULES if n not in ("member_term", "application_notice", "application_life"))]
    for step in range(300):
        s, h, ops = c.m.state, c.height + 1, []
        everybody = [*[f"m-{i}" for i in range(8)], *[f"n-{i}" for i in range(4)]]
        for op in rng.sample(everybody, 4):
            if op in c.held and rng.random() < 0.5 and c.held[op]["until"] < h + c.m.params.member_term:
                ops.append(c.renewal(op))
            elif op in c.held and rng.random() < 0.01:
                ops.append(c.leaving(op))
            elif op not in c.held and rng.random() < 0.6:
                ops.append((APPLY, c.asks(op)))
        counted = c.m.counted_members(h)
        for aid in s.member_applications:
            ops += [c.member_ballot(aid, op) for op in rng.sample(counted, min(3, len(counted)))]
            i, held = rng.randrange(6), s.member_applications[aid]["validator_votes"]
            ops.append(c.validator_ballot(aid, i, held.get(c.vkeys[i].public, {"number": 0})["number"] + 1))
        if rng.random() < 0.3:
            by = rng.choice([*counted, *ALL_V]) if counted else "op-0"
            picked = rng.sample(names, rng.choice([1, 1, 2]))
            ops.append((PROPOSE, c.proposal(by, **{n: v for n in picked if (v := another(n, c.m.rule(n))) is not None})))
        for cid, x in dict(s.rule_changes.items()).items():
            can = [op for g in c.m.electorate(h, x["proposed_at"]).values() for op in g]
            for op in rng.sample(can, min(6, len(can))):
                if x["accepted"]:
                    ops.append(c.change_ballot(cid, op, rng.choice(["stop", "keep"] if hash_value(cid) < "sha256:7" else ["keep"])))
                elif h > x["opens"]:
                    ops.append(c.change_ballot(cid, op, rng.choice(["yes"] * 20 + ["no", "abstain"])))
                elif x["kind"] == RULE and rng.random() < 0.06:
                    ops.append(c.review(cid, op))
        if rng.random() < 0.01:
            subject = rng.choice(everybody)
            if subject in c.m.state.operators:
                now = s.validator_affiliations.get(subject, {}).get("group")
                ops.append(c.says(subject, f"g-{step}") if now is None else ("proposeAffiliation", build_affiliation_proposal(
                    NET, operator_id="op-1", operator_key=c.okeys[1], subject=subject, group=None, evidence_hash=DOC,
                    version=s.validator_affiliations[subject]["findings"] + 1, valid_until=c.until())))
        rng.shuffle(ops)
        held_before = copy.deepcopy(dict(s.rule_changes.items()))
        results = c.block(*ops)
        h = c.height
        for (op, p), r in zip(ops, results):
            if op == VOTE and r.applied:
                book = stops if held_before[p["body"]["change_id"]]["accepted"] else votes
                book.setdefault(p["body"]["change_id"], {})[p["body"]["operator_id"]] = p["body"]["vote"]
        for how, cid, found in c.m.rule_events:
            if how == "proposed":
                continue
            ends[how] = ends.get(how, 0) + 1
            x = held_before[cid]
            if how in ("accepted", "refused"):
                assert h == x["closes"] + 1
                yes = {g: found[g]["yes"] for g in found}
                need = 2 if x["kind"] == SETTING else 1.5
                passed = all(need * yes[g] > found[g]["of"] for g in found) and found["members"]["of"] >= c.m.params_at(h).min_members
                assert passed == (how == "accepted")
                assert yes["validators"] == 10 * sum(v == "yes" for op, v in votes.get(cid, {}).items() if op in ALL_V)
                assert yes["members"] <= sum(v == "yes" for op, v in votes.get(cid, {}).items() if op not in ALL_V)
            elif how == "stopped":
                assert any(2 * found[g]["stop"] > found[g]["of"] for g in found) and x["accepted"] and h < x["effective_at"]
            elif how == "in_force":
                assert h == x["effective_at"]
                expected |= {y["name"]: y["to"] for y in x["changes"]}
            elif how == "unreviewed":
                assert h == x["opens"] + 1 and len(x["reviews"]) < 2 and x["kind"] == RULE
        assert {n: x[-1][1] for n, x in dict(c.m.state.rules_in_force.items()).items()} == expected
        waiting = [y["name"] for x in c.open.values() if x["accepted"] for y in x["changes"]]
        assert len(waiting) == len(set(waiting))
        if step == 150:
            twin, since = copy_of(c), len(c.blocks)
    assert alike(go_on(twin, c.blocks[since:]), c.m)
    assert ends["in_force"] > 3 and ends["refused"] and ends.get("unreviewed") and ends.get("stopped"), ends
    r = c.report()
    for how in ("in_force", "refused", "stopped", "unreviewed", "invalid"):
        assert sum(x["status"] == how for x in r["changes"]) == ends.get(how, 0)
    assert {n: x["value"] for n, x in r["rules"].items()} == expected


# -- the report (§3.5) ------------------------------------------------------------------------------------------------------------------------------------------------

def test_the_report_shows_the_rules_and_every_change():
    c = Voting()
    c.ok()
    r = c.report()
    assert r["changes"] == [] and r["flags"] == [] and set(r["rules"]) == {f.name for f in fields(ConsensusParams)} | {*OTHERS, VERSION}
    assert r["rules"]["workflow_retention"] == {"value": 10000, "since": 0, "before": []}
    cid = c.moves(node_suspension_max=90000)
    c.ok(c.review(cid, "m-1"), c.review(cid, "op-0"))
    row = c.report()["changes"][0]
    assert row["status"] == "notice" and row["proposer"] == "m-0" and row["document_hash"] == DOC and row["count"] is None
    assert [(x["operator_id"], x["review_hash"]) for x in row["reviews"]] == [("m-1", hash_value("m-1")), ("op-0", hash_value("op-0"))]
    c.pass_until(c.open[cid]["opens"])
    c.votes(cid, *ALL_V, *ALL_M[:5])
    c.ok(c.change_ballot(cid, "op-0", "no"))
    row = c.report()["changes"][0]
    assert row["status"] == "voting" and row["count"]["members"]["not_voted"] == ["m-5"] and row["count"]["validators"]["no"] == 10
    assert row["votes"][-1] == {"operator_id": "op-0", "height": c.height, "vote": "no", **WHY}
    c.count(cid)
    c.votes(cid, "m-3", vote="stop")
    r = c.report()
    row, at = r["changes"][0], c.open[cid]["effective_at"]
    assert row["status"] == "waiting" and row["stop_count"]["members"]["stop"] == 1 and row["effective_at"] == at
    assert r["flags"] == [f"change {cid} of node_suspension_max takes effect at height {at}, unless more than half of a group stops it"]
    c.pass_until(at)
    r = c.report()
    assert r["changes"][0]["status"] == "in_force" and r["changes"][0]["ended_at"] == at and r["flags"] == []
    assert r["rules"]["node_suspension_max"] == {"value": 90000, "since": at, "before": [[0, c.params.node_suspension_max]]}

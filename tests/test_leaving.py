"""Leaving the network, and coming back (ADR 0017 §3.1, checks 1 to 6, 17 and 18 of §6)."""

from __future__ import annotations

import copy
import json
import random

import pytest
from test_admissions import V4
from test_admissions import on_trial as put_on_trial
from test_forced_inclusion import Scenario, cfg, tasks  # noqa: F401  (fixtures)
from test_ledger_gateways import Rules
from test_members import APPLY, REMOVE, TERM, Members
from test_node_lifecycle import Net, Nodes
from test_rule_changes import Voting
from test_seats import Seats
from test_validators import NET, TRIAL, Chain, exits, key, rotates

from dgi.admission import VOTE as VALIDATOR_VOTE
from dgi.admission import build_vote
from dgi.consensus import ConsensusParams
from dgi.nodes import BY_VALIDATORS
from dgi.presence import (
    JOIN,
    LEAVE,
    WHILE_AWAY,
    WITHDRAWN,
    build_join_network,
    build_leave_network,
)
from dgi.registry import (
    BlockContext,
    Context,
    RegistryError,
    StateMachine,
    build_missed_deadline,
    build_requester_registration,
    build_supplier_registration,
)
from dgi.schemas import operation_schema
from dgi.state import RegistryState
from dgi.statetree import full_root
from dgi.validators import (
    address_of,
    build_approval,
    build_removal_proposal,
    latest_power,
    proposal_id,
)


def number(m: StateMachine, op: str) -> int:
    return m.state.operator_presence.get(op, {"number": 0})["number"] + 1


def leave(c: Chain, op: str, okey, **kw) -> tuple[str, dict]:
    return LEAVE, build_leave_network(NET, operator_id=op, operator_key=okey, **{"number": number(c.m, op), **kw})


def join(c: Chain, op: str, okey, **kw) -> tuple[str, dict]:
    return JOIN, build_join_network(NET, operator_id=op, operator_key=okey, **{"number": number(c.m, op), **kw})


def leaves(m: StateMachine) -> dict:
    return {(p, k): json.dumps(v, sort_keys=True, default=lambda o: sorted(o) if isinstance(o, set | frozenset) else vars(o))
            for p, k, v in m.state.leaves()}


# -- check 1: one operation ends all of it, in its block ---------------------------------------------------------------------

def test_a_validators_operator_leaves_with_its_nodes_its_seat_in_the_set_and_what_it_proposed():
    c = Nodes()
    a, b = c.node(1, operator=1), c.node(2, operator=1)
    other = c.node(3, operator=0)
    c.by_validators("suspendNode", other, proposer=1, until=c.height + 40)
    epoch, h = c.m.state.authorization_epoch, c.height + 1
    c.ok(leave(c, "op-1", c.okeys[1]))
    s = c.m.state
    assert s.operator_presence["op-1"] == {"number": 1, "away_since": h}
    assert [c.status(n) for n in (a, b, other)] == ["Suspended", "Suspended", "Active"]
    assert s.validators[c.vkeys[1].public]["status"] == "exited" and not s.validator_proposals
    assert [c.power(c.vkeys[1], h + d) for d in (1, 2)] == [10, 0]
    assert s.authorization_epoch == epoch + 1
    assert [n for n in s.nodes if c.m.is_active(n)] == [other]  # which is what a new pool is made of


def test_a_member_leaves_with_its_membership_its_votes_and_its_proposals():
    c = Voting(7)
    aid = c.open_application("new")
    c.say(aid, 1, 2, 3)
    cid = c.moves("m-1", member_term=900)
    rid = c.propose("m-2", by="m-1")
    c.ok(leave(c, "m-1", c.okey("m-1")))
    s = c.m.state
    assert "m-1" not in c.held and rid not in s.member_removals and cid not in s.rule_changes
    assert c.event()[:2] == (WITHDRAWN, cid) and s.rule_proposers["m-1"] == {"number": 1, "open": None}
    assert c.m.member_tally(s.member_applications[aid], c.counted(), c.height)["yes"] == 2
    row = next(r for r in c.report()["changes"] if r["change_id"] == cid)
    assert row["status"] == WITHDRAWN and "left the network" in row["why"]


def test_an_applicant_leaves_with_both_applications():
    c = Members(6)
    aid = c.ask("new")
    c.ok(("applyValidator", c.application("new", c.okey("new"), V4)))
    assert c.m.state.validator_applicants["new"]["open"] and c.m.state.member_applicants["new"]["open"] == aid
    c.ok(leave(c, "new", c.okey("new")))
    s = c.m.state
    assert not s.member_applications and not s.validator_applications and not s.validator_applying
    assert [r["status"] for r in c.report()["applications"]] == ["withdrawn"]


def test_a_gateways_operator_leaves_with_its_gateways_and_no_policy_brings_them_back():
    c = Rules()
    assert c.pass_policy(c.policy(1, "g1", "g2", new=("g1", "g2")))
    okey = key("gateway-operator-g1")
    waiting = c.policy(2, "g2", "g1")
    c.ok(("proposeGatewayPolicy", waiting))
    c.ok(leave(c, "operator-of-g1", okey))
    assert c.m.state.gateways["g1"]["stopped_at"] == c.height and c.m.state.gateways["g2"]["stopped_at"] is None
    c.approve(proposal_id("proposeGatewayPolicy", waiting["body"]), 0, 1, 2)
    assert 2 not in c.m.state.gateway_policies  # it named a gateway that has been stopped since
    c.refused(*c.anchor("g1", 1), "has been stopped")


def test_no_policy_names_a_new_gateway_of_an_operator_that_is_away():
    c = Rules()
    okey = key("gateway-operator-g1")
    c.nodes += 1
    assert c.pass_policy(c.policy(1, "g1", "g2", new=("g1", "g2")))
    c.ok(leave(c, "operator-of-g1", okey))
    from test_ledger_gateways import entry
    from test_ledger_gateways import policy as made
    new = entry("g3", operator_id="operator-of-g1", operator_public_key=okey.public)
    p = made(2, okeys=c.okeys, until=c.until(), gateways=[entry("g2"), new])
    with pytest.raises(RegistryError, match="has left the network: it runs no gateway"):
        c.m._new_gateways(p["body"])
    c.ok(join(c, "operator-of-g1", okey))
    assert [g["gateway_id"] for g in c.m._new_gateways(p["body"])] == ["g3"]


def test_what_it_said_about_a_change_counts_no_more_while_its_validator_still_has_power():
    c = Voting()
    cid = c.moves("m-0", member_term=900)
    c.to_vote(cid)
    c.votes(cid, "op-1", "op-2")
    assert c.m.change_tally(c.open[cid], c.height)["validators"]["yes"] == 20
    c.ok(leave(c, "op-1", c.okey("op-1")))
    tally = c.m.change_tally(c.open[cid], c.height)["validators"]
    assert (tally["yes"], tally["of"]) == (10, 60) and "op-1" in tally["not_voted"]
    c.ok(), c.ok()
    assert c.m.change_tally(c.open[cid], c.height)["validators"]["of"] == 50
    c = Voting()
    cid = c.moves("m-0", member_term=900)
    c.accept(cid)
    c.votes(cid, "op-1", "op-2", "op-3", vote="stop")
    assert c.m.stop_tally(c.open[cid], c.height)["validators"]["stop"] == 30  # exactly half
    c.ok(c.change_ballot(cid, "op-4", "stop"), leave(c, "op-1", c.okey("op-1")))
    assert cid in c.open and c.m.stop_tally(c.open[cid], c.height)["validators"]["stop"] == 30
    ready = {**c.open[cid], "ready": {op: {"number": 1, "ready": True} for op in ("op-1", "op-2")}}
    assert c.m.ready_tally(ready, c.height)["ready"] == 10


def test_an_accepted_change_goes_on_without_its_proposer():
    c = Voting()
    cid = c.moves("m-0", member_term=900)
    at = c.accept(cid)
    c.ok(leave(c, "m-0", c.okey("m-0")))
    c.pass_until(at)
    assert c.m.rule("member_term") == 900


# -- check 2: what an operator that is away may still do ---------------------------------------------------------------------

REFUSED, FREE, OUT = "refused", "free", "its validator or gateway is out"
TABLE = {
    # What finishes something, or does even less.
    **dict.fromkeys(["joinNetwork", "recordWithdrawal", "revealCalibration", "suspendNode", "exitNode",
                     "rotateOperatorKey"], FREE),
    # Nobody's in particular: anyone may send it.
    **dict.fromkeys(["beaconRound", "roleAssignment", "assignCorroboration", "recordSynthesis", "scoreCalibration", "publishAnswer",
                     "revealChecks", "missedReveal", "missedSynthesis"], FREE),
    "recordCheckpoint": FREE,  # each participant has to be an Active node, which none of its is
    # Signed with a key that ended with the leaving.
    **dict.fromkeys(["voteOnApplication", "approveValidatorChange", "anchorGatewayLog"], OUT),
    **dict.fromkeys([
        "leaveNetwork", "registerNode", "activateNode", "updateProvenance", "registerWorkflow", "commitCalibration", "registerRequester",
        "registerSupplier", "registerChecker", "attestChecks", "applyValidator", "challengeApplication", "answerChallenge",
        "withdrawApplication", "applyMember", "voteAsMember", "renewMembership", "leaveMembership", "proposeMemberRemoval",
        "proposeRuleChange", "reviewRuleChange", "declareReady", "voteOnRuleChange", "proposeValidatorPower", "proposeValidatorRemoval",
        "proposeAffiliation", "rotateValidatorKey", "exitValidator", "declareAffiliation", "rotateKey", "reinstateNode",
        "standForOffice", "voteOnCandidate", "voteOnHolder", "leaveOffice", "announceAbsence", "publishStatement",
        "answerStatement", "proposeTreasuryGrant", "voteOnTreasuryGrant", "transferCoins", "vouchFor", "withdrawVouch",
        "revokeCapability", "containNodes", "releaseNodes", "stopWorkflow", "proposeGatewayPolicy", "exitGateway"], REFUSED),
}


def test_every_operation_is_in_the_table_and_does_what_it_says():
    c = Nodes()
    nid = c.node(1, operator=1)
    assert set(TABLE) == set(c.m.handlers())
    assert WHILE_AWAY <= {op for op, says in TABLE.items() if says == FREE}
    s = c.m.state
    s.requester_operators["r"], s.supplier_operators["s"] = "op-1", "op-1"
    s.checkers["c"] = {"operator_id": "op-1", "public_key": "", "environment": {}}
    c.m._validate(*leave(c, "op-1", c.okeys[1]))()
    named = {"operator_id": "op-1", "requester_id": "r", "supplier_id": "s", "checker_id": "c", "node_id": nid}
    for op, says in TABLE.items():
        found = operation_schema(op)
        forms = [f for f in (found, *found.get("anyOf", ()), *found.get("oneOf", ())) if "properties" in f]
        fields = {k for f in forms for k in f["properties"].get("body", {}).get("properties", {})}
        if op in ("registerNode", "updateProvenance"):  # their schema is another one's
            fields = {"node_id"} | ({"operator_id"} if op == "registerNode" else set())
        payload = {"body": {k: v for k, v in named.items() if k in fields}}
        if says == REFUSED:
            with pytest.raises(RegistryError, match="left the network at height"):
                c.m.not_away(op, payload)
        else:
            c.m.not_away(op, payload)
            assert says == FREE or not payload["body"], op


def test_an_operator_that_is_away_starts_nothing_and_its_own_payloads_are_refused():
    c = Nodes()
    reg_only = c.node(1, operator=1, activate=False)
    nid = c.node(2, operator=1)
    c.ok(leave(c, "op-1", c.okeys[1]))
    okey, match = c.okeys[1], "until it comes back with joinNetwork"
    from dgi.registry import build_activation
    c.refused("activateNode", build_activation(NET, reg_only, okey), match)
    c.refused("rotateKey", c.rotate(nid, key("r"), operator=1), match)
    c.refused("registerRequester", build_requester_registration(NET, requester_id="r", requester_key=key("r"), operator_id="op-1",
                                                                operator_key=okey), match)
    c.refused("registerSupplier", build_supplier_registration(NET, supplier_id="s", supplier_key=key("s"), operator_id="op-1",
                                                              operator_key=okey), match)
    c.refused("applyValidator", c.application("op-1", okey, V4), match)
    p = build_approval(NET, proposal_id="vp-x", validator_key=c.vkeys[1])
    assert c.m.check("approveValidatorChange", p, keep=False).code
    # Its nodes can be made to do less, so that a leaked key is of no use on the day it comes back.
    c.ok(("suspendNode", c.suspend(nid, operator=1)))
    c.refused("reinstateNode", c.reinstate(nid, operator=1), match)
    c.ok(join(c, "op-1", okey))
    assert c.status(nid) == "Suspended"
    c.ok(("rotateKey", c.rotate(nid, key("r"), operator=1)))
    c.ok(("reinstateNode", c.reinstate(nid, operator=1)))
    assert c.status(nid) == "Active"
    c.ok(leave(c, "op-1", okey))
    c.ok(("exitNode", c.exit(nid, operator=1)))
    assert c.status(nid) == "Exited"


# -- checks 1 to 3 in a workflow -----------------------------------------------------------------------------------------------

@pytest.fixture
def net(cfg, tasks):  # noqa: F811
    return Net(Scenario(cfg, tasks, params=ConsensusParams(vote_extensions=True), operators=True), cfg)


def sent(net: Net, build, op: str) -> dict:
    return build(net.s.net_id, operator_id=op, operator_key=net.okey(op), number=number(net.m(), op))


def test_its_roles_move_on_at_once_and_count_as_withdrawn(net):
    wid = net.s.wids[0]
    holder = net.m().state.workflows[wid].holder("derivation")
    op, nid = holder["operator_id"], holder["node_id"]
    before = dict(net.m().state.records.get("liveness", {}).get(nid, {"withdrawn": 0}))
    m = copy.deepcopy(net.m())
    ctx = BlockContext(height=m.height + 1, network_id=net.s.net_id, block_hash="b", last_commit_round=0)
    ops = [(LEAVE, sent(net, build_leave_network, op)), ("recordWithdrawal", net.ledger_withdrawal(wid, "derivation", "suspended"))]
    m.begin_block(ctx)
    assert [m.apply(*o, Context(ctx, i)).log for i, o in enumerate(ops)] == ["", ""]  # in one block
    m.end_block()
    wf = m.state.workflows[wid]
    assert wf.withdrawals[-1]["reason"] == "suspended" and wf.withdrawals[-1]["node_id"] == nid
    assert m.state.records["liveness"][nid]["withdrawn"] == before["withdrawn"] + 1
    assert wf.holder("derivation") is None or wf.holder("derivation")["operator_id"] != op


def test_a_deadline_that_passes_is_recorded_while_it_is_away(net):
    wid = net.s.wids[0]
    holder = net.m().state.workflows[wid].holder("derivation")
    net.ok((LEAVE, sent(net, build_leave_network, holder["operator_id"])))
    deadline = net.m().role_deadline(net.m().state.workflows[wid], "derivation", holder["node_id"])
    while net.s.net.height <= deadline:
        net.s.net.step()
    missed = build_missed_deadline(net.s.net_id, workflow_id=wid, role="derivation", node_id=holder["node_id"])
    net.ok(("recordWithdrawal", missed))
    assert net.m().state.records["liveness"][holder["node_id"]]["missed_deadline"] == 1
    net.ok((JOIN, sent(net, build_join_network, holder["operator_id"])))
    assert net.m().state.records["liveness"][holder["node_id"]]["missed_deadline"] == 1


def test_a_requester_that_is_away_starts_no_workflow_and_finishes_those_it_has(net):
    m = net.m()
    wf = m.state.workflows[net.s.wids[0]]
    rid = wf.body["requester_id"]
    op = m.state.requester_operators[rid]
    net.ok((LEAVE, sent(net, build_leave_network, op)))
    with pytest.raises(RegistryError, match="left the network"):
        net.m().not_away("registerWorkflow", {"body": wf.body})
    assert net.m().state.workflows[net.s.wids[0]].ended_at is None  # what is under way goes on
    for role in ("hypothesis", "derivation"):
        assert "left the network" not in net.check("recordCheckpoint", json.loads(net.s.checkpoint(net.s.wids[0], role))["payload"])


# -- check 3: coming back gives back what was there, and nothing else ------------------------------------------------------------

def test_leaving_and_coming_back_changes_nothing_but_the_mark():
    """For an operator with nodes, requesters, records, a gate it is over and a suspension by the validators, the whole
    state is the same after five rounds."""
    c = Nodes()
    c.new_operator("many")
    okey = key("operator-many")
    c.m.state.nodes["node-1"].status = "Active"
    c.ok(("registerRequester", build_requester_registration(NET, requester_id="r", requester_key=key("r"), operator_id="many",
                                                            operator_key=okey)))
    s = c.m.state
    s.records["liveness"] = {"node-1": {"assigned": 9, "missed_deadline": 5, "no_answer": 1, "withdrawn": 2, "last_event": 3}}
    s.reveal_records["many"], s.claim_records["many"] = {"due": 9, "missed": 8, "probation": "wf"}, {"made": 7, "bad": 6}
    s.withdrawals_by_operator["many"], s.missed_syntheses["many"] = 4, 2
    c.approve(c.by_validators("suspendNode", "node-1", until=c.height + 60), 0, 2, 3)
    assert c.status("node-1") == "Suspended"
    before = leaves(c.m)
    for i in range(5):
        c.ok(leave(c, "many", okey))
        c.ok(join(c, "many", okey))
        after = leaves(c.m)
        assert {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)} == {("operator_presence", "many")}
        assert s.operator_presence["many"] == {"number": 2 * i + 2, "away_since": None}
    assert c.status("node-1") == "Suspended" and s.nodes["node-1"].suspensions[BY_VALIDATORS]
    c.idle(s.nodes["node-1"].suspensions[BY_VALIDATORS]["until"])
    assert c.status("node-1") == "Active"


def test_the_validators_suspend_a_node_whose_operator_is_away():
    c = Nodes()
    nid = c.node(1, operator=1)
    c.ok(leave(c, "op-1", c.okeys[1]))
    c.approve(c.by_validators("suspendNode", nid, proposer=0, until=c.height + 60), 0, 2, 3)
    c.ok(join(c, "op-1", c.okeys[1]))
    assert c.status(nid) == "Suspended" and BY_VALIDATORS in c.rec(nid).suspensions


def test_a_validator_and_a_member_start_again_and_an_old_key_is_no_use():
    c = Members(7)
    c.ok(leave(c, "op-3", c.okeys[3]), leave(c, "m-0", c.okey("m-0")))
    c.ok(join(c, "op-3", c.okeys[3]), join(c, "m-0", c.okey("m-0")))
    assert "m-0" not in c.held and c.power(c.vkeys[3], c.height + 2) == 0
    c.refused("applyValidator", c.application("op-3", c.okeys[3], c.vkeys[3]), "never used again")
    aid = c.open("m-0")
    c.say(aid, 1, 2, 3, 4)
    assert c.held["m-0"] == {"since": c.height, "until": c.height + TERM}


def test_terms_in_a_row_are_still_counted():
    c = Seats()
    while c.height < 90:
        c.ok()
    before = c.m.terms_in_a_row("op-3", c.height)
    c.exempt = True
    c.ok(leave(c, "op-3", c.okeys[3]))
    c.ok(join(c, "op-3", c.okeys[3]))
    assert before and c.m.terms_in_a_row("op-3", c.height) == before and c.holder(3) is None


# -- check 4: whoever it is, it can leave; only the last validator can't ---------------------------------------------------------

def test_a_suspended_validator_and_one_on_trial_can_leave():
    c = Chain()
    c.block(misbehaviour=(address_of(c.vkeys[2].public),))
    c.ok(leave(c, "op-2", c.okeys[2]))
    assert c.m.state.validators[c.vkeys[2].public]["status"] == "exited" and c.m.validator_updates == []
    c = Chain()
    put_on_trial(c)
    c.ok(leave(c, "new", key("operator-new")))
    rec = c.m.state.validators[V4.public]
    assert rec["trial"]["result"] == "left" and c.m.state.validator_on_trial is None
    c.pass_until(c.height + TRIAL + 3)
    assert c.m.state.validator_applicants["new"]["open"] is None


def test_a_key_changed_in_the_same_block_goes_too():
    c = Chain()
    new = key("validator-1b")
    c.ok(rotates(c, 1, c.vkeys[1], new, 0), leave(c, "op-1", c.okeys[1]))
    assert len(c.m.validator_updates) == 1 and c.m.state.validators[new.public]["status"] == "exited"


def test_the_last_validator_cannot_leave_also_if_the_others_went_in_the_same_block():
    c = Chain()
    r = c.block(*[leave(c, f"op-{i}", c.okeys[i]) for i in range(4)])
    assert [x.applied for x in r] == [True] * 3 + [False] and "last validator" in r[3].log
    c.refused(*leave(c, "op-3", c.okeys[3]), "the chain would stop")
    c.refused(*exits(c, 3, c.vkeys[3], 0), "the chain would stop")
    # A second one makes room, and an operator without power is never the last.
    c.new_operator("node-runner")
    c.ok(leave(c, "node-runner", key("operator-node-runner")))


def test_the_last_one_is_not_a_suspended_one():
    c = Chain(2)
    c.block(misbehaviour=(address_of(c.vkeys[0].public),))
    c.refused(*leave(c, "op-1", c.okeys[1]), "the chain would stop")
    c.ok(leave(c, "op-0", c.okeys[0]))


def test_an_operator_with_all_the_validators_cannot_leave_with_them():
    """Two validators of one operator are not each other's reason why it could."""
    c = Chain(2)
    c.m.state.validators[c.vkeys[1].public]["operator_id"] = "op-0"
    with pytest.raises(RegistryError, match="last validator"):
        c.m._validate(*leave(c, "op-0", c.okeys[0]))


# -- the operations themselves -----------------------------------------------------------------------------------------------------

def test_who_can_send_them_and_how_often():
    c = Chain()
    c.refused(*join(c, "op-1", c.okeys[1]), "hasn't left")
    c.refused(*leave(c, "op-1", c.okeys[0]), "invalid operator signature")
    c.refused(*leave(c, "nobody", c.okeys[0]), "is not registered")
    for wrong in (0, 2, True, None, "1", 1.0):
        payload = leave(c, "op-1", c.okeys[1], number=1)[1]
        body = {**payload["body"], "number": wrong}
        if wrong != 1.0 or isinstance(wrong, bool):
            c.refused(LEAVE, {"body": body, "operator_signature": c.okeys[1].sign(NET, LEAVE, body)}, "number is 1")
    first = leave(c, "op-1", c.okeys[1])
    c.ok(first)
    c.refused(*leave(c, "op-1", c.okeys[1]), "has left the network already")
    c.refused(JOIN, {**join(c, "op-1", c.okeys[1])[1], "operator_signature": first[1]["operator_signature"]}, "invalid operator signature")
    back = join(c, "op-1", c.okeys[1])
    c.ok(back)
    c.refused(*first, "number is 3")  # said once, and not again by whoever kept a copy
    c.ok(leave(c, "op-1", c.okeys[1]))
    c.refused(*back, "number is 4")
    other = build_leave_network("another", operator_id="op-2", operator_key=c.okeys[2], number=1)
    c.refused(LEAVE, other, "for a different network")


def test_it_works_where_the_set_of_validators_is_fixed():
    c = Nodes()
    c.m = StateMachine(NET, c.params)
    c.new_operator("runner")
    c.ok(leave(c, "runner", key("operator-runner")))
    assert c.m.is_away("runner")


# -- check 6: the cost ----------------------------------------------------------------------------------------------------------------

def test_leaving_touches_no_node_however_many_there_are():
    c = Nodes()
    for i in range(12):
        c.node(i, operator=1)
    c.m.state.changes.clear()
    c.m.touched["nodes"].clear()
    c.m._validate(*leave(c, "op-1", c.okeys[1]))()
    assert not c.m.touched["nodes"] and not {k for p, k in c.m.state.changes if p == "nodes"}
    assert all(c.status(f"n-{i}") == "Suspended" for i in range(12))


def random_events(rng, c, kept, step) -> tuple[int, int, bool]:
    """One block of leavings, returns, exits, key changes, applications, proposals and votes on ``c``, whose validators' keys are
    ``kept``. How many left, how many came back, and whether a member is one again."""
    left = back = again = 0
    s, h, ops = c.m.state, c.height + 1, []
    for op in rng.sample([*(f"op-{i}" for i in range(7)), *(f"m-{i}" for i in range(6)), "n-0", "n-1"], 4):
        if op not in s.operators:
            ops.append((APPLY, c.asks(op)))
            continue
        away, x, i = c.m.is_away(op), rng.random(), int(op[-1])
        rec = s.validators[kept[op].public] if op in kept else None
        if away:
            ops.append(join(c, op, c.okey(op)) if x < 0.7 else (APPLY, c.asks(op)))
        elif x < (0.12 if rec else 0.04):
            ops += [leave(c, op, c.okey(op))] * rng.choice([1, 2])
        elif rec is not None and rec["status"] != "exited" and x < 0.3:
            new = key(f"{op}-{step}")
            ops.append(rotates(c, i, kept[op], new, rec["last_change"]))
            if rng.random() < 0.5:
                ops.append(rng.choice([exits(c, i, new, h), leave(c, op, c.okey(op))]))
            kept[op] = new if rec["status"] == "active" and op != "op-0" else kept[op]
        elif rec is not None and rec["status"] == "active" and x < 0.6:
            j = rng.randrange(7)
            target = s.validators[kept[f"op-{j}"].public]
            ops.append(("proposeValidatorRemoval", build_removal_proposal(
                NET, operator_id=op, operator_key=c.okey(op), validator_key=kept[f"op-{j}"].public, action="remove",
                last_change=target["last_change"], valid_until=c.until(), reason_code="not_signing", evidence_hash="sha256:" + "0" * 64)))
        elif op in c.held and x < 0.4:
            ops.append((REMOVE, c.removal(rng.choice(sorted(c.held)), by=op, valid_until=h + 15)))
        elif op not in c.held and rec is None:
            ops.append((APPLY, c.asks(op)))
        elif op in c.held:
            ops.append(c.renewal(op))
    for aid in s.member_applications:
        ops += [c.member_ballot(aid, op) for op in rng.sample(c.counted(), min(4, len(c.counted())))]
        ops += [(VALIDATOR_VOTE, build_vote(NET, application_id=aid, validator_key=k, number=1)) for k in kept.values()]
    for pid in s.validator_proposals:
        ops += [("approveValidatorChange", build_approval(NET, proposal_id=pid, validator_key=k))
                for k in rng.sample([*kept.values()], 2)]
    # A key that was to change and didn't is found again by what the state says.
    bad = (address_of(rng.choice(list(kept.values())).public),) if rng.random() < 0.01 else ()
    powers = sum(p > 0 for p in c.powers().values())
    results = c.block(*ops, misbehaviour=bad if powers > 3 else ())
    for (name, _), r in zip(ops, results):
        left += r.applied and name == LEAVE
        back += r.applied and name == JOIN
    again += any(o in c.held and p["number"] > 1 for o, p in s.operator_presence.items())
    for op, held in list(kept.items()):
        mine = [k for k, r in s.validators.items() if r["operator_id"] == op and r["status"] != "exited"]
        if mine and held.public != mine[0]:
            kept[op] = next(k for k in (key(f"{op}-{n}") for n in range(step, -1, -1)) if k.public == mine[0])
    return left, back, bool(again)


# -- a random run -------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("seed", range(3))
def test_whoever_comes_and_goes_every_count_is_right_and_a_restored_node_goes_on_alike(seed):
    """Leaving, coming back, exits, key changes, suspensions, applications, proposals and votes, in any order. After each
    block ``check_indexes`` counts everything again, and ``consensus_takes`` plays CometBFT."""
    rng, c, twin, since = random.Random(seed), Members(6, term=80, n=7), None, 0
    kept = {f"op-{i}": k for i, k in enumerate(c.vkeys)}
    left = back = again = 0
    for step in range(300):
        s, counts = c.m.state, random_events(rng, c, kept, step)
        left, back, again = left + counts[0], back + counts[1], again or counts[2]
        assert sum(latest_power(r) for r in s.validators.values()) > 0
        if step == 150:
            twin = c.machine()
            names = RegistryState.__dataclass_fields__
            twin.restore(RegistryState(**{k: copy.deepcopy(v) for k, v in vars(s).items() if k in names}))
            since = len(c.blocks)
    for ctx, ops in c.blocks[since:]:
        twin.begin_block(ctx)
        for i, (op, payload) in enumerate(ops):
            twin.apply(op, payload, Context(ctx, i))
        twin.end_block()
    assert full_root(twin.state.leaves()) == full_root(c.m.state.leaves()) and twin.state.scalars() == c.m.state.scalars()
    assert left > 15 and back > 10 and again

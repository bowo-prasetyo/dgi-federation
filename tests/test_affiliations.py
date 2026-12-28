"""One owner counts as one: groups of operators, and how good the evidence is (ADR 0014 §3.1, §6 checks 1 to 10)."""

from __future__ import annotations

import copy
import json
from collections import Counter
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_gateway import OKEYS, Follower, World
from test_gateway_network import Net
from test_incident_faults import _pass, _registered
from test_ledger_gateways import Rules, entry, keys_of
from test_role_assignment import CONTRIBUTORS, PAIRED, _entry, _req
from test_settlement import OPEN, code_task
from test_settlement import Flow as Checked
from test_state_sync import assert_same_state
from test_storage import again, receipt, refused, signed
from test_third_solver_blind import (  # noqa: F401  (a fixture)
    Flow,
    federation,
    nocheck,
    right,
)
from test_validators import NET, Chain, key

from dgi import affiliations, diversity, selection
from dgi.affiliations import evidence_level, owner_of
from dgi.canonical import hash_value
from dgi.config import build_federation
from dgi.consensus import ConsensusParams, GenesisError, check_params
from dgi.gateway.client import connect
from dgi.gateways import LIMITED_ACTIONS, copies_needed
from dgi.keys import KeyPair
from dgi.orderer import StateHasher
from dgi.provenance import ModelProvenance, NodeSpec, RuntimeProvenance
from dgi.providers.mock import MockProvider
from dgi.registry import (
    RegistryError,
    build_provenance_update,
    build_registration,
    build_withdrawal_request,
)
from dgi.snapshot import Restorer, make_snapshot, restore_state
from dgi.validators import (
    MEMBER_PURPOSE,
    build_affiliation,
    build_affiliation_proposal,
    build_power_proposal,
    build_removal_proposal,
    proposal_id,
    validator_report,
)

THIRD = selection.CORROBORATION
PROOF = hash_value("what the validators saw")


# -- helpers: a chain of validators, and a federation -----------------------------------------------------------

def said(c: Chain, i: int, group: str | None, *, member: int | None = None, version: int | None = None, **kw) -> dict:
    """What op-i says of itself, with op-``member``'s signature."""
    known = c.m.state.validator_affiliations.get(f"op-{i}", {"version": 0})
    return build_affiliation(NET, operator_id=f"op-{i}", operator_key=c.okeys[i], group=group,
                             version=version or known["version"] + 1,
                             member=None if member is None else (f"op-{member}", c.okeys[member]), **kw)


def say(c: Chain, *args, **kw) -> None:
    c.ok(("declareAffiliation", said(c, *args, **kw)))


def finding(c: Chain, subject: int, group: str | None, *, by: int = 0, version: int | None = None, **kw) -> dict:
    known = c.m.state.validator_affiliations.get(f"op-{subject}", {"findings": 0})
    return build_affiliation_proposal(NET, operator_id=f"op-{by}", operator_key=c.okeys[by], subject=f"op-{subject}",
                                      group=group, version=version or known["findings"] + 1,
                                      evidence_hash=kw.pop("evidence_hash", PROOF), valid_until=c.until(), **kw)


def find(c: Chain, subject: int, group: str | None, *who: int, **kw) -> str:
    payload = finding(c, subject, group, **kw)
    c.ok(("proposeAffiliation", payload))
    pid = proposal_id("proposeAffiliation", payload["body"])
    c.approve(pid, *(who or (0, 1, 2)))
    return pid


def groups(c: Chain) -> dict[str, str | None]:
    return {op: a["group"] for op, a in c.m.state.validator_affiliations.items()}


def declare(fed, op: str, group: str | None, member: str | None = None) -> None:
    reg = fed.registry
    known = reg.state.validator_affiliations.get(op, {"version": 0})
    reg._append("declareAffiliation", build_affiliation(
        reg.network_id, operator_id=op, operator_key=fed.operator_keys[op], group=group, version=known["version"] + 1,
        member=None if member is None else (member, fed.operator_keys[member])))


def join(fed, group: str, *operators: str) -> None:
    """These operators say that they have one owner."""
    for i, op in enumerate(operators):
        declare(fed, op, group, None if i == 0 else operators[0])


def found(w: World, subject: str, group: str | None, *, open_only: bool = False) -> None:
    known = w.registry.state.validator_affiliations.get(subject, {"findings": 0})
    payload = build_affiliation_proposal(w.net, operator_id="val-op-0", operator_key=OKEYS[0], subject=subject,
                                         group=group, version=known["findings"] + 1, evidence_hash=PROOF,
                                         valid_until=w.registry.height + 40)
    if open_only:
        w.registry._append("proposeAffiliation", payload)
    else:
        _pass(w, "proposeAffiliation", payload)


@pytest.fixture(autouse=True)
def right_answers(monkeypatch):
    """Every mock node is right, so a status rests on who the nodes are."""
    monkeypatch.setattr(MockProvider, "_answer", lambda self, task, salt: task.mock.get("correct", ""))


def restored(state):
    meta, chunks = make_snapshot(state, chain_id="c", genesis_hash="g", height=state.height, block_hash=PROOF)
    r = Restorer(meta)
    for i, chunk in enumerate(chunks):
        r.apply(i, chunk)
    return restore_state(r.leaves, meta["scalars"])


@pytest.fixture
def world(monkeypatch):
    return World(monkeypatch)


def operators_of(w: World, wid: str) -> dict[str, str]:
    return {a["role"]: a["operator_id"] for a in w.registry.workflow(wid).current}


# -- check 1: into a group, and not out ----------------------------------------------------------------------------

def test_an_operator_starts_a_group_and_another_joins_it_with_a_members_signature():
    c = Chain()
    say(c, 0, "acme")
    c.refused("declareAffiliation", said(c, 1, "acme"), "is in use")
    say(c, 1, "acme", member=0)
    say(c, 2, "acme", member=1)  # any member lets another in
    assert groups(c) == dict.fromkeys(("op-0", "op-1", "op-2"), "acme")
    assert affiliations.members(c.m.state, "acme") == ["op-0", "op-1", "op-2"]


def test_a_signature_of_a_stranger_or_for_something_else_lets_nobody_in():
    c = Chain()
    say(c, 0, "acme")
    say(c, 3, "other")
    c.refused("declareAffiliation", said(c, 1, "acme", member=2), "op-2 is not in group acme")
    c.refused("declareAffiliation", said(c, 1, "acme", member=3), "op-3 is not in group acme")
    c.refused("declareAffiliation", said(c, 1, "acme", member=1), "op-1 is not in group acme")
    c.refused("declareAffiliation", said(c, 1, "nobody", member=0), "op-0 is not in group nobody")
    good, third, provider = said(c, 1, "acme", member=0), said(c, 2, "acme", member=0), \
        said(c, 1, "acme", member=0, dependencies={"dns": ["x"]})
    for other in (third, provider):  # for another operator, or another declaration of this one
        c.refused("declareAffiliation", {**good, "member_signature": other["member_signature"]}, "invalid member")
    c.refused("declareAffiliation", {**good, "member_signature": c.okeys[2].sign(NET, MEMBER_PURPOSE, good["body"])},
              "invalid member")
    c.refused("declareAffiliation", {**good, "member_signature": c.okeys[0].sign(NET, "declareAffiliation", good["body"])},
              "invalid member")
    c.ok(("declareAffiliation", good))


def test_nobody_leaves_or_changes_a_group_by_its_own_word():
    c = Chain()
    say(c, 0, "acme")
    say(c, 1, "acme", member=0)
    say(c, 2, "other")
    for payload in (said(c, 1, None), said(c, 1, "fresh"), said(c, 1, "other", member=2)):
        c.refused("declareAffiliation", payload, "only a finding of the validators takes it out")
    say(c, 1, "acme", dependencies={"hosting": ["hetzner.com"]})  # it may say more, with no other signature
    assert c.m.state.validator_affiliations["op-1"]["dependencies"] == {"hosting": ["hetzner.com"]}
    c.refused("declareAffiliation", said(c, 1, "acme", member=0), "only when an operator joins")


def test_an_operator_that_said_it_stands_alone_may_still_start_or_join_a_group():
    c = Chain()
    say(c, 0, None)
    say(c, 1, None)
    say(c, 0, "acme")
    say(c, 1, "acme", member=0)
    assert owner_of(c.m.state, "op-1") == owner_of(c.m.state, "op-0") == "group/acme"


def test_a_malformed_declaration_is_refused():
    c = Chain()
    say(c, 0, "acme")
    good = said(c, 1, "acme", member=0)

    def signs(body: dict, *, member: bool = True) -> dict:
        out = {"body": body, "operator_signature": c.okeys[1].sign(NET, "declareAffiliation", body)}
        return {**out, "member_signature": c.okeys[0].sign(NET, MEMBER_PURPOSE, body)} if member else out

    without = {k: v for k, v in good["body"].items() if k != "member"}
    c.refused("declareAffiliation", signs(without), "malformed")
    c.refused("declareAffiliation", signs(good["body"], member=False), "malformed")
    for member in (None, 1, ["op-0"], {}):
        c.refused("declareAffiliation", signs({**good["body"], "member": member}), "is not in group")
    for version in (True, "1", 0, 2, None):
        c.refused("declareAffiliation", signs({**good["body"], "version": version}), "a declaration is version 1")
    for group in ("", "a/b", "a:b", "a\n", 1, "x" * 129):
        c.refused("declareAffiliation", signs({**without, "group": group}, member=False), "group is an identifier")


def test_no_operator_id_reads_as_a_group():
    c = Chain()
    spec = NodeSpec(node_id="n", operator_id="group/acme", role="hypothesis",
                    model=ModelProvenance("m", "fam", "mock"), runtime=RuntimeProvenance("rt", "1"))
    assert not c.m.check("registerNode", build_registration(NET, spec, key("a"), key("b")), keep=False).applied


# -- check 2: findings -----------------------------------------------------------------------------------------------

def test_a_finding_puts_in_moves_and_takes_out_with_more_than_two_thirds():
    c = Chain()
    for group in ("acme", "other", None):
        before = groups(c).get("op-1")
        pid = find(c, 1, group, 0, 1)  # 20 of 40
        assert groups(c).get("op-1") == before
        c.approve(pid, 2)
        assert groups(c)["op-1"] == group
    rec = c.m.state.validator_affiliations["op-1"]
    assert (rec["version"], rec["findings"], rec["evidence_hash"]) == (0, 3, PROOF)


def test_a_finding_is_neither_undone_nor_outrun_by_its_subject():
    c = Chain()
    say(c, 1, None)
    payload = finding(c, 1, "acme")
    c.ok(("proposeAffiliation", payload))
    say(c, 1, None, dependencies={"dns": ["x"]})  # its own versions move on, and the finding still passes
    c.approve(proposal_id("proposeAffiliation", payload["body"]), 0, 1, 2)
    assert groups(c)["op-1"] == "acme"
    c.refused("declareAffiliation", said(c, 1, None), "only a finding")
    say(c, 1, "acme", dependencies={"region": ["de"]})
    rec = c.m.state.validator_affiliations["op-1"]
    assert (rec["dependencies"]["region"], rec["evidence_hash"], rec["version"], rec["findings"]) == (["de"], PROOF, 3, 1)


def test_of_two_findings_about_one_operator_the_first_to_pass_applies():
    c = Chain()
    first, second = finding(c, 1, "a", by=0), finding(c, 1, "b", by=2)
    c.ok(("proposeAffiliation", first), ("proposeAffiliation", second))
    c.approve(proposal_id("proposeAffiliation", second["body"]), 0, 1, 2)
    c.approve(proposal_id("proposeAffiliation", first["body"]), 0, 1, 2)
    assert groups(c)["op-1"] == "b" and not c.m.state.validator_proposals
    c.refused("proposeAffiliation", first, "the next is version 2")


def test_nobody_gets_into_a_group_ahead_of_an_open_finding():
    c = Chain()
    payload = finding(c, 1, "acme")
    c.ok(("proposeAffiliation", payload))
    c.refused("declareAffiliation", said(c, 3, "acme"), "is in use")
    say(c, 3, "elsewhere")
    c.approve(proposal_id("proposeAffiliation", payload["body"]), 0, 1, 2)
    c.refused("declareAffiliation", said(c, 2, "acme"), "is in use")
    say(c, 2, "acme", member=1)


def test_a_malformed_finding_is_refused():
    c = Chain()
    for proof in ("", "sha256:xyz", PROOF.upper(), PROOF + "\n", None, 7):
        c.refused("proposeAffiliation", finding(c, 1, "g", evidence_hash=proof), "evidence_hash")
    for version in (2, True, "1"):
        c.refused("proposeAffiliation", finding(c, 1, "g", version=version), "the next is version 1")
    c.refused("proposeAffiliation", finding(c, 1, "a/b"), "group is an identifier")


def test_without_validators_an_operator_may_declare_and_nobody_can_find(cfg):
    fed = build_federation(cfg, [code_task()])
    join(fed, "acme", "operator-1", "operator-2")
    assert owner_of(fed.registry.state, "operator-2") == "group/acme"
    with pytest.raises(RegistryError, match="names no validator operators"):
        fed.registry._append("proposeAffiliation", build_affiliation_proposal(
            fed.registry.network_id, operator_id="operator-1", operator_key=fed.operator_keys["operator-1"],
            subject="operator-3", group="x", version=1, evidence_hash=PROOF, valid_until=fed.registry.height + 9))


@pytest.fixture(scope="module")
def cfg():
    from test_role_assignment import ROOT, load_config

    return load_config(ROOT / "configs" / "pool-mock.toml")


# -- the validator set (item 3) -------------------------------------------------------------------------------------

def test_the_fewest_validator_operators_are_counted_by_groups():
    c = Chain(5)

    def remove(i: int) -> dict:
        k = c.vkeys[i].public
        return build_removal_proposal(NET, operator_id="op-0", operator_key=c.okeys[0], validator_key=k, action="remove",
                                      last_change=c.m.state.validators[k]["last_change"], valid_until=c.until(),
                                      reason_code="other", evidence_hash=PROOF)

    assert c.m.check("proposeValidatorRemoval", remove(4), keep=False).applied  # four of five are left
    say(c, 0, "acme")
    say(c, 1, "acme", member=0)
    c.refused("proposeValidatorRemoval", remove(4), "only 3 operators would hold power, those of one group")
    assert c.m.check("proposeValidatorRemoval", remove(1), keep=False).applied  # one of the group: none fewer
    say(c, 2, "acme", member=0)
    assert any("3 operators hold power" in f for f in validator_report(c.m.state, c.params, c.height)["flags"])
    k = c.vkeys[0].public  # fewer than the minimum refuses only what makes it fewer still
    less = build_power_proposal(NET, operator_id="op-0", operator_key=c.okeys[0], validator_key=k, power=9,
                                last_change=c.m.state.validators[k]["last_change"], valid_until=c.until())
    assert c.m.check("proposeValidatorPower", less, keep=False).applied
    rows = validator_report(c.m.state, c.params, c.height)["validators"]
    assert Counter(r["evidence"] for r in rows) == {"declared": 3, "undeclared": 2}


def test_nobody_blocks_anothers_power_by_joining_it_uninvited():
    c = Chain(5)
    say(c, 0, "acme")
    c.refused("declareAffiliation", said(c, 1, "acme"), "is in use")
    k = c.vkeys[0].public
    up = build_power_proposal(NET, operator_id="op-0", operator_key=c.okeys[0], validator_key=k, power=12,
                              last_change=c.m.state.validators[k]["last_change"], valid_until=c.until())
    assert c.m.check("proposeValidatorPower", up, keep=False).applied
    say(c, 1, "acme", member=0)
    c.refused("proposeValidatorPower", up, "group acme would hold 22 of 52")


# -- check 3: the draw ----------------------------------------------------------------------------------------------

def _owned(e: dict, group: str) -> dict:
    return {**e, "group": group}


FIVE = [_entry(f"n{i}", f"op-{i}", f"family-{i}") for i in range(1, 6)]
TWO_OF_FIVE = [_owned(e, "g") for e in FIVE[:2]] + FIVE[2:]
OWNER = {"op-1": "g", "op-2": "g"}


def _drawn(result: dict) -> dict[str, str]:
    ops = {a["role"]: a["operator_id"] for a in result["assignments"]}
    return {r: OWNER.get(o, o) for r, o in ops.items()}


@pytest.mark.parametrize("level", ["default", "strict"])
def test_two_of_one_group_never_solve_or_review_against_each_other(level):
    req = _req(independence=level)
    seen, thirds = Counter(), Counter()
    for i in range(150):
        seed, wid = f"sha256:{i}", f"wf-{i}"
        first = selection.draw(TWO_OF_FIVE, seed, wid, req)
        current, gone = first["assignments"], set()
        steps = [first]
        for role in ("derivation", "review"):  # the drawn node gives up, and another takes the role
            gone |= {a["operator_id"] for a in current if a["role"] == role}
            out = selection.replacement(TWO_OF_FIVE, seed, wid, req, current, role, gone)
            if out["outcome"] != "assigned":
                break
            steps.append(out)
            current = out["assignments"]
            assert _drawn(out)[role] not in {OWNER.get(o, o) for o in gone}  # nor the rest of its group
        for out in steps:
            who = _drawn(out)
            assert out["outcome"] == "assigned" and who["hypothesis"] not in (who["derivation"], who["review"])
            if level == "strict":
                assert len(set(who.values())) == 3
            seen[who["hypothesis"]] += 1
        third = selection.corroborator(TWO_OF_FIVE, seed, wid, req, first["assignments"], set())
        if third["assignments"]:
            thirds[_drawn(third)[THIRD]] += 1
            assert _drawn(third)[THIRD] not in _drawn(first).values()
        if "g" not in _drawn(first).values():  # nor if one of the group gave a role up before
            third = selection.corroborator(TWO_OF_FIVE, seed, wid, req, first["assignments"], {"op-1"})
            assert third["outcome"] == "insufficient"
    assert seen["g"] and thirds["g"]


@pytest.mark.parametrize(("policy", "outcome"), [("wait", "insufficient"), ("cancel", "insufficient"),
                                                 ("run_weaker", "assigned_weaker")])
def test_with_one_owner_for_all_nothing_is_reproduced(cfg, policy, outcome):
    tasks = [code_task()]
    fed = build_federation(replace(cfg, selection=replace(cfg.selection, insufficient_policy=policy)), tasks, clock=True)
    join(fed, "acme", *sorted({n.operator_id for n in fed.registry.state.nodes.values()}))
    r = fed.workflow.run(tasks[0])
    wf = fed.registry.workflow(r.workflow_id)
    assert wf.outcome == outcome and r.status != "reproduced"
    if outcome == "assigned_weaker":
        assert {selection.C_DER_OPERATOR, selection.C_REV_OPERATOR} <= set(wf.weakened)
        relation = r.record["independence"]["hypothesis_vs_derivation"]
        assert not relation["established"] and "operators of one group" in relation["reasons"]
        assert any("same_group" in line for line in r.record["limitations"])


def test_the_probe_that_started_it_is_no_longer_reproduced(world):
    """§2 item 1: five solvers and both checkers with one owner. One checker of it can't settle an outcome."""
    w = world
    assert w.fed.workflow.run(w.tasks[1]).status == "reproduced"
    join(w.fed, "acme", *sorted({n.operator_id for n in w.registry.state.nodes.values()}))
    assert w.fed.workflow.run(w.tasks[2]).status != "reproduced"


def test_a_draw_uses_the_groups_at_its_height_and_the_tickets_of_the_frozen_pool(world, monkeypatch):
    w = world
    wid = _registered(w, 1, monkeypatch)
    reg, pool = w.registry, w.registry.workflow(wid).pool
    before = reg.prepare_role_assignment(wid)
    assert "regrouped" not in before
    h, d = (next(a["operator_id"] for a in before["assignments"] if a["role"] == r) for r in selection.ROLES[:2])
    join(w.fed, "acme", h, d)
    after = reg.prepare_role_assignment(wid)
    who = {a["role"]: owner_of(reg.state, a["operator_id"]) for a in after["assignments"]}
    assert who["hypothesis"] == "group/acme" not in (who["derivation"], who["review"])
    assert after["rankings"] == before["rankings"] and after["regrouped"] == {h: "group/acme", d: "group/acme"}
    assert not any("group" in e for e in pool)
    reg.record_role_assignment(after)
    later = _registered(w, 2, monkeypatch)
    assert {e["operator_id"] for e in reg.workflow(later).pool if e.get("group") == "acme"} == {h, d}
    ranks = reg.prepare_role_assignment(later)["rankings"]["hypothesis"]
    assert "group/acme" in ranks and h not in ranks and d not in ranks


def test_a_group_formed_since_the_draw_costs_a_replacement_only_what_it_broke():
    """The two solvers turn out to have one owner; the reviewer still comes from neither of their group."""
    req = _req()
    pool = FIVE + [_entry("n6", "op-6", "family-6")]
    checked = 0
    for i in range(60):
        seed, wid = f"sha256:{i}", f"wf-{i}"
        first = selection.draw(pool, seed, wid, req)
        who = {a["role"]: a["operator_id"] for a in first["assignments"]}
        solvers = {who["hypothesis"], who["derivation"]}
        spare = next(e["operator_id"] for e in pool if e["operator_id"] not in who.values())
        now = [{**e, "owner": "group/g"} if e["operator_id"] in solvers | {spare} else e for e in pool]
        out = selection.replacement(now, seed, wid, req, first["assignments"], "review", {who["review"]})
        assert out["outcome"] == "assigned_weaker" and out["weakened"] == [selection.C_DER_OPERATOR]
        assert out["regrouped"] == dict.fromkeys(sorted(solvers | {spare}), "group/g")
        new = next(a["operator_id"] for a in out["assignments"] if a["role"] == "review")
        assert new not in solvers | {spare, who["review"]}
        checked += 1
    assert checked == 60


def test_a_replacement_on_the_ledger_leaves_out_the_whole_group(world):
    w = world
    who = operators_of(w, w.wid)
    spare = next(op for op in sorted({n.operator_id for n in w.registry.state.nodes.values()}) if op not in who.values())
    join(w.fed, "acme", who["derivation"], spare)
    node, _ = w.role("derivation")
    w.registry.record_withdrawal(w.registry.prepare_withdrawal(build_withdrawal_request(
        network_id=w.net, workflow_id=w.wid, role="derivation", node_id=node, reason="no_answer", signer_kind="node",
        signer_id=node, key=w.fed.nodes[node].key)))
    wf = w.registry.workflow(w.wid)
    assert wf.withdrawn_operators == {who["derivation"]}  # the group isn't charged for it
    assert set(w.registry.state.withdrawals_by_operator) == {who["derivation"]}
    assert spare not in operators_of(w, w.wid).values() and "derivation" in operators_of(w, w.wid)
    assert wf.withdrawals[-1]["outcome"] == "assigned"


# -- check 4: one ticket for each owner -----------------------------------------------------------------------------

def test_a_group_of_many_is_drawn_as_often_as_one_operator():
    pool = [_owned(_entry(f"b{i}", f"op-b{i}", "alpha"), "big") for i in range(10)] + \
        [_entry(f"s{i}", f"op-s{i}", f"f{i}") for i in range(3)]
    counts, members = Counter(), Counter()
    for i in range(400):
        op = selection.draw(pool, "sha256:s", f"wf-{i}", _req(mode="random"))["assignments"][0]["operator_id"]
        counts[op.startswith("op-b")] += 1
        members[op] += 1
    assert 60 <= counts[True] <= 140  # about a quarter, not 10 of 13
    assert all(members[f"op-b{i}"] for i in range(10))  # and within the group by the rank of its nodes


def test_a_draw_says_why_two_of_one_group_are_not_independent():
    for i in range(10):
        out = selection.draw([_owned(e, "g") for e in FIVE], f"sha256:{i}", "wf", _req(mode="random"))
        assert out["outcome"] == "assigned" and "operators of one group" in out["notes"][0]


def test_two_nodes_of_one_operator_are_recorded_as_that_and_nothing_more():
    a, b = (SimpleNamespace(node_id=n, operator_id="op", model={"model_id": n}, runtime_provenance_id=n, infrastructure=[])
            for n in "ab")
    pair = diversity.pair_relationships(a, b, same_group=True)
    assert pair["same_operator"] and "same_group" not in pair


def test_an_assignment_that_was_weaker_already_is_replaced_as_before():
    """Without groups nothing changes, also where the two solvers had one operator all along."""
    pool = [_entry("n0", "op-1", "family-0"), *FIVE]
    current = [{"role": r, "node_id": n, "operator_id": o}
               for r, n, o in (("hypothesis", "n0", "op-1"), ("derivation", "n1", "op-1"), ("review", "n2", "op-2"))]
    for i in range(40):
        out = selection.replacement([*pool, _entry("n6", "op-1", "family-6")], f"sha256:{i}", "wf", _req(), current,
                                    "review", {"op-2"})
        new = next(a["operator_id"] for a in out["assignments"] if a["role"] == "review")
        expected = [selection.C_DER_OPERATOR] + ([selection.C_REV_OPERATOR] if new == "op-1" else [])
        assert out["weakened"] == expected and "regrouped" not in out
        ranks = selection.rankings(pool, f"sha256:{i}", "wf")["review"]
        assert new == next(op for op in ranks if op != "op-2")  # simply the next in the ranking


def test_a_pool_without_groups_draws_as_before_and_its_result_names_none():
    out = selection.draw(FIVE, "sha256:s", "wf", _req())
    assert set(out["rankings"]["review"]) == {f"op-{i}" for i in range(1, 6)} and "regrouped" not in out


def test_the_fewest_operators_to_draw_from_are_counted_by_groups():
    three = FIVE[:3]
    owned = [_owned(e, "g") for e in three[:2]] + three[2:]
    assert selection.contributor_pool_met(three, CONTRIBUTORS)
    assert not selection.contributor_pool_met(owned, CONTRIBUTORS)
    for pool, unmet in ((three, False), (owned, True)):
        out = selection.draw(pool, "sha256:s", "wf", PAIRED)
        assert (selection.C_CONTRIBUTOR_POOL in out["weakened"]) == unmet
    # The liveness gate lets nodes back in until three owners are left, and none of one that is there already.
    silent = {"assigned": 30, "no_answer": 20}
    pool = [_owned(FIVE[0], "g"), {**_owned(FIVE[1], "g"), "liveness_records": silent}, FIVE[2],
            {**FIVE[3], "liveness_records": {**silent, "no_answer": 25}}]
    live, out, back = selection.live_pool(pool, _req())
    assert back == ["n4"] and out == ["n2"] and len(live) == 3


def test_a_weak_solver_is_let_back_in_only_if_its_owner_is_not_there_yet():
    weak = {"math": {"won": 0, "lost": 30}}
    pool = [_owned(FIVE[0], "g"), {**_owned(FIVE[1], "g"), "pairing_records": weak}, FIVE[2],
            {**FIVE[3], "pairing_records": weak}]
    assert all(selection.paired_excluded(e, PAIRED) for e in (pool[1], pool[3]))
    assert selection.paired_eligible(pool, PAIRED)[1] == ["n4"]
    pool[1] = _owned(FIVE[1], "g")  # three operators may solve, and two owners: one more is needed
    assert selection.paired_eligible(pool, PAIRED)[1] == ["n4"]


# -- check 5: checkers ----------------------------------------------------------------------------------------------

def test_a_checker_of_a_solvers_group_is_refused_and_two_of_one_group_count_as_one(cfg):
    flow = Checked(cfg, code_task(), attest=False, checker_operators=OPEN).contribute().reveal()
    fed, reg = flow.fed, flow.reg
    (c1, k1), (c2, k2) = flow.checkers
    o1, o2 = (reg.state.checkers[c]["operator_id"] for c in (c1, c2))
    solver = flow.wf.holder("derivation")["operator_id"]
    okey = KeyPair.generate()
    k3 = flow.add_checker("checker-3", "op-3", okey)
    fed.operator_keys["op-3"] = okey
    join(fed, "acme", solver, "op-3")
    with pytest.raises(RegistryError, match="or one of its group, holds a solving role"):
        flow.attest("checker-3", k3)
    join(fed, "pair", o1, o2)
    flow.attest(c1, k1)
    flow.attest(c2, k2)
    assert flow.cr["outcomes_settled_at"] is None and len(flow.cr["attestations"]) == 2
    flow.attest("checker-4", flow.add_checker("checker-4", "op-4"))
    assert flow.cr["outcomes"]["hypothesis"]["attestations"] == 2  # owners


def test_an_attestation_counts_for_nothing_once_its_checker_is_of_a_solvers_group(cfg):
    flow = Checked(cfg, code_task(), attest=False, checker_operators=OPEN).contribute().reveal()
    (c1, k1), (c2, k2) = flow.checkers
    flow.attest(c1, k1)
    join(flow.fed, "acme", flow.wf.holder("hypothesis")["operator_id"], flow.reg.state.checkers[c1]["operator_id"])
    flow.attest(c2, k2)
    assert flow.cr["outcomes_settled_at"] is None
    flow.attest("checker-3", flow.add_checker("checker-3", "op-3"))
    assert flow.cr["outcomes"]["hypothesis"]["attestations"] == 2
    flow.submit()


# -- check 6: copies and gateways -----------------------------------------------------------------------------------

@pytest.fixture
def make(monkeypatch):
    made = []

    def build(n: int = 3, copies: int = 2, **kw) -> Net:
        w = Net(monkeypatch, n, limits=dict.fromkeys(LIMITED_ACTIONS, 8), copies=copies, **kw)
        for g in w.ids:
            w.fed.operator_keys[f"operator-of-{g}"] = keys_of(g)[0]
        made.append(w)
        return w

    yield build
    for w in made:
        w.close()


def test_two_receipts_of_one_group_are_not_two_copies(make):
    w = make()
    cp = signed(w)
    a, b = sorted(cp["storage"]["receipts"])
    other = next(g for g in w.ids if g not in (a, b))
    join(w.fed, "acme", f"operator-of-{a}", f"operator-of-{b}")
    refused(w, cp, "of one operator, or of one group")
    w.registry.record_checkpoint(again(w, cp, receipts={a: cp["storage"]["receipts"][a], other: receipt(w, cp, other)}))


def test_as_many_copies_are_needed_as_there_are_owners(make):
    w = make(copies=3)
    grant = w.registry.workflow(w.wid).grants[w.role("hypothesis")[1]]
    assert copies_needed(w.registry.state, grant) == 3
    join(w.fed, "acme", "operator-of-gw-0", "operator-of-gw-1")
    assert copies_needed(w.registry.state, grant) == 2
    declare(w.fed, "operator-of-gw-2", "acme", "operator-of-gw-0")
    assert copies_needed(w.registry.state, grant) == 1
    w.registry.record_checkpoint(signed(w))


def test_an_author_asks_gateways_of_as_many_owners(make):
    w = make(n=4)
    join(w.fed, "acme", "operator-of-gw-0", "operator-of-gw-1", "operator-of-gw-2")
    for role in ("hypothesis", "derivation", "review"):
        cp = signed(w, role)
        assert "gw-3" in cp["storage"]["receipts"] and len(cp["storage"]["receipts"]) == 2
        w.registry.record_checkpoint(cp)


@pytest.mark.parametrize("left", [True, False])
def test_an_author_whose_gateways_turn_out_to_have_one_owner_stores_again(make, left):
    """§4: with a gateway of another owner if there is one, else with fewer receipts."""
    w = make(n=3 if left else 2)
    cp = signed(w)
    node = w.fed.nodes[cp["participants"][0]["node_id"]]
    content = next(s.get(cp["artifact"]["content_hash"]) for g, s in zip(w.ids, w.stores)
                   if g in cp["storage"]["receipts"])
    assert node.store_again(cp, content) is None
    a, b = sorted(cp["storage"]["receipts"])
    join(w.fed, "acme", f"operator-of-{a}", f"operator-of-{b}")
    new = node.store_again(cp, content)
    assert set(new["storage"]["receipts"]) == {a} | (set(w.ids) - {a, b})
    w.registry.record_checkpoint(new)


def test_a_policy_asks_for_no_more_copies_than_owners_and_lists_no_gateway_whose_group_runs_nodes():
    c = Rules()
    assert c.pass_policy(c.policy(1, "g1", "g2", new=("g1", "g2"), copies=2))
    say_as(c, "operator-of-g1", keys_of("g1")[0], "acme")
    say_as(c, "operator-of-g2", keys_of("g2")[0], "acme", ("operator-of-g1", keys_of("g1")[0]))
    c.refused("proposeGatewayPolicy", c.policy(2, "g1", "g2", copies=2), "copies is from 1")
    three = c.policy(2, "g1", "g2", "g3", new=("g3",), copies=2)
    c.ok(("proposeGatewayPolicy", three))
    # Before it passes, the owner of g1 and g2 turns out to run a node: the policy is dropped, and so is any other
    # that lists them.
    runner = c.new_operator("runner")
    say_as(c, "runner", runner, "acme", ("operator-of-g1", keys_of("g1")[0]))
    c.approve(proposal_id("proposeGatewayPolicy", three["body"]), 0, 1, 2)
    assert max(c.m.state.gateway_policies) == 1
    c.refused("proposeGatewayPolicy", c.policy(2, "g1", "g3", new=("g3",)), "runner runs node node-1")
    assert c.pass_policy(c.policy(2, "g3", new=("g3",), stop=["g1", "g2"]))


def test_a_new_gateway_of_a_group_that_runs_nodes_is_refused():
    c = Rules()
    runner = c.new_operator("runner")
    say_as(c, "runner", runner, "acme")
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id="op-1", operator_key=c.okeys[1], group="acme", version=1,
                                                  member=("runner", runner))))
    mine = entry("g1", operator_id="op-1", operator_public_key=c.okeys[1].public)
    c.refused("proposeGatewayPolicy", c.policy(1, gateways=[mine], new=("g1",)), "runner runs node node-1")


def say_as(c: Chain, op: str, okey: KeyPair, group: str, member: tuple[str, KeyPair] | None = None) -> None:
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id=op, operator_key=okey, group=group, version=1,
                                                  member=member)))


# -- check 7: when it is fixed --------------------------------------------------------------------------------------

@pytest.mark.parametrize("by", ["word", "finding"])
def test_a_group_known_after_the_last_role_closed_changes_no_status_and_one_before_does(world, by):
    w = world
    for before in (False, True):
        flow = Checked(w.cfg, w.tasks[1 + before], fed=w.fed)
        solvers = [flow.wf.holder(r)["operator_id"] for r in selection.ROLES[:2]]
        group = f"owner-{before}"

        def tell(solvers=solvers, group=group):
            if by == "word":
                join(w.fed, group, *solvers)
            else:
                for op in solvers:
                    found(w, op, group)
        if before:
            for op in solvers:  # what the first round found or said
                if owner_of(w.registry.state, op) != op:
                    found(w, op, None)
            tell()
        flow.contribute()
        fixed = copy.deepcopy(flow.wf.independence)
        if not before:
            tell()
        flow.reveal().submit()
        record = flow.wf.syntheses[0]["record"]
        assert flow.wf.independence == fixed and owner_of(w.registry.state, solvers[0]) == f"group/{group}"
        assert record["status"] == ("supported" if before else "reproduced")
        relation = record["independence"]["hypothesis_vs_derivation"]
        assert relation["reasons"] == (["operators of one group"] if before else [])
        assert ("same_group" in json.dumps(record["diversity"])) == before


def test_an_update_of_a_model_after_the_last_role_closed_changes_no_status(world):
    w = world
    flow = Checked(w.cfg, w.tasks[1], fed=w.fed).contribute()
    before = copy.deepcopy(w.registry.independence_of(flow.wf))
    first, second = (w.fed.nodes[flow.wf.holder(r)["node_id"]].spec for r in selection.ROLES[:2])
    rec = w.registry.node(second.node_id)
    w.registry.update_provenance(build_provenance_update(
        w.net, replace(second, model=first.model), w.fed.operator_keys[rec.operator_id], rec))
    assert w.registry.node(second.node_id).model["family"] == w.registry.node(first.node_id).model["family"]
    flow.reveal().submit()
    assert w.registry.independence_of(flow.wf) == before
    assert flow.wf.syntheses[0]["record"]["status"] == "reproduced"


def _third_run(nocheck):  # noqa: F811
    fed = federation(nocheck[:1], right)
    flow = Flow(fed, nocheck[0])
    assert flow.wf.independence["solvers"]["established"] and "third" not in flow.wf.independence
    return fed, flow


@pytest.mark.parametrize("when", ["never", "before", "after"])
def test_a_third_solver_found_to_have_a_solvers_owner_counts_for_nothing(nocheck, when):  # noqa: F811
    fed, flow = _third_run(nocheck)
    flow.draw()
    pair = (flow.wf.holder("derivation")["operator_id"], flow.wf.holder(THIRD)["operator_id"])
    third = flow.third(right(0, nocheck[0]))
    if when == "before":
        join(fed, "acme", *pair)
    flow.reg.record_checkpoint(third.checkpoint)
    if when == "after":
        join(fed, "acme", *pair)
    flow.reg.submit_synthesis(flow.synthesis(third))
    record = flow.wf.syntheses[0]["record"]
    derivation = flow.wf.holder("derivation")["node_id"]
    assert record["status"] == "agreed" and record["corroboration"]["agrees"]
    assert len(record["diversity"]["pairs"]) == 3  # of the three roles, as before
    assert record["acceptance"]["accepted"] == (when != "before")
    assert record["corroboration"].get("not_independent") == (
        [f"{derivation}: operators of one group"] if when == "before" else None)
    assert flow.wf.claim["outcome"] == "proved"  # the requester claimed no more than that the answers agree


def test_solvers_found_to_have_one_owner_before_the_third_answers_are_not_agreed(nocheck):  # noqa: F811
    fed, flow = _third_run(nocheck)
    flow.draw()
    third = flow.third(right(0, nocheck[0]))
    join(fed, "acme", *(flow.wf.holder(r)["operator_id"] for r in selection.ROLES[:2]))
    flow.reg.record_checkpoint(third.checkpoint)
    flow.reg.submit_synthesis(flow.synthesis(third))
    record = flow.wf.syntheses[0]["record"]
    assert record["status"] == "inconclusive" and not record["acceptance"]["accepted"]
    assert flow.wf.claim["outcome"] == "proved"


def test_no_third_solver_is_drawn_of_a_solvers_group_and_what_is_said_after_the_close_stops_no_draw(nocheck):  # noqa: F811
    fed, flow = _third_run(nocheck)
    who = [flow.wf.holder(r)["operator_id"] for r in selection.ROLES]
    free = sorted({n.operator_id for n in fed.registry.state.nodes.values()} - set(who))
    join(fed, "acme", who[0], who[1], free[0])  # the solvers' independence was fixed before
    flow.draw()
    assert flow.wf.holder(THIRD)["operator_id"] == free[1]
    assert flow.wf.corroboration["regrouped"] == dict.fromkeys(sorted((who[0], who[1], free[0])), "group/acme")


# -- check 8: how good the evidence is ------------------------------------------------------------------------------

@pytest.mark.parametrize("level", ["undeclared", "half", "solvers", "declared", "attested", "challenged"])
def test_each_result_says_what_its_independence_rests_on(world, level):
    w = world
    solvers = sorted({n.operator_id for n in w.registry.state.nodes.values()})
    if level in ("declared", "challenged"):
        for op in solvers:
            declare(w.fed, op, None)
    if level in ("attested", "challenged"):
        for op in solvers:
            found(w, op, None)
    flow = Checked(w.cfg, w.tasks[1], fed=w.fed)
    if level == "half":
        declare(w.fed, flow.wf.holder("hypothesis")["operator_id"], None)
    if level == "solvers":  # the reviewer has said nothing, and the two it is about have
        for role in selection.ROLES[:2]:
            declare(w.fed, flow.wf.holder(role)["operator_id"], None)
    if level == "challenged":
        found(w, flow.wf.holder("derivation")["operator_id"], "acme", open_only=True)
    flow.contribute()
    expected = {"half": "undeclared", "solvers": "declared"}.get(level, level)
    if level == "challenged":  # what was open when the last role closed, decided since
        w.registry.advance(41)
        assert not w.registry.state.validator_proposals
    flow.reveal().submit()
    record = flow.wf.syntheses[0]["record"]
    assert record["independence"]["hypothesis_vs_derivation"]["evidence_level"] == expected
    assert record["status"] == "reproduced"  # a level changes no status
    said_so = {"undeclared": "not even declared", "declared": "declared, not attested",
               "attested": "attested by the validators", "challenged": "challenged"}[expected]
    assert any(f"operator independence that is {said_so}" in line for line in record["limitations"])
    if level not in ("half", "solvers", "challenged"):
        assert flow.wf.assignment["independence_evidence"] == level


def test_the_first_level_that_applies_is_the_one_given():
    c = Chain()
    state = c.m.state

    def level(*who: int) -> str:
        return evidence_level(state, [f"op-{i}" for i in who])

    assert level(0, 1) == level() == "undeclared"
    say(c, 0, None)
    assert level(0) == "declared" and level(0, 1) == "undeclared"
    find(c, 1, "acme")
    assert level(1) == "attested" and level(0, 1) == "declared"  # known of both, by one's own word
    find(c, 0, None)
    assert level(0, 1) == "attested"
    c.ok(("proposeAffiliation", finding(c, 0, "acme", by=3)))
    assert level(0, 1) == level(0) == "challenged" and level(1) == "attested"
    say(c, 0, "own")  # it gives up what was found for a group of its own: its word again
    c.block()
    while state.validator_proposals:
        c.block()
    assert level(0) == "declared" and state.validator_affiliations["op-0"]["findings"] == 1


# -- the genesis may ask for declarations (§8 item 3) ----------------------------------------------------------------

def test_where_the_genesis_asks_nothing_is_reproduced_between_operators_that_said_nothing(monkeypatch):
    w = World(monkeypatch, params=ConsensusParams(declared_operators=True))
    solvers = sorted({n.operator_id for n in w.registry.state.nodes.values()})
    r = w.fed.workflow.run(w.tasks[1])
    assert r.status == "supported"
    why = r.record["independence"]["hypothesis_vs_derivation"]["reasons"]
    assert len(why) == 1 and why[0].startswith("nothing declared about the owner of: operator-")
    # The draw then looks for a pair that has said something, or of whom something was found.
    declare(w.fed, solvers[0], None)
    found(w, solvers[1], None)
    drawn = Counter()
    for i in range(12):
        wid = w.fed.workflow._workflow_id(w.tasks[2])
        w.fed.workflow._assign(w.tasks[2], wid)
        who = operators_of(w, wid)
        drawn[{who["hypothesis"], who["derivation"]} == set(solvers[:2])] += 1
    assert drawn == {True: 12}
    assert w.fed.workflow.run(w.tasks[2]).status == "reproduced"


def test_the_parameter_is_true_or_false():
    check_params(ConsensusParams(declared_operators=True), 4)
    for value in (1, 0, "true", None):
        with pytest.raises(GenesisError, match="declared_operators"):
            check_params(ConsensusParams(declared_operators=value), 4)


# -- check 10: the state --------------------------------------------------------------------------------------------

def test_a_restored_state_has_the_same_groups_and_what_was_fixed(world):
    w = world
    who = operators_of(w, w.wid)
    join(w.fed, "acme", who["hypothesis"], who["review"])
    found(w, who["derivation"], "other")
    for role in selection.ROLES:
        w.contribute(role)
    machine = w.registry.machine
    assert machine.state.workflows[w.wid].independence["solvers"]["evidence_level"] == "declared"
    assert_same_state(restored(machine.state), machine.state)


def test_a_state_that_never_used_it_keeps_its_form():
    c = Chain()
    c.new_operator("solver")
    assert not any("affiliation" in path or "independence" in str(value) for path, _, value in c.m.state.leaves())
    say(c, 0, "acme")
    find(c, 1, "acme")
    other = Chain()
    other.m.restore(restored(c.m.state))
    assert StateHasher.full(other.m, "h") == StateHasher.full(c.m, "h")


def test_a_run_with_groups_replays_to_the_same_state(world):
    w = world
    join(w.fed, "acme", *sorted({n.operator_id for n in w.registry.state.nodes.values()})[:2])
    found(w, "operator-3", None)
    w.fed.workflow.run(w.tasks[1])
    replica = Follower(w.chain, w.genesis)
    replica.follow()
    assert replica.app.info() == w.chain.app.info()  # the height and the app hash
    assert_same_state(replica.app.machine.state, w.registry.machine.state)


def test_a_network_run_with_groups_stores_and_reviews(make):
    """Through gateways: three groups of solvers, and copies with two owners."""
    w = make(n=3)
    connect(w.fed, w.network())
    join(w.fed, "acme", "operator-of-gw-0", "operator-of-gw-1")
    ops = sorted({n.operator_id for n in w.registry.state.nodes.values()})
    join(w.fed, "solvers", *ops[:2])
    r = w.fed.workflow.run(w.tasks[1])
    assert r.status in ("reproduced", "supported")
    for cp_id in w.registry.workflow(r.workflow_id).checkpoint_ids:
        gateways = w.registry.state.checkpoints[cp_id]["storage"]["receipts"]
        assert "gw-2" in gateways and len(gateways) == 2

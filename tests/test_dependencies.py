"""What operators depend on, and what fails with it (ADR 0014 §3.2, §6 checks 11 to 15). Check 16 is in
``test_cometbft_dependencies``."""

from __future__ import annotations

import json
import sys
from itertools import combinations
from types import SimpleNamespace

import pytest
from test_affiliations import PROOF, find, finding, found, groups, said, say
from test_containment import contain, stop
from test_gateway import OKEYS, World
from test_incident_faults import _pass
from test_ledger_gateways import keys_of
from test_storage import make, signed  # noqa: F401  (a fixture)
from test_validators import NET, Chain, key

from dgi import affiliations, cli, selection
from dgi.affiliations import KINDS, dependencies_of
from dgi.canonical import content_hash
from dgi.consensus import ConsensusParams
from dgi.dependency_report import _Changes, _Network, dependencies
from dgi.gateway import GatewayRefused
from dgi.gateway.client import _apart
from dgi.keys import KeyPair
from dgi.nodes import build_exit_node
from dgi.selection import SelectionConfig
from dgi.validators import (
    build_affiliation,
    build_affiliation_proposal,
    build_approval,
    build_exit,
    build_power_proposal,
    proposal_id,
    validator_report,
)

ALL_NONE = {kind: [] for kind in KINDS}


@pytest.fixture
def world(monkeypatch):
    return World(monkeypatch)


def depends(w: World, op: str, group: str | None = None, member: str | None = None, **said) -> None:
    """The operator says what it depends on, by kind."""
    def keys(o: str) -> KeyPair:
        if o.startswith("operator-of-"):
            return keys_of(o.removeprefix("operator-of-"))[0]
        return OKEYS[int(o[-1])] if o.startswith("val-op-") else w.fed.operator_keys[o]

    version = w.registry.state.validator_affiliations.get(op, {"version": 0})["version"] + 1
    w.registry._append("declareAffiliation", build_affiliation(
        w.net, operator_id=op, operator_key=keys(op), group=group, version=version, dependencies=said,
        member=None if member is None else (member, keys(member))))


def find_dependencies(w: World, subject: str, *, open_only: bool = False, until: int = 40, **what) -> None:
    known = w.registry.state.validator_affiliations.get(subject, {"findings": 0})
    payload = build_affiliation_proposal(
        w.net, operator_id="val-op-1", operator_key=OKEYS[1], subject=subject, dependencies=what,
        version=known["findings"] + 1, evidence_hash=PROOF, valid_until=w.registry.height + until)
    if open_only:
        w.registry._append("proposeAffiliation", payload)
    else:
        _pass(w, "proposeAffiliation", payload)


def report(w: World, since: int | None = None) -> dict:
    return dependencies(w.genesis, w.chain.app.store.records(), since)


def row(r: dict, kind: str, name: str | None) -> dict:
    return next(x for x in r["kinds"][kind]["names"] if x["name"] == name)


def pid(payload: dict) -> str:
    return proposal_id("proposeAffiliation", payload["body"])


def everyone(w: World) -> list[str]:
    return sorted(report(w)["operators"])


# -- item 7: what is declared, and what is found ------------------------------------------------------------------

def test_an_operator_says_what_it_depends_on_and_the_validators_correct_it():
    c = Chain()
    say(c, 1, None, dependencies={"hosting": ["hetzner"], "dns": [], "region": ["de", "fi"]})
    assert dependencies_of(c.m.state, "op-1") == {"hosting": ["hetzner"], "dns": [], "region": ["de", "fi"]}
    assert dependencies_of(c.m.state, "op-2") == {}
    fix = {"hosting": ["hetzner.com"], "keys": ["aws.amazon.com"]}
    payload = finding(c, 1, None, dependencies=fix)
    c.ok(("proposeAffiliation", payload))
    c.approve(pid(payload), 0, 1)  # 20 of 40
    assert dependencies_of(c.m.state, "op-1")["hosting"] == ["hetzner"]
    c.approve(pid(payload), 2)
    corrected = {"hosting": ["hetzner.com"], "dns": [], "region": ["de", "fi"], "keys": ["aws.amazon.com"]}
    assert dependencies_of(c.m.state, "op-1") == corrected
    say(c, 1, None, dependencies={"hosting": ["other.com"], "dns": ["x.org"]})  # its word undoes no finding
    assert dependencies_of(c.m.state, "op-1") == {"hosting": ["hetzner.com"], "dns": ["x.org"], "keys": ["aws.amazon.com"]}
    payload = finding(c, 1, None, dependencies={})
    c.ok(("proposeAffiliation", payload))
    c.approve(pid(payload), 0, 1, 2)
    assert dependencies_of(c.m.state, "op-1") == {"hosting": ["other.com"], "dns": ["x.org"]}


def test_a_finding_about_dependencies_says_nothing_about_the_owner():
    c = Chain()
    c.ok(("proposeAffiliation", finding(c, 1, None, dependencies={"dns": ["x.org"]})))
    assert not affiliations.challenged(c.m.state, "op-1")
    find(c, 2, None, dependencies={"dns": ["x.org"]}, by=1)
    assert affiliations.silent(c.m.state, "op-2") and affiliations.evidence_level(c.m.state, ["op-2"]) == "undeclared"
    find(c, 2, "acme", by=2)
    assert not affiliations.silent(c.m.state, "op-2") and affiliations.evidence_level(c.m.state, ["op-2"]) == "attested"
    find(c, 2, None, dependencies={"dns": ["y.org"]}, by=2)  # and undoes none about it
    assert affiliations.evidence_level(c.m.state, ["op-2"]) == "attested" and groups(c)["op-2"] == "acme"
    assert dependencies_of(c.m.state, "op-2") == {"dns": ["y.org"]}
    say(c, 3, "own")  # an open finding about dependencies reserves no group's name


@pytest.mark.parametrize("bad", [
    None, [], "x", {"host": ["x"]}, {"hosting": "x.com"}, {"hosting": None}, {"hosting": ["Hetzner.com"]},
    {"hosting": ["x.com", "x.com"]}, {"hosting": ["b.com", "a.com"]}, {"hosting": [""]}, {"hosting": ["x."]},
    {"hosting": ["-x"]}, {"hosting": ["a b"]}, {"hosting": ["x\n"]}, {"hosting": [1]}, {"hosting": ["a" * 101]},
    {"hosting": [["x"]]}, {"hosting": [f"n{i:02}" for i in range(17)]}, {1: ["x"]}])
def test_malformed_dependencies_are_refused(bad):
    c = Chain()
    assert affiliations.dependencies_error(bad)
    if bad == {1: ["x"]}:
        return  # no JSON says this
    good = said(c, 1, None)
    body = {**good["body"], "dependencies": bad}
    c.refused("declareAffiliation", {"body": body, "operator_signature": c.okeys[1].sign(NET, "declareAffiliation", body)},
              "§3.2 item 7")
    body = {**finding(c, 1, None, dependencies={})["body"], "dependencies": bad}
    c.refused("proposeAffiliation", {"body": body, "operator_signature": c.okeys[0].sign(NET, "proposeAffiliation", body)},
              "§3.2 item 7")


def test_the_longest_and_the_most_names_are_taken():
    c = Chain()
    say(c, 1, None, dependencies={"hosting": ["a" * 100, *(f"n{i:02}" for i in range(15))], "dns": ["1"]})


def test_a_finding_is_about_one_thing():
    c = Chain()
    body = {**finding(c, 1, "acme")["body"], "dependencies": {}}
    c.refused("proposeAffiliation", {"body": body, "operator_signature": c.okeys[0].sign(NET, "proposeAffiliation", body)},
              "malformed")
    with pytest.raises(ValueError, match="or about"):
        finding(c, 1, "acme", dependencies={})


def test_the_validators_report_uses_the_same_names_and_shows_the_undisclosed_share():
    c = Chain()
    say(c, 0, None, dependencies={"hosting": ["a.com", "b.com"], "region": ["de"]})
    say(c, 1, None, dependencies={"hosting": ["b.com"], "region": ["de"], "software": []})
    r = validator_report(c.m.state, c.params, c.height)
    assert {n: s["power"] for n, s in r["shares"]["hosting"].items()} == {"a.com": 10, "b.com": 20}
    assert r["undisclosed"]["hosting"] == {"power": 20, "permille": 500}
    assert r["undisclosed"]["software"]["power"] == 30 and r["undisclosed"]["dns"]["power"] == 40
    assert any(f.startswith("hosting b.com holds 20 of 40") for f in r["flags"])
    assert not any("region" in f or "a.com" in f for f in r["flags"])


# -- check 11: four validators, one host -----------------------------------------------------------------------------

def test_one_host_in_three_spellings_and_a_silence_are_flagged_as_a_possible_failure_of_all(world):
    w = world
    for i, name in enumerate(("hetzner.com", "hetzner", "hetzner-online")):
        depends(w, f"val-op-{i}", hosting=[name])
    r = report(w)
    one = row(r, "hosting", "hetzner")
    assert one["disclosed"]["blocks"] is False and one["disclosed"]["power_left"] == 30
    assert one["worst"]["blocks"] is True and one["worst"]["power_left"] == 20
    assert any(f.startswith("if hosting hetzner fails and the") and "undisclosed" in f and "blocks (20 of 40" in f
               for f in r["flags"])
    for i in (1, 2):
        find_dependencies(w, f"val-op-{i}", hosting=["hetzner.com"])
    r = report(w)
    one = row(r, "hosting", "hetzner.com")
    assert (one["disclosed"]["blocks"], one["disclosed"]["power_left"]) == (True, 10)
    assert (one["worst"]["blocks"], one["worst"]["power_left"]) == (True, 0)
    assert "if hosting hetzner.com fails, it stops: blocks (10 of 40 power left)" in r["flags"]
    assert any("undisclosed" in f and "it also stops: blocks (0 of 40 power left)" in f for f in r["flags"])


def test_where_nobody_says_anything_all_may_depend_on_one(world):
    r = report(world)
    assert set(r["kinds"]) == set(KINDS)
    for table in r["kinds"].values():
        assert [x["name"] for x in table["names"]] == [None] and table["undisclosed"] == sorted(r["operators"])
        only = table["names"][0]
        assert only["disclosed"]["operators"] == [] and not only["disclosed"]["blocks"]
        assert only["worst"]["blocks"] and only["worst"]["power_left"] == 0 and only["worst"]["no_draw"]
    assert len(r["flags"]) == len(KINDS) and all("depend on one name and it fails" in f for f in r["flags"])


# -- check 13: silence is not "none" ----------------------------------------------------------------------------------

def test_an_undisclosed_kind_is_never_counted_as_none(world):
    w = world
    for op in everyone(w):
        depends(w, op, **ALL_NONE)
    r = report(w)
    assert r["flags"] == [] and all(t == {"undisclosed": [], "names": []} for t in r["kinds"].values())
    for op in ("val-op-0", "val-op-1"):
        depends(w, op, **{k: v for k, v in ALL_NONE.items() if k != "dns"})
    r = report(w)
    assert r["kinds"]["dns"]["undisclosed"] == ["val-op-0", "val-op-1"] and r["operators"]["val-op-0"]["dependencies"].keys() \
        == set(KINDS) - {"dns"}
    assert row(r, "dns", None)["worst"]["blocks"] and len(r["flags"]) == 1 and "dns is undisclosed" in r["flags"][0]
    depends(w, "val-op-1", **ALL_NONE)  # one of four may fail
    assert report(w)["flags"] == []


def test_blocks_need_more_than_two_thirds(world):
    """Of 40, losing 10 is borne and losing 20 is not; and of three equal validators, losing one is not."""
    w = world
    for op in everyone(w):
        depends(w, op, **ALL_NONE)
    depends(w, "val-op-0", **{**ALL_NONE, "dns": ["a.com"], "network": ["as1", "as2"]})
    depends(w, "val-op-1", **{**ALL_NONE, "network": ["as2"]})
    r = report(w)
    assert not row(r, "dns", "a.com")["disclosed"]["blocks"] and not row(r, "network", "as1")["disclosed"]["blocks"]
    assert row(r, "network", "as2")["disclosed"]["blocks"]
    assert r["flags"] == ["if network as2 fails, it stops: blocks (20 of 40 power left)"]
    v = w.registry.state.validators
    mine = next(k for k, rec in v.items() if rec["operator_id"] == "val-op-3")
    w.registry._append("exitValidator", build_exit(w.net, operator_id="val-op-3", operator_key=OKEYS[3], validator_key=mine,
                                                   last_change=v[mine]["last_change"]))
    w.blocks(3)
    r = report(w)
    assert r["total_power"] == 30 and "val-op-3" not in r["operators"]
    assert row(r, "dns", "a.com")["disclosed"]["blocks"] and row(r, "dns", "a.com")["disclosed"]["power_left"] == 20


# -- check 12: the report against what really happens -----------------------------------------------------------------

AT = {"one.com": ("val-op-0", "operator-of-gw-0", "operator-1"),
      "two.com": ("val-op-1", "val-op-2", "operator-of-gw-1", "operator-of-gw-2", "operator-2", "operator-3"),
      "three.com": ("val-op-3", "operator-of-gw-3", "operator-4", "operator-5")}


@pytest.mark.parametrize("where", [*AT, "one.com three.com"])
def test_the_answers_are_what_happens_when_everything_at_a_provider_is_stopped(make, where):  # noqa: F811
    """Blocks are checked in ``test_cometbft_dependencies``: here one process orders them."""
    w = make(n=4)
    for name, ops in AT.items():
        for op in ops:
            both = ["both.com"] if name in where and " " in where else []
            depends(w, op, **{**ALL_NONE, "hosting": sorted([name, *both])})
    for role in ("hypothesis", "derivation"):
        w.registry.record_checkpoint(signed(w, role))
        w.blocks()
    name, fails = ("both.com", [op for n in where.split() for op in AT[n]]) if " " in where else (where, AT[where])
    r = report(w)
    says = row(r, "hosting", name)
    assert says["disclosed"] == says["worst"] and says["disclosed"]["operators"] == sorted(fails)
    says = says["disclosed"]
    gateways = [i for i in range(4) if f"operator-of-gw-{i}" in fails]
    held = {role: w.artifact(role)["content_hash"] for role in ("hypothesis", "derivation")}
    for i in gateways:
        w.down(i)
    # Artifacts: is there still one that answers and holds the content?
    lost = {role for role, digest in held.items()
            if not any(i not in gateways and w.stores[i].has(digest) for i in range(4))}
    assert {a["role"] for a in says["lost_artifacts"]} == lost
    # New work: the reviewer writes its review.
    try:
        w.registry.record_checkpoint(signed(w, "review", patience=0.0))
        recorded = True
    except GatewayRefused:
        recorded = False
    assert says["new_work"] is not recorded
    # Draws: every node there is gone, and a new workflow is registered, which takes no weaker draw.
    for node, rec in sorted(w.registry.state.nodes.items()):
        if rec.operator_id in fails:
            w.registry._append("exitNode", build_exit_node(
                w.net, node_id=node, operator_id=rec.operator_id, operator_key=w.fed.operator_keys[rec.operator_id],
                version=rec.operator_version))
    for kind in ("math", "code", "general"):
        drawn = w.registry.machine.could_draw(
            {**SelectionConfig().requirements(kind), "insufficient_policy": "cancel"}, frozenset())
        assert drawn is not any(d["task_kind"] == kind for d in says["no_draw"]), (kind, says)


def test_the_answers_differ_between_the_providers(make):  # noqa: F811
    """The check above would prove little if every answer were the same."""
    seen = {}
    w = make(n=4)
    for name, ops in AT.items():
        for op in ops:
            depends(w, op, **{**ALL_NONE, "hosting": [name]})
    for role in ("hypothesis", "derivation", "review"):
        w.registry.record_checkpoint(signed(w, role))
    r = report(w)
    for name in AT:
        x = row(r, "hosting", name)["disclosed"]
        seen[name] = (x["blocks"], x["new_work"], bool(x["no_draw"]))
    assert seen["one.com"] == (False, False, False) and seen["two.com"][0]
    assert any(d for *_, d in seen.values())
    # Whether an artifact is lost follows its receipts, whichever gateways they are of.
    for gone in (c for n in (1, 2, 3) for c in combinations(range(4), n)):
        says = _Network(w.registry.machine).stopped(f"operator-of-gw-{i}" for i in gone)
        cps = [w.registry.state.checkpoints[c] for c in w.registry.state.checkpoints_by_workflow[w.wid].values()]
        assert {a["content_hash"] for a in says["lost_artifacts"]} == {
            c["artifact"]["content_hash"] for c in cps if set(c["storage"]["receipts"]) <= {f"gw-{i}" for i in gone}}
        assert says["new_work"] is (4 - len(gone) < 2)


def test_a_stopped_gateway_holds_nothing_and_a_group_is_one(make):  # noqa: F811
    w = make(n=3)
    w.registry.record_checkpoint(signed(w))
    a, b = sorted(w.registry.state.checkpoints[next(reversed(w.registry.state.checkpoints))]["storage"]["receipts"])
    for op in everyone(w):
        depends(w, op, **{**ALL_NONE, "hosting": ["x.com"] if op in (f"operator-of-{a}", "val-op-0") else []})
    assert report(w)["flags"] == []
    w.stop(b)
    r = report(w)  # two are left, and a's failure loses the artifact and leaves one
    assert f"operator-of-{b}" not in r["operators"]
    assert r["flags"] == ["if hosting x.com fails, it stops: new work, for want of gateways; 1 artifacts of open workflows"]
    w.stop(a)
    r = report(w)
    assert r["now"]["new_work"] is True and len(r["now"]["lost_artifacts"]) == 1  # fewer copies are asked for, as before
    assert r["flags"] == ["with nothing failing, 1 artifacts of open workflows have no gateway left"]
    w.stop(next(g for g in w.ids if g not in (a, b)))
    # What doesn't work already is nobody's failure: x.com still has a validator.
    r = report(w)
    assert r["flags"] == ["with nothing failing, no gateway of the policy is left",
                          "with nothing failing, 1 artifacts of open workflows have no gateway left"]
    says = row(r, "hosting", "x.com")["disclosed"]
    assert says["operators"] == ["val-op-0"] and says["new_work"] is False and says["lost_artifacts"] == []


def test_a_policy_that_asks_for_no_copies_needs_one_gateway(make):  # noqa: F811
    w = make(n=2, copies=None)
    for i in range(2):
        depends(w, f"operator-of-gw-{i}", **{**ALL_NONE, "hosting": ["both.com"], "dns": [f"dns{i}.com"]})
    r = report(w)
    assert row(r, "hosting", "both.com")["disclosed"]["new_work"]
    assert not any(row(r, "dns", f"dns{i}.com")["disclosed"]["new_work"] for i in range(2))


def test_gateways_of_one_group_are_one_when_new_work_is_asked_about(make):  # noqa: F811
    w = make(n=3)
    for op in everyone(w):
        depends(w, op, **{**ALL_NONE, "hosting": ["x.com"] if op == "operator-of-gw-2" else []})
    assert report(w)["flags"] == []
    depends(w, "operator-of-gw-0", "acme", **ALL_NONE)
    depends(w, "operator-of-gw-1", "acme", "operator-of-gw-0", **ALL_NONE)
    assert report(w)["flags"] == ["if hosting x.com fails, it stops: new work, for want of gateways"]


def test_an_open_workflows_own_rules_are_asked_about_too(monkeypatch):
    w = World(monkeypatch)
    r = report(w)
    mine = w.registry.workflow(w.wid).requirements
    gone = r["kinds"]["dns"]["names"][0]["worst"]["no_draw"]
    assert [d for d in gone if d["workflows"] == [w.wid]] == [
        {"task_kind": "math", "mode": mine["mode"], "independence": mine["independence"], "workflows": [w.wid]}]


def test_a_draw_is_asked_about_with_what_the_validators_and_the_record_say_of_nodes(world, monkeypatch):
    """Who is contained may not hold the role, and who is on trial may be drawn."""
    w, seen = world, []
    draw = selection.draw
    monkeypatch.setattr(selection, "draw", lambda *a, **kw: seen.append(kw) or draw(*a, **kw))
    snapshot = type(w.registry.machine)._pool_snapshot
    monkeypatch.setattr(type(w.registry.machine), "_pool_snapshot", lambda self, req: [
        {**e, "on_trial": True} if e["node_id"] == "node-b" else e for e in snapshot(self, req)])
    asked = SelectionConfig().requirements("math")
    assert w.registry.machine.could_draw(asked, frozenset())
    assert seen.pop() == {"on_trial": frozenset({"node-b"}), "barred": {}}
    _pass(w, "containNodes", contain(w, ["node-a", "node-b", "node-c", "node-d", "node-e", "node-f"], ("review",)))
    assert not w.registry.machine.could_draw(asked, frozenset())


def test_only_what_runs_and_what_is_open_counts(make):  # noqa: F811
    w = make(n=3)
    w.registry.record_checkpoint(signed(w))
    before = report(w)
    assert before["operators"]["operator-2"]["nodes"] == ["node-b"]
    assert w.wid in {x for d in _Network(w.registry.machine).draws.values() for x in d["workflows"]}
    gateways = [f"operator-of-gw-{i}" for i in range(3)]
    assert _Network(w.registry.machine).without(gateways)["lost_artifacts"]
    _pass(w, "stopWorkflow", stop(w))
    left = _Network(w.registry.machine)
    assert left.without(gateways)["lost_artifacts"] == []
    assert w.wid not in {x for d in left.draws.values() for x in d["workflows"]}
    rec = w.registry.node("node-b")
    w.registry._append("exitNode", build_exit_node(w.net, node_id="node-b", operator_id="operator-2",
                                                   operator_key=w.fed.operator_keys["operator-2"], version=rec.operator_version))
    assert "operator-2" not in report(w)["operators"]


def test_all_validators_of_an_operator_fail_with_it():
    c = Chain(5)
    c.admit("op-0", c.okeys[0], key("second"), power=1, voters=(1, 2, 3))
    assert _Network(c.m).power["op-0"] == 11 and _Network(c.m).without(["op-0"])["power_left"] == 40


def test_what_stops_either_way_is_said_once(world):
    w = world
    for op in everyone(w):
        depends(w, op, **{**{k: v for k, v in ALL_NONE.items() if (op, k) != ("operator-5", "dns")},
                          **({"dns": ["x.org"]} if op.startswith("operator-") and op != "operator-5" else {})})
    r = report(w)
    assert row(r, "dns", "x.org")["worst"]["no_draw"] == row(r, "dns", "x.org")["disclosed"]["no_draw"] != []
    assert len(r["flags"]) == 1 and r["flags"][0].startswith("if dns x.org fails, it stops: draws for")


# -- check 14: what changed -----------------------------------------------------------------------------------------------

def test_since_lists_each_change_and_nothing_else(world):
    w = world
    depends(w, "val-op-0", "acme", hosting=["a.com"])
    depends(w, "operator-1", hosting=["a.com"])
    start = w.registry.height
    w.blocks(2)
    assert report(w, start)["since"] == {"height": start, "changes": [], "shares": {}}
    want = []

    def saw(op: str, what: str, **more) -> None:
        want.append({"operator_id": op, "what": what, **more})

    depends(w, "val-op-1", "acme", "val-op-0", hosting=["a.com"], dns=[])
    saw("val-op-1", "declared", group=[None, "acme"], dependencies={"dns": [None, []], "hosting": [None, ["a.com"]]})
    depends(w, "operator-1", hosting=["a.com"])  # the same again: no change
    depends(w, "operator-1", hosting=["b.com"])
    saw("operator-1", "declared", dependencies={"hosting": [["a.com"], ["b.com"]]})
    depends(w, "operator-2")
    saw("operator-2", "declared", dependencies={})
    found(w, "operator-3", "acme")
    saw("operator-3", "challenged", group="acme", evidence_hash=PROOF)
    saw("operator-3", "found", group=[None, "acme"], evidence_hash=PROOF)
    saw("operator-3", "challenge_ended", ended="passed")
    found(w, "val-op-1", "acme")  # it said so itself: now it is attested
    saw("val-op-1", "challenged", group="acme", evidence_hash=PROOF)
    saw("val-op-1", "found", evidence_hash=PROOF)
    saw("val-op-1", "challenge_ended", ended="passed")
    find_dependencies(w, "operator-1", hosting=["c.com"])
    saw("operator-1", "challenged", dependencies={"hosting": ["c.com"]}, evidence_hash=PROOF)
    saw("operator-1", "found", dependencies={"hosting": [None, ["c.com"]]}, evidence_hash=PROOF)
    saw("operator-1", "challenge_ended", ended="passed")
    find_dependencies(w, "operator-4", open_only=True, until=5, dns=["x.org"])
    saw("operator-4", "challenged", dependencies={"dns": ["x.org"]}, evidence_hash=PROOF)
    w.blocks(6)
    saw("operator-4", "challenge_ended", ended="dropped")
    found(w, "operator-5", None, open_only=True)
    saw("operator-5", "challenged", group=None, evidence_hash=PROOF)
    r = report(w, start)
    heights = [c["height"] for c in r["since"]["changes"]]
    assert heights == sorted(heights) and heights[0] > start
    assert [{k: v for k, v in c.items() if k not in ("height", "proposal_id")} for c in r["since"]["changes"]] == want
    assert r["since"]["shares"] == {
        "group": {"(operator val-op-1)": [250, None], "acme": [250, 500]}, "hosting": {"a.com": [250, 500]},
        "undisclosed": {"dns": [1000, 750], "hosting": [750, 500]}}
    assert "since" not in report(w) and report(w)["flags"] == r["flags"]
    middle = heights[4]
    assert [c for c in r["since"]["changes"] if c["height"] > middle] == report(w, middle)["since"]["changes"]
    for no_height in (-1, w.registry.height + 1):
        with pytest.raises(ValueError, match="have no height"):
            report(w, no_height)


def test_a_declaration_and_a_finding_in_one_block_are_told_apart():
    c, changes = Chain(), _Changes()
    changes.start(c.m)
    p = finding(c, 1, "acme")
    c.ok(("proposeAffiliation", p))
    changes.block(c.height, c.m)
    c.ok(*[("approveValidatorChange", build_approval(NET, proposal_id=pid(p), validator_key=c.vkeys[i])) for i in range(3)],
         ("declareAffiliation", said(c, 1, "mine", dependencies={"dns": ["x"]})))
    changes.block(c.height, c.m)
    assert [(x["what"], x.get("group"), x.get("dependencies")) for x in changes.rows] == [
        ("challenged", "acme", None), ("declared", None, {"dns": [None, ["x"]]}), ("found", [None, "acme"], None),
        ("challenge_ended", None, None)]


def test_each_kind_of_change_is_told_apart_from_the_others():
    c, changes = Chain(params=ConsensusParams(max_operator_power_permille=330)), _Changes()
    say(c, 1, None)
    find(c, 2, None)
    find(c, 2, None, dependencies={"dns": ["x"]}, by=1)
    changes.start(c.m)

    def rows() -> list[tuple]:
        changes.rows.clear()
        changes.block(c.height, c.m)
        return [(x["what"], x.get("group"), x.get("dependencies"), x.get("evidence_hash")) for x in changes.rows]

    k = c.vkeys[0].public  # about something else: no challenge
    c.ok(("proposeValidatorPower", build_power_proposal(
        NET, operator_id="op-3", operator_key=c.okeys[3], validator_key=k, power=11,
        last_change=c.m.state.validators[k]["last_change"], valid_until=c.until())))
    assert rows() == []
    say(c, 1, "acme")  # only the group is new
    assert rows() == [("declared", [None, "acme"], {}, None)]
    ended = ("challenge_ended", None, None, None)
    # Findings about dependencies: of one whose owner is attested, and the same again of one whose owner isn't.
    for i, names, differs in ((2, ["y"], {"dns": [["x"], ["y"]]}), (1, ["z"], {"dns": [None, ["z"]]}), (1, ["z"], {})):
        p = finding(c, i, None, dependencies={"dns": names}, by=1)
        c.ok(("proposeAffiliation", p))
        assert rows() == [("challenged", None, {"dns": names}, PROOF)]
        c.approve(pid(p), 0, 1, 2)
        assert rows() == [("found", None, differs, PROOF), ended]
    p = finding(c, 3, "other", by=1)
    say(c, 3, None)
    c.ok(("proposeAffiliation", p))
    rows()
    c.ok(*[("approveValidatorChange", build_approval(NET, proposal_id=pid(p), validator_key=c.vkeys[i])) for i in range(3)],
         ("declareAffiliation", said(c, 3, "mine")))
    assert rows() == [("found", [None, "other"], None, PROOF), ended]  # nothing it declared is left to see


@pytest.mark.parametrize("together", [True, False])
@pytest.mark.parametrize("a, b", [({"group": "acme"}, {"group": "other"}), ({"group": "acme"}, {"dependencies": {"dns": ["x"]}}),
                                  ({"dependencies": {"dns": ["y"]}}, {"dependencies": {"dns": ["x"]}})])
def test_a_challenge_that_a_rival_overtook_was_dropped(a, b, together):
    c, changes = Chain(), _Changes()
    changes.start(c.m)
    two = [finding(c, 1, x.get("group"), by=i, **{k: v for k, v in x.items() if k != "group"}) for i, x in enumerate((a, b))]
    c.ok(*[("proposeAffiliation", p) for p in two])
    changes.block(c.height, c.m)
    first = min(two, key=pid) if together else two[0]
    votes = [[("approveValidatorChange", build_approval(NET, proposal_id=pid(p), validator_key=c.vkeys[i])) for i in range(3)]
             for p in two]
    for block in [votes[0] + votes[1]] if together else votes:
        c.ok(*block)
        changes.block(c.height, c.m)
    ends = {x["proposal_id"]: x["ended"] for x in changes.rows if x["what"] == "challenge_ended"}
    assert ends == {pid(p): "passed" if p is first else "dropped" for p in two}


# -- check 15: where an author stores its work -----------------------------------------------------------------------------

def _receipts(w) -> list[set[str]]:
    out = []
    for role in ("hypothesis", "derivation", "review"):
        cp = signed(w, role)
        out.append(set(cp["storage"]["receipts"]))
        w.registry.record_checkpoint(cp)
    return out


def test_an_author_prefers_gateways_that_share_no_dependency(make):  # noqa: F811
    w = make(n=4)
    for i, (host, dns) in enumerate((("a.com", "x"), ("a.com", "y"), ("b.com", "x"), ("b.com", "y"))):
        depends(w, f"operator-of-gw-{i}", hosting=[host], dns=[dns])
    assert all(r in ({"gw-0", "gw-3"}, {"gw-1", "gw-2"}) for r in _receipts(w))


def test_an_author_stores_its_work_all_the_same_where_all_share_one(make):  # noqa: F811
    w = make(n=3)
    for i in range(3):
        depends(w, f"operator-of-gw-{i}", hosting=["a.com"], dns=["x"] if i else [])
    assert all(len(r) == 2 for r in _receipts(w))
    w.down(0)
    w.wid = w.assign(2)
    assert _receipts(w) == [{"gw-1", "gw-2"}] * 3


def test_the_whole_set_is_chosen_at_once(make):  # noqa: F811
    """gw-1 shares a name with each of the others, which share none: whoever starts with it ends with a shared one."""
    w = make(n=3)
    for i, dns in enumerate((["a.org"], ["a.org", "b.org"], ["b.org"])):
        depends(w, f"operator-of-gw-{i}", dns=dns)
    assert _receipts(w) == [{"gw-0", "gw-2"}] * 3


def test_another_copy_is_stored_apart_from_the_ones_there_are(make):  # noqa: F811
    w = make(n=4)
    for i, (host, dns) in enumerate((("a.com", "x"), ("a.com", "y"), ("b.com", "x"), ("b.com", "y"))):
        depends(w, f"operator-of-gw-{i}", hosting=[host], dns=[dns])
    for i in range(4):
        access = w.access("hypothesis")
        access.put(b"an answer", {f"gw-{i}": "its receipt"})
        assert set(access.storage(content_hash(b"an answer"))["receipts"]) == {f"gw-{i}", f"gw-{3 - i}"}


def test_another_is_picked_apart_from_those_that_signed():
    def pick(n: int, chosen: list[str], free: str, owner: dict | None = None):
        deps = {"a": {1}, "b": {1, 2}, "c": {2}, "d": {3}, "e": set()}
        listed = [(SimpleNamespace(gateway_id=g), None) for g in free]
        x = _apart(listed, n, chosen, {**{g: g for g in "abcde"}, **(owner or {})}, deps)
        return x and x[0].gateway_id

    assert pick(1, [], "bac") == "b"
    assert pick(2, [], "bac") == "a"  # b shares with both of the others, which share nothing
    assert pick(1, ["a"], "bcd") == "c" and pick(1, ["a", "c"], "bd") == "d" and pick(1, ["a"], "b") == "b"
    assert pick(3, [], "ab") == "a" and pick(0, [], "ab") == "a" and pick(2, [], "") is None
    assert pick(2, [], "acd", {"a": "x", "c": "x"}) == "a"  # of one owner: a and c are no pair
    assert pick(2, [], "abd", {"a": "x", "d": "x"}) == "b"


# -- the command -------------------------------------------------------------------------------------------------------------

def test_the_command_exits_with_1_if_one_failure_stops_something(world, monkeypatch, tmp_path, capsys):
    w = world
    genesis, blocks = tmp_path / "genesis.json", tmp_path / "application.sqlite"
    genesis.write_text("{}")
    blocks.write_bytes(b"")
    monkeypatch.setitem(sys.modules, "dgi.cometbft.app", SimpleNamespace(load_genesis=lambda path: w.genesis))
    monkeypatch.setattr("dgi.orderer.BlockStore", lambda *a: w.chain.app.store)
    args = ["dependencies", "--genesis", str(genesis), "--blocks", str(blocks)]
    assert cli.main(args) == 1
    assert json.loads(capsys.readouterr().out) == json.loads(json.dumps(report(w)))
    for op in everyone(w):
        depends(w, op, **ALL_NONE)
    assert cli.main([*args, "--since", "3"]) == 0
    assert json.loads(capsys.readouterr().out)["since"]["height"] == 3
    assert cli.main([*args, "--since", "9999"]) == 1 and "no height 9999" in capsys.readouterr().err


def test_without_validator_operators_or_a_policy_the_report_says_that_it_does_not_know(tmp_path):
    from test_affiliations import code_task
    from test_role_assignment import ROOT, load_config

    from dgi.config import build_federation
    from dgi.consensus import Genesis

    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    fed = build_federation(cfg, [code_task()])
    r = dependencies(Genesis(fed.registry.network_id), fed.registry.orderer.app.store.records())
    assert r["now"]["blocks"] is None and r["now"]["new_work"] is None and r["total_power"] == 0
    only = row(r, "dns", None)["worst"]
    assert only["blocks"] is None and only["new_work"] is None and only["no_draw"]

"""Going on separately as a branch (ADR 0017 §3.2 and §3.3, checks 7, 8 and 10 to 16 of §6). On real CometBFT nodes:
``tests/test_cometbft_branch.py``."""

from __future__ import annotations

import ast
import base64
import json
import random
from dataclasses import asdict, fields, replace
from pathlib import Path

import pytest
from branches import ASKED, DOCUMENT, Group, comes, federation, key
from test_calibration import _commit, _reveal
from test_forced_inclusion import Scenario, cfg, tasks  # noqa: F401  (fixtures)
from test_leaving import random_events
from test_members import Members
from test_node_lifecycle import Net
from test_rule_changes import Voting
from test_seats import Seats
from test_settlement import Flow, number_task
from test_state_tree import populated
from test_third_solver_blind import Flow as Claimed
from test_third_solver_blind import federation as confirmed
from test_third_solver_blind import right
from test_validators import CRITERIA, NET, raw

from dgi import branching, environment
from dgi.admission import build_application
from dgi.beacon import quicknet
from dgi.branch import (
    ENDS,
    GOES,
    NODE,
    STATE,
    convert,
    copied,
    first_machine,
    machine_of,
)
from dgi.config import build_federation, load_config
from dgi.consensus import (
    PUBLIC_LEAST,
    SIGN_BRANCH,
    Ancestor,
    Branch,
    ConsensusParams,
    Genesis,
    GenesisError,
    Governance,
    Validator,
    check_identity,
    genesis_hash,
    own_name,
    private_key,
    public_bytes,
    record_hash,
    signed_record,
)
from dgi.nodes import BY_VALIDATORS, build_reinstate, build_rotate_key
from dgi.operations import (
    build_missed_reveal,
    build_registration,
    build_requester_registration,
    build_supplier_registration,
)
from dgi.orderer import Application, BlockStore, RecoveryError, StateHasher
from dgi.presence import build_leave_network
from dgi.provenance import ModelProvenance, NodeSpec, RuntimeProvenance
from dgi.registry import CODE_APPLIED, RegistryError
from dgi.simnet import drop_extended_commit
from dgi.state import GENESIS_HASH, NodeRecord, RegistryState
from dgi.statetree import canonical
from dgi.tasks import load_tasks
from dgi.validators import build_affiliation, build_affiliation_proposal, proposal_id

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def net(cfg, tasks):  # noqa: F811
    return Net(Scenario(cfg, tasks, params=ConsensusParams(vote_extensions=True), operators=True), cfg)


def read(net_, height: int | None = None) -> branching.Copy:
    """One validator's copy of a simulated network's ledger, at the last block that another confirms."""
    return branching.read_copy(net_.genesis, net_.validators[1].store, net_.height - 1 if height is None else height)


def of(fed, height: int | None = None) -> branching.Copy:
    """The same of a federation's own orderer."""
    app = fed.registry.orderer.app
    return branching.read_copy(app.genesis, app.store, fed.registry.height - 1 if height is None else height)


def plain(value):
    return json.loads(canonical(value))


# -- check 7: nothing goes along, or is lost, without somebody deciding it -----------------------------------------------------

def test_every_field_of_the_state_and_of_a_node_is_in_the_conversion():
    assert set(STATE) == {f.name for f in fields(RegistryState)} and set(NODE) == {f.name for f in fields(NodeRecord)}
    old = populated()
    old.height = 6
    old.calibration_sets.clear()  # that sample's isn't a whole one
    old.workflows.clear()
    old.schedule.clear()
    before = plain({name: getattr(old, name) for name in STATE})
    new, empty = convert(old), RegistryState()
    for name, how in STATE.items():
        want = getattr(old, name) if how == GOES else getattr(empty, name) if how == ENDS else None
        assert want is None or plain(getattr(new, name)) == plain(want), name
        if how == GOES and name not in ("height", "head_hash", "authorization_epoch", "issuer_sequence"):
            assert getattr(new, name), f"{name}: the sample has nothing of it"
    assert before == plain({name: getattr(old, name) for name in STATE})  # the ancestor's state stays as it is


@pytest.mark.parametrize("where", [
    lambda s: s.reveal_records["op-1"], lambda s: s.claim_records["op-1"], lambda s: s.validator_affiliations["op-1"],
    lambda s: s.operator_presence["op-2"], lambda s: s.nodes["node-2"].suspensions["operator"]])
def test_a_new_field_deeper_down_stops_it_too(where):
    s = populated()
    s.height = 6
    s.calibration_sets.clear()
    s.workflows.clear()
    s.schedule.clear()
    convert(s)
    where(s)["new"] = 1
    with pytest.raises(GenesisError, match="doesn't know"):
        convert(s)


# -- check 8: what goes along points to nothing that doesn't; what was under way is neither done nor missed -------------------------

def ended_names(old: RegistryState) -> set[str]:
    """Whatever only the ancestor has: its workflows and what belongs to them, sets not revealed, ballots, gateways."""
    out = {*old.workflows, *old.checkpoints, *old.open_grants, *old.validator_proposals, *old.validator_applications,
           *old.member_applications, *old.member_removals, *old.rule_changes, *old.gateways, *old.gateway_keys}
    out |= {g for wf in old.workflows.values() for g in wf.grants}
    return out | {sid for sid, c in old.calibration_sets.items() if c["revealed"] is None and not c["missed"]}


def loose_ends(old: RegistryState, new: RegistryState) -> set[str]:
    """The names of that sort in the new state, wherever they stand."""
    gone, found = ended_names(old), set()

    def look(value) -> None:
        if isinstance(value, dict):
            for k, v in value.items():
                look(k)
                look(v)
        elif isinstance(value, list):
            for v in value:
                look(v)
        elif isinstance(value, str) and value in gone:
            found.add(value)
    look(plain([getattr(new, name) for name in STATE]))
    return found


def fair(new: RegistryState) -> None:
    """No count is below what it counts."""
    for rec in new.records.get("liveness", {}).values():
        assert rec["assigned"] >= sum(v for k, v in rec.items() if k in ("withdrawn", "no_answer")) >= 0, rec
    assert all(r["due"] >= r["missed"] >= 0 for r in new.reveal_records.values())
    assert all(r["made"] >= r["bad"] >= 0 for r in new.claim_records.values())


@pytest.fixture(scope="module")
def mock():
    return load_config(ROOT / "configs" / "pool-mock.toml")


def test_a_branch_at_each_height_of_a_workflow_counts_what_is_done_and_blames_nobody(mock):
    """Before it is given out, with roles open, with its answers and its tests still to come, and after its end."""
    tasks_ = [number_task(f"num-{i}") for i in range(3)]
    fed = build_federation(mock, tasks_, clock=True)
    short = {"answer_deadline": 9, "reveal_deadline": 9}
    Flow(mock, tasks_[0], fed=fed, **short).contribute().reveal().submit()

    def counts(s: RegistryState) -> dict:
        """A row with nothing in it says what no row says."""
        said = plain({k: getattr(s, k) for k in ("records", "reveal_records", "claim_records")})
        said["records"]["liveness"] = {n: row for n, row in said["records"]["liveness"].items() if any(row.values())}
        return said
    done = counts(fed.registry.state)
    first = fed.registry.height
    f = Flow(mock, tasks_[1], fed=fed, **short)
    f.contribute()
    fed.registry.advance(2)
    f.publish()
    rest = f.cr["reveal_deadline"] - fed.registry.height
    fed.registry.advance(rest + 1)  # it can be revealed late, and counts as due by then
    owed = fed.registry.height
    assert fed.registry.state.reveal_records != done["reveal_records"]
    app, seen = fed.registry.orderer.app, []
    states: dict[int, RegistryState] = {}
    replay = Application(fed.registry.network_id, app.store, None, genesis=app.genesis)
    replay.load(lambda h: states.__setitem__(h, copied(replay.machine.state)))
    # A node that has done all of its part keeps that: a review once it is in, a solution once its answer is published too.
    did: dict[str, list[int]] = {}
    for record in fed.registry.orderer.engine.records():
        for tx in record["txs"]:
            op = json.loads(tx)
            if record["height"] > first and op["operation"] in ("recordCheckpoint", "publishAnswer"):
                role = op["payload"]["role"] if op["operation"] == "publishAnswer" else next(
                    r for r, (_, cp) in f.arts.items() if cp == op["payload"]["checkpoint_id"])
                did.setdefault(role, []).append(record["height"])
    assert {r: len(hs) for r, hs in did.items()} == {"hypothesis": 2, "derivation": 2, "review": 1}
    parts = {f.wf.holder(r)["node_id"]: max(hs) for r, hs in did.items()}
    for h in range(first, owed + 1):
        new = convert(states[h])
        seen.append(counts(states[h]) != done)
        got = counts(new)
        # The first workflow's reveal was made, and counts in the ancestor once its deadline has passed.
        got["reveal_records"] = {k: v for k, v in got["reveal_records"].items() if v != {"due": 1, "missed": 0}}
        for node, at in parts.items():
            if at <= h:
                got["records"]["liveness"][node]["assigned"] -= 1
        got["records"]["liveness"] = {n: row for n, row in got["records"]["liveness"].items() if any(row.values())}
        assert got["records"] == done["records"] and got["claim_records"] == done["claim_records"], h
        assert not got["reveal_records"], h
        assert not loose_ends(states[h], new)
        fair(new)
    assert any(seen)  # the ancestor itself had counted it


def test_a_missed_deadline_that_was_recorded_goes_along(mock):
    fed = build_federation(mock, [number_task()], clock=True)
    f = Flow(mock, number_task(), fed=fed, answer_deadline=4, reveal_deadline=6).contribute().publish()
    fed.registry.advance(f.cr["reveal_deadline"] - fed.registry.height + 1)
    fed.registry.record_missed_reveal(build_missed_reveal(f.net, workflow_id=f.wid))
    op = fed.registry.state.requester_operators[fed.requester.requester_id]
    assert convert(fed.registry.state).reveal_records[op] == {"due": 1, "missed": 1}


def test_a_claim_that_is_not_settled_is_taken_back():
    tasks_ = load_tasks(ROOT / "benchmarks" / "nocheck-confirm.jsonl")[:2]
    fed = confirmed(tasks_, right)
    first = Claimed(fed, tasks_[0])
    first.draw()
    op = fed.registry.state.requester_operators[fed.requester.requester_id]
    assert fed.registry.state.claim_records[op] == {"made": 1, "bad": 0}
    assert convert(fed.registry.state).claim_records[op] == {"made": 0, "bad": 0}
    third = first.third(right(0, tasks_[0]))
    first.reg.record_checkpoint(third.checkpoint)
    first.reg.submit_synthesis(first.synthesis(third))
    assert convert(fed.registry.state).claim_records[op] == {"made": 1, "bad": 0}


def held_back() -> RegistryState:
    """A node with a suspension and a containment that hold, and one of each that has ended."""
    s, h = populated(), "sha256:" + "0" * 64
    s.height = 20
    for table in (s.calibration_sets, s.workflows, s.schedule):
        table.clear()
    contained = {"from": 5, "until": 90, "roles": ["review"], "open_work": True, "incident_id": "i", "reason_code": "resolved",
                 "reason_hash": h, "stopped": {"wf-1": 7}}
    s.nodes["node-1"].suspensions = {"operator": {"reason_hash": h, "from": 5, "until": None, "earlier": [[1, 3]]},
                                     "validators": {"reason_hash": h, "from": 5, "until": 20}}
    s.nodes["node-2"].suspensions = {}
    s.nodes["node-1"].containments = {"operator": {**contained, "until": 20}, "validators": {**contained, "earlier": [[1, 3]]}}
    return s


def test_what_holds_a_node_back_goes_along_while_it_holds():
    s = held_back()
    was, node = s.nodes["node-1"], convert(s).nodes["node-1"]
    assert node.suspensions == {"operator": {k: v for k, v in was.suspensions["operator"].items() if k != "earlier"}}
    kept = {k: v for k, v in was.containments["validators"].items() if k != "earlier"}
    assert node.containments == {"validators": {**kept, "stopped": {}}}  # what it stopped has ended
    with pytest.raises(GenesisError, match="nothing to lift"):
        convert(s, ("node-1",))  # it has ended by itself


def test_which_keys_and_addresses_do_not_go_along_as_they_are():
    s = held_back()
    s.validator_affiliations["op-1"]["p2p_id"] = "ab" * 20
    new = convert(s)
    assert new.validator_affiliations["op-1"]["p2p_id"] == ""  # a node of the ancestor's
    assert set(new.ancestor_validator_keys) == {"ed25519:v1", "ed25519:v2", "ed25519:Vk0"}  # had, applied for, and had before


def test_a_probation_ends_with_the_workflow_it_waits_for(mock):
    """Otherwise the operator could never register one again: that workflow ends in no branch (ADR 0007 §44)."""
    tasks_ = [number_task(f"num-{i}") for i in range(3)]
    fed = build_federation(mock, tasks_, clock=True)
    op = fed.registry.state.requester_operators[fed.requester.requester_id]
    bad = {"due": 20, "missed": 3}
    fed.registry.state.reveal_records[op] = dict(bad)
    fed.registry.state.claim_records[op] = {"made": 20, "bad": 3, "probation": "wf-gone"}
    on = Flow(mock, tasks_[0], fed=fed)
    assert fed.registry.state.reveal_records[op] == {**bad, "probation": on.wid}
    with pytest.raises(RegistryError, match="one such workflow at a time"):
        Flow(mock, tasks_[1], fed=fed)
    new = convert(fed.registry.state)
    assert new.reveal_records[op] == bad and new.claim_records[op] == {"made": 20, "bad": 3}  # what it did stays with it


def test_the_probation_gate_opens_again_in_the_branch(mock, monkeypatch):
    tasks_ = [number_task(f"num-{i}") for i in range(12)]
    fed = build_federation(mock, tasks_, clock=True)
    Flow(mock, tasks_[0], fed=fed).contribute().reveal().submit()
    copy = of(fed)
    genesis = Group().genesis(copy)
    there = federation(monkeypatch, mock, tasks_, genesis, clock=True)
    op = there.registry.state.requester_operators[there.requester.requester_id]
    everybody_comes(there, genesis)
    there.registry.state.reveal_records[op] = {"due": 20, "missed": 3}
    Flow(mock, tasks_[1], fed=there).contribute().reveal().submit()


def everybody_comes(fed, genesis: Genesis, but: tuple[str, ...] = ()) -> None:
    for op, okey in sorted(fed.operator_keys.items()):
        p = fed.registry.state.operator_presence.get(op)
        if op not in but and p is not None and p["away_since"] is not None:
            r = fed.registry.submit(*comes(genesis, fed.registry.state, op, okey))
            assert r.code == CODE_APPLIED, r.log


def test_a_calibration_set_goes_along_once_it_is_revealed(mock):
    fed = build_federation(mock, [number_task(f"num-{i}") for i in range(4)])
    all_ = [number_task(f"num-{i}") for i in range(4)]
    first, k = _commit(fed, all_[:2])
    for t in all_[:2]:
        fed.workflow.run(t)
    _reveal(fed.registry, first, k)
    second, _ = _commit(fed, all_[2:], set_id="cal-2")
    height = fed.registry.state.calibration_sets["cal-1"]["revealed"]["height"]
    new = convert(fed.registry.state)
    assert set(new.calibration_sets) == {"cal-1"} and new.calibration_sets["cal-1"]["revealed"] == {"height": height, "workflows": []}
    assert new.suppliers and not new.calibration_open and "sealed_tasks" not in new.calibration_sets["cal-1"]
    assert second and not loose_ends(fed.registry.state, new)


def test_a_suspension_goes_along_unless_the_branch_lifts_it(net):
    s = net.s
    a, b, c = sorted(net.m().state.nodes)[:3]
    net.suspend(a)
    net.suspend_by_validators(b)
    net.suspend_by_validators(c)
    for _ in range(3):
        s.net.step()
    copy = read(s.net)
    machine = first_machine(branching.plan(copy, Group().choices(lifted=[c])), copy.state)
    kept = machine.state.nodes
    assert set(kept[a].suspensions) == {"operator"} and not kept[c].suspensions
    was = copy.state.nodes[b].suspensions[BY_VALIDATORS]
    assert {k: kept[b].suspensions[BY_VALIDATORS][k] for k in ("reason_hash", "from", "until")} == \
        {k: was[k] for k in ("reason_hash", "from", "until")}
    for nobody in (a, "nobody", sorted(net.m().state.nodes)[4]):
        with pytest.raises(GenesisError, match="nothing to lift"):
            branching.plan(copy, Group().choices(lifted=[nobody]))


# -- both go on --------------------------------------------------------------------------------------------------------------------

def test_both_networks_go_on_and_a_node_that_has_not_joined_keeps_its_record(mock, monkeypatch):
    tasks_ = [number_task(f"num-{i}") for i in range(6)]
    fed = build_federation(mock, tasks_, clock=True)
    fed.workflow.run(tasks_[0])
    under_way = Flow(mock, tasks_[1], fed=fed)
    fed.registry.advance(2)
    copy = of(fed)
    requester = fed.registry.state.requester_operators[fed.requester.requester_id]
    stays = min({r.operator_id for r in fed.registry.state.nodes.values()} - {requester})
    genesis = Group(known={requester: fed.operator_keys[requester]}).genesis(copy)
    there = federation(monkeypatch, mock, tasks_, genesis, clock=True)
    s = there.registry.state
    assert there.registry.height == genesis.start and set(s.nodes) == set(fed.registry.state.nodes)
    theirs = [n for n, r in s.nodes.items() if r.operator_id == stays]
    before = {n: (plain(s.nodes[n]), plain(s.records["liveness"].get(n))) for n in theirs}
    stop = there.workflow.run(tasks_[2])  # too few have come for a draw: nobody is asked, and it can be tried again
    assert not stop.ran and s.workflows[stop.workflow_id].outcome == "insufficient"
    everybody_comes(there, genesis, but=(stays,))
    for t in tasks_[3:5]:
        assert there.workflow.run(t).record["status"] == "reproduced"
    assert {n: (plain(s.nodes[n]), plain(s.records["liveness"].get(n))) for n in theirs} == before
    under_way.contribute().reveal().submit()
    assert under_way.wf.ended_at and fed.workflow.run(tasks_[5]).record["status"] == "reproduced"
    # Neither moved the other.
    assert under_way.wid not in s.workflows and there.registry.app_hash != fed.registry.app_hash
    assert of(there).ancestor.height == there.registry.height - 1  # it replays alike from the ancestor's snapshot


# -- check 10: nothing said in one is taken in the other ------------------------------------------------------------------------------

def test_no_operation_of_either_is_taken_in_the_other(mock, monkeypatch):
    """Of a whole workflow, in the very state in which it was taken. ``conftest.py`` does it for every operation there is, in
    every test (``malformed.check_other_network``)."""
    tasks_ = [number_task(f"num-{i}") for i in range(3)]
    fed = build_federation(mock, tasks_, clock=True)
    fed.workflow.run(tasks_[0])
    genesis = Group().genesis(of(fed))
    there = federation(monkeypatch, mock, tasks_, genesis, clock=True)
    everybody_comes(there, genesis)
    there.workflow.run(tasks_[1])
    for one, other in ((fed, there), (there, fed)):
        engine = one.registry.orderer.engine
        for record in engine.records():
            for tx in record["txs"]:
                r = other.registry.orderer.app.check_tx(tx)
                assert not r.applied and "network" in r.log, r.log


def test_whatever_is_signed_names_the_network_first():
    """A signature covers its network, its purpose and its body (``keys.signing_message``), and no caller leaves the first out.
    The consensus keys sign CometBFT's own form, with the chain's name in it."""
    said, other = 0, []
    for path in sorted((ROOT / "src" / "dgi").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "sign" \
                    and ast.unparse(node.func.value) not in ("branching", "founding"):  # functions that call a key's
                first = ast.unparse(node.args[0]) if node.args else ""
                if first.endswith("network_id") or first == "genesis.chain_id":
                    said += 1
                else:
                    other.append((path.name, first))
    assert said > 35
    assert sorted(other) == [("beacon.py", "round_"), ("consensus.py", "sign"),
                             ("consensus.py", "vote_extension_sign_bytes(extension, height, round_, chain_id)"),
                             ("keys.py", "signing_message(network_id, purpose, body)"), ("tls.py", "key.private_key")]


# -- check 11: what doesn't start ---------------------------------------------------------------------------------------------------

def renamed(genesis: Genesis) -> Genesis:
    return replace(genesis, chain_id=own_name("b", genesis))


def starts(genesis: Genesis) -> Application:
    return Application(genesis.chain_id, BlockStore(None, genesis.chain_id, "application", genesis.start), None, genesis=genesis)


def test_what_a_node_does_not_start_with(net):
    s, group = net.s, Group()
    copy = read(s.net)
    good = group.genesis(copy)
    assert starts(good).info() == (good.start, good.branch.first_state)

    def refused(genesis: Genesis, match: str, error=GenesisError) -> None:
        with pytest.raises(error, match=match):
            starts(genesis)
    b = good.branch
    # Another name, or the same name for something else.
    refused(replace(good, chain_id="b"), "a branch's name ends in")
    refused(replace(good, chain_id=good.chain_id[:-1] + ("0" if good.chain_id[-1] != "0" else "1")), "isn't this genesis's")
    refused(replace(good, chain_id="B" + good.chain_id[1:].upper()), "small letters")
    refused(replace(good, params=replace(good.params, max_block_bytes=good.params.max_block_bytes - 1)), "isn't this genesis's")
    refused(replace(good, branch=replace(b, document_hash="sha256:" + "0" * 64)), "isn't this genesis's")
    # Signatures.
    refused(replace(good, branch=replace(b, signatures=b.signatures[1:])), "hasn't signed")
    refused(replace(good, branch=replace(b, signatures=())), "9 of 9 missing")
    o, mine = b.signatures[0]
    wrong = [(o, b.signatures[1][1]), *b.signatures[1:]]
    refused(replace(good, branch=replace(b, signatures=tuple(wrong))), "signature of the branch is wrong")
    refused(replace(good, branch=replace(b, signatures=tuple(sorted([*b.signatures, ("zz", mine)])))), "neither a validator nor")
    # Another state: of another height, of a later block, or none that fits. Whoever signed it.
    other = read(s.net, good.start - 1)
    refused(replace(good, origin=other.snapshot), "isn't the ancestor's snapshot", RecoveryError)
    chunks = copy.snapshot.chunks
    refused(replace(good, origin=replace(copy.snapshot, chunks=chunks[:-1] + (chunks[-1][:-1],))), "isn't the ancestor's snapshot",
            RecoveryError)
    lied = branch_signed(group, replace(good, branch=replace(b, first_state="sha256:" + "1" * 64, signatures=())))
    refused(lied, "gives the first state", RecoveryError)
    for field in ("block_hash", "app_hash", "genesis_hash"):
        lied = branch_signed(group, replace(good, branch=replace(b, ancestor=replace(b.ancestor, **{field: "sha256:" + "1" * 64}),
                                                                 signatures=())))
        refused(lied, "isn't the ancestor's snapshot", RecoveryError)


def branch_signed(group: Group, genesis: Genesis) -> Genesis:
    """Signed by everybody without a look."""
    genesis = renamed(genesis)
    return replace(genesis, branch=replace(genesis.branch, signatures=tuple(sorted(
        (o, k.sign(genesis.chain_id, SIGN_BRANCH, signed_record(genesis, o))) for o, k in group.keys.items()))))


def test_what_cannot_be_planned_or_signed(net):
    s, group = net.s, Group()
    copy = read(s.net)
    with pytest.raises(branching.BranchError, match="no block confirms"):
        read(s.net, s.net.height)
    with pytest.raises(branching.BranchError, match="not the one after block"):
        read(s.net, s.net.height + 5)
    with pytest.raises(branching.BranchError, match="has no block 0"):
        read(s.net, 0)
    said = group.choices()

    def refused(match: str, **other) -> None:
        with pytest.raises((branching.BranchError, GenesisError), match=match):
            branching.plan(copy, {**said, **other})
    old = s.net.consensus_key(0).public
    refused("was a validator's key before", validators=[{**said["validators"][0], "public_key": raw_hex(s.net, 0)}, *said["validators"][1:]])
    assert old in convert(copy.state).ancestor_validator_keys
    refused("at least min_validator_operators", validators=[{**v, "power": 10} for v in said["validators"][:3]],
            params={**said["params"], "max_operator_power_permille": 330})
    refused("1 to 17 letters", name="a" * 18)
    refused("1 to 17 letters", name="-a")
    refused("unknown choices", why="because")
    refused("unknown parameters", params={"coins": 1})
    refused("sha256", document_hash="a paper")
    with pytest.raises(branching.BranchError, match="don't say document_hash, governance"):
        branching.plan(copy, {k: v for k, v in said.items() if k not in ("document_hash", "governance")})
    # A name keeps its key, and a key its use.
    op = next(iter(copy.state.operators))
    members = said["governance"]["members"]
    refused("has another key in the network", governance={**said["governance"], "members": [
        {"operator_id": op, "public_key": key("another").public}, *members[1:]]})
    node_key = next(iter(copy.state.node_keys))
    refused("has been a node's", governance={**said["governance"], "members": [
        {"operator_id": "new", "public_key": node_key}, *members[1:]]})
    used = {"operator_id": "checks", "public_key": said["governance"]["members"][0]["public_key"]}
    refused("two checker operators have one key", checker_operators=[used, {**used, "operator_id": "checks-too"}])
    runs = next(iter(copy.state.nodes.values())).operator_id
    refused("a checker operator runs none", checker_operators=[
        {**used, "public_key": key("checks").public}, {"operator_id": runs, "public_key": copy.state.operators[runs]}])
    taken = raw(net.okey(runs)).hex()  # an operator's key of the ancestor
    refused("used for something else", validators=[{**said["validators"][0], "public_key": taken}, *said["validators"][1:]])
    with pytest.raises(GenesisError, match="names its constitution"):
        replace(branching.plan(copy, said), governance=None)
    # A signer's own copy says otherwise.
    genesis = branching.plan(copy, said)
    s.net.step()
    with pytest.raises(branching.BranchError, match="in this copy"):
        branching.sign(genesis, read(s.net), group.members[0], group.keys[group.members[0]])
    lie = renamed(replace(genesis, branch=replace(genesis.branch, first_state="sha256:" + "1" * 64)))
    with pytest.raises(branching.BranchError, match="the conversion gives"):
        branching.sign(lie, copy, group.members[0], group.keys[group.members[0]])
    with pytest.raises(branching.BranchError, match="isn't the key"):
        branching.sign(genesis, copy, group.members[0], key("another"))
    with pytest.raises(branching.BranchError, match="joins later"):
        branching.sign(genesis, copy, op, net.okey(op))
    with pytest.raises(branching.BranchError, match="isn't one of this branch"):
        branching.collect(genesis, {group.members[0]: "AAAA"})


def test_a_branch_that_calls_itself_public_has_no_gap_either(net):
    """ADR 0020 §3.3 item 14."""
    group, copy = Group(), read(net.s.net)
    with pytest.raises(GenesisError, match="says that its network is public.*drand's quicknet.*checker_operators.*guests is off.*rule_wait is 5"):
        branching.plan(copy, group.choices(public=True))
    fit = {"public": True, "beacon": {"source": "drand", **quicknet().to_dict()}, "validator_criteria": ASKED, "params": {**PUBLIC_LEAST, "guests": True},
           "checker_operators": [{"operator_id": o, "public_key": key(o).public} for o in ("c0", "c1")]}
    done = group.genesis(copy, **fit)
    check_identity(done)
    assert done.public and done.to_dict()["public"] is True and "c0" not in dict(done.branch.signatures)  # as before, a branch's checkers don't sign
    with pytest.raises(GenesisError, match="isn't this genesis's"):
        check_identity(replace(done, public=False))


def raw_hex(net_, i: int) -> str:
    return net_.genesis.validators[i].public_key.hex()


def test_the_name_is_the_record_and_the_state_does_not_depend_on_the_name(net):
    copy, group = read(net.s.net), Group()
    a, b = (branching.plan(copy, group.choices(name=n)) for n in ("one", "two"))
    assert a.branch.first_state == b.branch.first_state and record_hash(a) == record_hash(b) and a.chain_id != b.chain_id
    assert a.chain_id == f"one-{record_hash(a)[7:39]}" and len(own_name("x" * 17, a)) == 50
    assert record_hash(branching.plan(copy, group.choices(document_hash="sha256:" + "0" * 64))) != record_hash(a)
    signed = group.sign(a, copy)
    assert genesis_hash(signed) == genesis_hash(a) and record_hash(signed) == record_hash(a)
    text = canonical(plain([getattr(first_machine(a, copy.state).state, n) for n in STATE]))
    assert b"one-" not in text
    # A network that is no branch may have such a name only if it is its own.
    alone = Genesis("alone", (Validator(public_bytes(private_key(b"x")), 1),))
    check_identity(alone)
    check_identity(replace(alone, chain_id=own_name("alone", alone)))
    with pytest.raises(GenesisError, match="isn't this genesis's"):
        check_identity(replace(alone, chain_id=signed.chain_id))


def test_a_branchs_record_has_no_field_that_it_does_not_have(net):
    said = Group().genesis(read(net.s.net)).branch.to_dict()
    assert Branch.from_dict(json.loads(json.dumps(said))).to_dict() == said
    for change in ({"more": 1}, {"ancestor": {**said["ancestor"], "more": 1}}, {"ancestor": {**said["ancestor"], "height": 0}},
                   {"lifted": ["b", "a"]}, {"lifted": [1]}, {"version": {"number": 1}}, {"signatures": said["signatures"][::-1]},
                   {"signatures": [{**said["signatures"][0], "more": 1}]}, {"first_state": "x"},
                   {"version": {**said["version"], "number": True}}, {"ancestor": None}):
        with pytest.raises(GenesisError):
            Branch.from_dict({**said, **change})


# -- check 12: a name at rest --------------------------------------------------------------------------------------------------------

def test_a_name_at_rest_is_kept_for_its_key_and_only_joins(net):
    s, group = net.s, Group()
    copy = read(s.net)
    genesis = group.genesis(copy)
    app = starts(genesis)
    m, name = app.machine, genesis.chain_id
    nid, rec = next(iter(m.state.nodes.items()))
    op, okey, thief = rec.operator_id, net.okey(rec.operator_id), key("thief")
    away = m.state.operator_presence[op]
    assert away == {"number": 1, "away_since": genesis.start} and not m.is_away(group.members[0])
    m.state.height = genesis.start

    def says(operation: str, payload: dict) -> str:
        r = m.check(operation, payload, keep=False)
        return "" if r.applied else r.log
    spec = NodeSpec(node_id="new", operator_id=op, role="hypothesis", model=ModelProvenance("m", "f", "mock"),
                    runtime=RuntimeProvenance("rt", "1"))
    assert "key" in says("registerNode", build_registration(name, spec, thief, key("n")))
    assert "invalid operator signature" in says("joinNetwork", comes(genesis, m.state, op, thief)[1])
    assert "left the network" in says("registerNode", build_registration(name, spec, okey, key("n")))
    assert "left the network" in says("registerSupplier", build_supplier_registration(
        name, supplier_id="s", supplier_key=key("s"), operator_id=op, operator_key=okey))
    # Nor can what it runs be taken: the node's name, or its requester's.
    other = replace(spec, node_id=nid, operator_id=group.members[0])
    assert "registered" in says("registerNode", build_registration(name, other, group.keys[group.members[0]], key("n")))
    held = next(iter(m.state.requesters))
    assert says("registerRequester", build_requester_registration(name, requester_id=held, requester_key=key("r"),
                                                                  operator_id=group.members[0],
                                                                  operator_key=group.keys[group.members[0]]))
    assert says(*comes(genesis, m.state, op, okey)) == ""
    assert m.node_status(nid, genesis.start + 1) == "Suspended"


def test_nobody_is_away_for_shorter_than_before(net):
    s = net.s
    op = next(iter(net.m().state.nodes.values())).operator_id
    net.ok(("leaveNetwork", build_leave_network(s.net_id, operator_id=op, operator_key=net.okey(op), number=1)))
    left = s.net.height
    for _ in range(3):
        s.net.step()
    new = convert(read(s.net).state)
    assert new.operator_presence[op] == {"number": 1, "away_since": left}
    assert {p["away_since"] for o, p in new.operator_presence.items() if o != op} == {s.net.height - 1}
    assert set(new.operator_presence) == set(new.operators)


def test_an_old_validator_key_is_refused_later_too(net):
    s, group = net.s, Group()
    genesis = group.genesis(read(s.net), validator_criteria=CRITERIA)
    m = starts(genesis).machine
    who = group.members[0]
    apply = lambda k: m.check("applyValidator", build_application(
        genesis.chain_id, operator_id=who, operator_key=group.keys[who], validator_key=k, power=1, number=1,
        valid_until=genesis.start + m.params.application_notice + 50, disclosure_hash=DOCUMENT, criteria_hash=CRITERIA,
        affiliation=affiliation(genesis.chain_id, who, group)), keep=False)
    fine = apply(key("a new validator"))
    assert fine.applied, fine.log
    old = apply(s.net.consensus_key(2))
    assert not old.applied and "validator" in old.log


def affiliation(name: str, who: str, group: Group) -> dict:
    return build_affiliation(name, operator_id=who, operator_key=group.keys[who], group=None, version=1)


# -- checks 13 and 14 ------------------------------------------------------------------------------------------------------------------

def test_a_branch_of_a_branch(net):
    s, one, two = net.s, Group("one"), Group("two")
    first = one.genesis(read(s.net))
    a = one.network(first)
    for _ in range(3):
        a.step()
    copy = read(a)
    second = two.genesis(copy)
    assert second.branch.ancestor.chain_id == first.chain_id and second.start == first.start + 2
    b = two.network(second)
    for _ in range(3):
        b.step()
    keys = b.validators[0].app.machine.state.ancestor_validator_keys
    assert {s.net.consensus_key(0).public, a.consensus_key(0).public} <= set(keys)
    with pytest.raises(GenesisError, match="was a validator's key before"):
        branching.plan(copy, two.choices(validators=[
            {**two.choices()["validators"][0], "public_key": raw_hex(s.net, 0)}, *two.choices()["validators"][1:]]))
    # Whoever never came is away since the first branch, and who was in that, since the second.
    away = b.validators[0].app.machine.state.operator_presence
    assert away[one.members[0]]["away_since"] == second.start
    assert away[next(iter(net.m().state.nodes.values())).operator_id] == {"number": 1, "away_since": first.start}


def test_a_network_that_stopped_goes_on_as_a_branch(net):
    s, group = net.s, Group()
    for v in s.net.validators[2:]:
        v.down = True
    with pytest.raises(RuntimeError, match="no block committed"):
        s.net.step()
    genesis = group.genesis(read(s.net))
    b = group.network(genesis)
    for _ in range(3):
        b.step()
    assert b.height == genesis.start + 3


# -- check 15 --------------------------------------------------------------------------------------------------------------------------------

def test_a_node_replays_from_the_ancestors_snapshot_and_syncs_without_it(net, tmp_path):
    s, group = net.s, Group()
    genesis = group.genesis(read(s.net))
    b = group.network(genesis, directory=tmp_path)
    for _ in range(4):
        b.step()
    want = b.validators[0].app.info()
    b.restart(1)
    assert b.validators[1].app.info() == want
    bare = replace(genesis, origin=None)
    assert genesis_hash(bare) == genesis_hash(genesis) and bare == genesis
    # A replay from the start needs the snapshot, also of a node that has every block.
    held = BlockStore(tmp_path / "validator-1" / "application.sqlite", genesis.chain_id, "application", genesis.start)
    with pytest.raises(RecoveryError, match="ancestor.snapshot"):
        Application(genesis.chain_id, held, None, genesis=bare).load()
    waits = starts(bare)
    assert "of a height of" in waits.offer_snapshot(b"", genesis.start, genesis.branch.first_state)
    b.genesis = bare
    b.state_sync(2, source=0)
    assert b.validators[2].app.info() == want
    b.step()
    b.restart(2)  # it goes on from its own snapshot, and still knows nothing of the ancestor's
    assert b.validators[2].app.info() == b.validators[0].app.info() and b.validators[2].app.genesis.origin is None
    b.step()


def test_a_recovery_of_a_branch(net, tmp_path):
    """A branch that loses its last commit goes on as every network does (ADR 0007 §16), under the same name."""
    genesis = Group().genesis(read(net.s.net))
    b = Group().network(genesis, directory=tmp_path)
    for _ in range(3):
        b.step()
    for i in range(b.n):
        drop_extended_commit(tmp_path / f"validator-{i}")
        b.restart(i)
    with pytest.raises(RuntimeError, match="no block committed"):
        b.step()
    b.recover()
    assert b.genesis.recovery.height == genesis.start + 3 and record_hash(b.genesis) == record_hash(genesis)
    for _ in range(2):
        b.step()
    assert len({v.app.info()[1] for v in b.validators}) == 1
    with pytest.raises(GenesisError, match="heights of its own"):
        replace(b.genesis, recoveries=(replace(b.genesis.recovery, height=genesis.start),))


# -- check 16 ------------------------------------------------------------------------------------------------------------------------------------

class Branched(Members):
    """What :class:`Members` is, on a branch of one: its people come along, and its validators' keys are new."""

    def __init__(self, old: Members, params: ConsensusParams) -> None:
        self.vkeys = [key(f"branch-validator-{i}") for i in range(len(old.vkeys))]
        self.okeys, self.keys, self.params, self.nodes, self.blocks = old.okeys, old.keys, params, old.nodes, []
        h = "sha256:" + "0" * 64
        branch = Branch(Ancestor(NET, h, old.height, h, h), h, {"number": 1, "source_hash": h, "environment": environment.pinned()}, (),
                        GENESIS_HASH)
        self.genesis = replace(
            old.genesis, validators=tuple(Validator(raw(k), 10) for k in self.vkeys), params=params, branch=branch,
            validator_operators=tuple((raw(k).hex(), f"op-{i}", self.okeys[i].public) for i, k in enumerate(self.vkeys)))
        self.old = old.m.state
        self.m = first_machine(self.genesis, self.old)

    def machine(self):
        return machine_of(self.genesis)


@pytest.mark.parametrize("seed", [3, 4])
def test_after_random_events_both_sides_go_on_with_every_count_right(seed):
    """Members, validators, votes, leavings and returns: at every tenth height a branch is right, and one that starts then
    goes on through as many again. ``Chain.block`` recounts every index after each block."""
    rng, c = random.Random(seed), Members(6, term=80, n=7)
    kept = {f"op-{i}": k for i, k in enumerate(c.vkeys)}
    for step in range(150):
        random_events(rng, c, kept, step)
        if step % 10 == 9:
            new = Branched(c, c.params)
            assert not loose_ends(c.m.state, new.m.state)
            assert all(new.m.is_away(o) != o.startswith(("op-", "m-")) for o in new.m.state.operators)
    before = StateHasher().app_hash(c.m, GENESIS_HASH)
    b = Branched(c, c.params)
    theirs = {f"op-{i}": k for i, k in enumerate(b.vkeys)}
    events = 0
    for step in range(150, 300):
        events += random_events(rng, b, theirs, step)[0]
    assert StateHasher().app_hash(c.m, GENESIS_HASH) == before  # nothing of the ancestor moved
    for step in range(150, 200):
        random_events(rng, c, kept, step)
    assert events and b.height == c.height + 100
    assert not {k for k in b.m.state.validators} & set(b.m.state.ancestor_validator_keys)


@pytest.mark.parametrize("seed", [1, 2])
def test_after_random_work_every_height_can_be_branched_from(mock, monkeypatch, seed):
    """Workflows at every stage at once, some left alone, some finished; then work on both sides."""
    rng = random.Random(seed)
    tasks_ = [number_task(f"num-{i}") for i in range(40)]
    fed = build_federation(mock, tasks_, clock=True)
    todo, open_ = iter(tasks_), []

    def some_work(f_, steps: int, flows: list) -> None:
        for _ in range(steps):
            r = rng.random()
            try:
                if r < 0.35 or not flows:
                    flows.append((Flow(mock, next(todo), fed=f_), 0))
                elif r < 0.45:
                    f_.registry.advance(rng.randrange(1, 12))
                else:
                    i = rng.randrange(len(flows))
                    f, stage = flows[i]
                    [f.contribute, f.publish, f.reveal, f.submit][stage]()
                    flows[i] = (f, stage + 1)
                    if stage == 3:
                        flows.pop(i)
            except (RegistryError, TypeError, KeyError):  # too late for it, or on probation
                continue
    some_work(fed, 25, open_)
    app = fed.registry.orderer.app
    replay = Application(fed.registry.network_id, app.store, None, genesis=app.genesis)
    seen = 0

    def at(h: int) -> None:
        nonlocal seen
        if h % 3 and h != fed.registry.height - 1:
            return
        new = convert(replay.machine.state)
        assert not loose_ends(replay.machine.state, new)
        fair(new)
        seen += any(wf.ended_at is None for wf in replay.machine.state.workflows.values())
    replay.load(at)
    assert seen > 5
    genesis = Group().genesis(of(fed))
    there = federation(monkeypatch, mock, tasks_, genesis, clock=True)
    everybody_comes(there, genesis)
    mine: list = []
    some_work(there, 12, mine)
    some_work(fed, 8, open_)
    assert len(there.registry.state.workflows) >= 3
    for one in (fed, there):
        one.registry.machine.check_indexes()
        assert of(one).top.height == one.registry.height  # and replays alike


def shifted(c, start: int):
    """``c``, before its first block, on a branch at height ``start`` of a network in which nothing was."""
    empty, h = RegistryState(), "sha256:" + "0" * 64
    empty.height = start
    five = Governance(tuple((f"m-{i}", key(f"member-{i}").public) for i in range(5)), h, h)
    version = {"number": 1, "source_hash": h, "environment": environment.pinned()}
    c.genesis = replace(c.genesis, governance=c.genesis.governance or five,
                        branch=Branch(Ancestor(NET, h, start, h, h), h, version, (), GENESIS_HASH) if start else None)
    c.m = first_machine(c.genesis, empty) if start else machine_of(c.genesis)
    return c


def since_start(value, start: int):
    """Heights, counted from the start: here, every number from it on. An application's id has one in it."""
    if isinstance(value, dict):
        return {k: since_start(v, start) for k, v in value.items() if k != "application_id"}
    if isinstance(value, list):
        return [since_start(v, start) for v in value]
    return value - start if type(value) is int and value >= start else value


SEEN = ("validators", "validator_seats", "validator_served", "governance_members")


def test_terms_and_rules_run_from_a_branchs_own_start():
    """Seats, terms, members and changes of the rules: a branch does what a new network does, counted from its start."""
    start, seen = 700, []
    for at in (0, start):
        c, rows = shifted(Seats(5, seats=6, term=150), at), []
        first = c.m.state.validators[c.vkeys[0].public]
        assert (first["powers"], first["last_change"]) == ([[at + 1, 10]], at)
        assert c.m.state.validator_seats["5"]["empty_since"] == at and c.m.state.validator_seats["0"]["ends"] == at + 25
        new, last = None, at + 340
        while c.height < last:
            if c.height == at + 5:
                new = c.accepted("new", vkey=key("a new validator"))
            c.block()
            row = plain({n: getattr(c.m.state, n) for n in SEEN})
            rows.append(since_start(row, at or 10 ** 9))
        assert new
        v = shifted(Voting(), at)
        for _ in range(3):
            v.block()
        took = v.makes(min_members=6) - at
        assert v.m.rule("min_members") == 6 and v.m.params_at(at + took - 1).min_members == 5
        rules = {n: [[h - at, value] for h, value in held] for n, held in plain(v.m.state.rules_in_force).items() if n != "version"}
        seen.append((rows, took, plain({o: m["until"] - at for o, m in v.held.items()}), rules))
    one, two = seen
    for i, (a, b) in enumerate(zip(one[0], two[0])):
        assert a == b, i
    assert one[1:] == two[1:] and len(one[0]) == len(two[0])


def test_a_branch_starts_under_the_version_that_it_names_and_counts_on_from_it():
    start, h = 40, "sha256:" + "0" * 64
    c = shifted(Voting(), start)
    b = replace(c.genesis.branch, version={"number": 3, "source_hash": h, "environment": environment.pinned()})
    c.genesis = replace(c.genesis, branch=b)
    empty = RegistryState()
    empty.height = start
    c.m = first_machine(c.genesis, empty)
    assert c.m.version_next(start + 1) == b.version and c.m.version == 3
    nxt = {"number": 4, "source_hash": "sha256:" + "4" * 64, "environment": environment.pinned()}
    for number, match in ((3, "version"), (5, "version"), (2, "version")):
        c.refused("proposeRuleChange", c.proposal(changes=[{"name": "version", "from": b.version, "to": {**nxt, "number": number}}]), match)
    c.ok(("proposeRuleChange", c.proposal(changes=[{"name": "version", "from": b.version, "to": nxt}])))


# -- §3.3: what the check shows, and the commands -------------------------------------------------------------------------------------------------

def test_the_check_shows_what_the_ancestor_has_done_since(net):
    s, group = net.s, Group()
    ids = sorted(net.m().state.nodes)
    for _ in range(2):
        s.net.step()
    h = s.net.height - 1
    genesis = group.genesis(read(s.net, h))
    assert branching.check(genesis, read(s.net, h))["since_then_in_the_ancestor"] == []
    net.suspend_by_validators(ids[0])
    net.exit(ids[1])
    op = next(r.operator_id for n, r in net.m().state.nodes.items() if n not in ids[:2]
              and r.operator_id not in {net.m().state.nodes[i].operator_id for i in ids[:2]})
    net.ok(("leaveNetwork", build_leave_network(s.net_id, operator_id=op, operator_key=net.okey(op), number=1)))
    s.net.step()
    report = branching.check(genesis, read(s.net, h))
    got = {(r.get("node_id") or r["operator_id"], r["what"]) for r in report["since_then_in_the_ancestor"]}
    assert got == {(ids[0], "a suspension by the validators was made or changed"), (ids[1], "it exited"), (op, "it left the network")}
    assert report["problems"] == [] and report["not_signed"] == [] and report["the_copy_ends_at"] == s.net.height
    assert report["goes_along"]["nodes"] == len(ids) and report["ends"]["workflows_under_way"] == 1
    missing = replace(genesis, branch=replace(genesis.branch, signatures=genesis.branch.signatures[2:]))
    report = branching.check(missing, read(s.net, h))
    assert report["not_signed"] == [o for o, _ in genesis.branch.signatures[:2]] and "2 of 9 missing" in report["problems"][0]


def test_the_check_shows_what_was_lifted_changed_and_said(net):
    s = net.s
    ids = sorted(net.m().state.nodes)
    net.suspend(ids[0])
    s.net.step()
    h = s.net.height - 1
    rec = net.m().state.nodes[ids[0]]
    net.ok(("reinstateNode", build_reinstate(s.net_id, node_id=ids[0], operator_id=rec.operator_id, operator_key=net.okey(rec.operator_id),
                                             reason_hash=DOCUMENT, version=rec.operator_version)))
    other = net.m().state.nodes[ids[1]]
    net.ok(("rotateKey", build_rotate_key(s.net_id, node_id=ids[1], operator_id=other.operator_id,
                                          operator_key=net.okey(other.operator_id), new_key=key("n"), version=other.operator_version)))
    net.ok(("declareAffiliation", build_affiliation(s.net_id, operator_id=other.operator_id, operator_key=net.okey(other.operator_id),
                                                    group="acme", version=1)))
    third = next(o for o in sorted({r.operator_id for r in net.m().state.nodes.values()}) if o != other.operator_id)
    finding = build_affiliation_proposal(s.net_id, operator_id=s.net.validator_operator(0), operator_key=s.net.operator_key(0),
                                         subject=third, group="acme", evidence_hash=DOCUMENT, version=1, valid_until=s.net.height + 50)
    net.ok(("proposeAffiliation", finding))
    net.approve(proposal_id("proposeAffiliation", finding["body"]))
    s.net.step()
    got = {(r.get("node_id") or r["operator_id"], r["what"]) for r in branching.since(read(s.net, h))}
    assert got == {(ids[0], "the suspension by its operator was lifted"), (ids[1], "its key was changed"),
                   (other.operator_id, "it declared who it belongs to, or depends on"),
                   (third, "the validators found something about who it belongs to, or depends on")}


def cometbft_doc(genesis: Genesis) -> dict:
    """As CometBFT's ``init`` and this repository write it."""
    said = genesis.to_dict()
    return {"genesis_time": "2026-01-01T00:00:00Z", "chain_id": genesis.chain_id, "initial_height": "1", "app_hash": "",
            "consensus_params": {"block": {"max_bytes": "1", "max_gas": "-1"}, "abci": {"vote_extensions_enable_height": "1"}},
            "validators": [{"address": v.address, "pub_key": {"type": "tendermint/PubKeyEd25519",
                                                              "value": base64.b64encode(v.public_key).decode()},
                            "power": str(v.power), "name": ""} for v in genesis.validators],
            "app_state": {"dgi": {k: v for k, v in said.items() if k not in ("chain_id", "validators", "recoveries") and v is not None}}}


def test_the_commands_plan_sign_collect_and_check(cfg, tasks, tmp_path, capsys):  # noqa: F811
    pytest.importorskip("google.protobuf")
    from dgi.cli import main
    from dgi.cometbft.app import load_genesis

    s = Scenario(cfg, tasks, params=ConsensusParams(vote_extensions=True), operators=True, directory=tmp_path / "net")
    for _ in range(2):
        s.net.step()
    group, blocks, out = Group(), tmp_path / "net" / "validator-1" / "application.sqlite", tmp_path / "out"
    (tmp_path / "old.json").write_text(json.dumps(cometbft_doc(s.net.genesis)))
    (tmp_path / "choices.json").write_text(json.dumps(group.choices()))
    mine = ["--genesis", str(tmp_path / "old.json"), "--blocks", str(blocks)]

    def run(*args: str) -> tuple[int, str, str]:
        code = main(["branch", *args])
        got = capsys.readouterr()
        return code, got.out, got.err
    plan = ["plan", *mine, "--choices", str(tmp_path / "choices.json"), "--out", str(out)]
    code, _, err = run(*plan, "--height", str(s.net.height))
    assert code == 1 and "no block confirms" in err
    h = s.net.height - 1
    code, said, err = run(*plan, "--height", str(h))
    assert code == 0, err
    assert json.loads(said)["goes_along"]["nodes"] == len(s.machine().state.nodes)
    assert run(*plan, "--height", str(h))[0] == 1  # it writes over nothing
    genesis = load_genesis(out / "genesis.json")
    assert genesis.origin is not None and genesis.start == h and genesis.chain_id == json.loads(said)["network_id"]
    code, said, _ = run("check", *mine, "--branch", str(out / "genesis.json"))
    assert code == 1 and len(json.loads(said)["not_signed"]) == 9
    # Two groups sign copies of their own, which are then put together.
    copies = []
    for part, who in (("a", list(group.keys)[:5]), ("b", list(group.keys)[5:])):
        copies.append(tmp_path / f"{part}.json")
        copies[-1].write_text((out / "genesis.json").read_text())
        for o in who:
            group.keys[o].save(tmp_path / f"{o}.key")
            code, _, err = run("sign", *mine, "--branch", str(copies[-1]), "--operator-id", o, "--key", str(tmp_path / f"{o}.key"))
            assert code == 0, err
    assert run("collect", "--branch", str(out / "genesis.json"), str(copies[0]))[0] == 1
    code, said, _ = run("collect", "--branch", str(out / "genesis.json"), *map(str, copies))
    assert code == 0 and json.loads(said)["not_signed"] == []
    code, said, _ = run("check", *mine, "--branch", str(out / "genesis.json"))
    assert code == 0 and json.loads(said)["problems"] == []
    done = load_genesis(out / "genesis.json")
    assert asdict(done.branch.ancestor) == json.loads(said)["branch_of"]
    b = group.network(done, directory=tmp_path / "branch")
    for _ in range(3):
        b.step()
    # Every report reads a branch's ledger, and says whose branch it is.
    for report in ("governance", "admissions", "incidents", "dependencies"):
        code = main([report, "--genesis", str(out / "genesis.json"), "--blocks", str(tmp_path / "branch" / "validator-1" / "application.sqlite")])
        got = json.loads(capsys.readouterr().out)
        assert code in (0, 1) and got["branch_of"] == asdict(done.branch.ancestor), report
    code, _, err = run("check", *mine, "--branch", str(tmp_path / "old.json"))
    assert code == 1 and "is no branch's genesis" in err
    doc = json.loads((out / "genesis.json").read_text())
    beside = {"app_state": {"dgi": {**doc["app_state"]["dgi"], "environment": environment.pinned()}}}
    for change, match in (({"initial_height": "1"}, "initial_height"), ({"app_hash": ""}, "app_hash"), (beside, "environment")):
        (out / "genesis.json").write_text(json.dumps({**doc, **change}))
        code, _, err = run("check", *mine, "--branch", str(out / "genesis.json"))
        assert code == 1 and match in err


"""What a trial has shown (ADR 0020 §3.4 items 18 to 20), on a ledger of three days with everything in it that the design asks for."""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from pathlib import Path

import pytest

pytest.importorskip("google.protobuf")  # dgi trial reads a CometBFT network's genesis

from test_founding import MEMBERS, VALIDATORS, key, people, signed

from dgi import environment, founding, trial_report, versions
from dgi.admission import application_id, build_application, build_vote
from dgi.canonical import hash_value
from dgi.cli import main
from dgi.config import _key, build_federation, load_config
from dgi.consensus import SIGN_GENESIS, Recovery, add_signatures, signed_record
from dgi.incidents import build_contain, build_release
from dgi.operator_keys import build_operator_key_rotation
from dgi.orderer import Application, Block, BlockStore, encode_operation
from dgi.registry import CODE_APPLIED
from dgi.rule_changes import (
    build_change_vote,
    build_ready,
    build_review,
    build_rule_change,
    change_id,
)
from dgi.tasks import load_tasks
from dgi.trial_report import EXERCISES, PlanError, _said, read_plan, trial, witness
from dgi.validators import (
    address_of,
    build_affiliation,
    build_approval,
    build_exit,
    build_removal_proposal,
    build_rotation,
    power_at,
    proposal_id,
)

ROOT = Path(__file__).resolve().parent.parent
DAY = 2 * trial_report.HOUR  # shorter than a real one: what conftest checks after every block takes most of the time here
T0, STEP, H = 1_830_297_600_000, 50_000, hash_value("x")  # a midnight; milliseconds a block takes
NOW = ("v0", "v1", "v2", "eve")  # who has a validator once one was admitted and one removed
PERIODS = {"application_notice": 3, "validator_trial": 6, "setting_notice": 3, "setting_voting": 3, "setting_wait": 3,
           "rule_notice": 4, "rule_voting": 4, "rule_wait": 4}


class Chain:
    """A network of four validators: each block is made here, with its time and whoever signed the one before."""

    def __init__(self, path: Path, config, tasks) -> None:
        made = {**people(), "name": "trial", "genesis_time": "2027-12-31T00:00:00Z", "document": H, "constitution": H, "member_criteria": H,
                "validator_criteria": H, "params": PERIODS,
                "checker_operators": [{"operator_id": o, "public_key": _key(config, None, f"operator-{o}").public}
                                      for o in sorted({o for _, o in config.checkers})]}
        self.genesis = founding.plan(made)
        self.genesis = signed(self.genesis, *(o for o, _ in self.genesis.checker_operators))
        self.genesis = add_signatures(self.genesis, {
            o: _key(config, None, f"operator-{o}").sign(self.genesis.chain_id, SIGN_GENESIS, signed_record(self.genesis, o))
            for o, _ in self.genesis.checker_operators})
        self.network_id, self.path, self.at, self.silent = self.genesis.chain_id, path, T0, set()
        self.app = Application(self.network_id, BlockStore(path, self.network_id, "application"), None, genesis=self.genesis)
        self.given, self.config, self.tasks = config, replace(config, network_id=self.network_id), tasks

    @property
    def m(self):
        return self.app.machine

    @property
    def height(self) -> int:
        return self.app.info()[0]

    # what a LocalRegistry asks of an ordering layer
    def execute(self, tx: str):
        return self.block([tx])[0]

    def advance(self, blocks: int = 1) -> None:
        for _ in range(blocks):
            self.block([])

    def block(self, txs: list[str], step: int = STEP) -> list:
        top, app_hash = self.app.info()
        self.at += step
        signers = tuple(sorted(v["address"] for v in self.m.state.validators.values() if power_at(v, top) > 0 and v["operator_id"] not in self.silent))
        found, _ = self.app.finalize_block(Block(self.network_id, top + 1, self.app.last_block_hash, app_hash, 0, tuple(txs),
                                                 signers=signers if top else (), time_ms=self.at))
        self.app.commit()
        return found

    def does(self, *ops: tuple[str, dict]) -> None:
        for r in self.block([encode_operation(self.network_id, op, payload) for op, payload in ops]):
            assert r.code == CODE_APPLIED, r.log

    def run_until(self, at: int) -> None:
        while self.at < at:
            self.block([])

    def federation(self, monkeypatch):
        """AI nodes of operators that the genesis doesn't name, and somebody who asks them."""
        monkeypatch.setenv("DGI_ORDERER", "cometbft")
        monkeypatch.setattr("dgi.cometbft.orderer.start_network_orderer", lambda *a, **kw: self)
        monkeypatch.setattr("dgi.config._key", lambda _, state_dir, name: _key(self.given, state_dir, name))  # the keys that the genesis names
        return build_federation(self.config, self.tasks)

    # votes
    def validators_pass(self, operation: str, payload: dict, by: tuple[str, ...] = ("v0", "v1", "v2")) -> None:
        pid = proposal_id(operation, payload["body"])
        self.does((operation, payload))
        self.does(*[("approveValidatorChange", build_approval(self.network_id, proposal_id=pid, validator_key=key(f"validator of {o}"))) for o in by])

    def change(self, number: int, change: dict) -> None:
        n = self.network_id
        p = build_rule_change(n, operator_id="m0", operator_key=key("m0"), number=number, changes=[change], document_hash=H)
        cid = change_id(p["body"])
        self.does(("proposeRuleChange", p))
        self.does(*[("reviewRuleChange", build_review(n, operator_id=o, operator_key=key(o), change_id=cid, review_hash=H)) for o in ("m1", "m2")])
        self.advance(4)
        self.does(*[("voteOnRuleChange", build_change_vote(n, operator_id=o, operator_key=key(o), change_id=cid, number=1, vote="yes"))
                    for o in (*NOW, *MEMBERS)])
        while not self.m.state.rule_changes[cid]["accepted"]:
            self.block([])
        if change["name"] == "version":
            self.does(*[("declareReady", build_ready(n, operator_id=o, operator_key=key(o), change_id=cid, number=1, version=change["to"])) for o in NOW])
        while cid in self.m.state.rule_changes:
            self.block([])


def _admit(c: Chain, affiliation: dict) -> None:
    p = build_application(c.network_id, operator_id="eve", operator_key=key("eve"), validator_key=key("validator of eve"), power=1, number=1,
                          criteria_hash=H, disclosure_hash=H, valid_until=c.height + 500, affiliation=affiliation)
    c.does(("applyValidator", p))
    c.advance(4)
    c.does(*[("voteOnApplication", build_vote(c.network_id, application_id=application_id(p["body"]), validator_key=key(f"validator of {o}"), number=1))
             for o in VALIDATORS])
    c.advance(12)


def _everything(c: Chain, patch) -> dict:
    """Three days with all ten exercises. What the people who did them write down."""
    n, hosts = c.network_id, {"v0": ("one.example", "xa"), "v1": ("two.example", "xa"), "v2": ("three.example", "xb"), "v3": ("four.example", "xb")}

    def says(o: str, where: tuple[str, str], k=None) -> dict:
        return build_affiliation(n, operator_id=o, operator_key=k or key(o), group=None, version=1, dependencies={"hosting": [where[0]], "region": [where[1]]})
    c.does(*[("declareAffiliation", says(o, where)) for o, where in hosts.items()])
    c.advance(2)
    begins = c.height
    # Work, and somebody who was not there at the start.
    fed = c.federation(patch)
    done = [fed.workflow.run(task) for task in c.tasks]
    assert all(r.ran for r in done)
    # One that was drawn. Who is drawn follows from the network's name, which every change of the source changes.
    node = min(n for r in done for n in r.roles.values())
    newcomer = fed.nodes[node].spec.operator_id
    # A key is replaced.
    c.does(("rotateOperatorKey", build_operator_key_rotation(n, operator_id=newcomer, operator_key=fed.operator_keys[newcomer], new_key=key("newer"))))
    # A validator is admitted, and then another is removed.
    _admit(c, says("eve", ("five.example", "xb")))
    gone = key("validator of v3").public
    c.validators_pass("proposeValidatorRemoval", build_removal_proposal(
        n, operator_id="v0", operator_key=key("v0"), validator_key=gone, action="remove", last_change=c.m.state.validators[gone]["last_change"],
        valid_until=c.height + 50, reason_code="other", evidence_hash=H), ("v0", "v1", "v2", "v3"))
    c.advance(4)
    # A rule, and a new version of the software.
    c.change(1, {"name": "validator_trial", "from": 6, "to": 7})
    two = {"number": 2, "source_hash": versions.RUNNING, "environment": environment.pinned()}
    c.change(2, {"name": "version", "from": c.m.rule("version"), "to": two})
    # An incident.
    common = {"operator_id": "v0", "operator_key": key("v0"), "incident_id": "inc-1", "reason_hash": H, "authority": "validators"}
    c.validators_pass("containNodes", build_contain(n, **common, nodes={node: c.m.state.nodes[node].validators_version}, roles=["review"],
                                                    reason_code="malfunction", until=c.height + 60, valid_until=c.height + 50))
    c.advance(5)
    c.validators_pass("releaseNodes", build_release(n, **common, nodes={node: c.m.state.nodes[node].validators_version}, reason_code="resolved",
                                                    valid_until=c.height + 50))
    # A provider is off for an hour, and then another validator is gone for a day.
    off = c.at + STEP
    c.silent = {"v1"}
    c.run_until(off + 70 * 60_000)
    c.silent = set()
    c.advance(3)
    c.silent = {"v2"}
    c.run_until(c.at + DAY + 20 * STEP)
    c.silent = set()
    c.advance(5)
    # All stop for half an hour.
    stopped = c.at
    c.stop_point = c.height
    c.block([], step=30 * 60_000)
    c.run_until(T0 + 3 * DAY)
    return {"from_height": begins, "until_height": c.height,
            "stops": [{"from": _said(stopped), "until": _said(stopped + 31 * 60_000), "why": "recovery"}],
            "exercises": {**{name: {"by": "ada"} for name in EXERCISES}, "newcomer": {"by": "ada", "operator_id": newcomer},
                          "provider_off": {"by": "ada", "provider": "two.example", "from": _said(off), "until": _said(off + 65 * 60_000)}}}


@pytest.fixture(scope="module")
def ledger(tmp_path_factory):
    """The chain, its blocks, its genesis as it is after the recovery, the plan, and the word of each validator."""
    with pytest.MonkeyPatch.context() as patch:
        config = load_config(ROOT / "configs" / "pool-mock.toml")
        tasks = [t for t in load_tasks(ROOT / "benchmarks" / "phase1-smoke.jsonl") if t.task_id in ("math-001", "general-001")]
        c = Chain(tmp_path_factory.mktemp("trial") / "application.sqlite", config, tasks)
        patch.setattr(versions, "KNOWN", {1: (versions.RUNNING,), 2: ()})  # the next release, which knows both
        plan = _everything(c, patch)
    at = c.app.store.get(c.stop_point)
    after = copy.copy(c.genesis)
    # Set from outside: a recovery needs vote extensions, whose reports only real validators' blocks carry.
    object.__setattr__(after, "recoveries", (Recovery(1, c.stop_point, at["block_hash"], at["app_hash"]),))
    said = [witness(c.genesis, c.path, plan["until_height"], o) for o in ("v0", "v1", "v2", "eve")]
    return c, after, plan, said


@pytest.fixture
def report(ledger, monkeypatch):
    """The report. Two short days are enough here, the stand-in stands for the real beacon, and the nodes' models count as real."""
    c, after, plan, said = ledger
    monkeypatch.setattr(versions, "KNOWN", {1: (versions.RUNNING,), 2: ()})
    monkeypatch.setattr(trial_report, "DAYS", 2)
    monkeypatch.setattr(trial_report, "DAY", DAY)
    monkeypatch.setattr(trial_report, "quicknet", lambda: None)
    real = trial_report._Trial._operations

    def as_if_real(self, *a):
        real(self, *a)
        self.models = {n: "self-hosted" for n in self.models}
    monkeypatch.setattr(trial_report._Trial, "_operations", as_if_real)

    def made(changes=lambda plan: plan, genesis=after, witnesses=said, blocks=None) -> dict:
        plan_ = changes(json.loads(json.dumps(plan)))
        return trial(genesis, c.app.store.records() if blocks is None else blocks, read_plan(plan_), witnesses)
    return made


def test_a_trial_with_everything_passes(report, ledger):
    r = report()
    assert r["flags"] == []
    assert set(r["exercises"]) == set(EXERCISES) and all(e["done"] for e in r["exercises"].values())
    found = {name: e["on_the_ledger"] for name, e in r["exercises"].items()}
    assert [e["operator_id"] for e in found["validator_admitted"]] == ["eve"] and [e["operator_id"] for e in found["validator_removed"]] == ["v3"]
    assert [e["operator_id"] for e in found["validator_away"]] == ["v2"] and found["validator_away"][0]["hours"] == 2
    assert found["provider_off"][0]["validators"] == [address_of(key("validator of v1").public)]
    assert len(found["rule_changed"]) == len(found["new_release"]) == 1 and found["incident"][0]["incident_id"] == "inc-1"
    assert found["recovery"] == [{"after_height": ledger[0].stop_point}]
    assert r["work"]["asked"] == 2 and r["work"]["without_reason"] == [] and r["steadiness"]["permille"] == 1000 and r["steadiness"]["gaps"] == []
    assert all(d["owners"] >= 4 for d in r["who"].values()) and [d["providers"] for d in r["who"].values()][-1] == [
        "five.example", "one.example", "three.example", "two.example"]


def without(name: str):
    return lambda plan: {**plan, "exercises": {k: v for k, v in plan["exercises"].items() if k != name}}


@pytest.mark.parametrize("name", EXERCISES)
def test_an_exercise_that_nobody_says_was_done_is_missing(report, name):
    flags = report(without(name))["flags"]
    assert len(flags) == 1 and EXERCISES[name] in flags[0], flags


def _until(seconds: int):
    def change(plan: dict) -> dict:
        plan["exercises"]["provider_off"]["until"] = _said(trial_report._time(plan["exercises"]["provider_off"]["until"]) + seconds * 1000)
        return plan
    return change


@pytest.mark.parametrize("change, name", [
    (lambda p: {**p, "exercises": {**p["exercises"], "newcomer": {"by": "ada", "operator_id": "nobody"}}}, "newcomer"),
    (lambda p: {**p, "exercises": {**p["exercises"], "newcomer": {"by": "ada", "operator_id": "v0"}}}, "newcomer"),
    (lambda p: {**p, "exercises": {**p["exercises"], "provider_off": {**p["exercises"]["provider_off"], "provider": "one.example"}}}, "provider_off"),
    (lambda p: {**p, "exercises": {**p["exercises"], "provider_off": {**p["exercises"]["provider_off"], "provider": "none.example"}}}, "provider_off"),
    (_until(7 * 60), "provider_off"),  # it was back before that
    (_until(-10 * 60), "provider_off"),  # less than an hour
])
def test_what_the_ledger_does_not_bear_out_does_not_count(report, change, name):
    flags = report(change)["flags"]
    assert flags == [f"not done: {EXERCISES[name]} (the ledger doesn't show it)"]


def test_a_provider_that_is_not_back_yet(report, ledger):
    c, _, plan, _ = ledger
    until = trial_report._time(plan["exercises"]["provider_off"]["until"])
    flags = report(blocks=[r for r in c.app.store.records() if r["time_ms"] <= until + 2 * STEP])["flags"]
    assert f"not done: {EXERCISES['provider_off']} (the ledger doesn't show it)" in flags


def test_who_was_there_at_the_start_is_no_newcomer(report, ledger, monkeypatch):
    who = ledger[2]["exercises"]["newcomer"]["operator_id"]
    monkeypatch.setattr(trial_report, "signers", lambda genesis: {who: "ed25519:x"})
    assert f"not done: {EXERCISES['newcomer']} (the ledger doesn't show it)" in report()["flags"]


def test_who_leaves_or_replaces_its_key_was_not_removed(ledger):
    c, *_ = ledger
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(versions, "KNOWN", {1: ()})
        other = Chain(c.path.with_name("leaving.sqlite"), replace(c.config, network_id="x"), c.tasks)
        n, old = other.network_id, key("validator of v0")
        _admit(other, build_affiliation(n, operator_id="eve", operator_key=key("eve"), group=None, version=1))
        rows = other.m.state.validators
        other.does(("rotateValidatorKey", build_rotation(n, operator_id="v0", operator_key=key("v0"), validator_key=old.public, new_key=key("newer v0"),
                                                                   last_change=rows[old.public]["last_change"])))
        mine = key("validator of eve").public
        other.does(("exitValidator", build_exit(n, operator_id="eve", operator_key=key("eve"), validator_key=mine, last_change=rows[mine]["last_change"])))
        other.advance(5)
        assert rows[mine]["status"] == rows[old.public]["status"] == "exited"
        plan = read_plan({"from_height": 1, "until_height": other.height, "stops": [], "exercises": {}})
        found = trial(other.genesis, other.app.store.records(), plan)["exercises"]
    assert found["validator_removed"]["on_the_ledger"] == [] and len(found["key_replaced"]["on_the_ledger"]) == len(found["validator_admitted"]["on_the_ledger"]) == 1


def test_a_recovery_is_in_the_genesis_that_everybody_has_afterwards(report, ledger):
    assert report(genesis=ledger[0].genesis)["flags"] == [f"not done: {EXERCISES['recovery']} (the ledger doesn't show it)"]


def test_what_was_before_the_trial_began_again_does_not_count(report, ledger):
    """Item 20: after a change of a rule the 30 days start again, and so do the exercises that must be done."""
    flags = report(lambda p: {**p, "from_height": ledger[0].stop_point - 100})["flags"]
    for name in ("newcomer", "key_replaced", "validator_admitted", "validator_removed", "rule_changed", "new_release", "incident", "provider_off"):
        assert f"not done: {EXERCISES[name]} (the ledger doesn't show it)" in flags, name
    assert "nobody asked for work" in flags and any(f.startswith(("it ran for 0", "it ran for 1")) for f in flags)


def test_minutes_without_a_block(report, ledger):
    """The stop of half an hour, if nobody had announced it: more than 1% of three short days."""
    r = report(lambda p: {**p, "stops": []})
    assert r["flags"] == [f"{r['steadiness']['without_a_block']} of {r['steadiness']['minutes']} minutes outside the planned stops had no block: more than 1%"]
    assert 28 <= r["steadiness"]["without_a_block"] <= 30 and [g["seconds"] for g in r["steadiness"]["gaps"]] == [1800]


def test_nobody_is_away_while_the_whole_network_stands_still(report, ledger):
    rows = {a["operator_id"]: a for a in report()["away"]}
    assert rows["v0"] == {"operator_id": "v0", "longest_seconds": 0, "now_away_seconds": 0}
    assert 2 * 3600 <= rows["v2"]["longest_seconds"] < 3 * 3600 and 4200 <= rows["v1"]["longest_seconds"] < 4500


def test_who_gives_its_word_on_the_blocks(report, ledger):
    c, _, plan, said = ledger
    assert report(witnesses=said[1:])["flags"] == ["no word yet on the blocks that they have from v0"]
    for change, words in (({"app_hash": H}, "has another block"), ({"block_hash": H}, "has another block"), ({"network_id": "other"}, "another network"),
                          ({"height": plan["until_height"] + 9}, "which isn't among these blocks")):
        flags = report(witnesses=[{**said[0], **change}, *said[1:]])["flags"]
        assert len(flags) == 1 and words in flags[0], flags
    early = witness(c.genesis, c.path, 40, "v0")
    assert early["height"] == 40 and report(witnesses=[early, *said[1:]])["flags"] == ["the node of v0 ended at height 40, before the last"]
    assert witness(c.genesis, c.path, 10**9, "v0")["height"] == c.height


def test_a_trial_that_goes_on(report, ledger):
    c, *_ = ledger
    flags = report(lambda p: {**p, "until_height": c.height + 1000})["flags"]
    assert flags == [f"it isn't over: the last block here is {c.height}, and it ends with {c.height + 1000}",
                     *[f"the node of {o} ended at height {c.height}, before the last" for o in ("v0", "v1", "v2", "eve")]]
    with pytest.raises(ValueError, match="from which the trial counts"):
        report(lambda p: {**p, "from_height": c.height + 1, "until_height": c.height + 2})


def test_who_took_part(ledger, monkeypatch):
    """Without the help of the fixture: the stand-in beacon, the mock models and the days are all named."""
    c, after, plan, said = ledger
    monkeypatch.setattr(versions, "KNOWN", {1: (versions.RUNNING,), 2: ()})
    monkeypatch.setattr(trial_report, "DAY", DAY)
    flags = trial(after, c.app.store.records(), read_plan(plan), said)["flags"]
    assert len(flags) == 3 and flags[0].startswith(("it ran for 2.", "it ran for 3.")) and flags[1] == "its beacon isn't drand's quicknet" and "no real model" in flags[2]
    monkeypatch.setattr(trial_report, "OWNERS", 5)
    monkeypatch.setattr(trial_report, "PROVIDERS", 5)
    monkeypatch.setattr(trial_report, "COUNTRIES", 3)
    flags = trial(after, c.app.store.records(), read_plan(plan), said)["flags"]
    assert [f.split(" by what")[0] for f in flags[2:5]] == ["fewer than 5 owners of validators", "fewer than 5 providers", "fewer than 3 countries"]


def test_work_without_a_result_needs_a_reason(ledger, monkeypatch):
    """A requester that goes away after the last role leaves its workflow open for good, and so does one whose checkers stay away."""
    c, *_ = ledger
    with pytest.MonkeyPatch.context() as patch:
        other = Chain(c.path.with_name("other.sqlite"), replace(c.config, network_id="x"), c.tasks)
        fed = other.federation(patch)
        other.block([])
        fed.workflow.checkers = []
        with pytest.raises(ValueError, match="not settled"):
            fed.workflow.run(next(t for t in c.tasks if t.task_id == "math-001"))
        patch.setattr(fed.workflow.registry, "submit_synthesis", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))
        with pytest.raises(KeyboardInterrupt):
            fed.workflow.run(next(t for t in c.tasks if t.task_id == "general-001"))
        other.block([])
    plan = read_plan({"from_height": 1, "until_height": other.height, "stops": [], "exercises": {}})
    r = trial(other.genesis, other.app.store.records(), plan)
    assert r["work"]["asked"] == 2 and r["work"]["ended"] == {"no reason": 2}
    assert sorted(w["waits_for_checkers"] for w in r["work"]["without_reason"]) == [False, True]
    assert "2 workflows have no result, and no reason on the ledger" in r["flags"]


@pytest.mark.parametrize("bad, words", [
    ([], "a plan is"), ({"from_height": 1}, "a plan is"), ({"from_height": 0}, "are heights"), ({"from_height": 9, "until_height": 9}, "are heights"),
    ({"stops": [{"from": "2027-06-01T12:00:00Z"}]}, "stops is a list"), ({"stops": [{"from": "soon", "until": "later", "why": "x"}]}, "is no time"),
    ({"stops": [{"from": "2027-06-01T12:00:00Z", "until": "2027-06-01T11:00:00Z", "why": "x"}]}, "ends after it begins"),
    ({"exercises": {"fun": {"by": "ada"}}}, "exercises are by name"), ({"exercises": {"incident": {}}}, "incident is"),
    ({"exercises": {"newcomer": {"by": "ada"}}}, "newcomer is"), ({"exercises": {"incident": {"by": ""}}}, "incident is")])
def test_a_plan_that_says_something_else(bad, words):
    good = {"from_height": 1, "until_height": 2, "stops": [], "exercises": {}}
    said = bad if isinstance(bad, list) or bad == {"from_height": 1} else {**good, **bad}
    with pytest.raises(PlanError, match=words):
        read_plan(said)


def test_blocks_without_times_are_no_trial(ledger):
    plan = read_plan({"from_height": 1, "until_height": 2, "stops": [], "exercises": {}})
    with pytest.raises(ValueError, match="have no times"):
        trial_report._Trial(ledger[0].genesis, plan, set()).block({"height": 1, "block_hash": H, "app_hash": H}, None)


def test_the_files_of_the_trial_fit():
    """``docs/trial``: the settings make a network that isn't public, and leave time for all that has to be done in 30 days."""
    given, hours = json.loads((ROOT / "docs" / "trial" / "genesis-choices.json").read_text()), 1.5 / 3600
    who = people()
    g = founding.plan({**given, **{t: H for t in ("document", "constitution", "member_criteria", "validator_criteria")}, "validators": who["validators"],
                       "members": who["members"][:3], "checker_operators": [{k: m[k] for k in ("operator_id", "public_key")} for m in who["members"][:2]]})
    p = g.params
    assert g.chain_id.startswith("dgi-trial-1-") and not g.public and g.beacon == trial_report.quicknet()
    assert (p.rule_notice + p.rule_voting + p.rule_wait) * hours < 5 * 24 and (p.application_notice + p.validator_trial) * hours < 2 * 24
    plan = read_plan(json.loads((ROOT / "docs" / "trial" / "plan.example.json").read_text()))
    assert set(plan["exercises"]) == set(EXERCISES) and 31 * 24 < (plan["until"] - plan["from"]) * hours < 33 * 24


def test_the_commands(ledger, tmp_path, capsys, monkeypatch):
    c, _, plan, said = ledger
    monkeypatch.setattr(versions, "KNOWN", {1: (versions.RUNNING,), 2: ()})
    founding.write(tmp_path / "genesis.json", c.genesis)
    (tmp_path / "plan.json").write_text(json.dumps(plan))
    common = ["--genesis", str(tmp_path / "genesis.json"), "--blocks", str(c.path), "--plan", str(tmp_path / "plan.json")]
    for o in ("v0", "v1"):
        assert main(["trial", "witness", *common, "--operator-id", o]) == 0
        (tmp_path / f"{o}.json").write_text(capsys.readouterr().out)
    assert json.loads((tmp_path / "v0.json").read_text()) == said[0]
    assert main(["trial", "report", *common, "--witness", str(tmp_path / "v0.json"), str(tmp_path / "v1.json")]) == 1
    r = json.loads(capsys.readouterr().out)
    assert "no word yet on the blocks that they have from eve, v2" in r["flags"]
    assert main(["trial", "witness", *common[:2], "--blocks", str(tmp_path / "none"), *common[4:], "--operator-id", "x"]) == 1
    assert "no " in capsys.readouterr().err

"""Who contributed what (ADR 0019 §3.1, check 1 of §6)."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest
from branches import Group, federation
from test_branch import everybody_comes, of
from test_commit_reveal import Run
from test_containment import World, _pass, stop
from test_copies import make  # noqa: F401  (a fixture)
from test_sealed_answers import _commit, _reveal, _score_all
from test_settlement import OPEN, Flow, code_task, condition_task, number_task
from test_statements import Speaking
from test_third_solver_blind import Flow as Claimed
from test_third_solver_blind import different, right
from test_third_solver_blind import federation as confirmed

from dgi import schemas
from dgi.cli import main
from dgi.config import build_federation, load_config
from dgi.consensus import ConsensusParams, Genesis
from dgi.contributions_report import (
    GOVERNANCE,
    ITSELF,
    OTHERS,
    UNKNOWN,
    contributions,
)
from dgi.keys import KeyPair
from dgi.orderer import encode_operation
from dgi.providers import MockProvider
from dgi.registry import build_missed_synthesis, build_withdrawal_request
from dgi.simnet import SimulatedNetwork
from dgi.tasks import load_tasks
from dgi.validators import build_affiliation, build_exit

ROOT = Path(__file__).resolve().parent.parent
WHOLE = 10**9  # one period for everything


@pytest.fixture(scope="module")
def cfg():
    return load_config(ROOT / "configs" / "pool-mock.toml")


@pytest.fixture(scope="module")
def math_tasks():
    return load_tasks(ROOT / "benchmarks" / "math-120.jsonl")[:8]


@pytest.fixture(scope="module")
def unchecked():
    return load_tasks(ROOT / "benchmarks" / "nocheck-confirm.jsonl")[:6]


def shows(fed, period: int = WHOLE) -> dict:
    app = fed.registry.orderer.app
    return contributions(app.genesis, app.store.records(), period)


def only(report: dict) -> dict:
    [p] = report["periods"]
    return p


def work_of(rows: dict) -> Counter:
    """(role, what) -> how many, of all owners and whomever the work was for."""
    out: Counter = Counter()
    for row in rows["owners"].values():
        for roles in row.get("work", {}).values():
            for role, counts in roles.items():
                out.update({(role, what): n for what, n in counts.items()})
    return out


def by_role(row: dict, whose: str) -> dict:
    return row.get("work", {}).get(whose, {})


def closes(report: dict) -> None:
    """Each role that was given is done, given up, closed or open, and each that was done is judged once, or waits."""
    judged = ("passed", "passed_in_part", "failed", "withheld", "right", "wrong", "unclear", "no_check", "no_result")
    ended = ("done", "closed", "withdrawn", "no_answer", "missed_deadline", "unavailable", "suspended", "exited", "revoked", "contained")
    total = Counter()
    for p in report["periods"]:
        for (_, what), n in work_of(p).items():
            total[what] += n
    waits = Counter()
    for c in report["open"].values():
        waits.update(c)
    assert total["given"] == sum(total[w] for w in ended) + waits["roles"]
    assert total["done"] == sum(total[w] for w in judged) + waits["done_and_not_judged"]


# -- counted by hand ------------------------------------------------------------------------------------------------------------

def test_a_workflow_counted_by_hand(cfg):
    f = Flow(cfg, number_task(answer="5", reference="5")).contribute()
    f.publish().reveal()
    f.submit()
    wf, nodes = f.wf, f.reg.state.nodes
    asks = f.reg.state.requester_operators[wf.body["requester_id"]]
    said = wf.syntheses[0]["record"]["review"]["verdict"]
    want: dict = {asks: {"requests": {"with_a_check": 1, "answers_passed": 2}}}
    for role, came in (("hypothesis", "passed"), ("derivation", "passed"), ("review", {"accept": "right", "reject": "wrong"}[said])):
        op = nodes[wf.holder(role)["node_id"]].operator_id
        whose = want.setdefault(op, {}).setdefault("work", {}).setdefault(ITSELF if op == asks else OTHERS, {})
        whose[role] = {"given": 1, "done": 1, came: 1}
    r = shows(f.fed)
    assert only(r)["owners"] == want and r["open"] == {}
    assert only(r)["unknown_requesters"] == only(r)["unknown_validators"] == {}
    closes(r)


def test_a_false_answer_key_shows_at_its_requester(cfg):
    f = Flow(cfg, number_task(answer="5", reference="6")).contribute()
    f.publish().reveal()
    r = shows(f.fed)
    asks = f.reg.state.requester_operators[f.wf.body["requester_id"]]
    assert only(r)["owners"][asks]["requests"] == {"with_a_check": 1, "answers_failed": 2}
    assert work_of(only(r))["hypothesis", "failed"] == work_of(only(r))["derivation", "failed"] == 1
    assert sum(c["done_and_not_judged"] for c in r["open"].values()) == 1  # the review, until the synthesis
    closes(r)


def test_a_reviewer_that_said_unclear_was_neither_right_nor_wrong(cfg):
    class Unsure(MockProvider):
        def review(self, task, hypothesis):
            return {"verdict": "unclear", "concerns": []}

    task = number_task()
    fed = build_federation(cfg, [task], clock=True, providers={
        c.spec.node_id: Unsure(c.spec.model.model_id, c.spec.model.family, error_rate=0) for c in cfg.nodes})
    f = Flow(cfg, task, fed=fed).contribute()
    f.publish().reveal()
    f.submit()
    got = work_of(only(shows(fed)))
    assert got["review", "unclear"] == 1 and not got["review", "right"] + got["review", "wrong"]


def test_a_partial_check_and_one_that_gave_nothing_are_told_apart(cfg):
    f = Flow(cfg, condition_task()).contribute()
    f.publish().reveal()
    f.submit()
    got = work_of(only(shows(f.fed)))
    assert got["hypothesis", "passed_in_part"] == got["derivation", "passed_in_part"] == got["review", "no_result"] == 1
    f = Flow(cfg, code_task(), attest=False, checker_operators=OPEN).contribute()
    f.publish().reveal()
    nothing = {role: {"outcome": "skipped", "method": "pytest", "detail": "", "complete": False} for role in f.cr["attest_roles"]}
    for i in range(2):
        f.attest(f"c-{i}", f.add_checker(f"c-{i}", f"c-op-{i}"), nothing)
    f.submit()
    r = shows(f.fed)
    got = work_of(only(r))
    assert got["hypothesis", "no_result"] == got["derivation", "no_result"] == got["review", "no_result"] == 1
    assert {op: row["attestations"] for op, row in only(r)["owners"].items() if "attestations" in row} == \
        {"c-op-0": 1, "c-op-1": 1}
    closes(r)


# -- against the ledger's own records, which other code counts ------------------------------------------------------------------

def test_it_agrees_with_the_performance_records_and_the_periods_add_up(cfg, math_tasks, unchecked):
    tasks = math_tasks + unchecked[:4]
    fed = build_federation(cfg, tasks)
    for t in tasks:
        fed.workflow.run(t)
    s, r = fed.registry.state, shows(fed)
    got, owner = Counter(), {n: rec.operator_id for n, rec in s.nodes.items()}
    asks = s.requester_operators[fed.requester.requester_id]
    want: Counter = Counter()
    for node, roles in s.records["contribution"].items():
        for role, kinds in roles.items():
            for c in kinds.values():
                want.update({(owner[node], role, "done"): c["contributions"], (owner[node], role, "passed"): c["passed_complete_check"],
                             (owner[node], role, "passed_in_part"): c["passed_partial_check"], (owner[node], role, "failed"): c["failed_check"]})
    for node, kinds in s.records["review"].items():
        for c in kinds.values():
            want.update({(owner[node], "review", "done"): c["reviews"],
                         (owner[node], "review", "right"): c["correct_rejections"] + c["correct_accepts"],
                         (owner[node], "review", "wrong"): c["missed_errors"] + c["false_rejections"]})
    given = Counter()
    for op, row in only(r)["owners"].items():
        assert set(row.get("work", {})) <= ({ITSELF} if op == asks else {OTHERS})
        for roles in row.get("work", {}).values():
            for role, counts in roles.items():
                given[op] += counts.get("given", 0)
                got.update({(op, role, w): counts.get(w, 0) for w in ("done", "passed", "passed_in_part", "failed", "right", "wrong")})
    assert +got == +want and any(k[2] == "failed" for k in +got) and any(k[2] == "wrong" for k in +got)
    assert +given == Counter({op: sum(c["assigned"] for n, c in s.records["liveness"].items() if owner[n] == op) for op in set(owner.values())})
    closes(r)

    small = shows(fed, 7)
    assert [p["from"] for p in small["periods"]] == [1 + 7 * (p["number"] - 1) for p in small["periods"]]
    assert small["periods"][-1]["to"] == small["height"] or small["periods"][-1]["over"]
    total: Counter = Counter()
    for p in small["periods"]:
        total.update(work_of(p))
    assert total == work_of(only(r))
    closes(small)


def test_a_period_that_is_over_never_changes(cfg, math_tasks):
    fed = build_federation(cfg, math_tasks[:3])
    before = []
    for t in math_tasks[:3]:
        fed.workflow.run(t)
        r = shows(fed, 5)
        assert [p for p in r["periods"] if p["over"]][:len(before)] == before
        before = [p for p in r["periods"] if p["over"]]
    assert len(before) > 3
    last = shows(fed, fed.registry.height)["periods"]
    assert [(p["number"], p["to"], p["over"]) for p in last] == [(1, fed.registry.height, True)]


def test_an_answer_counts_when_it_was_given_and_again_when_it_was_judged(cfg):
    f = Flow(cfg, number_task()).contribute()
    given = f.wf.contributed["hypothesis"]
    f.until(f.reg.height + 4)
    f.publish().reveal()
    judged = f.cr["outcomes_settled_at"]
    f.reg.advance(3)
    f.submit()
    ended = f.reg.height
    at = {what: [p["from"] for p in shows(f.fed, 1)["periods"] if work_of(p)["hypothesis", what]] for what in ("done", "passed")}
    assert at == {"done": [given], "passed": [judged]} and given < judged < ended
    f.fed.workflow.checker_environment = {**f.fed.workflow.checker_environment, "software_hash": "sha256:" + "1" * 64}
    f.reg.advance(3)
    f.submit()  # a second synthesis, by another checker, judges nothing again
    assert len(f.wf.syntheses) == 2
    assert [p["from"] for p in shows(f.fed, 1)["periods"] if work_of(p)["review", "right"]] == [ended]


def test_it_is_the_same_once_the_workflows_have_left_the_state(monkeypatch):
    w = World(monkeypatch, params=ConsensusParams(workflow_retention=20, registration_window=20))
    _pass(w, "stopWorkflow", stop(w))
    app = w.registry.orderer.app
    before = contributions(app.genesis, app.store.records(), WHOLE)
    w.registry.advance(200)
    assert w.wid not in app.machine.state.workflows and w.wid in app.machine.archive
    after = contributions(app.genesis, app.store.records(), WHOLE)
    assert only(after)["owners"] == only(before)["owners"] and work_of(only(after))


# -- work that isn't done, or isn't judged --------------------------------------------------------------------------------------

def test_who_gives_a_role_up_and_who_takes_it(cfg):
    run = Run(cfg, load_tasks(ROOT / "benchmarks" / "phase1-smoke.jsonl"))
    first = run.reg.state.nodes[run.holder("hypothesis")].operator_id
    run.withdraw("hypothesis")
    r = shows(run.fed)
    rows = only(r)["owners"]
    [row] = [c for x in rows[first]["work"].values() for role, c in x.items() if role == "hypothesis"]
    assert row == {"given": 1, "no_answer": 1}
    node = run.reg.state.nodes[run.holder("derivation")]
    request = build_withdrawal_request(run.net, workflow_id=run.wid, role="derivation", node_id=node.node_id, reason="withdrawn",
                                       signer_kind="operator", signer_id=node.operator_id, key=run.fed.operator_keys[node.operator_id])
    run.reg.record_withdrawal(run.reg.prepare_withdrawal(request))
    r = shows(run.fed)
    assert work_of(only(r))["derivation", "withdrawn"] == 1 and work_of(only(r))["derivation", "given"] == 2
    assert work_of(only(r))["hypothesis", "given"] == 2 and sum(c["roles"] for c in r["open"].values()) == 3
    closes(r)


def test_an_answer_held_back_and_a_reveal_missed(cfg):
    run = Run(cfg, load_tasks(ROOT / "benchmarks" / "phase1-smoke.jsonl"))
    run.contribute_all()
    run.publish("hypothesis")
    run.until(run.cr["answer_deadline"] + 1)
    asks = run.reg.state.requester_operators[run.wf.body["requester_id"]]
    r = shows(run.fed)
    assert work_of(only(r))["derivation", "withheld"] == 1 == run.withheld("derivation")
    assert only(r)["owners"][asks]["requests"] == {"with_a_check": 1, "answers_withheld": 1}
    run.until(run.cr["reveal_deadline"])
    run.missed_reveal()
    r = shows(run.fed)
    got = work_of(only(r))
    assert got["hypothesis", "no_result"] == got["derivation", "withheld"] == got["review", "no_result"] == 1  # the first two not twice
    assert only(r)["owners"][asks]["requests"] == {"with_a_check": 1, "answers_withheld": 1, "answers_no_result": 1, "missed_reveals": 1}
    assert r["open"] == {}
    closes(r)


def test_a_synthesis_missed_leaves_the_review_without_a_result(cfg):
    f = Flow(cfg, number_task()).contribute()
    f.publish().reveal()
    f.until(f.cr["synthesis_deadline"])
    f.reg.record_missed_synthesis(build_missed_synthesis(f.net, workflow_id=f.wid))
    r = shows(f.fed)
    asks = f.reg.state.requester_operators[f.wf.body["requester_id"]]
    assert work_of(only(r))["review", "no_result"] == work_of(only(r))["hypothesis", "passed"] == 1
    assert only(r)["owners"][asks]["requests"]["missed_syntheses"] == 1
    closes(r)


def test_a_workflow_that_the_validators_stopped(monkeypatch):
    w = World(monkeypatch)
    _pass(w, "stopWorkflow", stop(w))
    app = w.registry.orderer.app
    r = contributions(app.genesis, app.store.records(), WHOLE)
    got = work_of(only(r))
    assert sum(n for (_, what), n in got.items() if what == "closed") == got.total() / 2 > 0  # each given, none done
    votes = {op: row["governance"] for op, row in only(r)["owners"].items() if "governance" in row}
    assert len(votes) >= 3 and all(v["approveValidatorChange"] >= 1 for v in votes.values()) and r["open"] == {}
    closes(r)


# -- tasks without a check ------------------------------------------------------------------------------------------------------

def test_sealed_answers_come_on_top_of_no_check(cfg, unchecked):
    fed = build_federation(cfg, unchecked)
    secret, key = _commit(fed, unchecked)
    results = [fed.workflow.run(t) for t in unchecked]
    before = work_of(only(shows(fed)))
    assert before["hypothesis", "no_check"] and before["review", "no_check"]
    _reveal(fed.registry, secret, key)
    _score_all(fed, results)
    r = shows(fed)
    got, want = work_of(only(r)), Counter()
    for roles in fed.registry.state.records["contribution"].values():
        for role, kinds in roles.items():
            for c in kinds.values():
                want.update({(role, w): c.get(w, 0) for w in ("sealed_right", "sealed_wrong")})
    for kinds in fed.registry.state.records["review"].values():
        for c in kinds.values():
            want.update({("review", "sealed_right"): c["correct_rejections"] + c["correct_accepts"],
                         ("review", "sealed_wrong"): c["missed_errors"] + c["false_rejections"],
                         ("review", "sealed_unclear"): c["unclear_on_wrong"] + c["unclear_on_right"]})
    assert got - before == +want and {w for _, w in +want} >= {"sealed_right", "sealed_wrong"}
    closes(r)


def test_a_sealed_answer_judges_nothing_that_a_check_had_judged(cfg, unchecked):
    """A node that signs an answer without one fails, also where a task has no check."""
    fed = build_federation(cfg, unchecked)
    for n in fed.nodes.values():
        n.provider.solve = lambda task, *, sample=0: {"answer": None, "rationale": "r"}
    secret, key = _commit(fed, unchecked[:1])
    results = [fed.workflow.run(unchecked[0])]
    _reveal(fed.registry, secret, key)
    _score_all(fed, results)
    r = shows(fed)
    got = work_of(only(r))
    assert got["hypothesis", "failed"] == got["derivation", "failed"] == 1 and not any(w.startswith("sealed") for _, w in got)
    closes(r)


def test_a_third_solver_counts_and_no_check_judges_it(cfg, unchecked):
    fed = build_federation(replace(cfg, selection=replace(cfg.selection, acceptance="high_stakes")), unchecked)
    for t in unchecked:
        fed.workflow.run(t)
    third = [wf for wf in fed.registry.all_workflows() if "corroboration" in wf.contributed]
    r = shows(fed)
    got = work_of(only(r))
    assert got["corroboration", "done"] == got["corroboration", "no_check"] == len(third) > 0
    closes(r)


def test_a_requester_whom_no_operator_registered(cfg, unchecked):
    fed = build_federation(cfg, unchecked)
    fed.requester.key, fed.requester.requester_id = KeyPair.generate(), "nobody-knows-me"
    fed.workflow.run(unchecked[0])
    rows = only(shows(fed))
    assert rows["unknown_requesters"] == {"nobody-knows-me": {"requests": {"without_a_check": 1}}}
    assert all(set(row["work"]) == {UNKNOWN} for row in rows["owners"].values() if "work" in row)


@pytest.mark.parametrize("how", ["false", "unproved"])
def test_a_claim_of_agreement_that_was_false_or_never_proved(unchecked, how):
    f = Claimed(confirmed(unchecked[:1], different if how == "false" else right), unchecked[0])
    f.draw()
    f.give_up()
    if how == "false":
        f.reg.submit_synthesis(f.synthesis())
    else:
        f.until(f.wf.claim["deadline"])
    r = shows(f.fed)
    asks = f.reg.state.requester_operators[f.fed.requester.requester_id]
    assert only(r)["owners"][asks]["requests"] == {"without_a_check": 1, f"claims_{how}": 1}
    assert work_of(only(r))["corroboration", "no_answer"] + work_of(only(r))["corroboration", "missed_deadline"] > 0
    closes(r)


# -- who has one owner ----------------------------------------------------------------------------------------------------------

def test_what_is_found_out_about_an_owner_later_counts_for_the_past(cfg, unchecked):
    fed = build_federation(cfg, unchecked)
    for t in unchecked:
        fed.workflow.run(t)
    before, asks = only(shows(fed))["owners"], fed.registry.state.requester_operators[fed.requester.requester_id]
    other = next(op for op in sorted(before) if op != asks and by_role(before[op], OTHERS))
    for op, member in ((asks, None), (other, (asks, fed.operator_keys[asks]))):
        fed.registry._append("declareAffiliation", build_affiliation(
            fed.registry.network_id, operator_id=op, operator_key=fed.operator_keys[op], group="one", version=1, member=member))
    r = shows(fed)
    after = only(r)["owners"]
    assert r["owners"]["group/one"] == sorted([asks, other]) and asks not in after and other not in after
    assert OTHERS not in after["group/one"]["work"]
    done = lambda row, whose: sum(c.get("done", 0) for c in by_role(row, whose).values())
    assert done(after["group/one"], ITSELF) == done(before[asks], ITSELF) + done(before[other], OTHERS)


# -- validators -----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("named", [True, False])
def test_votes_in_the_reports_of_the_blocks(named):
    net = SimulatedNetwork("contributions", operators=named, params=ConsensusParams(vote_extensions=True))
    for _ in range(6):
        net.step()
    net.validators[3].down = True
    for _ in range(5):
        net.step()
    records = list(net.validators[0].app.store.records())
    said: Counter = Counter()
    for rec in records:
        first = json.loads(rec["txs"][0]) if rec["txs"] else {"operation": None}
        if first["operation"] == "inclusionReports":
            said["blocks"] += 1
            said.update(v["validator"] for v in first["payload"]["votes"])
    p = only(contributions(net.genesis, records, WHOLE))
    kind, other = ("owners", "unknown_validators") if named else ("unknown_validators", "owners")
    want = {(net.validator_operator(i) if named else v.address): {"blocks": said["blocks"], "voted": said[v.address]}
            for i, v in enumerate(net.genesis.validators)}
    assert {who: row["validator"] for who, row in p[kind].items()} == want and p[other] == {}
    voted = [row["voted"] for row in want.values()]
    assert said["blocks"] >= 9 and max(voted) > min(voted) > 0


def test_an_owner_of_two_validators_counts_once_in_a_block():
    net = SimulatedNetwork("contributions", operators=True, n=5, params=ConsensusParams(vote_extensions=True))
    for i, member in ((0, None), (1, (net.validator_operator(0), net.operator_key(0)))):
        tx = encode_operation(net.chain_id, "declareAffiliation", build_affiliation(
            net.chain_id, operator_id=net.validator_operator(i), operator_key=net.operator_key(i), group="one", version=1, member=member))
        assert all(r.applied for r in net.submit(tx))
        net.step()
    for _ in range(4):
        net.step()
    rows = only(contributions(net.genesis, net.validators[0].app.store.records(), WHOLE))["owners"]
    assert len(rows) == 4 and len({row["validator"]["blocks"] for row in rows.values()}) == 1
    assert rows["group/one"]["validator"]["voted"] <= rows["group/one"]["validator"]["blocks"]


def test_a_validator_that_left_is_no_longer_expected_and_reports_that_were_refused_do_not_count():
    net = SimulatedNetwork("contributions", operators=True, n=5, params=ConsensusParams(vote_extensions=True))
    for _ in range(3):
        net.step()
    key, last = next((k, rec["last_change"]) for k, rec in net.validators[0].app.machine.state.validators.items()
                     if rec["operator_id"] == net.validator_operator(4))
    tx = encode_operation(net.chain_id, "exitValidator", build_exit(net.chain_id, operator_id=net.validator_operator(4),
                                                                    operator_key=net.operator_key(4), validator_key=key, last_change=last))
    assert all(r.applied for r in net.submit(tx))
    for _ in range(8):
        net.step()
    records = list(net.validators[0].app.store.records())
    blocks = {who: row["validator"]["blocks"] for who, row in only(contributions(net.genesis, records, WHOLE))["owners"].items()}
    gone = blocks.pop(net.validator_operator(4))
    [since] = [at for at, power in net.validators[0].app.machine.state.validators[key]["powers"] if not power]
    assert set(blocks.values()) == {len(records) - 1} and gone == since - 1 < len(records) - 3  # it voted up to the block before
    votes = sum(row["validator"]["voted"] for row in only(contributions(net.genesis, records, WHOLE))["owners"].values())
    ends = {**records[-1], "results": [[1, "refused"], *records[-1]["results"][1:]]}
    less = sum(row["validator"]["voted"] for row in only(contributions(net.genesis, [*records[:-1], ends], WHOLE))["owners"].values())
    assert less < votes


# -- gateways -------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("ends", [False, True])
def test_what_gateways_confirmed_as_stored(make, ends):  # noqa: F811
    w = make()
    w.contribute_through("hypothesis")
    if ends:
        _pass(w, "stopWorkflow", stop(w))
    cp = w.checkpoint("hypothesis")
    r = contributions(w.genesis, w.chain.app.store.records(), WHOLE)
    stored = {op: row["stored"] for op, row in only(r)["owners"].items() if "stored" in row}
    assert len(cp["storage"]["receipts"]) == 2 == len(stored)
    for op, row in stored.items():
        [(whose, counts)] = row.items()
        assert counts == {"artifacts": 1, "bytes": cp["storage"]["size"]}
        assert whose == (ITSELF if op == w.registry.state.requester_operators[w.fed.requester.requester_id] else OTHERS)
    closes(r)


@pytest.mark.parametrize("copies", [None, 2])
def test_an_answer_that_gateways_had_was_not_held_back(make, copies):  # noqa: F811
    w = make(copies=copies)
    for role in ("hypothesis", "derivation", "review"):
        w.contribute_through(role)
    w.registry.advance(w.registry.workflow(w.wid).checks["answer_deadline"] - w.registry.height + 1)
    assert sorted(w.registry.workflow(w.wid).checks["missed"]) == ["derivation", "hypothesis"]
    got = work_of(only(contributions(w.genesis, w.chain.app.store.records(), WHOLE)))
    came = "no_result" if copies else "withheld"
    assert got["hypothesis", came] == got["derivation", came] == 1 and got["hypothesis", "withheld"] == (0 if copies else 1)


# -- a branch -------------------------------------------------------------------------------------------------------------------

def test_a_branch_counts_from_its_own_first_block_and_what_happened_in_it(cfg, monkeypatch):
    tasks = [number_task(f"num-{i}") for i in range(2)]
    fed = build_federation(cfg, tasks, clock=True)
    fed.workflow.run(tasks[0])
    genesis = Group().genesis(of(fed))
    there = federation(monkeypatch, cfg, tasks, genesis, clock=True)
    everybody_comes(there, genesis)
    there.workflow.run(tasks[1])
    r = shows(there, 5)
    assert genesis.start % 5 and [(p["from"] - genesis.start - 1) % 5 for p in r["periods"]] == [0] * len(r["periods"])
    assert r["periods"][0]["from"] >= genesis.start + 1 and set(r["owners"]) == set(there.registry.state.operators)
    assert sum(work_of(p)["hypothesis", "done"] for p in r["periods"]) == 1
    closes(r)


# -- governance -----------------------------------------------------------------------------------------------------------------

def test_statements_answers_and_votes_and_a_vote_changed_is_one():
    c = Speaking()
    sid = c.say(c.calls(c.who["security"], "security"))
    c.answer(sid, "m-7")
    c.answer(sid, "m-7", agrees=False)
    r = c.shows(lambda genesis, blocks: contributions(genesis, [{"txs": [], **b} for b in blocks], WHOLE))
    want: dict[str, Counter] = {}
    seen = set()
    for _, ops in c.blocks:
        for op, payload in ops:
            if op not in GOVERNANCE:
                continue
            body = payload["body"]
            who = body.get("operator_id") or c.m.state.validators[body["validator_key"]]["operator_id"]
            about = (op, who, *(body[k] for k in GOVERNANCE[op]))
            if about not in seen:
                seen.add(about)
                want.setdefault(who, Counter())[op] += 1
    got = {o: row["governance"] for o, row in only(r)["owners"].items() if "governance" in row}
    assert got == want and got["m-7"]["answerStatement"] == 1 and got[c.who["security"]]["publishStatement"] >= 1
    assert any("voteOnCandidate" in g for g in got.values())


def test_the_operations_that_count_in_governance_exist_and_have_the_fields():
    assert set(GOVERNANCE) <= set(schemas.operation_names())
    for op, about in GOVERNANCE.items():
        assert set(about) <= set(schemas.operation_schema(op)["properties"]["body"]["properties"])
    votes = {op for op in schemas.operation_names() if op.startswith("vote") or op == "approveValidatorChange"}
    assert votes <= set(GOVERNANCE)


# -- the command ----------------------------------------------------------------------------------------------------------------

def test_dgi_contributions(cfg, math_tasks, tmp_path, capsys):
    fed = build_federation(cfg, math_tasks[:2], state_dir=tmp_path)
    for t in math_tasks[:2]:
        fed.workflow.run(t)
    args = ["contributions", "--state-dir", str(tmp_path), "--network-id", fed.registry.network_id]
    assert main(args) == 0
    r = json.loads(capsys.readouterr().out)
    assert r["period"] == ConsensusParams().office_report_period and len(r["periods"]) == 1
    assert main([*args, "--period", "20"]) == 0
    assert json.loads(capsys.readouterr().out) == shows(fed, 20)
    assert main([*args, "--period", "0"]) == 1 and "one block or more" in capsys.readouterr().err


def test_a_ledger_with_nothing_in_it():
    r = contributions(Genesis("empty"), [])
    assert r["periods"] == [] and r["owners"] == {} and r["height"] == 0

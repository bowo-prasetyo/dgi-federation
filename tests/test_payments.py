"""Paying for work and for validators (ADR 0019 §3.3, checks 5 to 8, 11, 12, 14 and 15 of §6)."""

from __future__ import annotations

import random
from dataclasses import replace
from pathlib import Path

import pytest
from paying import FEE, FUNDS, PRICE, SUPPLY, paid, payer, with_a_coin
from test_commit_reveal import Run
from test_containment import _pass, stop
from test_copies import make  # noqa: F401  (a fixture)
from test_gateway import World
from test_rule_changes import force
from test_settlement import (
    OPEN,
    Flow,
    cfg,  # noqa: F401  (a fixture)
    code_task,
    condition_task,
    expression_task,
    number_task,
)
from test_third_solver_blind import Flow as Claimed
from test_third_solver_blind import different, right
from test_third_solver_blind import federation as confirmed
from test_treasury import NO_COIN, Coins
from test_treasury import SUPPLY as COINS
from test_validators import NET

from dgi import selection
from dgi.branch import convert
from dgi.canonical import hash_value
from dgi.config import build_federation
from dgi.consensus import MAX_COINS
from dgi.contributions_report import FAILED, WITHHELD, _outcomes
from dgi.operations import (
    build_missed_synthesis,
    build_requester_registration,
    build_workflow_registration,
    expiring_workflow_id,
    latest_register_by,
)
from dgi.orderer import encode_operation
from dgi.payments import SHARES, UNATTESTED
from dgi.registry import RegistryError
from dgi.tasks import load_tasks
from dgi.treasury import coins_go_along, coins_of
from dgi.treasury_report import treasury

ROOT = Path(__file__).resolve().parent.parent
THREE, THIRD = selection.ROLES, selection.CORROBORATION


@pytest.fixture(autouse=True)
def coin(monkeypatch):
    return with_a_coin(monkeypatch)


@pytest.fixture(scope="module")
def unchecked():
    return load_tasks(ROOT / "benchmarks" / "nocheck-confirm.jsonl")[:6]


@pytest.fixture(scope="module")
def smoke():
    return load_tasks(ROOT / "benchmarks" / "phase1-smoke.jsonl")


def balance(fed) -> int:
    return fed.registry.state.accounts.get(payer(fed), 0)


def vault(fed) -> int:
    return fed.registry.state.treasury["now"]["balance"]


def by(fed, wid: str, *roles: str) -> dict[str, str]:
    """role -> the operator of the node that holds it."""
    wf = fed.registry.workflow(wid)
    return {r: fed.registry.state.nodes[wf.holder(r)["node_id"]].operator_id for r in roles}


# -- item 11: what a registration costs, and who pays ------------------------------------------------------------------------------------

class Asks:
    """Registrations, of a task without a check, that nothing else is done with."""

    def __init__(self, cfg) -> None:  # noqa: F811
        self.fed = build_federation(cfg, [], clock=True)
        self.reg, self.n = self.fed.registry, 0

    def payload(self, requester=None, policy: str | None = None, **kw) -> dict:
        self.n += 1
        req = self.fed.workflow.selection.requirements("math")
        if policy:
            req = replace(self.fed.workflow.selection, acceptance=policy).requirements("math")
        asks = requester or self.fed.requester
        return build_workflow_registration(
            self.reg.network_id, workflow_id=expiring_workflow_id(f"w-{self.n}", latest_register_by(self.reg)), workflow_type="x",
            task_id="t", task_hash=hash_value(self.n), requirements=req, seed_delay=1, requester_id=asks.requester_id,
            requester_key=asks.key, **{"pay_at_most": MAX_COINS, **kw})

    def asks(self, **kw) -> str:
        payload = self.payload(**kw)
        self.reg.register_workflow(payload)
        return payload["body"]["workflow_id"]

    def refused(self, match: str, payload: dict | None = None, **kw) -> None:
        before = self.reg.state.head_hash, dict(self.reg.state.accounts)
        with pytest.raises(RegistryError, match=match):
            self.reg.register_workflow(payload or self.payload(**kw))
        assert before == (self.reg.state.head_hash, dict(self.reg.state.accounts))


def test_a_registration_locks_the_price_of_its_roles_and_pays_the_fee(cfg):  # noqa: F811
    a = Asks(cfg)
    held, s = vault(a.fed), a.reg.state
    wid = a.asks()
    assert balance(a.fed) == FUNDS - 3 * PRICE - FEE and vault(a.fed) == held and s.treasury["now"]["fees"] == FEE
    assert s.coins_locked[wid] == {"operator_id": payer(a.fed), "price": PRICE, "roles": 3, "settled": []} and wid in s.work_undrawn
    high = a.asks(policy="high_stakes")  # it may ask for a third solver
    assert s.coins_locked[high]["roles"] == 4 and balance(a.fed) == FUNDS - 7 * PRICE - 2 * FEE
    assert coins_of(s) == SUPPLY


def test_a_registration_is_refused_without_the_coins_or_the_will_to_pay(cfg, coin):  # noqa: F811
    cost = 3 * PRICE + FEE
    coin.funds = 2 * cost - 1
    a = Asks(cfg)
    for wrong in (None, 0, -1, True, "360", [360], MAX_COINS + 1):
        a.refused("pay_at_most is what the requester pays at most", pay_at_most=wrong)
    a.refused(f"it costs {cost} now, and the requester pays {cost - 1} at most", pay_at_most=cost - 1)
    a.asks(pay_at_most=cost)
    a.refused(f"it costs {cost}, and operator {payer(a.fed)} has {cost - 1}")
    coin.funds = cost
    b = Asks(cfg)
    b.asks()
    assert payer(b.fed) not in b.reg.state.accounts  # to the last one: an empty account isn't there
    b.refused("has 0")


def test_only_a_requester_that_an_operator_registered_can_ask(cfg):  # noqa: F811
    from types import SimpleNamespace

    from test_validators import key

    a = Asks(cfg)
    other = SimpleNamespace(requester_id="somebody", key=key("somebody"))
    a.refused("no operator has registered requester somebody", requester=other)
    op = next(o for o in a.fed.operator_keys if o != payer(a.fed))
    a.reg.register_requester(build_requester_registration(a.reg.network_id, requester_id="somebody", requester_key=other.key, operator_id=op,
                                                          operator_key=a.fed.operator_keys[op]))
    a.refused(f"operator {op} has 0", requester=other)  # its own operator pays, and nobody else
    a.asks()


def test_where_there_is_no_coin_nobody_says_what_it_pays(cfg, unchecked, coin):  # noqa: F811
    coin.on = False
    fed = build_federation(cfg, unchecked)
    a = Asks.__new__(Asks)
    a.fed, a.reg, a.n = fed, fed.registry, 0
    a.refused("this network has no coin: a registration says no pay_at_most", pay_at_most=5)
    wid = a.asks(pay_at_most=None)
    assert "pay_at_most" not in a.reg.workflow(wid).body
    fed.workflow.run(unchecked[0])
    s = a.reg.state
    assert not (s.accounts or s.treasury or s.coins_locked or s.work_undrawn or s.blocks_signed)


# -- the fee (item 11, check 7) ----------------------------------------------------------------------------------------------------------

def test_the_fee_doubles_with_each_eighth_of_the_cap_above_half_of_it(cfg, monkeypatch, coin):  # noqa: F811
    a, load = Asks(cfg), 0
    m = a.reg.machine
    monkeypatch.setattr(type(m), "work_load", lambda self: load)
    for load, times in ((0, 1), (499, 1), (500, 2), (624, 2), (625, 4), (749, 4), (750, 8), (874, 8), (875, 16), (999, 16), (1000, 32)):
        assert m.work_fee() == times * FEE, load
    load, held = 750, vault(a.fed)
    a.asks()
    assert vault(a.fed) == held + 7 * FEE and a.reg.state.treasury["now"]["fees"] == FEE  # what is above the usual one is nobody's gain
    assert balance(a.fed) == FUNDS - 3 * PRICE - 8 * FEE
    coin.params = {"g_max": 9, "max_beacon_rounds_per_block": 9}
    m = Asks(cfg).reg.machine
    for load, times in ((4, 1), (5, 2), (6, 4), (7, 8), (8, 16)):
        assert m.work_fee() == times * FEE, load


def test_filling_the_cap_costs_what_the_design_says(cfg, monkeypatch, coin):  # noqa: F811
    """Check 7: as 602 usual workflows, where a role costs as much as the fee. 333 if the fee stayed the same."""
    coin.params = {"coin_fee": PRICE}
    a, load = Asks(cfg), 0
    m = a.reg.machine
    monkeypatch.setattr(type(m), "work_load", lambda self: load)
    req = a.fed.workflow.selection.requirements("math")
    cost = 0
    for load in range(0, m.params.g_max - 2, 3):
        cost += m.work_cost(req)["total"]
    assert round(cost / (4 * PRICE)) == 602


def test_work_that_is_not_drawn_yet_counts_for_the_fee(cfg, coin):  # noqa: F811
    """Otherwise all could be registered at the usual fee first, and drawn at once afterwards."""
    coin.params = {"g_max": 24, "max_beacon_rounds_per_block": 24}
    a = Asks(cfg)
    m = a.reg.machine
    fees = [m.work_fee()]
    wids = []
    for _ in range(8):
        wids.append(a.asks())
        fees.append(m.work_fee())
    assert [f // FEE for f in fees] == [1, 1, 1, 1, 2, 4, 8, 16, 32] and m.open_role_count() == 0
    while a.reg.seed_for(wids[-1]) is None:
        a.reg.append_beacon(a.reg.network_id)
    for i, wid in enumerate(wids):
        assert m.work_load() == 24
        a.reg.record_role_assignment(a.reg.prepare_role_assignment(wid))  # as many roles as before, and now they are open
        assert m.open_role_count() == 3 * (i + 1) and wid not in a.reg.state.work_undrawn
    assert m.work_load() == 24


# -- item 12: every way a role can end (check 5) --------------------------------------------------------------------------------------------

def test_without_a_check_each_role_is_paid_when_it_is_delivered(unchecked):
    fed = confirmed(unchecked, different)
    f = Claimed(fed, unchecked[0])
    assert paid(fed, f.wid) == by(fed, f.wid, *THREE)  # and the workflow still runs
    lock = fed.registry.state.coins_locked[f.wid]
    assert sorted(lock["settled"]) == sorted(THREE) and lock["roles"] == 4 and f.wf.ended_at is None
    before = balance(fed)
    fed.registry.submit_synthesis(f.synthesis())  # the answers differ: nobody asks for a third
    assert f.wid not in fed.registry.state.coins_locked and balance(fed) == before + PRICE
    assert fed.registry.machine.book.work[f.wid]["returned"] == PRICE and paid(fed, f.wid) == by(fed, f.wid, *THREE)


def test_a_third_solver_is_paid_as_the_others(unchecked):
    fed = confirmed(unchecked, right)
    result = fed.workflow.run(unchecked[0])
    wid = result.workflow_id
    assert THIRD in fed.registry.workflow(wid).contributed
    assert paid(fed, wid) == by(fed, wid, *THREE, THIRD) and fed.registry.machine.book.work[wid]["returned"] == 0


def test_a_third_solver_that_never_answers_is_not_paid(unchecked):
    fed = confirmed(unchecked, right)
    f = Claimed(fed, unchecked[0])
    f.draw()
    fed.registry.append_beacon(fed.workflow.selection.beacon_seed or fed.registry.network_id)
    while fed.registry.workflow(f.wid).ended_at is None:
        fed.registry.append_beacon(fed.workflow.selection.beacon_seed or fed.registry.network_id)
    assert f.wf.claim["outcome"] == "unproved" and paid(fed, f.wid) == by(fed, f.wid, *THREE)
    assert fed.registry.machine.book.work[f.wid]["returned"] == PRICE


@pytest.mark.parametrize("task", [number_task(), condition_task()], ids=["in_full", "in_part"])
def test_an_answer_that_passed_its_check_is_paid_when_it_is_settled(cfg, task):  # noqa: F811
    f = Flow(cfg, task).contribute()
    assert paid(f.fed, f.wid) == by(f.fed, f.wid, "review")  # a review is paid whatever it says
    f.publish()
    assert len(paid(f.fed, f.wid)) == 1
    f.reveal()
    assert f.cr["outcomes"]["hypothesis"]["result"]["outcome"] == "passed" and f.wf.ended_at is None
    assert paid(f.fed, f.wid) == by(f.fed, f.wid, *THREE)
    f.submit()
    assert f.fed.registry.machine.book.work[f.wid]["returned"] == 0 and f.wid not in f.reg.state.coins_locked


def test_a_failed_answer_is_paid_to_the_treasury_and_a_false_key_saves_nothing(cfg):  # noqa: F811
    """Check 6: the requester pays the same, whether its key is true or false."""
    spent = []
    for reference in ("5", "6"):
        f = Flow(cfg, number_task(answer="5", reference=reference)).contribute().publish()
        held = vault(f.fed)
        f.reveal()
        f.submit()
        work = f.fed.registry.machine.book.work[f.wid]
        spent.append(work["price"] * work["roles"] + work["fee"] + work["extra"] - work["returned"])
        if reference == "6":
            assert paid(f.fed, f.wid) == {**by(f.fed, f.wid, "review"), "hypothesis": None, "derivation": None}
            assert vault(f.fed) == held + 2 * PRICE
        else:
            assert vault(f.fed) == held
    assert spent == [3 * PRICE + FEE] * 2


def test_an_answer_held_back_pays_the_treasury_and_a_key_held_back_pays_the_node(cfg, smoke):  # noqa: F811
    run = Run(cfg, smoke)
    run.contribute_all()
    run.publish("hypothesis")
    held = vault(run.fed)
    run.until(run.cr["answer_deadline"] + 1)
    assert run.cr["missed"] == ["derivation"] and vault(run.fed) == held + PRICE
    assert paid(run.fed, run.wid) == {**by(run.fed, run.wid, "review"), "derivation": None}
    run.until(run.cr["reveal_deadline"])
    run.missed_reveal()
    assert paid(run.fed, run.wid) == {**by(run.fed, run.wid, "review", "hypothesis"), "derivation": None}
    assert vault(run.fed) == held + PRICE and run.fed.registry.machine.book.work[run.wid]["returned"] == 0


@pytest.mark.parametrize("copies", [None, 2])
def test_an_answer_that_gateways_had_was_not_held_back(make, copies):  # noqa: F811
    w = make(copies=copies)
    for role in THREE:
        w.contribute_through(role)
    w.registry.advance(w.registry.workflow(w.wid).checks["answer_deadline"] - w.registry.height + 1)
    solvers = by(w.fed, w.wid, "hypothesis", "derivation")
    assert paid(w.fed, w.wid) == {**by(w.fed, w.wid, "review"), **(solvers if copies else dict.fromkeys(solvers))}


def test_a_node_that_gave_its_role_up_is_not_paid_and_the_next_one_is(cfg, smoke):  # noqa: F811
    run = Run(cfg, smoke, register=False)
    run.req["synthesis_deadline"] = 6
    run.register()
    first = run.holder("hypothesis")
    run.withdraw("hypothesis")
    assert run.holder("hypothesis") != first and paid(run.fed, run.wid) == {}
    run.contribute_all()
    run.until(run.cr["closed_at"] + 1)
    run.reveal(["hypothesis", "derivation"])
    run.reg.advance(8)  # no checker says anything
    assert paid(run.fed, run.wid) == by(run.fed, run.wid, *THREE)


def test_what_nobody_did_goes_back(cfg, smoke):  # noqa: F811
    """No node is left for a role: the workflow ends, and pays for what was done."""
    run = Run(cfg, smoke)
    run.solve("derivation")
    did = by(run.fed, run.wid, "derivation")
    while run.wf.ended_at is None:
        run.withdraw("hypothesis")
    assert run.wf.outcome == "insufficient" and paid(run.fed, run.wid) == did  # its check gave no result
    assert run.fed.registry.machine.book.work[run.wid]["returned"] == 2 * PRICE
    # A workflow that is never drawn.
    a = Asks(cfg)
    wid = a.asks()
    a.reg.advance(a.reg.machine.params.assignment_window + 20)
    assert a.reg.machine.book.work[wid]["returned"] == 3 * PRICE and wid not in a.reg.state.work_undrawn
    assert balance(a.fed) == FUNDS - FEE and a.reg.state.treasury["now"]["fees"] == FEE  # the fee is never paid back


@pytest.mark.parametrize("done", [(), ("hypothesis",), THREE])
def test_a_workflow_that_the_validators_stopped_pays_for_what_was_done(monkeypatch, done):
    w = World(monkeypatch)
    for role in done:
        w.contribute(role)
    _pass(w, "stopWorkflow", stop(w))
    assert w.registry.workflow(w.wid).stopped and paid(w.fed, w.wid) == by(w.fed, w.wid, *done)
    assert w.registry.machine.book.work[w.wid]["returned"] == (3 - len(done)) * PRICE


def test_answers_that_no_checker_attests_are_paid_in_the_end(cfg):  # noqa: F811
    """Nothing else would end it: a requester could keep the pay by letting its workflow lie."""
    f = Flow(cfg, expression_task(), attest=False, checker_operators=OPEN, synthesis_deadline=7).contribute().publish().reveal()
    assert f.cr["attest_roles"] and f.cr["outcomes_settled_at"] is None
    at = f.reg.height + 7
    assert [k for k, *_ in f.reg.state.schedule[str(at)]] == [UNATTESTED]
    f.until(at)
    assert paid(f.fed, f.wid) == by(f.fed, f.wid, "review")
    f.reg.advance(1)
    solved = by(f.fed, f.wid, *THREE)
    assert paid(f.fed, f.wid) == solved and f.wf.ended_at is None
    # Attested after that, and wrong: what was paid stays paid.
    outcomes = {r: {**o, "outcome": "failed"} for r, o in f.outcomes().items()}
    for i in range(2):
        f.attest(f"c-{i}", f.add_checker(f"c-{i}", f"c-op-{i}"), outcomes)
    assert f.cr["outcomes_settled_at"] is not None and paid(f.fed, f.wid) == solved
    f.submit()
    assert paid(f.fed, f.wid) == solved and f.fed.registry.machine.book.work[f.wid]["returned"] == 0


def test_a_workflow_that_is_registered_and_stopped_in_one_block_has_ended(monkeypatch):
    """Its lock is in the state at the end of no block, and the report says when it ended all the same (ADR 0019 §14)."""
    w, sent = World(monkeypatch), []
    wid = w.fed.workflow._workflow_id(w.tasks[1])

    def keep(payload: dict) -> None:
        sent.append(payload)
        raise InterruptedError

    monkeypatch.setattr(w.registry, "register_workflow", keep)
    with pytest.raises(InterruptedError):
        w.fed.workflow._assign(w.tasks[1], wid)
    before, why = balance(w.fed), stop(w, wid)
    block, results = w.chain._make([encode_operation(w.net, *op) for op in (
        ("registerWorkflow", sent[0]), ("stopWorkflow", why),
        *(("approveValidatorChange", a) for a in w.approvals("stopWorkflow", why, 0, 1, 2)))])
    assert not any(r.code for r in results)
    assert w.registry.workflow(wid).ended_at == block.height and balance(w.fed) == before - FEE
    w.blocks(2)
    app = w.chain.app
    rows = {r["workflow_id"]: r for r in treasury(app.genesis, app.store.records())["work"]}
    assert (rows[wid]["registered_at"], rows[wid]["ended_at"], rows[wid]["returned"]) == (block.height, block.height, 3 * PRICE)
    assert rows[w.wid]["ended_at"] is None  # the other one still runs


@pytest.mark.parametrize("outcome", ["failed", "passed", "skipped"])
def test_an_attested_answer_is_paid_by_what_was_attested(cfg, outcome):  # noqa: F811
    f = Flow(cfg, code_task(), attest=False, checker_operators=OPEN).contribute().publish().reveal()
    said = {r: {"outcome": outcome, "method": "pytest", "detail": "", "complete": outcome == "passed"} for r in f.cr["attest_roles"]}
    for i in range(2):
        f.attest(f"c-{i}", f.add_checker(f"c-{i}", f"c-op-{i}"), said)
    did = by(f.fed, f.wid, "hypothesis", "derivation")
    assert paid(f.fed, f.wid) == {**by(f.fed, f.wid, "review"), **(dict.fromkeys(did) if outcome == "failed" else did)}


def test_a_missed_synthesis_changes_no_pay(cfg):  # noqa: F811
    f = Flow(cfg, number_task(), synthesis_deadline=7).contribute().publish().reveal()
    before = paid(f.fed, f.wid)
    f.until(f.cr["synthesis_deadline"])
    f.reg.record_missed_synthesis(build_missed_synthesis(f.net, workflow_id=f.wid))
    assert paid(f.fed, f.wid) == before == by(f.fed, f.wid, *THREE)


def test_a_change_of_the_price_does_not_change_work_under_way(cfg):  # noqa: F811
    f = Flow(cfg, number_task()).contribute()
    m = f.reg.machine
    force(m, f.reg.height + 1, coin_role_price=2 * PRICE, coin_fee=30)
    f.reg.advance(1)
    assert m.params.coin_role_price == 2 * PRICE
    f.publish().reveal()
    f.submit()
    assert {p["amount"] for p in m.book.work[f.wid]["paid"]} == {PRICE}


# -- many at once, and against the report on contributions, which other code counts ---------------------------------------------------------------

def test_pay_agrees_with_what_the_report_on_contributions_says(cfg, unchecked):  # noqa: F811
    tasks = load_tasks(ROOT / "benchmarks" / "math-120.jsonl")[:12] + unchecked[:3]
    fed = build_federation(cfg, tasks)
    for t in tasks:
        fed.workflow.run(t)
    s, seen = fed.registry.state, set()
    for wid, wf in s.workflows.items():
        judged = fed.registry.height if wf.syntheses else None
        for role, (_, what) in _outcomes(wf, {c: s.checkpoints[c] for c in wf.checkpoint_ids}, judged).items():
            earned = wf.checks is None or role == "review" or what not in (FAILED, WITHHELD)
            assert (paid(fed, wid)[role] is not None) == earned, (wid, role, what)
            seen.add((wf.checks is None, what))
    assert {(False, "passed"), (False, "failed"), (True, "no_check")} <= seen
    assert not s.coins_locked and coins_of(s) == SUPPLY


@pytest.mark.parametrize("seed", range(4))
def test_a_random_run_loses_no_coin(cfg, smoke, seed):  # noqa: F811
    """Workflows side by side, each left at a random point. The book of ``paying.py`` checks every account in every block."""
    rng, ends = random.Random(seed), set()
    task = next(t for t in smoke if t.verifier["type"] == "sympy_equivalent")
    first = Run(cfg, smoke, register=False)
    first.req |= {"deadline": 8, "synthesis_deadline": 5}
    runs = []
    for i in range(10):
        r = Run.__new__(Run)
        r.__dict__.update({**first.__dict__, "wid": f"wf-{i}.r1000", "arts": {}, "task": task})
        runs.append(r)
        r.register()
        for role in ("hypothesis", "derivation"):
            while r.wf.ended_at is None and rng.random() < 0.3:
                r.withdraw(role)
            if r.wf.ended_at is None and rng.random() < 0.9:
                r.solve(role)
        if r.wf.ended_at is None and "hypothesis" in r.arts and rng.random() < 0.9:
            r.review()
        for role in r.arts:
            if r.wf.ended_at is None and role != "review" and r.cr["closed_at"] is not None and rng.random() < 0.6:
                r.publish(role)
        if r.wf.ended_at is None and r.cr["settled_at"] is not None and rng.random() < 0.6:
            r.reveal()
    first.reg.advance(45)  # past every deadline
    for r in runs:
        if r.wid in first.reg.state.workflows and r.wf.ended_at is None and r.cr["reveal_deadline"] and r.cr["revealed"] is None:
            r.missed_reveal()
        ends.add(tuple(sorted(role for role, to in paid(first.fed, r.wid).items() if to)))
    assert len(ends) > 2 and coins_of(first.reg.state) == SUPPLY


# -- check 6: what cheating is worth, by the build's own rules -------------------------------------------------------------------------------------

def test_the_signs_of_the_design(cfg, unchecked):  # noqa: F811
    """The fourth row of the table in §2.2. A role costs two thirds of its price, as there."""
    cost = PRICE * 2 // 3
    # Work asked of oneself loses whatever the others earn, and the fee.
    fed = build_federation(cfg, unchecked)
    op = payer(fed)
    for t in unchecked:
        fed.workflow.run(t)
    did = [to for w in fed.registry.machine.book.work.values() for to in (p["to"] for p in w["paid"])]
    assert balance(fed) - FUNDS == -(len(did) - did.count(op)) * PRICE - len(unchecked) * FEE < 0
    # Nonsense with a check costs more than it brings; without one it is paid (§5 says so).
    f = Flow(cfg, number_task(answer="nonsense")).contribute().publish().reveal()
    assert paid(f.fed, f.wid)["hypothesis"] is None and 0 - (PRICE - cost) < 0
    fed = confirmed(unchecked, lambda i, t: "nonsense")
    c = Claimed(fed, unchecked[0])
    assert paid(fed, c.wid)["hypothesis"] is not None


# -- item 13: validators (check 8) ----------------------------------------------------------------------------------------------------------------

LENGTH, FEES = 20, 1201


class Shares(Coins):
    """Six validators. ``op-0`` has two, and the fees of a period are there without any work."""

    def __init__(self, **kw) -> None:
        super().__init__(declared=(), **{"coin_period": LENGTH, **kw})
        self.address = {rec["operator_id"]: rec["address"] for rec in self.m.state.validators.values()}
        self.shared: list = []

    def block(self, *ops, misbehaviour=(), signers=None):
        out = super().block(*ops, misbehaviour=misbehaviour, signers=signers)
        self.shared += [e[2] for e in self.m.treasury_events if e[0] == SHARES]
        return out

    def fees(self, n: int = FEES) -> None:
        self.t["balance"], self.t["fees"] = self.t["balance"] - n, n

    def period(self, **signed: int) -> dict:
        """One whole period in which each operator signs this many of the first blocks; then the next one begins."""
        assert self.height + 1 == self.t["from"] or self.height == self.t["from"]
        self.fees()
        held, had = self.t["balance"], self.held_coins
        first = self.height == self.t["from"]  # the block that began it had no signers
        for i in range(LENGTH - first):
            self.block(signers=tuple(self.address[op.replace("_", "-")] for op, n in signed.items() if i < n))
        assert self.height == self.t["ends"]
        self.block()
        assert coins_of(self.m.state) == COINS and self.t["fees"] == 0
        got = {op: n - had.get(op, 0) for op, n in self.held_coins.items() if n != had.get(op, 0)}
        assert self.t["balance"] == held + FEES - sum(got.values()) == self.t["start"]
        return got


def test_validators_share_half_of_the_fees_if_they_signed_half_of_the_blocks():
    c = Shares()
    half = LENGTH // 2
    assert c.period(op_0=LENGTH, op_1=half, op_2=half - 1, op_3=1) == {"op-0": 300, "op-1": 300}  # half of 1201 is 600
    assert c.shared == [{"fees": FEES, "each": 300, "to": ["op-0", "op-1"]}]
    assert c.period(op_2=half - 1) == {}  # what it signed before counts for nothing now
    assert c.period(op_0=19, op_1=19, op_2=19, op_3=19, op_4=19, op_5=19) == {f"op-{i}": 100 for i in range(6)}
    assert c.period() == {}


@pytest.mark.parametrize("length, enough", [(20, 10), (21, 11)])
def test_half_of_a_period_is_rounded_up(length, enough):
    c = Shares(coin_period=length)
    c.fees()
    for i in range(length - c.height):
        c.block(signers=tuple(c.address[op] for op, n in (("op-0", enough), ("op-1", enough - 1)) if i < n))
    c.block()
    assert c.held_coins == {"op-0": 600}


def test_a_period_without_fees_shares_nothing_and_says_nothing():
    c = Shares()
    while c.t["period"] == 1:
        c.block(signers=tuple(c.address.values()))
    assert not c.shared and not c.held_coins


def test_without_a_coin_nobody_counts_who_signed():
    c = Coins(**{**NO_COIN, "coin_period": LENGTH})
    c.block(signers=tuple(r["address"] for r in c.m.state.validators.values()))
    assert not c.m.state.blocks_signed and not c.m.state.treasury


def test_the_treasury_gets_what_can_not_be_split():
    c = Shares()
    got = c.period(**{f"op_{i}": LENGTH for i in range(5)})
    assert got == {f"op-{i}": 120 for i in range(5)}
    c.fees(5)
    c.pass_until(c.t["ends"])
    before = c.held_coins
    c.ok()
    assert c.held_coins == before and c.shared[-1] == {"fees": 5, "each": 0, "to": []}


def test_one_owner_gets_one_share_however_much_power_it_has():
    c = Shares()
    c.finds("op-1", "op-2", group="acme")
    c.pass_until(c.t["ends"] + 1)
    assert c.period(op_0=19, op_1=12, op_2=15) == {"op-0": 300, "op-2": 300}  # to the one that signed more
    assert c.period(op_0=19, op_1=15, op_2=15) == {"op-0": 300, "op-1": 300}
    c.m.state.validators[next(k for k, r in c.m.state.validators.items() if r["operator_id"] == "op-0")]["powers"] = [[0, 1]]
    assert c.period(op_0=19, op_3=19) == {"op-0": 300, "op-3": 300}


def test_an_operator_with_two_validators_counts_once_in_a_block():
    c = Shares()
    recs = {r["operator_id"]: r for r in c.m.state.validators.values()}
    recs["op-1"]["operator_id"] = "op-0"
    c.block(signers=(recs["op-0"]["address"], recs["op-1"]["address"]))
    assert dict(c.m.state.blocks_signed) == {"op-0": 1}
    c.block(signers=(recs["op-1"]["address"],))
    c.block(signers=("00" * 20,))
    c.block(signers=())
    assert dict(c.m.state.blocks_signed) == {"op-0": 2}


def test_a_validator_whose_seat_ended_in_the_period_is_paid_if_it_signed_half_of_it():
    """Also one that a proposer left out of some blocks (check 8): half is enough."""
    c = Shares()
    c.fees()
    for i in range(LENGTH - c.height):
        if i == 11:
            k = c.vkeys[1].public
            from dgi.validators import build_exit
            c.block(("exitValidator", build_exit(NET, operator_id="op-1", operator_key=c.okey("op-1"), validator_key=k,
                                                 last_change=c.m.state.validators[k]["last_change"])), signers=(c.address["op-1"],))
        else:
            c.block(signers=(c.address["op-0"], *([c.address["op-1"]] if i < 11 else [])) if i % 2 or i < 11 else (c.address["op-0"],))
    c.block()
    assert c.held_coins == {"op-0": 300, "op-1": 300}


def test_no_fees_are_lost_where_blocks_have_no_signers():
    c = Shares()
    c.fees()
    c.pass_until(c.t["ends"] + 1)
    assert not c.held_coins and c.t["balance"] == COINS and c.shared == [{"fees": FEES, "each": 0, "to": []}]


def test_the_report_shows_who_got_a_share():
    c = Shares()
    c.fees = lambda n=0: None  # the report makes the blocks again, and knows of no fees put there by hand
    c.block(signers=(c.address["op-1"],))
    r = c.shows(treasury)
    assert r["this_period"]["blocks_signed"] == {"op-1": 1} and r["prices"] == {"role": 100, "fee": 60, "fee_now": 60}
    assert r["work"] == [] and r["periods"][0]["shared"] is None


def test_the_fees_of_work_are_shared_and_the_report_shows_every_coin(cfg, coin):  # noqa: F811
    """One workflow, its period and the next, with the report made from the blocks."""
    coin.params = {"coin_period": 25, "coin_fee": 61}
    f = Flow(cfg, number_task(answer="5", reference="6")).contribute().publish().reveal()
    f.submit()
    app, wf = f.reg.orderer.app, f.wf
    f.reg.advance(app.machine.state.treasury["now"]["ends"] + 1 - f.reg.height)
    r = treasury(app.genesis, app.store.records())
    reviewer, asks = by(f.fed, f.wid, "review")["review"], payer(f.fed)
    [row] = r["work"]
    settled = f.cr["outcomes_settled_at"]
    assert row == {"workflow_id": f.wid, "operator_id": asks, "registered_at": wf.height, "price": PRICE, "roles": 3, "fee": 61, "extra": 0,
                   "returned": 0, "ended_at": wf.ended_at, "paid": [
                       {"height": wf.contributed["review"], "role": "review", "to": reviewer, "amount": PRICE},
                       *({"height": settled, "role": role, "to": None, "amount": PRICE} for role in ("derivation", "hypothesis"))]}
    [at] = [p for p in r["periods"] if p["from"] <= wf.height <= p["ends"]]
    assert at["fees"] == 61 and at["shared"] == {"fees": 61, "each": 0, "to": []}  # one validator orders these blocks, and names no signers
    moved = {a["operator_id"]: a["moved"] for a in r["accounts"]}
    assert moved[asks] == {"for_work": PRICE * (asks == reviewer), "for_validating": 0, "for_requests": -3 * PRICE, "fees": -61,
                           "from_others": 0, "to_others": 0}
    assert moved[reviewer]["for_work"] == PRICE
    assert r["coins"] == {"all": SUPPLY, "at_the_start": SUPPLY, "new": 0, "treasury": SUPPLY - FUNDS + 2 * PRICE + 61,
                          "accounts": FUNDS - 2 * PRICE - 61, "locked_for_work": 0, "fees_to_share": 0}
    assert not r["flags"]


def test_the_report_shows_work_under_way(cfg):  # noqa: F811
    f = Flow(cfg, number_task()).contribute()
    app = f.reg.orderer.app
    r = treasury(app.genesis, app.store.records())
    assert r["coins"]["locked_for_work"] == 2 * PRICE and r["coins"]["fees_to_share"] == FEE and r["work"][0]["ended_at"] is None
    assert r["periods"][-1]["fees"] == FEE and r["periods"][-1]["shared"] is None and [p["role"] for p in r["work"][0]["paid"]] == ["review"]


# -- the prices are rules ---------------------------------------------------------------------------------------------------------------------

def test_a_vote_changes_the_prices_step_by_step():
    from dgi.rule_changes import PROPOSE

    c = Coins()
    for to in (201, 49, 0, -1, True, 100):
        c.refused(PROPOSE, c.proposal(coin_role_price=to), "")
    c.refused(PROPOSE, c.proposal(coin_fee=121), "at most doubles or halves coin_fee")
    c.makes(coin_role_price=200, coin_fee=30)
    assert (c.m.params.coin_role_price, c.m.params.coin_fee) == (200, 30)


# -- check 12: a branch -----------------------------------------------------------------------------------------------------------------------------

def test_a_branch_gives_back_what_was_locked(cfg, smoke):  # noqa: F811
    run = Run(cfg, smoke)
    run.contribute_all()
    a = run.reg.state
    did = by(run.fed, run.wid, "review")
    assert a.coins_locked[run.wid]["settled"] == ["review"] and a.treasury["now"]["fees"] == FEE
    new = convert(a)
    coins_go_along(run.reg.machine.params, new)  # all are there
    assert coins_of(new) == coins_of(a) == SUPPLY and not (new.coins_locked or new.work_undrawn or new.blocks_signed)
    assert new.accounts[payer(run.fed)] == a.accounts[payer(run.fed)] + 2 * PRICE
    assert all(new.accounts[op] >= PRICE for op in did.values())  # what was paid stays paid
    assert new.treasury["now"]["fees"] == FEE and a.coins_locked[run.wid]["roles"] == 3
    # The first period begins with those fees in the treasury.
    run.reg.machine.state.treasury = {k: dict(v) for k, v in new.treasury.items()}
    run.reg.machine._run_treasury(a.height + 1)
    assert run.reg.machine.state.treasury["now"]["balance"] == new.treasury["now"]["balance"] + FEE
    assert run.reg.machine.state.treasury["now"]["fees"] == 0
    # One whose account was empty has it again.
    del a.accounts[payer(run.fed)]
    assert convert(a).accounts[payer(run.fed)] == 2 * PRICE


# -- what must never be is found ----------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("spoil, match", [
    (lambda s, wid: s.coins_locked.__setitem__("wf-x", {**s.coins_locked[wid]}), "which has ended"),
    (lambda s, wid: setattr(s.workflows[wid], "ended_at", 5), "which has ended"),
    (lambda s, wid: s.coins_locked[wid].__setitem__("settled", ["review", "review"]), "paid twice"),
    (lambda s, wid: s.coins_locked[wid].__setitem__("settled", ["corroboration"]), "or not done"),
    (lambda s, wid: s.coins_locked[wid].__setitem__("roles", 0), "paid twice"),
    (lambda s, wid: s.work_undrawn.__setitem__(wid, None), "work_undrawn is wrong"),
    (lambda s, wid: s.work_undrawn.__setitem__("wf-x", None), "that nobody pays for"),
    (lambda s, wid: s.blocks_signed.__setitem__("op", 10**6), "more blocks than the period has"),
    (lambda s, wid: s.treasury["now"].update(fees=-1, balance=s.treasury["now"]["balance"] + FEE + 1), "nobody's"),
])
def test_a_wrong_state_is_found(cfg, smoke, spoil, match):  # noqa: F811
    run = Run(cfg, smoke)
    run.contribute_all()
    run.reg.machine.check_treasury()
    spoil(run.reg.state, run.wid)
    machine = run.reg.machine
    with pytest.raises(RuntimeError, match=match):
        {"nobody's": machine.check_coins, "work_undrawn is wrong": machine.check_treasury}.get(match, machine.check_payments)()

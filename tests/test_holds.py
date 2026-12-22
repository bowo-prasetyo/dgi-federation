"""ADR 0007 Amendment 16: what holds a finished workflow (§33).

A calibration supplier is registered by an operator, and only its own operator's requesters run, and
are held by, the sets it commits; an operator has at most ``max_open_calibration_sets`` sets open. No
schedule entry holds a workflow: a reveal entry carries its operator and counts for it whether or
not the workflow has retired. These are the checks of §33.5; with ``DGI_CHECK_APP_HASH``
(tests/conftest.py), every block also checks ``calibration_open`` against the sets and that every
reveal entry names an operator."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_calibration import supplier
from test_retirement import RETENTION, due, pass_to, small

from dgi import calibration
from dgi.config import build_federation, load_config
from dgi.consensus import ConsensusParams, GenesisError, check_params
from dgi.keys import KeyPair
from dgi.registry import RegistryError, build_supplier_registration
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def pool_mock():
    return load_config(ROOT / "configs" / "pool-mock.toml")


@pytest.fixture
def nocheck():
    return load_tasks(ROOT / "benchmarks" / "nocheck-confirm.jsonl")


def commit(fed, tasks, *, set_id="cal-1", supplier_id="supplier-1", key=None):
    """Commit ``tasks`` as a set; return the reveal to submit later."""
    reg, key = fed.registry, key or supplier(fed, supplier_id)
    secret = calibration.seal(tasks, set_id=set_id, supplier_id=supplier_id, sealed=True)
    reg.commit_calibration(calibration.build_commit(
        reg.network_id, set_id=set_id, supplier_id=supplier_id, key=key, salt=secret["salt"],
        task_hashes=secret["task_hashes"], sealed_tasks=secret["sealed_tasks"]))
    return lambda: calibration.build_reveal(
        reg.network_id, set_id=set_id, supplier_id=supplier_id, key=key, salt=secret["salt"],
        task_hashes=secret["task_hashes"], sealed_tasks=secret["sealed_tasks"])


def other_operator(fed) -> str:
    """An operator other than the federation requester's."""
    mine = fed.registry.state.requester_operators[fed.requester.requester_id]
    return next(op for op in sorted(fed.operator_keys) if op != mine)


def register_under(fed, operator_id, supplier_id, key):
    fed.registry.register_supplier(build_supplier_registration(
        fed.registry.network_id, supplier_id=supplier_id, supplier_key=key, operator_id=operator_id,
        operator_key=fed.operator_keys[operator_id]))


# -- §33.5 item 1: the gap ------------------------------------------------------------------


def test_a_supplier_no_operator_registered_cannot_commit(pool_mock, nocheck):
    """§33.2 item 1: before this amendment, this commitment was applied, and held every later workflow."""
    fed = build_federation(pool_mock, nocheck[:1])
    with pytest.raises(RegistryError, match="not registered by an operator"):
        commit(fed, nocheck[:1], supplier_id="nobody", key=KeyPair.generate())
    assert not fed.registry.state.calibration_sets and "nobody" not in fed.registry.state.suppliers
    supplier(fed)
    with pytest.raises(RegistryError, match="bound to a different key"):
        commit(fed, nocheck[:1], key=KeyPair.generate())


# -- §33.5 item 2: registering a supplier ---------------------------------------------------


def test_a_supplier_registration_is_checked_like_a_requesters(pool_mock, nocheck):
    fed = build_federation(pool_mock, nocheck[:1])
    reg, key = fed.registry, KeyPair.generate()
    op = reg.state.requester_operators[fed.requester.requester_id]

    def payload(**over):
        args = {"supplier_id": "supplier-1", "supplier_key": key, "operator_id": op,
                "operator_key": fed.operator_keys[op], **over}
        return build_supplier_registration(reg.network_id, **args)

    with pytest.raises(RegistryError, match="invalid operator signature"):
        reg.register_supplier(payload(operator_key=KeyPair.generate()))
    bad = payload()
    bad["supplier_signature"] = KeyPair.generate().sign(reg.network_id, "registerSupplier/proof-of-possession",
                                                         bad["body"])
    with pytest.raises(RegistryError, match="invalid supplier signature"):
        reg.register_supplier(bad)
    with pytest.raises(RegistryError, match="operator nobody is not registered"):
        reg.register_supplier(payload(operator_id="nobody"))
    with pytest.raises(RegistryError, match="not a node id"):
        reg.register_supplier(payload(supplier_id=next(iter(reg.state.nodes))))
    reg.register_supplier(payload())
    assert reg.state.supplier_operators["supplier-1"] == op and reg.state.suppliers["supplier-1"] == key.public
    with pytest.raises(RegistryError, match="already registered by operator"):
        reg.register_supplier(payload(operator_id=other_operator(fed), operator_key=fed.operator_keys[other_operator(fed)]))


# -- §33.5 item 3: the cap -----------------------------------------------------------------


def test_an_operator_has_at_most_the_cap_of_open_sets(pool_mock, nocheck):
    fed = build_federation(pool_mock, nocheck[:3])
    machine, reg = small(fed, calibration_reveal_window=20), fed.registry
    reveal = commit(fed, nocheck[:1])
    with pytest.raises(RegistryError, match="max_open_calibration_sets"):
        commit(fed, nocheck[1:2], set_id="cal-2")
    fed.workflow.run(nocheck[0])
    reg.reveal_calibration(reveal())  # revealed: no longer open
    commit(fed, nocheck[1:2], set_id="cal-2")
    cset = machine.state.calibration_sets["cal-2"]
    pass_to(fed, cset["reveal_deadline"])  # missed: no longer open either
    assert cset["missed"] and not machine.state.calibration_open
    commit(fed, nocheck[2:3], set_id="cal-3")
    # Another operator's supplier is not counted against this one.
    other = other_operator(fed)
    key = KeyPair.generate()
    register_under(fed, other, "supplier-2", key)
    commit(fed, nocheck[2:3], set_id="cal-4", supplier_id="supplier-2", key=key)
    assert sorted(machine.state.calibration_open) == sorted([other, reg.state.supplier_operators["supplier-1"]])


# -- §33.5 item 4: who runs the tasks --------------------------------------------------------


def test_a_task_run_only_by_another_operators_requester_has_not_run_for_the_set(pool_mock, nocheck):
    fed = build_federation(pool_mock, nocheck[:1])
    reg, key, other = fed.registry, KeyPair.generate(), other_operator(fed)
    register_under(fed, other, "supplier-2", key)
    reveal = commit(fed, nocheck[:1], supplier_id="supplier-2", key=key)
    fed.workflow.run(nocheck[0])  # by the federation's requester, of another operator than the supplier's
    with pytest.raises(RegistryError, match=f"has not run for operator {other}"):
        reg.reveal_calibration(reveal())


def test_a_task_run_by_its_own_operators_requester_is_revealed_and_scored(pool_mock, nocheck):
    fed = build_federation(pool_mock, nocheck[:1])
    reg = fed.registry
    reveal = commit(fed, nocheck[:1])
    wf = reg.workflow(fed.workflow.run(nocheck[0]).workflow_id)
    reg.reveal_calibration(reveal())
    assert wf.calibration_set == "cal-1"
    assert reg.state.calibration_sets["cal-1"]["revealed"]["workflows"] == [wf.workflow_id]
    reg.score_calibration(calibration.build_score(reg.network_id, wf.workflow_id, wf.syntheses[0]["inputs"],
                                                  fed.store))
    assert wf.sealed_score is not None


# -- §33.5 item 5: the narrowed hold --------------------------------------------------------


def test_an_open_set_holds_only_its_own_operators_later_workflows(pool_mock, nocheck):
    fed = build_federation(pool_mock, nocheck[:2])
    machine, reg = small(fed, calibration_reveal_window=60), fed.registry
    key, other = KeyPair.generate(), other_operator(fed)
    register_under(fed, other, "supplier-2", key)
    commit(fed, nocheck[1:2], supplier_id="supplier-2", key=key)  # never revealed
    wf = reg.workflow(fed.workflow.run(nocheck[0]).workflow_id)
    at = due(wf)
    pass_to(fed, at - 1)
    assert wf.workflow_id in machine.state.workflows
    assert machine.retirement_hold(wf, reg.height) is None
    pass_to(fed, at)  # exactly when it would retire with no set open
    assert machine.archive[wf.workflow_id]["retired_at"] == at
    # The same set of its own operator holds it.
    fed = build_federation(pool_mock, nocheck[:2])
    machine, reg = small(fed, calibration_reveal_window=60), fed.registry
    commit(fed, nocheck[1:2])
    wf = reg.workflow(fed.workflow.run(nocheck[0]).workflow_id)
    pass_to(fed, due(wf) + 1)
    assert machine.retirement_hold(wf, reg.height) == (
        "an unrevealed calibration set of its requester's operator may hold its task")


# -- §33.5 item 6: deadlines ----------------------------------------------------------------


def test_a_checked_workflow_retires_before_its_deadlines_and_its_reveal_entry_still_counts(mock_config, tasks):
    fed = build_federation(mock_config, tasks[:1])
    machine, reg = small(fed), fed.registry
    wf = reg.workflow(fed.workflow.run(tasks[0]).workflow_id)
    wid, op = wf.workflow_id, reg.state.requester_operators[fed.requester.requester_id]
    assert wf.checks is not None and wf.checks["reveal_deadline"] > wf.ended_at + RETENTION
    pass_to(fed, wf.ended_at + RETENTION)
    assert machine.archive[wid]["retired_at"] == wf.ended_at + RETENTION  # before: its reveal deadline
    entries = [e for es in machine.state.schedule.values() for e in es if e[1] == wid]
    assert sorted(e[0] for e in entries) == ["answers", "assignment", "reveal"]  # still named, once retired
    assert ["reveal", wid, op] in entries
    pass_to(fed, wf.checks["reveal_deadline"])
    assert machine.state.reveal_records[op] == {"due": 1, "missed": 0}


def test_the_missed_reveal_gate_counts_every_reveal_deadline_once(mock_config, tasks):
    fed = build_federation(mock_config, tasks[:3])
    machine, reg = small(fed), fed.registry
    wfs = [reg.any_workflow(fed.workflow.run(t).workflow_id) for t in tasks[:3]]
    checked = [wf for wf in wfs if wf.checks is not None]
    assert checked
    pass_to(fed, max(wf.checks["reveal_deadline"] for wf in checked))
    op = reg.state.requester_operators[fed.requester.requester_id]
    assert machine.state.reveal_records[op]["due"] == len(checked)
    assert all(wf.workflow_id in machine.archive for wf in wfs)


# -- §33.3 item 6: the parameter ------------------------------------------------------------


def test_the_cap_is_a_genesis_parameter_with_the_designs_default():
    assert ConsensusParams().max_open_calibration_sets == 1
    for bad in (0, -1, True, 1.5):
        with pytest.raises(GenesisError, match="max_open_calibration_sets"):
            check_params(ConsensusParams(max_open_calibration_sets=bad), 1)

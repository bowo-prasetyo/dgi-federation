"""ADR 0007 Amendment 14: finished workflows leave the state (§31).

A registration carries ``register_by`` and the workflow id carries it too, so a registration is
refused once that height has passed, whether it is a replay or a reuse of the id. A finished
workflow retires at the end of a block, at most ``max_retirements_per_block`` of them, once
``workflow_retention`` heights have passed since it ended and nothing holds it. A calibration set is
revealed within its window or recorded missed. Retired workflows are kept in an archive that is not
state, and reports read it. These are the checks of §31.5; with ``DGI_CHECK_APP_HASH``
(tests/conftest.py), every block also checks the indexes, the retirement queue among them."""

from __future__ import annotations

import json
from dataclasses import asdict, replace
from pathlib import Path

import pytest
from test_calibration import supplier
from test_replay_protection import replayed_after

from dgi import calibration
from dgi.config import build_federation, load_config
from dgi.consensus import ConsensusParams, Genesis
from dgi.registry import (
    CODE_REJECTED,
    LocalRegistry,
    RegistryError,
    all_workflows,
    build_workflow_registration,
    expiring_workflow_id,
    latest_register_by,
    request_of,
    settlement_report,
    task_key,
)
from dgi.tasks import load_tasks
from dgi.workflow import reproduce_checks

ROOT = Path(__file__).resolve().parent.parent
RETENTION = 5


def small(fed, **params):
    """Short windows on the federation's state machine (genesis parameters), before any workflow, and
    a short role deadline, which also sets the answer and reveal windows of checked work."""
    machine = fed.registry.machine
    machine.params = replace(machine.params, **{"registration_window": 3, "workflow_retention": RETENTION,
                                                **params})
    fed.workflow.selection = replace(fed.workflow.selection, deadline=30)
    return machine


def seed_of(fed) -> str:
    return fed.workflow.selection.beacon_seed or fed.registry.network_id


def due(wf) -> int:
    """The first block at whose end a finished workflow with nothing holding it retires. No deadline
    the schedule still names holds it (Amendment 16, §33.3 item 5)."""
    return max(wf.ended_at + RETENTION, wf.body["register_by"])


def pass_to(fed, height: int) -> None:
    """Let blocks pass until ``height`` is committed (replay mode: beacon rounds, one a block)."""
    reg = fed.registry
    while reg.height < height:
        reg.append_beacon(seed_of(fed))


def registration(fed, wid: str, *, task_hash: str = "sha256:" + "1" * 64, register_by: int | None = None):
    reg = fed.registry
    return build_workflow_registration(
        reg.network_id, workflow_id=wid, workflow_type="x", task_id="t", task_hash=task_hash,
        requirements=fed.workflow.selection.requirements("math"), seed_delay=1,
        requester_id=fed.requester.requester_id, requester_key=fed.requester.key, register_by=register_by)


# -- item 1: registration expiry ------------------------------------------------------

def test_a_registration_is_refused_past_its_register_by_too_far_ahead_or_with_an_id_not_carrying_it(
        mock_config, tasks):
    fed = build_federation(mock_config, tasks[:1])
    reg = fed.registry
    window = reg.machine.params.registration_window
    latest = latest_register_by(reg)
    assert latest == reg.height + window

    with pytest.raises(RegistryError, match="expired at height"):
        reg.register_workflow(registration(fed, expiring_workflow_id("wf-late", reg.height)))
    with pytest.raises(RegistryError, match="heights ahead"):
        reg.register_workflow(registration(fed, expiring_workflow_id("wf-far", latest + 2)))
    with pytest.raises(RegistryError, match=r"must end in \.r"):
        reg.register_workflow(registration(fed, expiring_workflow_id("wf-odd", latest), register_by=latest - 1))
    with pytest.raises(ValueError, match="carries no register_by"):
        registration(fed, "wf-plain")
    reg.register_workflow(registration(fed, expiring_workflow_id("wf-ok", latest)))
    reg.register_workflow(registration(fed, expiring_workflow_id("wf-now", reg.height + 1),
                                       task_hash="sha256:" + "2" * 64))  # register_by = its own block


# -- item 2: retirement -----------------------------------------------------------------

def test_a_finished_workflow_retires_exactly_when_it_may_with_its_checkpoints_and_index_entries(
        mock_config, tasks):
    fed = build_federation(mock_config, tasks[:1])
    machine, reg = small(fed), fed.registry
    wid = fed.workflow.run(tasks[0]).workflow_id
    wf = reg.workflow(wid)
    assert wf.ended_at is not None and wf.checkpoint_ids and machine.state.retiring() == [wid]
    cps, task_hash, at = list(wf.checkpoint_ids), wf.body["task_hash"], due(wf)

    pass_to(fed, at - 1)
    assert wid in machine.state.workflows  # one block early
    pass_to(fed, at)
    state = machine.state
    assert wid not in state.workflows and not state.retiring()
    assert wid not in state.checkpoints_by_workflow and task_hash not in state.workflows_by_task
    assert not any(cp in state.checkpoints for cp in cps)
    assert state.task_first_registered[task_key(task_hash)] == wf.height  # kept (§31.8)
    archived = machine.archive[wid]
    assert archived["retired_at"] == at and archived["workflow"] is wf and sorted(archived["checkpoints"]) == sorted(cps)
    machine.check_indexes()
    with pytest.raises(RegistryError, match="unknown workflow"):
        reg.workflow(wid)
    assert reg.any_workflow(wid) is wf


def test_a_workflow_waits_for_its_registration_to_expire(mock_config, tasks):
    fed = build_federation(mock_config, tasks[:1])
    machine = small(fed, registration_window=80)  # register_by past the retention
    wf = fed.registry.workflow(fed.workflow.run(tasks[0]).workflow_id)
    assert wf.body["register_by"] > wf.ended_at + RETENTION
    pass_to(fed, wf.body["register_by"] - 1)
    assert wf.workflow_id in machine.state.workflows
    assert machine.retirement_hold(wf, fed.registry.height) == "its registration has not expired"
    pass_to(fed, wf.body["register_by"])
    assert wf.workflow_id in machine.archive


# -- item 3: replays after retirement ----------------------------------------------------

def test_every_operation_of_a_retired_workflow_is_refused_again_and_its_id_cannot_be_registered_again(
        mock_config, tasks):
    fed = build_federation(mock_config, tasks[:1])
    machine, reg = small(fed), fed.registry
    wid = fed.workflow.run(tasks[0]).workflow_id
    wf = reg.workflow(wid)
    pass_to(fed, due(wf))
    assert wid in machine.archive

    counts = replayed_after(fed)  # every operation of the ledger, as its request: code 1
    assert {"registerWorkflow", "roleAssignment", "recordCheckpoint", "recordSynthesis"} <= set(counts)
    logs = {}
    for e in machine.entries:
        op, payload = e["entry"]["operation"], e["entry"]["payload"]
        logs.setdefault(op, machine.check(op, request_of(op, payload), keep=False).log)
    assert "expired" in logs["registerWorkflow"]
    assert "workflow is not registered" in logs["recordCheckpoint"]
    assert "unknown workflow" in logs["recordSynthesis"] and "unknown workflow" in logs["roleAssignment"]

    # The same id, signed again for another task: refused by its height alone.
    again = reg.submit("registerWorkflow", registration(fed, wid, task_hash="sha256:" + "3" * 64))
    assert again.code == CODE_REJECTED and "expired" in again.log


# -- item 4: the cap and the holds ------------------------------------------------------

def test_a_block_retires_at_most_the_cap(mock_config, tasks):
    fed = build_federation(mock_config, tasks[:3])
    machine = small(fed, max_retirements_per_block=1)
    wfs = [fed.registry.workflow(fed.workflow.run(t).workflow_id) for t in tasks[:3]]
    pass_to(fed, max(due(wf) for wf in wfs))
    retired = []
    while len(machine.archive) < 3:
        before = len(machine.archive)
        pass_to(fed, fed.registry.height + 1)
        retired.append(len(machine.archive) - before)
    assert all(n <= 1 for n in retired)
    assert [machine.archive[wf.workflow_id]["retired_at"] for wf in wfs] == sorted(
        machine.archive[wf.workflow_id]["retired_at"] for wf in wfs)


def _commit(fed, tasks, set_id="cal-1"):
    reg, key = fed.registry, supplier(fed)
    secret = calibration.seal(tasks, set_id=set_id, supplier_id="supplier-1", sealed=True)
    reg.commit_calibration(calibration.build_commit(
        reg.network_id, set_id=set_id, supplier_id="supplier-1", key=key, salt=secret["salt"],
        task_hashes=secret["task_hashes"], sealed_tasks=secret["sealed_tasks"]))
    return lambda: calibration.build_reveal(
        reg.network_id, set_id=set_id, supplier_id="supplier-1", key=key, salt=secret["salt"],
        task_hashes=secret["task_hashes"], sealed_tasks=secret["sealed_tasks"])


@pytest.fixture
def nocheck():
    return load_tasks(ROOT / "benchmarks" / "nocheck-confirm.jsonl")


@pytest.fixture
def pool_mock():
    return load_config(ROOT / "configs" / "pool-mock.toml")


def test_an_unrevealed_calibration_set_holds_later_workflows_until_its_reveal_window_passes(pool_mock, nocheck):
    fed = build_federation(pool_mock, nocheck[:1])
    machine, reg = small(fed, calibration_reveal_window=30), fed.registry
    reveal = _commit(fed, nocheck[:1])
    cset = machine.state.calibration_sets["cal-1"]
    wf = reg.workflow(fed.workflow.run(nocheck[0]).workflow_id)
    assert wf.height > cset["commit_height"]
    pass_to(fed, max(due(wf), cset["reveal_deadline"] - 1))
    assert wf.workflow_id in machine.state.workflows  # held: the set may name its task
    assert machine.retirement_hold(wf, reg.height) == (
        "an unrevealed calibration set of its requester's operator may hold its task")
    pass_to(fed, cset["reveal_deadline"])
    assert cset["missed"] and "cal-1" not in machine.state.calibration_open
    with pytest.raises(RegistryError, match="missed its reveal deadline"):
        reg.reveal_calibration(reveal())
    pass_to(fed, reg.height + 2)
    assert wf.workflow_id in machine.archive


def test_a_held_workflow_holds_up_no_other_and_retires_unscored_after_the_score_window(pool_mock, nocheck):
    fed = build_federation(pool_mock, nocheck[:2])
    machine, reg = small(fed, calibration_score_window=25), fed.registry
    reveal = _commit(fed, nocheck[:1])
    held = reg.workflow(fed.workflow.run(nocheck[0]).workflow_id)
    reg.reveal_calibration(reveal())
    revealed_at = machine.state.calibration_sets["cal-1"]["revealed"]["height"]
    other = reg.workflow(fed.workflow.run(nocheck[1]).workflow_id)
    assert held.syntheses and held.sealed_score is None and held.calibration_set == "cal-1"
    assert held.ended_at <= other.ended_at  # it ended first

    pass_to(fed, due(other))
    assert other.workflow_id in machine.archive  # behind the held one in the queue, and retired first
    assert held.workflow_id in machine.state.workflows
    assert machine.retirement_hold(held, reg.height) == "it can still be scored on its sealed answer"
    pass_to(fed, revealed_at + 25)
    assert held.workflow_id in machine.archive


def test_a_task_that_ran_before_the_commitment_is_refused_even_once_its_workflow_has_retired(pool_mock, nocheck):
    fed = build_federation(pool_mock, nocheck[:1])
    machine, reg = small(fed), fed.registry
    early = reg.workflow(fed.workflow.run(nocheck[0]).workflow_id)
    pass_to(fed, due(early))
    assert early.workflow_id in machine.archive
    reveal = _commit(fed, nocheck[:1])
    fed.workflow.run(nocheck[0])
    with pytest.raises(RegistryError, match=f"registered before the commitment \\(at height {early.height}\\)"):
        reg.reveal_calibration(reveal())


# -- items 5 and 6: calibration, reports and the archive -----------------------------------

def _canonical(wfs) -> str:
    return json.dumps([asdict(wf) for wf in wfs], sort_keys=True, default=lambda o: sorted(o))


def test_reports_read_the_archive_and_give_the_same_numbers_as_with_nothing_retired(mock_config, tasks):
    kept, retired = build_federation(mock_config, tasks[:3]), build_federation(mock_config, tasks[:3])
    small(kept, workflow_retention=10**6)
    machine = small(retired)
    for t in tasks[:3]:
        kept.workflow.run(t)
        retired.workflow.run(t)
    pass_to(retired, max(due(wf) for wf in retired.registry.state.workflows.values()))
    pass_to(kept, retired.registry.height)
    assert len(machine.archive) == 3 and not machine.state.workflows and len(kept.registry.state.workflows) == 3

    assert _canonical(all_workflows(retired.registry)) == _canonical(all_workflows(kept.registry))
    assert settlement_report(retired.registry) == settlement_report(kept.registry)
    by_id = {t.task_id: t for t in tasks[:3]}
    assert reproduce_checks(retired.registry, by_id, allow_code_execution=False) == \
        reproduce_checks(kept.registry, by_id, allow_code_execution=False)
    assert retired.registry.state.records == kept.registry.state.records


def test_the_archive_is_rebuilt_by_replaying_the_blocks(mock_config, tasks, tmp_path):
    fed = build_federation(mock_config, tasks[:2], state_dir=tmp_path)
    machine = small(fed)
    for t in tasks[:2]:
        fed.workflow.run(t)
    pass_to(fed, max(due(wf) for wf in machine.state.workflows.values()))
    assert len(machine.archive) == 2

    genesis = Genesis(fed.registry.network_id, params=machine.params,
                      checker_operators=tuple(machine.checker_operators.items()))
    again = LocalRegistry(fed.registry.network_id, fed.registry.path, genesis=genesis)
    assert again.app_hash == fed.registry.app_hash
    assert {w: a["retired_at"] for w, a in again.machine.archive.items()} == \
        {w: a["retired_at"] for w, a in machine.archive.items()}
    assert _canonical(again.all_workflows()) == _canonical(fed.registry.all_workflows())
    again.verify_log()


def test_the_defaults_are_the_designs_and_are_checked_in_the_genesis():
    from dgi.consensus import GenesisError, check_params

    p = ConsensusParams()
    assert (p.registration_window, p.workflow_retention, p.max_retirements_per_block,
            p.calibration_reveal_window, p.calibration_score_window) == (1000, 10000, 256, 100000, 10000)
    for name in ("registration_window", "workflow_retention", "max_retirements_per_block",
                 "calibration_reveal_window", "calibration_score_window"):
        with pytest.raises(GenesisError, match=name):
            check_params(replace(p, **{name: 0}), 4)

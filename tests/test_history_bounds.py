"""ADR 0007 Amendment 15: beacon rounds, task hashes and checkpoints without a grant (§32).

A workflow is assigned within ``assignment_window`` heights of its seed's height, or it ends as
unassigned and retires. With that, beacon rounds far enough behind can be read by no workflow, and
they are pruned at the end of a block. First registrations are kept by a 64-bit prefix of the task
hash. A checkpoint with no grant is refused, except when re-reading a ledger written before
ADR 0001. These are the checks of §32.5; with ``DGI_CHECK_APP_HASH`` (tests/conftest.py), every block
also checks the kept beacon rounds and that every checkpoint belongs to a workflow in the state."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from pathlib import Path

import pytest
from test_retirement import RETENTION, _commit, pass_to, seed_of, small

from dgi import selection
from dgi.canonical import hash_value
from dgi.config import build_federation, load_config
from dgi.consensus import ConsensusParams, GenesisError, check_params
from dgi.registry import (
    CODE_REJECTED,
    MAX_SEED_DELAY,
    RegistryError,
    beacon_value,
    build_workflow_registration,
    expiring_workflow_id,
    latest_register_by,
    task_key,
)
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent
WINDOW = 5


def register(fed, name: str, *, seed_delay: int = 1, task_hash: str | None = None) -> str:
    """Register a workflow, and assign nothing."""
    reg = fed.registry
    wid = expiring_workflow_id(name, latest_register_by(reg))
    reg.register_workflow(build_workflow_registration(
        reg.network_id, workflow_id=wid, workflow_type="x", task_id=name,
        task_hash=task_hash or "sha256:" + hashlib.sha256(name.encode()).hexdigest(),
        requirements=fed.workflow.selection.requirements("math"), seed_delay=seed_delay,
        requester_id=fed.requester.requester_id, requester_key=fed.requester.key))
    return wid


def kept_heights(state) -> list[int]:
    return [state.beacons[r]["height"] for r in range(state.beacon_head, state.beacon_next)]


# -- item 1: the role assignment deadline ----------------------------------------------------

def test_a_workflow_not_assigned_within_its_window_ends_as_unassigned_and_retires(mock_config, tasks):
    fed = build_federation(mock_config, tasks[:1])
    machine, reg = small(fed, assignment_window=WINDOW), fed.registry
    wf = reg.workflow(register(fed, "wf-late"))
    deadline = machine.assignment_deadline(wf)
    assert deadline == wf.height + 1 + WINDOW

    pass_to(fed, deadline - 1)
    assert wf.outcome is None and wf.ended_at is None  # not one height early
    pass_to(fed, deadline)
    assert wf.outcome == "unassigned" and wf.ended_at == deadline and wf.assignment is None
    with pytest.raises(RegistryError, match="its assignment window has passed"):
        reg.record_role_assignment(reg.prepare_role_assignment(wf.workflow_id))
    assert machine.retirement_hold(wf, deadline + RETENTION) is None
    pass_to(fed, max(deadline + RETENTION, wf.body["register_by"]))
    assert wf.workflow_id in machine.archive
    assert machine.archive[wf.workflow_id]["workflow"].outcome == "unassigned"


def test_a_workflow_assigned_at_the_last_height_of_its_window_is_assigned_as_before(mock_config, tasks):
    fed = build_federation(mock_config, tasks[:1])
    machine, reg = small(fed, assignment_window=WINDOW), fed.registry
    wf = reg.workflow(register(fed, "wf-just"))
    pass_to(fed, machine.assignment_deadline(wf) - 2)  # the assignment executes at the deadline - 1
    reg.record_role_assignment(reg.prepare_role_assignment(wf.workflow_id))
    assert wf.assignment is not None and wf.outcome != "unassigned"
    pass_to(fed, machine.assignment_deadline(wf) + 1)
    assert wf.outcome != "unassigned"  # the schedule entry finds it assigned


# -- item 2: beacon rounds ----------------------------------------------------------------------

def test_beacon_rounds_behind_the_window_are_pruned_and_no_others(mock_config, tasks):
    fed = build_federation(mock_config, tasks[:1])
    machine, reg = small(fed, assignment_window=WINDOW), fed.registry
    pass_to(fed, 60)
    state = machine.state
    floor = reg.height - WINDOW - MAX_SEED_DELAY
    assert state.beacon_head > 1 and min(kept_heights(state)) == floor
    assert state.beacon_pruned_height == floor - 1  # one round a block, here
    assert state.beacon_next == len(state.beacons) + state.beacon_head
    machine.check_indexes()


def test_at_most_the_cap_of_rounds_is_pruned_in_a_block(mock_config, tasks):
    fed = build_federation(mock_config, tasks[:1])
    machine, reg = small(fed, assignment_window=1000, max_retirements_per_block=2), fed.registry
    pass_to(fed, 40)
    state = machine.state
    assert state.beacon_head == 1
    machine.params = replace(machine.params, assignment_window=WINDOW)  # a backlog of about 19 rounds
    pass_to(fed, 41)
    assert state.beacon_head == 3
    pass_to(fed, 60)
    assert min(kept_heights(state)) == reg.height - WINDOW - MAX_SEED_DELAY


def test_the_longest_seed_delay_assigned_last_draws_the_seed_it_would_have(mock_config, tasks):
    fed = build_federation(mock_config, tasks[:1])
    machine, reg = small(fed, assignment_window=WINDOW), fed.registry
    pass_to(fed, 30)
    wf = reg.workflow(register(fed, "wf-slow", seed_delay=MAX_SEED_DELAY))
    target = wf.height + MAX_SEED_DELAY
    pass_to(fed, target)
    expected = dict(reg.seed_for(wf.workflow_id))
    assert expected["height"] == target
    pass_to(fed, machine.assignment_deadline(wf) - 2)
    assert machine.state.beacon_head > 1  # rounds were pruned meanwhile
    reg.record_role_assignment(reg.prepare_role_assignment(wf.workflow_id))
    assert {k: wf.assignment["seed"][k] for k in ("round", "height", "value")} == expected


def test_rounds_are_numbered_by_the_counter_and_a_pruned_round_cannot_be_replayed(mock_config, tasks):
    fed = build_federation(mock_config, tasks[:1])
    machine, reg = small(fed, assignment_window=WINDOW), fed.registry
    pass_to(fed, 40)
    state = machine.state
    seed = seed_of(fed)
    assert reg.machine.beacon_round(seed)["round"] == state.beacon_next
    for round_ in (1, state.beacon_next - 1):  # pruned, and kept
        replayed = {"beacon_seed": seed, "network_id": reg.network_id, "round": round_,
                    "source": selection.RANDOMNESS_SOURCE, "value": beacon_value(reg.network_id, seed, round_)}
        result = reg.submit("beaconRound", replayed)
        assert result.code == CODE_REJECTED and "stand-in beacon rule" in result.log


# -- item 3: first registrations by a prefix --------------------------------------------------

@pytest.fixture
def pool_mock():
    return load_config(ROOT / "configs" / "pool-mock.toml")


@pytest.fixture
def nocheck():
    return load_tasks(ROOT / "benchmarks" / "nocheck-confirm.jsonl")


def test_first_registrations_are_kept_by_a_64_bit_prefix(mock_config, tasks):
    fed = build_federation(mock_config, tasks[:1])
    small(fed)
    task_hash = "sha256:" + "ab" * 32
    wf = fed.registry.workflow(register(fed, "wf-key", task_hash=task_hash))
    assert task_key(task_hash) == "ab" * 8
    assert dict(fed.registry.state.task_first_registered) == {"ab" * 8: wf.height}


def test_a_task_whose_prefix_matches_an_earlier_registration_is_refused(pool_mock, nocheck):
    """A collision, constructed: another task with the same 64-bit prefix was registered before the
    commitment. The reveal is refused as if the task itself had been (§32.3 item 3)."""
    fed = build_federation(pool_mock, nocheck[:1])
    machine, reg = small(fed), fed.registry
    reveal = _commit(fed, nocheck[:1])
    commit_height = machine.state.calibration_sets["cal-1"]["commit_height"]
    machine.state.task_first_registered[task_key(hash_value(nocheck[0].public_view()))] = commit_height
    fed.workflow.run(nocheck[0])
    with pytest.raises(RegistryError, match=f"registered before the commitment \\(at height {commit_height}\\)"):
        reg.reveal_calibration(reveal())


# -- item 4: checkpoints with no grant ----------------------------------------------------------

def _grantless(fed, wid: str, task) -> dict:
    """A checkpoint of ``wid`` with no grant, produced and signed by an Active node of the federation."""
    node = min(fed.registry.state.nodes)
    rep = fed.workflow.requester.request(node, "solve", {
        "task_id": task.task_id, "sequence": 1, "artifact_type": "hypothesis", "workflow_id": wid,
        "role": "hypothesis", "grant_id": None})
    return rep["checkpoint"]


def test_a_retired_workflows_checkpoint_id_cannot_be_used_again_without_a_grant(mock_config, tasks):
    """§32.2 item 3: before this amendment, this checkpoint was applied with code 0."""
    fed = build_federation(mock_config, tasks[:1])
    machine, reg = small(fed, assignment_window=WINDOW), fed.registry
    wid = fed.workflow.run(tasks[0]).workflow_id
    wf = reg.workflow(wid)
    pass_to(fed, max(wf.ended_at + RETENTION, wf.body["register_by"], wf.scheduled_until))
    assert wid in machine.archive
    cp = _grantless(fed, wid, tasks[0])
    assert cp["checkpoint_id"] in machine.archive[wid]["checkpoints"]  # the same id as an archived one
    with pytest.raises(RegistryError, match="a checkpoint needs a registered workflow and a grant"):
        reg.record_checkpoint(cp)
    assert cp["checkpoint_id"] not in machine.state.checkpoints and wid not in machine.state.checkpoints_by_workflow


def test_a_checkpoint_of_a_workflow_never_registered_is_refused_unless_reading_an_old_ledger(mock_config, tasks):
    fed = build_federation(mock_config, tasks[:1])
    machine, reg = small(fed), fed.registry
    cp = _grantless(fed, "wf-phase1", tasks[0])
    with pytest.raises(RegistryError, match="a checkpoint needs a registered workflow and a grant"):
        reg.record_checkpoint(cp)
    machine.params = replace(machine.params, checkpoints_without_grant=True)
    reg.record_checkpoint(cp)  # the old path, for ledgers written before ADR 0001
    assert cp["checkpoint_id"] in machine.state.checkpoints


def test_the_defaults_are_the_designs_and_are_checked_in_the_genesis():
    p = ConsensusParams()
    assert (p.assignment_window, p.checkpoints_without_grant) == (1000, False)
    check_params(p, 1)
    for bad in (replace(p, assignment_window=0), replace(p, assignment_window=True),
                replace(p, checkpoints_without_grant=1)):
        with pytest.raises(GenesisError):
            check_params(bad, 1)

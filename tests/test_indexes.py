"""ADR 0007 Amendment 12: no operation scans a collection that grows with the ledger's history.

Two indexes kept in state replace three scans: ``checkpoints_by_workflow`` (a workflow id taken by
a checkpoint, and a role's checkpoint) and ``workflows_by_task`` (the workflows of a calibration
set's tasks), and a binary search over the beacon rounds finds a workflow's seed. Every other test
checks the indexes against the collections they index, rebuilt from nothing, after every block
(``StateMachine.check_indexes``, with ``DGI_CHECK_APP_HASH``); these test what the lookups return,
what a check catches, and their cost."""

from __future__ import annotations

import statistics
import time
from dataclasses import replace

import pytest

from dgi.config import build_federation
from dgi.registry import (
    RegistryError,
    StateMachine,
    WorkflowState,
    build_workflow_registration,
)


def scan_role_checkpoint(machine, wf, role):
    """The scan Amendment 12 replaces (the reference)."""
    holder = wf.holder(role)
    for cp in machine.state.checkpoints.values():
        p = cp["participants"][0]
        if cp["workflow"]["workflow_id"] == wf.workflow_id and holder is not None \
                and p["role"] == role and p["node_id"] == holder["node_id"]:
            return cp
    return None


def scan_seed(machine, target):
    s = machine.state
    return next((s.beacons[r] for r in range(s.beacon_head, s.beacon_next) if s.beacons[r]["height"] >= target),
                None)


@pytest.fixture
def ran(mock_config, tasks):
    fed = build_federation(mock_config, tasks[:3])
    for t in tasks[:3]:
        fed.workflow.run(t)
    return fed


def test_a_roles_checkpoint_is_the_one_the_scan_finds(ran):
    machine = ran.registry.machine
    found = 0
    for wf in machine.state.workflows.values():
        for holder in wf.current:
            ref = scan_role_checkpoint(machine, wf, holder["role"])
            if ref is None:
                with pytest.raises(RegistryError, match="no .* contribution recorded"):
                    machine._role_checkpoint(wf, holder["role"])
            else:
                assert machine._role_checkpoint(wf, holder["role"]) is ref
                found += 1
    assert found >= 3


def test_the_indexes_follow_the_ledger(ran):
    state = ran.registry.machine.state
    assert set(state.checkpoints_by_workflow) == {cp["workflow"]["workflow_id"] for cp in state.checkpoints.values()}
    assert sorted(w for ws in state.workflows_by_task.values() for w in ws) == sorted(state.workflows)
    ran.registry.machine.check_indexes()


def test_a_workflow_id_named_by_a_checkpoint_cannot_be_registered(ran, tasks):
    """The check registerWorkflow made by scanning every checkpoint: a checkpoint of a workflow that
    is not registered (a Phase 1 checkpoint) takes its id. Only a ledger written before ADR 0001 holds
    one, so the old path is on (Amendment 15, §32.3 item 4)."""
    reg = ran.registry
    reg.machine.params = replace(reg.machine.params, checkpoints_without_grant=True)
    state = reg.machine.state
    cp = dict(next(iter(state.checkpoints.values())), checkpoint_id="cp-standalone",
              workflow={"workflow_id": "wf-standalone.r1000", "workflow_type": "t", "sequence": 1})
    state.checkpoints["cp-standalone"] = cp
    first = cp["participants"][0]
    state.checkpoints_by_workflow["wf-standalone.r1000"] = {f"{first['role']}/{first['node_id']}": "cp-standalone"}
    t = tasks[0]
    for wid, ok in (("wf-standalone.r1000", False), ("wf-fresh.r1000", True)):
        payload = build_workflow_registration(
            reg.network_id, workflow_id=wid, workflow_type="x", task_id=t.task_id,
            task_hash="sha256:" + "0" * 64, requirements=ran.workflow.selection.requirements(t.kind),
            comparison=None, seed_delay=1, requester_id=ran.requester.requester_id, requester_key=ran.requester.key)
        if ok:
            reg.register_workflow(payload)
        else:
            with pytest.raises(RegistryError, match="already exists"):
                reg.register_workflow(payload)


def test_the_seed_is_the_first_round_at_or_after_the_target():
    machine = StateMachine("net")
    for r, h in enumerate([3, 5, 5, 8, 13], start=1):
        machine.state.beacons[r] = {"round": r, "height": h, "value": f"v{r}"}
        machine.state.beacon_next = r + 1
    machine.state.workflows["wf"] = WorkflowState(workflow_id="wf", height=0, body={"seed_delay": 0}, pool=[],
                                                  pool_hash="h")
    for target in range(16):
        machine.state.workflows["wf"].height = target
        assert machine.seed_for("wf") == scan_seed(machine, target), target


@pytest.mark.parametrize("broken", ["checkpoint", "task", "beacons"])
def test_the_check_catches_an_index_that_differs(ran, broken):
    machine = ran.registry.machine
    state = machine.state
    if broken == "checkpoint":
        wid = next(iter(state.checkpoints_by_workflow))
        state.checkpoints_by_workflow[wid] = {}
    elif broken == "task":
        h = next(iter(state.workflows_by_task))
        state.workflows_by_task[h] = list(reversed(state.workflows_by_task[h])) + ["wf-none"]
    else:
        state.beacons[state.beacon_next] = {"round": state.beacon_next, "height": -1, "value": "v"}
        state.beacon_next += 1
    with pytest.raises(RuntimeError):
        machine.check_indexes()


# ---------------------------------------------------------------------------
# The cost
# ---------------------------------------------------------------------------

def sized_machine(n: int) -> StateMachine:
    """n checkpoints of n workflows, n beacon rounds, n registered tasks; and one workflow, the
    last, whose hypothesis holder recorded the last checkpoint."""
    machine = StateMachine("net")
    s = machine.state
    for i in range(n):
        wid = f"wf-{i}"
        s.checkpoints[f"cp-{i}"] = {"workflow": {"workflow_id": wid},
                                    "participants": [{"role": "hypothesis", "node_id": f"node-{i}"}]}
        s.checkpoints_by_workflow[wid] = {f"hypothesis/node-{i}": f"cp-{i}"}
        s.beacons[i + 1] = {"round": i + 1, "height": 2 * i, "value": "v"}
        s.beacon_next = i + 2
        s.workflows_by_task[f"sha256:{i}"] = [wid]
    last = f"wf-{n - 1}"
    s.workflows[last] = WorkflowState(workflow_id=last, height=2 * n - 3, body={"seed_delay": 1}, pool=[],
                                      pool_hash="h", current=[{"role": "hypothesis", "node_id": f"node-{n - 1}"}])
    s.changes.clear()
    return machine


def lookups_us(machine: StateMachine, n: int) -> float:
    """The lookups of one operation of each kind, in microseconds (median of 200)."""
    s, wf = machine.state, machine.state.workflows[f"wf-{n - 1}"]
    times = []
    for _ in range(200):
        start = time.perf_counter()
        assert "wf-taken" not in s.checkpoints_by_workflow and f"wf-{n - 1}" in s.checkpoints_by_workflow
        assert machine._role_checkpoint(wf, "hypothesis")["participants"][0]["node_id"] == f"node-{n - 1}"
        assert machine.seed_for(wf.workflow_id)["round"] == n
        assert s.workflows_by_task.get(f"sha256:{n - 1}") == [wf.workflow_id]
        times.append((time.perf_counter() - start) * 1e6)
    return statistics.median(times)


def test_the_lookups_cost_about_the_same_at_ten_thousand_and_a_million_entries():
    """Measured on the build machine: the four lookups of §29.2 take about 4 µs together, at
    10,000 checkpoints, beacon rounds and tasks as at 1,000,000. At 1,000,000 the scans they
    replace took about 0.27 s (a workflow id against the checkpoints), 0.31 s (a role's
    checkpoint) and 0.14 s (the seed)."""
    small = lookups_us(sized_machine(10_000), 10_000)
    large = lookups_us(sized_machine(1_000_000), 1_000_000)
    assert large < 3 * small + 20, f"{large:.0f} µs at 1M entries against {small:.0f} µs at 10k"
    assert large < 1000, f"{large:.0f} µs at 1M entries"

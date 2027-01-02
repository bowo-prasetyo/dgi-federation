"""ADR 0007 Amendment 13: replay protection by state, and no set of used operation ids.

Every operation uses up a one-time key in state (``dgi.registry.ONE_TIME_KEYS``), so its handler
refuses the same request once it is applied. With ``DGI_CHECK_REPLAY`` (tests/conftest.py), every
operation applied in every test is validated again at once and must be refused. These tests check
the table, a replay against committed state after whole runs, ``recordSynthesis``'s key, the
duplicate code within a block, and that the state keeps no set of used ids."""

from __future__ import annotations

import copy
import json
from dataclasses import fields, replace
from pathlib import Path

from dgi import calibration
from dgi.config import build_federation, load_config
from dgi.keys import KeyPair
from dgi.orderer import SingleValidatorOrderer, encode_operation
from dgi.registry import (
    CODE_APPLIED,
    CODE_DUPLICATE,
    CODE_REJECTED,
    ONE_TIME_KEYS,
    RegistryState,
    StateMachine,
    request_of,
)
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent


def test_every_operation_names_its_one_time_key():
    assert set(StateMachine("net").handlers()) == set(ONE_TIME_KEYS)
    assert all(isinstance(k, str) and k for k in ONE_TIME_KEYS.values())


def test_the_state_keeps_no_set_of_used_operation_ids():
    names = {f.name for f in fields(RegistryState)}
    assert "op_ids" not in names
    assert not any(isinstance(getattr(RegistryState(), n), (set, frozenset)) for n in names)


def replayed_after(fed) -> dict[str, int]:
    """Every operation the ledger applied, sent again as its request against committed state:
    each must be refused by state (code 1), not applied and not a duplicate. Returns the count of
    replays per operation."""
    machine = fed.registry.machine
    counts: dict[str, int] = {}
    for e in machine.entries:
        op, payload = e["entry"]["operation"], e["entry"]["payload"]
        result = machine.check(op, request_of(op, payload), keep=False)
        assert result.code == CODE_REJECTED, (op, result)
        counts[op] = counts.get(op, 0) + 1
    return counts


def test_whole_runs_replayed_against_committed_state_are_refused_by_state(mock_config, tasks):
    fed = build_federation(mock_config, tasks[:3])
    for t in tasks[:3]:
        fed.workflow.run(t)
    counts = replayed_after(fed)
    assert {"registerNode", "activateNode", "registerWorkflow", "beaconRound", "roleAssignment",
            "recordCheckpoint", "recordSynthesis"} <= set(counts)


def test_a_commit_and_reveal_run_replayed_is_refused_by_state():
    from test_settlement import Flow, expression_task

    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    flow = Flow(cfg, expression_task(), attest=False).contribute().reveal()
    for checker, key in flow.checkers:
        flow.attest(checker, key)
    counts = replayed_after(flow.fed)
    assert {"registerRequester", "registerChecker", "publishAnswer", "revealChecks", "attestChecks"} <= set(counts)


def test_a_third_solver_and_a_sealed_score_replayed_are_refused_by_state():
    # assignCorroboration: a high_stakes run draws third solvers for agreed answers.
    nocheck = load_tasks(ROOT / "benchmarks" / "nocheck-confirm.jsonl")
    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    fed = build_federation(replace(cfg, selection=replace(cfg.selection, acceptance="high_stakes")), nocheck[:30])
    for t in nocheck[:30]:
        fed.workflow.run(t)
    assert "assignCorroboration" in replayed_after(fed)

    # commitCalibration, revealCalibration, scoreCalibration: a set with sealed answers.
    tasks = load_tasks(ROOT / "benchmarks" / "nocheck-confirm.jsonl")[:4]
    fed = build_federation(load_config(ROOT / "configs" / "pool-mock.toml"), tasks)
    reg, key = fed.registry, KeyPair.generate()
    fed.register_supplier("supplier-1", key)
    secret = calibration.seal(tasks, set_id="cal-1", supplier_id="supplier-1", sealed=True)
    reg.commit_calibration(calibration.build_commit(
        reg.network_id, set_id="cal-1", supplier_id="supplier-1", key=key, salt=secret["salt"],
        task_hashes=secret["task_hashes"], sealed_tasks=secret["sealed_tasks"]))
    results = [fed.workflow.run(t) for t in tasks]
    reg.reveal_calibration(calibration.build_reveal(
        reg.network_id, set_id="cal-1", supplier_id="supplier-1", key=key, salt=secret["salt"],
        task_hashes=secret["task_hashes"], sealed_tasks=secret["sealed_tasks"]))
    for r in results:
        wf = reg.workflow(r.workflow_id)
        if wf.syntheses:
            reg.score_calibration(calibration.build_score(reg.network_id, wf.workflow_id,
                                                          wf.syntheses[0]["inputs"], fed.store))
    assert {"commitCalibration", "revealCalibration", "scoreCalibration"} <= set(replayed_after(fed))


def test_a_provenance_update_replayed_is_refused_by_state(tmp_path):
    from test_provenance import _changed_spec, _registered

    from dgi.registry import build_provenance_update

    cfg, fed, op = _registered(tmp_path)
    reg = fed.registry
    payload = build_provenance_update(cfg.network_id, _changed_spec(cfg, fed, 1), op, reg.node("node-a"))
    assert reg.submit("updateProvenance", payload).applied
    again = reg.submit("updateProvenance", payload)
    assert again.code == CODE_REJECTED and "provenance" in again.log
    assert "updateProvenance" in replayed_after(fed)


def test_a_synthesis_is_refused_once_recorded_and_so_is_another(mock_config, tasks):
    fed = build_federation(mock_config, tasks[:1])
    fed.workflow.run(tasks[0])
    reg = fed.registry
    wf = next(w for w in reg.state.workflows.values() if w.syntheses)
    first = wf.syntheses[0]
    records = json.dumps(reg.state.records, sort_keys=True)

    again = reg.submit("recordSynthesis", first)
    assert again.code == CODE_REJECTED and "already recorded" in again.log
    other = copy.deepcopy(first)
    other["checker_environment"]["software_hash"] = "sha256:" + "1" * 64  # by another checker (ADR 0007 §48)
    again = reg.submit("recordSynthesis", other)
    assert again.code == CODE_REJECTED and "already recorded" in again.log
    assert wf.syntheses == [first] and json.dumps(reg.state.records, sort_keys=True) == records
    assert reg.submit_synthesis(other) is None  # the facade's own check: the same record is there


def test_two_copies_in_one_block_are_a_duplicate_and_a_later_copy_is_refused_by_state(mock_config, tasks, monkeypatch):
    fed = build_federation(mock_config, tasks[:1])
    reg, sent = fed.registry, []
    monkeypatch.setattr(reg, "submit_synthesis", sent.append)  # the runner's own is not submitted
    fed.workflow.run(tasks[0])
    tx = encode_operation(reg.network_id, "recordSynthesis", sent[0])
    node = reg.orderer
    assert isinstance(node, SingleValidatorOrderer)
    _, results = node._make([tx, tx])
    assert [r.code for r in results] == [CODE_APPLIED, CODE_DUPLICATE]
    _, results = node._make([tx])
    assert results[0].code == CODE_REJECTED and "already recorded" in results[0].log

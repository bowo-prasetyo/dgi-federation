"""The end of a workflow and expired grants (ADR 0007 §15, Amendment 4), on the single-validator
application.

A workflow ends when its first synthesis is recorded, or when a withdrawal finds no replacement
(the second is tested on the simulated network, in ``test_forced_inclusion.py``). At the end of
that block its grants still active are closed. A grant past its expiry leaves the open grants at
the end of the block it expires in, and no result changes.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from dgi import registry, rules, selection
from dgi.config import build_federation, load_config
from dgi.consensus import ConsensusParams, Genesis
from dgi.orderer import Application, Block, BlockStore, encode_operation
from dgi.registry import (
    CODE_APPLIED,
    CODE_REJECTED,
    build_missed_deadline,
    build_withdrawal_request,
)
from dgi.rules import roles, settlement
from dgi.tasks import load_tasks
from dgi.workflow import build_synthesis, compute_synthesis, input_contents

ROOT = Path(__file__).resolve().parent.parent


class Stop(Exception):
    pass


def _replica(fed, *, drop_expired=True):
    """A fresh application with the federation's blocks."""
    net = fed.registry.network_id
    app = Application(net, BlockStore(None, net, "application"), None, genesis=Genesis(net, params=ConsensusParams()))
    if not drop_expired:
        app.machine._drop_expired = lambda height: None
    for record in fed.registry.orderer.engine.records():
        app.finalize_block(Block.from_dict(record))
        app.commit()
    return app


def _block(app, txs):
    height, app_hash = app.info()
    block = Block(chain_id=app.network_id, height=height + 1, last_block_hash=app.last_block_hash,
                  last_app_hash=app_hash, last_commit_round=0, txs=tuple(txs))
    assert app.process_proposal(block)
    results, _ = app.finalize_block(block)
    app.commit()
    return results


# -- The first synthesis closes a third solver's grant (§15.2 items 1 and 3) ------------------


@pytest.fixture(scope="module")
def third_drawn():
    """A ``high_stakes`` workflow whose hypothesis, derivation and review agree, with its third
    solver drawn and not yet answering, and the synthesis that does not wait for it."""
    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    cfg = replace(cfg, selection=replace(cfg.selection, acceptance="high_stakes", deadline=5))
    tasks = load_tasks(ROOT / "benchmarks" / "nocheck-confirm.jsonl")[:30]
    fed = build_federation(cfg, tasks)
    reg, net = fed.registry, fed.registry.network_id
    captured = {}

    def capture(payload):
        captured.update(payload)
        raise Stop

    reg.assign_corroboration = capture
    for task in tasks:
        try:
            fed.workflow.run(task)
        except Stop:
            break
    else:
        raise AssertionError("no workflow reached its third solver")
    del reg.assign_corroboration
    reg.assign_corroboration(captured)
    wid = captured["workflow_id"]
    wf = reg.workflow(wid)
    inputs = {}
    for cp_id, cp in reg.machine.state.checkpoints.items():
        if cp["workflow"]["workflow_id"] == wid:
            inputs[cp["participants"][0]["role"]] = {"checkpoint_id": cp_id,
                                                     "content_hash": cp["artifact"]["content_hash"]}
    assert set(inputs) == set(selection.ROLES)
    store = fed.workflow.store
    record = compute_synthesis(reg, store, task, wid, inputs, allow_code_execution=fed.workflow.allow_code_execution)
    assert record["corroboration"]["answer"] is None
    synthesis = encode_operation(net, "recordSynthesis", build_synthesis(
        net, wid, inputs, record, fed.workflow.checker_environment, input_contents(store, inputs)))
    third = wf.holder(selection.CORROBORATION)
    node = fed.nodes[third["node_id"]]
    gid = reg.active_grant(wf, selection.CORROBORATION, node.node_id)
    produced = node.produce(workflow_id=wid, artifact_type="corroboration", content={"answer": "x"}, sequence=4,
                            parents=[], role=selection.CORROBORATION, grant_id=gid)
    checkpoint = encode_operation(net, "recordCheckpoint", produced.checkpoint)
    withdrawal = encode_operation(net, "recordWithdrawal", build_withdrawal_request(
        net, workflow_id=wid, role=selection.CORROBORATION, node_id=node.node_id, reason="no_answer",
        signer_kind="node", signer_id=node.node_id, key=node.key))
    return fed, wid, gid, third["operator_id"], synthesis, checkpoint, withdrawal


def test_the_first_synthesis_closes_the_third_solvers_grant(third_drawn):
    fed, wid, gid, operator, synthesis, checkpoint, withdrawal = third_drawn
    app = _replica(fed)
    m = app.machine
    assert m.state.workflows[wid].grant_status[gid] == "active" and gid in m.state.open_grants
    before = {"open": m.open_role_count(), "withdrawals": dict(m.state.withdrawals_by_operator)}
    assert _block(app, [synthesis])[0].applied
    wf = m.state.workflows[wid]
    assert wf.grant_status[gid] == "closed" and gid not in m.state.open_grants
    assert m.open_role_count() == before["open"] - 1
    assert wf.outcome != "insufficient"  # it ended with its synthesis
    for tx in (checkpoint, withdrawal):
        result = app.check_tx(tx)
        assert result.code == CODE_REJECTED and "closed" in result.log
    assert [r.code for r in _block(app, [checkpoint, withdrawal])] == [CODE_REJECTED, CODE_REJECTED]
    # Closing recorded nothing about the third solver.
    assert m.state.withdrawals_by_operator == before["withdrawals"]
    assert not any(w["role"] == selection.CORROBORATION for w in wf.withdrawals)
    assert operator not in wf.withdrawn_operators


def test_in_the_block_of_the_synthesis_the_third_solver_may_still_contribute(third_drawn):
    """§15.2 item 2: the end takes effect at the end of the block."""
    fed, wid, gid, _, synthesis, checkpoint, _ = third_drawn
    app = _replica(fed)
    assert [r.code for r in _block(app, [synthesis, checkpoint])] == [CODE_APPLIED, CODE_APPLIED]
    assert app.machine.state.workflows[wid].grant_status[gid] == "used"


# -- Expired grants leave the open grants (§15.2 item 5) --------------------------------------

TTL = 20


@pytest.fixture
def short_lived(monkeypatch):
    """Two workflows with their roles open, on a federation whose grants expire after 20 heights."""
    for module in (registry, rules, roles, settlement):  # every module that reads it (it moved, ADR 0007 §3)
        monkeypatch.setattr(module, "GRANT_TTL", TTL)
    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    cfg = replace(cfg, selection=replace(cfg.selection, mode="paired_contributors", deadline=8))
    tasks = load_tasks(ROOT / "benchmarks" / "math-120.jsonl")[:2]
    fed = build_federation(cfg, tasks)
    wids = []
    for t in tasks:
        wid = fed.workflow._workflow_id(t)
        fed.workflow._assign(t, wid)
        wids.append(wid)
    return fed, wids


def _grants(machine):
    """Every grant ever issued: grant_id -> (workflow_id, expires_at, status)."""
    return {gid: (wf.workflow_id, wf.grants[gid]["constraints"]["expires_at"], status)
            for wf in machine.state.workflows.values() for gid, status in wf.grant_status.items()}


def test_an_expired_grant_leaves_the_open_grants_at_the_end_of_the_block_it_expires_in(short_lived):
    fed, _ = short_lived
    app = _replica(fed)
    grants = _grants(app.machine)
    last = max(e for _, e, _ in grants.values())
    assert len(grants) == 6
    while app.info()[0] <= last:
        _block(app, [])
        h = app.info()[0]
        assert set(app.machine.state.open_grants) == {g for g, (_, e, s) in grants.items() if s == "active" and e > h}
    assert app.machine.state.open_grants == {}
    assert _grants(app.machine) == grants  # the workflows keep their grants, with their status


def test_skipping_empty_blocks_drops_expired_grants_too(short_lived):
    """A Phase 1 log is read with ``skip_to`` (§3.5): it must leave the same open grants as
    empty blocks do."""
    fed, _ = short_lived
    app = _replica(fed)
    target = min(e for _, e, _ in _grants(app.machine).values())
    app.machine.skip_to(target)
    assert all(e > target for _, e, _ in (_grants(app.machine)[g] for g in app.machine.state.open_grants))
    assert len(app.machine.state.open_grants) < 6


def test_dropping_expired_grants_changes_no_result(short_lived):
    """The same blocks with and without the removal: every result, count and role with a deadline
    is the same; only the app hash differs. A missed deadline is still recorded after the grant
    has expired, as Phase 1 does when a workflow has no ``deadline`` (``_wait_out``)."""
    fed, wids = short_lived
    apps = [_replica(fed), _replica(fed, drop_expired=False)]
    m = apps[0].machine
    wf = m.state.workflows[wids[0]]
    node = wf.holder("derivation")["node_id"]
    expires = wf.grants[m.active_grant(wf, "derivation", node)]["constraints"]["expires_at"]
    missed = encode_operation(apps[0].network_id, "recordWithdrawal", build_missed_deadline(
        apps[0].network_id, workflow_id=wids[0], role="derivation", node_id=node))
    hashes = []
    while apps[0].info()[0] <= expires + 2:
        txs = [missed] if apps[0].info()[0] == expires + 1 else []
        results = [[(r.code, r.log) for r in _block(app, txs)] for app in apps]
        assert results[0] == results[1]
        h = apps[0].info()[0]
        assert apps[0].machine.open_role_count() == apps[1].machine.open_role_count()
        assert apps[0].machine.roles_with_deadline(h + 1) == apps[1].machine.roles_with_deadline(h + 1)
        hashes.append(apps[0].info()[1] == apps[1].info()[1])
        if txs:
            assert results[0][0][0] == CODE_APPLIED
    assert [e["entry"] for e in apps[0].machine.entries] == [e["entry"] for e in apps[1].machine.entries]
    assert len(apps[1].machine.state.open_grants) > len(apps[0].machine.state.open_grants)
    assert hashes[-1] is False

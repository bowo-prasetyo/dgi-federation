"""Operations that carry only the request (ADR 0007 §11.2, §11.7 items 1 and 2), and the cap on
open roles (§10.6.3 item 11, §10.8 item 6.10 "the cap"), on the single-validator application with
several operations in a block.

The state is a federation run with the ``high_stakes`` policy, stopped at three points: workflow A
registered with its seed available and not yet drawn, workflow B with its hypothesis, derivation
and review recorded and agreed, just before its third solver is drawn, and workflow C with its
roles open.
"""

from __future__ import annotations

import copy
from dataclasses import replace
from itertools import permutations
from pathlib import Path

import pytest

from dgi.config import build_federation, load_config
from dgi.consensus import ConsensusParams, Genesis
from dgi.orderer import Application, Block, BlockStore, encode_operation
from dgi.registry import (
    CODE_APPLIED,
    CODE_AT_CAP,
    CODE_REJECTED,
    build_missed_deadline,
    build_withdrawal_request,
)
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent


class Stop(Exception):
    pass


@pytest.fixture(scope="module")
def staged():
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
    for i, t in enumerate(tasks):
        try:
            fed.workflow.run(t)
        except Stop:
            break
    else:
        raise AssertionError("no workflow reached its third solver")
    del reg.assign_corroboration
    t_c, t_a = tasks[i + 1], tasks[i + 2]
    wid_c = fed.workflow._workflow_id(t_c)
    fed.workflow._assign(t_c, wid_c)
    wid_a = fed.workflow._workflow_id(t_a)
    reg.record_role_assignment = lambda payload: None  # registered, seeded, not drawn
    fed.workflow._assign(t_a, wid_a)
    del reg.record_role_assignment
    assert reg.workflow(wid_a).assignment is None and reg.seed_for(wid_a) is not None

    wf_c = reg.workflow(wid_c)
    hyp = wf_c.holder("hypothesis")["node_id"]
    node = fed.nodes[hyp]
    requests = {
        "roleAssignment": {"network_id": net, "workflow_id": wid_a},
        "assignCorroboration": {"network_id": net, "workflow_id": captured["workflow_id"],
                                "signature": captured["signature"]},
        "recordWithdrawal": build_withdrawal_request(net, workflow_id=wid_c, role="hypothesis", node_id=hyp,
                                                     reason="no_answer", signer_kind="node", signer_id=hyp,
                                                     key=node.key),
    }
    txs = {op: encode_operation(net, op, payload) for op, payload in requests.items()}
    produced = node.produce(workflow_id=wid_c, artifact_type="hypothesis", content={"answer": "x"}, sequence=1,
                            parents=[], role="hypothesis", grant_id=reg.active_grant(wf_c, "hypothesis", hyp))
    checkpoint = encode_operation(net, "recordCheckpoint", produced.checkpoint)
    return fed, txs, checkpoint, wid_c


def _replica(fed, **params):
    """A fresh application with the federation's blocks, and a genesis with ``params``."""
    net = fed.registry.network_id
    if "g_max" in params:  # the beacon cap may not exceed G_max (ADR 0009 §11.4 item 1)
        params.setdefault("max_beacon_rounds_per_block", min(params["g_max"], 64))
    app = Application(net, BlockStore(None, net, "application"), None, genesis=Genesis(net, params=ConsensusParams(**params)))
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


def _positional(payload):
    """The payload without what §11.2 item 2 lets differ with the position in the block."""
    payload = copy.deepcopy(payload)
    for g in payload["grants"]:
        del g["issuer_sequence"], g["previous_state_hash"], g["constraints"]["valid_from"]
        del g["constraints"]["expires_at"]
    return payload


def test_requests_are_applied_at_any_position_with_the_effects_they_have_alone(staged):
    """§11.7 item 1."""
    fed, txs, _, _ = staged
    alone = {}
    for op, tx in txs.items():
        results = _block(_replica(fed), [tx])
        assert results[0].applied, (op, results[0].log)
        alone[tx] = results[0].entry["entry"]["payload"]
    assert all(alone[tx]["grants"] for tx in txs.values())
    for order in permutations(txs.values()):
        app = _replica(fed)
        start = app.machine.state.head_hash
        results = _block(app, list(order))
        assert [r.code for r in results] == [CODE_APPLIED] * 3
        sequences = []
        for tx, r in zip(order, results):
            payload = r.entry["entry"]["payload"]
            assert _positional(payload) == _positional(alone[tx])
            for g in payload["grants"]:
                assert g["constraints"]["valid_from"] == r.entry["entry"]["height"]
                assert g["previous_state_hash"] == start
                sequences.append(g["issuer_sequence"])
        assert sequences == list(range(sequences[0], sequences[0] + len(sequences)))


def test_full_payloads_prepared_against_committed_state_conflict_in_one_block(staged):
    """Why the requests: the full payloads, each prepared against committed state as the Phase 1
    code requires, no longer match once another one is before them in the block."""
    fed, txs, _, _ = staged
    app = _replica(fed)
    m, net = app.machine, app.network_id
    full = [encode_operation(net, "roleAssignment", m.prepare_role_assignment(_wid(txs["roleAssignment"]))),
            encode_operation(net, "recordWithdrawal", m.prepare_withdrawal(_payload(txs["recordWithdrawal"])))]
    results = _block(app, full)
    assert [r.code for r in results] == [CODE_APPLIED, CODE_REJECTED]
    assert "does not match" in results[1].log


def _payload(tx):
    import json
    return json.loads(tx)["payload"]


def _wid(tx):
    return _payload(tx)["workflow_id"]


def test_at_the_cap_new_draws_are_refused_and_replacements_applied(staged):
    """§10.8 item 6.10, "the cap"."""
    fed, txs, _, wid_c = staged
    k = _replica(fed).machine.open_role_count()
    assert k >= 3
    app = _replica(fed, g_max=k)
    results = _block(app, [txs["roleAssignment"], txs["assignCorroboration"]])
    assert [r.code for r in results] == [CODE_AT_CAP, CODE_AT_CAP]
    assert "G_max" in results[0].log
    assert app.check_tx(txs["roleAssignment"]).code == CODE_AT_CAP
    assert _block(app, [txs["recordWithdrawal"]])[0].applied  # a replacement at the cap
    assert app.machine.open_role_count() == k
    wf = app.machine.state.workflows[wid_c]
    node = wf.holder("derivation")["node_id"]
    deadline = app.machine.role_deadline(wf, "derivation", node)
    while app.info()[0] <= deadline:
        _block(app, [])
    missed = encode_operation(app.network_id, "recordWithdrawal",
                              build_missed_deadline(app.network_id, workflow_id=wid_c, role="derivation", node_id=node))
    assert _block(app, [missed])[0].applied  # a replacement after a missed deadline, at the cap
    assert app.machine.open_role_count() == k


def test_a_request_refused_at_the_cap_is_applied_later_with_the_same_id(staged):
    """§11.7 item 2 (§11.2 item 4): a rejected operation's id is not used."""
    fed, txs, checkpoint, _ = staged
    k = _replica(fed).machine.open_role_count()
    app = _replica(fed, g_max=k + 2)  # the draw opens 3
    assert _block(app, [txs["roleAssignment"]])[0].code == CODE_AT_CAP
    assert _block(app, [checkpoint])[0].applied  # a role closes
    result = _block(app, [txs["roleAssignment"]])[0]
    assert result.applied and app.machine.open_role_count() == k + 2
    assert result.entry["entry"]["payload"]["grants"]  # the log has the full payload


# -- the registry sends requests where heights pass by themselves (ADR 0007 §19.1 item 3) -------


def _ledger(monkeypatch, requests_only):
    from dgi.orderer import SingleValidatorOrderer
    from dgi.providers import ProviderError

    monkeypatch.setattr(SingleValidatorOrderer, "requests_only", requests_only, raising=False)
    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    cfg = replace(cfg, selection=replace(cfg.selection, acceptance="high_stakes"))
    tasks = load_tasks(ROOT / "benchmarks" / "nocheck-confirm.jsonl")[:12]
    fed = build_federation(cfg, tasks)
    assert fed.registry.requests is requests_only

    def silent(task, hypothesis):  # a reviewer that never answers: its role moves on (recordWithdrawal)
        raise ProviderError("simulated outage")
    fed.nodes["node-d"].provider.review = silent
    records = [fed.workflow.run(t).record for t in tasks]
    fed.registry.verify_log()
    return records, fed.registry.entries


def test_requests_write_the_ledger_the_full_payloads_write(monkeypatch):
    """Sent as requests, ``roleAssignment``, ``recordWithdrawal`` and ``assignCorroboration``
    give the same records and the same Phase 1 log, full payloads and op_ids included."""
    full = _ledger(monkeypatch, False)
    requested = _ledger(monkeypatch, True)
    assert requested == full
    operations = {e["entry"]["operation"] for e in full[1]}
    assert {"roleAssignment", "recordWithdrawal", "assignCorroboration"} <= operations

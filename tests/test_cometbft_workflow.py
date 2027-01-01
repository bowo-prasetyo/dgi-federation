"""The federation's workflows on four CometBFT validators (ADR 0007 §9 items 3 and 4, §19).

The registry runs on :class:`dgi.cometbft.orderer.NetworkOrderer` (``DGI_ORDERER=cometbft``):
operations go to four local validators, and the registry reads committed state from a
follower that checks every block's app hash against the chain. Skipped unless
``DGI_COMETBFT_BIN`` names a CometBFT v0.40.1 binary and the extra ``cometbft`` is installed.
"""

from __future__ import annotations

import copy
import os
from dataclasses import replace
from pathlib import Path

import pytest

pytest.importorskip("google.protobuf")
if not os.environ.get("DGI_COMETBFT_BIN"):
    pytest.skip("DGI_COMETBFT_BIN is not set", allow_module_level=True)

from faulty import FaultyNet

from dgi import selection
from dgi.canonical import hash_value
from dgi.cometbft import orderer as orderer_module
from dgi.cometbft.orderer import NetworkOrderer, stop_network
from dgi.config import build_federation, load_config
from dgi.keys import KeyPair
from dgi.orderer import encode_operation
from dgi.providers import ModelProvider
from dgi.registry import CODE_REJECTED, build_agreement_claim
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def network(monkeypatch, tmp_path):
    """Federations built in the test run on four validators, under ``tmp_path``."""
    def on():
        monkeypatch.setenv("DGI_ORDERER", "cometbft")
        monkeypatch.setenv("DGI_COMETBFT_DIR", str(tmp_path))
        monkeypatch.setattr(orderer_module, "LocalNet", FaultyNet)
    yield on
    stop_network()


def _orderer(fed) -> NetworkOrderer:
    orderer = fed.registry.orderer
    assert isinstance(orderer, NetworkOrderer)
    return orderer


def _records(fed, tasks):
    """The records, without the heights at which outcomes settled: four validators make blocks at
    other heights than one, and the heights are the only part of a record that says so (ADR 0007
    §6.3; the owner's decision of 2026-12-20 on what "identical" means)."""
    out = []
    for t in tasks:
        record = fed.workflow.run(t).record
        if "outcomes" in record:
            record = {**record, "outcomes": {role: {k: v for k, v in o.items() if k not in ("settled_at", "revealed_at")}
                                             for role, o in record["outcomes"].items()}}
        out.append(record)
    return out


# -- §9 item 3, restated (§19.2 item 3) ---------------------------------------------------------


def test_four_validators_give_the_records_of_the_single_validator_orderer(network):
    cfg = load_config(ROOT / "configs" / "genesis-mock.toml")
    tasks = load_tasks(ROOT / "benchmarks" / "phase1-smoke.jsonl")
    chosen = [tasks[0], tasks[1], tasks[8], tasks[13]]  # math, math, code, general
    expected = _records(build_federation(cfg, tasks), chosen)
    network()
    fed = build_federation(cfg, tasks)
    assert _records(fed, chosen) == expected
    fed.registry.verify_log()
    orderer = _orderer(fed)
    heights = orderer.check_agreement()  # all four validators, every height the follower ran
    assert heights >= orderer.checked > 0


# -- §9 item 4: one faulty validator of four ----------------------------------------------------


def test_with_one_validator_stopped_the_chain_goes_on_and_a_workflow_finishes(network):
    cfg = load_config(ROOT / "configs" / "genesis-mock.toml")
    tasks = load_tasks(ROOT / "benchmarks" / "phase1-smoke.jsonl")
    expected = _records(build_federation(cfg, tasks), tasks[:2])
    network()
    fed = build_federation(cfg, tasks)
    orderer = _orderer(fed)
    net = orderer.net
    net.stop(3)
    orderer.follow()
    stopped_at = orderer.app.info()[0]
    assert _records(fed, tasks[:2]) == expected  # three of four have more than two thirds of the power
    assert orderer.app.info()[0] > stopped_at
    orderer.check_agreement(0, 1, 2)
    net.start(3)  # it rejoins and reaches the same state at every height
    orderer.check_agreement(3)


class Fixed(ModelProvider):
    def __init__(self, model_id, table):
        self.model_id, self.table = model_id, table

    def solve(self, task, *, sample=0):
        return {"answer": self.table[task.task_id], "rationale": "r"}

    def review(self, task, hypothesis):
        return {"verdict": "accept", "concerns": [], "own_answer": ""}


class Held(Exception):
    pass


def test_a_forged_synthesis_in_a_proposal_is_rejected_in_the_block(network):
    """ADR 0006's forged third-solver agreement, put in a block by a Byzantine proposer (§9
    item 4): the honest validators accept the block (§10.8 item 2), the operation is rejected in
    it, nothing of it is recorded, and all four reach the same state."""
    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    cfg = replace(cfg, selection=replace(cfg.selection, acceptance="high_stakes"))
    tasks = load_tasks(ROOT / "benchmarks" / "nocheck-confirm.jsonl")[:40]
    dissenter = cfg.nodes[-1].spec.node_id
    providers = {c.spec.node_id: Fixed(c.spec.model.model_id, {
        t.task_id: t.mock["distractors"][0] if c.spec.node_id == dissenter else t.reference["accepted_answers"][0]
        for t in tasks}) for c in cfg.nodes}
    network()
    fed = build_federation(cfg, tasks, providers=providers)
    orderer, net = _orderer(fed), _orderer(fed).net
    held, real = [], fed.registry.submit_synthesis

    def capture(payload):
        held.append(payload)
        raise Held
    fed.registry.submit_synthesis = capture
    honest = None
    for t in tasks:
        try:
            fed.workflow.run(t)
        except Held:
            p = held[-1]
            holder = fed.registry.workflow(p["workflow_id"]).holder(selection.CORROBORATION)
            if holder is not None and holder["node_id"] == dissenter and p["record"]["status"] == "agreed":
                honest = p
                break
    assert honest is not None and honest["record"]["corroboration"]["agrees"] is False
    forged = copy.deepcopy(honest)
    rec, acc = forged["record"], forged["record"]["acceptance"]
    rec["corroboration"] = {"answer": acc["candidate_answer"], "agrees": True}
    acc.update(accepted=True, reason="agreed, rule third_agrees: a third independent solver agreed")
    rec["accepted_answer"], rec["accepted_from"] = acc["candidate_answer"], acc["candidate_from"]
    rec["limitations"] = [x for x in rec["limitations"] if "not accepted" not in x]
    forged["record_hash"] = hash_value(forged["record"])
    tx = encode_operation(fed.registry.network_id, "recordSynthesis", forged)

    refused = orderer.submit(tx)  # no honest validator admits it
    assert refused.code == CODE_REJECTED and "corroboration" in refused.log
    net.insert(3, [tx])
    proposer = net.validator_address(3)
    found = None
    while found is None:
        for block, results in orderer.follow():
            if tx in block.txs:
                found = block, results[block.txs.index(tx)]
    net.insert(3, [])
    block, result = found
    assert net.block(block.height)["proposer"] == proposer
    assert result.code == CODE_REJECTED and "does not follow from the signed contents" in result.log
    assert not fed.registry.workflow(honest["workflow_id"]).syntheses  # nothing recorded
    real(honest)  # the honest record is then accepted
    assert fed.registry.workflow(honest["workflow_id"]).syntheses
    fed.registry.verify_log()
    orderer.follow()
    orderer.check_agreement()


def test_a_third_solver_is_drawn_and_answers_on_four_validators(network):
    """ADR 0005 §6.6 check 10: the draw on the requester's claim, the third solver's answer and the
    synthesis that proves the claim give one state on all four, and what one validator gives. A copy
    of the claim signed by another key is refused in a block a Byzantine proposer made."""
    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    cfg = replace(cfg, selection=replace(cfg.selection, acceptance="high_stakes"))
    tasks = load_tasks(ROOT / "benchmarks" / "nocheck-confirm.jsonl")[:2]
    providers = {c.spec.node_id: Fixed(c.spec.model.model_id, {t.task_id: t.reference["accepted_answers"][0]
                                                              for t in tasks}) for c in cfg.nodes}
    expected = _records(build_federation(cfg, tasks, providers=providers), tasks)
    network()
    fed = build_federation(cfg, tasks, providers=providers)
    orderer, net = _orderer(fed), _orderer(fed).net
    real, forged = fed.registry.assign_corroboration, []

    def forge_first(payload):
        if not forged:
            claim = build_agreement_claim(fed.registry.network_id, workflow_id=payload["workflow_id"],
                                          requester_key=KeyPair.generate())
            tx = encode_operation(fed.registry.network_id, "assignCorroboration", claim)
            assert orderer.submit(tx).code == CODE_REJECTED  # no honest validator admits it
            net.insert(3, [tx])
            while not forged:
                forged.extend(results[block.txs.index(tx)] for block, results in orderer.follow() if tx in block.txs)
            net.insert(3, [])
        return real(payload)
    fed.registry.assign_corroboration = forge_first
    assert _records(fed, tasks) == expected
    assert forged[0].code == CODE_REJECTED and "invalid signature" in forged[0].log
    assert all(r["corroboration"]["agrees"] and r["accepted_answer"] for r in expected)
    assert list(fed.registry.state.claim_records.values()) == [{"made": 2, "bad": 0}]
    fed.registry.verify_log()
    orderer.follow()
    orderer.check_agreement()

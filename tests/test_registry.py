"""Mock registry: lifecycle, checkpoint rules of spec §8.14, replay protection, tamper evidence."""

import copy
import json

import pytest

from dgi.consensus import ConsensusParams, Genesis
from dgi.keys import KeyPair
from dgi.provenance import ModelProvenance, NodeSpec, RuntimeProvenance
from dgi.registry import (
    LocalRegistry,
    RegistryError,
    build_activation,
    build_registration,
    checkpoint_signing_body,
)

NET = "test-net"


def phase1(net=NET, path=None):
    """A registry that reads ledgers written before ADR 0001: checkpoints of unregistered workflows,
    with no grant, protected by signer sequences (spec §8.14). Only this path accepts them
    (ADR 0007 Amendment 15, §32.3 item 4)."""
    return LocalRegistry(net, path, genesis=Genesis(net, params=ConsensusParams(checkpoints_without_grant=True, local_mock_finality=True)))


def spec(node_id, operator="op-1"):
    return NodeSpec(node_id=node_id, operator_id=operator, role="hypothesis",
                    model=ModelProvenance("m-1", "fam", "mock"), runtime=RuntimeProvenance("rt", "1"))


@pytest.fixture
def setup():
    reg = phase1()
    op = KeyPair.generate()
    keys = {}
    for nid in ("node-a", "node-b"):
        keys[nid] = KeyPair.generate()
        reg.register_node(build_registration(NET, spec(nid), op, keys[nid]))
        reg.activate_node(build_activation(NET, nid, op))
    return reg, op, keys


def make_cp(reg, keys, cp_id, *, signers=("node-a",), parents=(), seq=1, workflow="wf-1", seqs=None):
    s = spec("x")
    cp = {
        "operation": "recordCheckpoint",
        "checkpoint_id": cp_id,
        "network_id": NET,
        "workflow": {"workflow_id": workflow, "workflow_type": "t", "sequence": seq},
        "artifact": {"artifact_type": "hypothesis", "content_hash": "sha256:" + "a" * 64,
                     "content_location": "x", "format": "application/json"},
        "participants": [{"node_id": n, "agent_id": f"{n}/agent", "model_provenance_id": s.model.provenance_id,
                          "runtime_provenance_id": s.runtime.provenance_id, "role": "r"} for n in signers],
        "provenance": {"parent_checkpoint_ids": list(parents), "method_reference": "m"},
        "authorization": {"authorization_epoch": reg.authorization_epoch, "ledger_height": reg.height,
                          "finality_status": "local_mock"},
        "signer_sequences": seqs or {n: reg.next_sequence(n) for n in signers},
        "nonce": "n" * 16 + cp_id,
        "timestamp": 1,
    }
    body = checkpoint_signing_body(cp)
    cp["signatures"] = [{"signer": n, "signature": keys[n].sign(NET, "recordCheckpoint", body)} for n in signers]
    return cp


def test_lifecycle_and_epochs(setup):
    reg, _, _ = setup
    assert reg.is_active("node-a") and reg.authorization_epoch == 4 and reg.height == 4


def test_cannot_register_twice_or_with_bad_signature(setup):
    reg, op, keys = setup
    # A byte-identical resubmission in a later block is refused by the id it used up (Amendment 13).
    with pytest.raises(RegistryError, match="already registered"):
        reg.register_node(build_registration(NET, spec("node-a"), op, keys["node-a"]))
    with pytest.raises(RegistryError, match="already registered"):  # same id, new key: identity takeover
        reg.register_node(build_registration(NET, spec("node-a"), op, KeyPair.generate()))
    payload = build_registration(NET, spec("node-c"), op, KeyPair.generate())
    payload["operator_signature"] = KeyPair.generate().sign(NET, "registerNode", payload["body"])
    with pytest.raises(RegistryError, match="operator signature"):
        reg.register_node(payload)


def test_operator_key_is_bound(setup):
    reg, _, _ = setup
    with pytest.raises(RegistryError, match="different key"):
        reg.register_node(build_registration(NET, spec("node-c"), KeyPair.generate(), KeyPair.generate()))


def test_inactive_node_cannot_checkpoint(setup):
    reg, op, keys = setup
    keys["node-c"] = KeyPair.generate()
    reg.register_node(build_registration(NET, spec("node-c"), op, keys["node-c"]))  # Registered, not Active
    with pytest.raises(RegistryError, match="not an Active node"):
        reg.record_checkpoint(make_cp(reg, keys, "cp-1", signers=("node-c",)))


def test_valid_chain_and_multisig(setup):
    reg, _, keys = setup
    reg.record_checkpoint(make_cp(reg, keys, "cp-1"))
    reg.record_checkpoint(make_cp(reg, keys, "cp-2", signers=("node-a", "node-b"), parents=["cp-1"], seq=2))
    reg.verify_log()


@pytest.mark.parametrize("mutate, error", [
    (lambda reg, keys: make_cp(reg, keys, "cp-x", parents=["cp-x"], seq=2), "itself"),
    (lambda reg, keys: make_cp(reg, keys, "cp-x", parents=["cp-missing"], seq=2), "unknown or future parent"),
    (lambda reg, keys: make_cp(reg, keys, "cp-x", parents=["cp-1"], seq=1), "sequence is not lower"),
    (lambda reg, keys: make_cp(reg, keys, "cp-x", parents=["cp-1"], seq=2, workflow="wf-other"), "another workflow"),
    (lambda reg, keys: make_cp(reg, keys, "cp-1", seq=2), "duplicate checkpoint id"),
    (lambda reg, keys: make_cp(reg, keys, "cp-x", seqs={"node-a": 1}), "stale signer sequence"),
])
def test_checkpoint_rules(setup, mutate, error):
    reg, _, keys = setup
    reg.record_checkpoint(make_cp(reg, keys, "cp-1"))
    with pytest.raises(RegistryError, match=error):
        reg.record_checkpoint(mutate(reg, keys))


def test_signatures_must_match_participants(setup):
    reg, _, keys = setup
    cp = make_cp(reg, keys, "cp-1", signers=("node-a", "node-b"))
    cp["signatures"] = cp["signatures"][:1]
    with pytest.raises(RegistryError, match="every participant must sign"):
        reg.record_checkpoint(cp)
    cp = make_cp(reg, keys, "cp-1")
    cp["signatures"][0]["signature"] = keys["node-b"].sign(NET, "recordCheckpoint", checkpoint_signing_body(cp))
    with pytest.raises(RegistryError, match="invalid signature"):
        reg.record_checkpoint(cp)


def test_future_authorization_state_rejected(setup):
    reg, _, keys = setup
    cp = make_cp(reg, keys, "cp-1")
    cp["authorization"]["ledger_height"] = reg.height + 5
    body = checkpoint_signing_body(cp)
    cp["signatures"] = [{"signer": "node-a", "signature": keys["node-a"].sign(NET, "recordCheckpoint", body)}]
    with pytest.raises(RegistryError, match="future authorization"):
        reg.record_checkpoint(cp)


def test_exact_replay_rejected(setup):
    reg, _, keys = setup
    cp = make_cp(reg, keys, "cp-1")
    reg.record_checkpoint(cp)
    with pytest.raises(RegistryError):
        reg.record_checkpoint(copy.deepcopy(cp))


def test_schema_violation_rejected(setup):
    reg, _, keys = setup
    cp = make_cp(reg, keys, "cp-1")
    cp["unexpected"] = True
    with pytest.raises(RegistryError, match="checkpoint payload invalid"):
        reg.record_checkpoint(cp)


def test_rejection_leaves_state_unchanged(setup):
    reg, _, keys = setup
    before = (reg.height, reg.state.head_hash, dict(reg.state.signer_sequences))
    bad = make_cp(reg, keys, "cp-1", parents=["nope"], seq=2)
    with pytest.raises(RegistryError):
        reg.record_checkpoint(bad)
    assert (reg.height, reg.state.head_hash, dict(reg.state.signer_sequences)) == before


def test_persisted_log_replays_and_detects_tampering(tmp_path):
    path = tmp_path / "registry.jsonl"
    reg = phase1(path=path)
    op, ka = KeyPair.generate(), KeyPair.generate()
    reg.register_node(build_registration(NET, spec("node-a"), op, ka))
    reg.activate_node(build_activation(NET, "node-a", op))
    reg.record_checkpoint(make_cp(reg, {"node-a": ka}, "cp-1"))

    reloaded = phase1(path=path)
    assert reloaded.state.head_hash == reg.state.head_hash and "cp-1" in reloaded.state.checkpoints

    lines = path.read_text().splitlines()
    entry = json.loads(lines[2])
    entry["entry"]["payload"]["artifact"]["content_hash"] = "sha256:" + "b" * 64
    path.write_text("\n".join(lines[:2] + [json.dumps(entry)]) + "\n")
    with pytest.raises(RegistryError, match="hash mismatch"):
        phase1(path=path)

    with pytest.raises(RegistryError, match="different network"):
        LocalRegistry("other-net", tmp_path / "x.jsonl").register_node(
            build_registration(NET, spec("node-z"), KeyPair.generate(), KeyPair.generate()))

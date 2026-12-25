"""A malformed payload signed by the right key is refused, and never stops a node (ADR 0007 §41).

The malformed copies of §37 change a payload without signing it again, so a change inside a signed
body fails the signature check first, and the checks behind it are never reached. The holder of the
key can sign any body. These tests sign malformed bodies with the right key; ``tests/conftest.py``
does the same for every operation the suite applies (``tests/malformed.py``, the re-signed pass).
"""

from __future__ import annotations

import pytest
from test_validators import NET, Chain, key

from dgi.consensus import ConsensusParams, Genesis, GenesisError
from dgi.keys import decode_public_key
from dgi.registry import RegistryError, _check_requirements
from dgi.tasks import Task
from dgi.validators import build_rotation, build_validator_proposal

NOT_KEYS = (123, True, None, {"k": 1}, ["ed25519:x"], 0)


def test_the_decoder_refuses_anything_but_text_with_a_value_error():
    """Before §41 its error message sliced the value: an integer, a boolean, None or an object
    raised TypeError or KeyError instead."""
    for value in NOT_KEYS:
        with pytest.raises(ValueError):
            decode_public_key(value)


def _signed(payload: dict, field: str, value, operator, purpose: str) -> dict:
    body = dict(payload["body"], **{field: value})
    return {**payload, "body": body, "operator_signature": operator.sign(NET, purpose, body)}


def test_a_validator_proposal_signed_over_a_key_that_is_not_text_is_refused():
    c = Chain()
    op4 = c.new_operator("op-4")
    good = build_validator_proposal(NET, operator_id="op-4", operator_key=op4, validator_key=key("validator-4"),
                                    power=10, valid_until=c.until())
    for value in NOT_KEYS:
        c.refused("proposeValidator", _signed(good, "validator_key", value, op4, "proposeValidator"),
                  "a validator key is an Ed25519 public key")
    c.ok(("proposeValidator", good))  # the honest one still applies


def test_a_validator_key_rotation_signed_over_a_new_key_that_is_not_text_is_refused():
    c = Chain()
    v0 = c.m.state.validators[c.vkeys[0].public]
    good = build_rotation(NET, operator_id="op-0", operator_key=c.okeys[0], validator_key=c.vkeys[0].public,
                          new_key=key("validator-0b"), last_change=v0["last_change"])
    for value in NOT_KEYS:
        c.refused("rotateValidatorKey", _signed(good, "new_key", value, c.okeys[0], "rotateValidatorKey"),
                  "a validator key is an Ed25519 public key")
    c.ok(("rotateValidatorKey", good))


def test_the_genesis_refuses_an_operator_key_that_is_not_text():
    from dgi.keys import KeyPair

    other = KeyPair.from_seed(bytes([9]) * 32).public
    for value in (123, None, {"k": 1}):
        with pytest.raises(GenesisError):
            Genesis("net", (), ConsensusParams(), checker_operators=(("c-1", value), ("c-2", other)))


def test_a_task_whose_verifier_or_reference_is_not_an_object_is_refused_as_a_value_error():
    """A sealed calibration task is read with ``Task.from_dict``, whose ValueError the reveal turns
    into a refusal; before §41 a verifier or reference that was not an object raised AttributeError."""
    base = {"task_id": "t", "kind": "math", "prompt": "p", "answer_format": "f"}
    for field in ("verifier", "reference"):
        for value in (1, "x", [], None, True):
            with pytest.raises(ValueError, match="must be objects"):
                Task.from_dict({**base, field: value})


# The mode whose requirements carry each rule object, as the builder writes them.
RULE_MODES = {"liveness": "constrained", "contributor_eligibility": "eligible_contributors",
              "paired_contributor_eligibility": "paired_contributors", "pair_complementarity": "complementary_pairs",
              "pair_rescue": "rescue_pairs", "reviewer_eligibility": "eligible"}


def _requirements(mode: str) -> dict:
    from dgi.selection import ROLES, SelectionConfig

    cfg = SelectionConfig(mode=mode, liveness_min_assigned=7,
                          fixed_roles={r: f"node-{i}" for i, r in enumerate(ROLES)} if mode == "fixed" else {})
    req = cfg.requirements("math")
    _check_requirements(req)  # the honest requirements are taken
    return req


@pytest.mark.parametrize("field", sorted(RULE_MODES))
def test_a_rule_object_present_as_null_is_refused(field):
    """Before §41 a present null passed as absent, although the draw reads the rule as present: a
    paired mode with ``paired_contributor_eligibility: null`` was registered, and its draw would read
    ``None["min_operators"]``. ``reviewer_eligibility: 0`` raised TypeError at registration."""
    req = _requirements(RULE_MODES[field])
    assert field in req
    for value in (None, 0, "x", []):
        with pytest.raises(RegistryError):
            _check_requirements({**req, field: value})


def test_fixed_roles_name_nodes_by_text():
    from dgi import selection

    req = _requirements("fixed")
    for value in (None, 1, ["node-1"]):
        with pytest.raises(RegistryError, match="fixed_roles"):
            _check_requirements({**req, "fixed_roles": {**req["fixed_roles"], selection.ROLES[0]: value}})


def test_a_registration_signed_over_a_task_hash_that_is_not_a_hash_is_refused_in_a_block():
    """Found by the re-signed pass: ``task_hash`` was never checked, and the registration's commit
    read it, so one requester's own signed registration with ``task_hash: null`` passed ``check_tx``
    and ``process_proposal`` and stopped every validator in ``finalize_block``."""
    from pathlib import Path

    from dgi.config import build_federation, load_config
    from dgi.keys import KeyPair
    from dgi.operations import build_workflow_registration, expiring_workflow_id
    from dgi.orderer import Block, encode_operation
    from dgi.registry import CODE_REJECTED
    from dgi.tasks import load_tasks

    root = Path(__file__).resolve().parent.parent
    cfg = load_config(root / "configs" / "pool-mock.toml")
    fed = build_federation(cfg, load_tasks(root / "benchmarks" / "math-120.jsonl")[:1])
    app, net = fed.registry.orderer.app, fed.registry.network_id
    height, app_hash = app.info()
    bad = [("task_hash", v) for v in (None, 1, {}, [], "x", "sha256:" + "A" * 64)] + \
          [("task_id", v) for v in (None, 1, {}, "")] + [("workflow_type", v) for v in (None, 1)]
    txs = []
    for i, (name, value) in enumerate(bad):
        fields = {"task_id": "t-1", "task_hash": "sha256:" + "0" * 64, "workflow_type": "math", name: value}
        payload = build_workflow_registration(net, workflow_id=expiring_workflow_id(f"w-{i}", height + 2),
                                              requirements=cfg.selection.requirements("math"), seed_delay=1,
                                              requester_id="req-x", requester_key=KeyPair.from_seed(bytes([7]) * 32),
                                              **fields)
        tx = encode_operation(net, "registerWorkflow", payload)
        assert app.check_tx(tx).code == CODE_REJECTED, (name, value)
        txs.append(tx)
    block = Block(chain_id=net, height=height + 1, last_block_hash=app.last_block_hash, last_app_hash=app_hash,
                  last_commit_round=0, txs=tuple(txs))
    assert app.process_proposal(block)
    results, _ = app.finalize_block(block)
    app.commit()
    assert [r.code for r in results] == [CODE_REJECTED] * len(bad)
    assert not app.stopped and app.info()[0] == height + 1

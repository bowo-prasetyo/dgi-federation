"""A pattern matches a whole text: a final newline is never let through (ADR 0007 §42).

In Python, ``$`` matches at the end of a text and also just before a final newline, so
``re.compile(r"^x$").match("x\\n")`` matches. Every pattern that checks a value ends in ``\\Z``,
and the schema validator reads a schema's ``pattern`` as the JSON Schema specification means it.
The malformed pass (``tests/malformed.py``) also appends a final newline to every text it copies.
"""

from __future__ import annotations

import pytest
from test_validators import NET, Chain, key

from dgi import schemas
from dgi.beacon import BeaconError, _hex
from dgi.nodes import _HASH
from dgi.operations import build_registration, register_by_of
from dgi.provenance import ModelProvenance, NodeSpec, RuntimeProvenance
from dgi.rules import _IDENTIFIER
from dgi.rules import _SHA256 as _TASK_HASH
from dgi.validators import _GROUP

HASH = "sha256:" + "a" * 64


@pytest.mark.parametrize("pattern, good", [(_TASK_HASH, HASH), (_HASH, HASH), (_IDENTIFIER, "node-1"),
                                           (_GROUP, "group-1")])
def test_each_pattern_refuses_a_final_newline(pattern, good):
    assert pattern.match(good)
    for bad in (good + "\n", good + "\r\n", "\n" + good, good + " "):
        assert not pattern.match(bad), repr(bad)


def test_a_workflow_id_with_a_final_newline_names_no_expiry():
    assert register_by_of("w.r5") == 5
    assert register_by_of("w.r5\n") is None


def test_beacon_hex_refuses_a_final_newline():
    assert _hex("ab" * 4, 4, "x") == bytes.fromhex("ab" * 4)
    with pytest.raises(BeaconError):
        _hex("ab" * 4 + "\n", 4, "x")  # bytes.fromhex would skip the newline; the length check stops it


def test_a_schema_pattern_means_what_the_specification_says():
    ident = {"$ref": "https://dgi-federation.invalid/schemas/operation_common.schema.json#/$defs/identifier"}
    sha = {"$ref": "https://dgi-federation.invalid/schemas/operation_common.schema.json#/$defs/sha256"}
    for schema, good in ((ident, "node-1"), (sha, HASH)):
        v = schemas.Validator(schema, registry=schemas._registry())
        assert v.is_valid(good)
        assert not v.is_valid(good + "\n"), schema
    # A $ inside a character class or after a backslash is a character; \d is ASCII, as in ECMA-262.
    assert schemas._ecma(r"^[$a]+\$$").pattern == r"^[$a]+\$\Z"
    assert not schemas._ecma(r"^\d$").search("\u0663")


def test_every_schema_pattern_refuses_a_final_newline():
    """No pattern in any schema takes a value followed by a newline, whichever value it takes."""
    found = []

    def walk(node):
        if isinstance(node, dict):
            if isinstance(node.get("pattern"), str):
                found.append(node["pattern"])
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    for name in schemas.SCHEMA_NAMES:
        walk(schemas.load_schema(name))
    for op in schemas.operation_names():
        walk(schemas.operation_schema(op))
    assert found
    for p in set(found):
        assert schemas._ecma(p).pattern.endswith("\\Z"), p
        assert not schemas._ecma(p).search("a" * 200 + "\n"), p


def test_a_node_id_with_a_final_newline_is_refused():
    """Node registration is checked by its schema: before §42 it took ``"n-1\\n"``, a second id that
    prints as ``n-1``."""
    c = Chain()

    def reg(nid, i):
        spec = NodeSpec(node_id=nid, operator_id="op-0", role="hypothesis",
                        model=ModelProvenance("m", "fam", "mock"), runtime=RuntimeProvenance("rt", "1"))
        return build_registration(NET, spec, c.okeys[0], key(f"node-key-{i}"))

    c.refused("registerNode", reg("n-1\n", 1), "does not match")
    c.ok(("registerNode", reg("n-1", 2)))


def test_a_registration_whose_task_hash_ends_in_a_newline_records_no_first_registration():
    """The reported case: a task hash with a final newline was taken, and recorded its first
    registration under the prefix of the hash without the newline."""
    from pathlib import Path

    from dgi.config import build_federation, load_config
    from dgi.keys import KeyPair
    from dgi.operations import (
        build_workflow_registration,
        expiring_workflow_id,
        task_key,
    )
    from dgi.orderer import encode_operation
    from dgi.registry import CODE_APPLIED, CODE_REJECTED
    from dgi.tasks import load_tasks

    root = Path(__file__).resolve().parent.parent
    cfg = load_config(root / "configs" / "pool-mock.toml")
    fed = build_federation(cfg, load_tasks(root / "benchmarks" / "math-120.jsonl")[:1])
    app, net = fed.registry.orderer.app, fed.registry.network_id
    height = app.info()[0]

    def tx(name, task_hash):
        return encode_operation(net, "registerWorkflow", build_workflow_registration(
            net, workflow_id=expiring_workflow_id(name, height + 2), workflow_type="math", task_id="t-1",
            task_hash=task_hash, requirements=cfg.selection.requirements("math"), seed_delay=1,
            requester_id="req-x", requester_key=KeyPair.from_seed(bytes([7]) * 32)))

    for bad in (HASH + "\n", HASH + "\r\n"):
        r = app.check_tx(tx("w-bad", bad))
        assert r.code == CODE_REJECTED and "task_hash" in r.log, (bad, r.log)
    assert app.check_tx(tx("w-good", HASH)).code == CODE_APPLIED
    assert task_key(HASH) not in fed.registry.machine.state.task_first_registered
    assert not app.stopped

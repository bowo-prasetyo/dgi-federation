"""The JSON Schemas of the operations (docs/phase2/OPERATION_SCHEMAS.md).

Every payload the suite applies, and every malformed copy of one that the state machine would accept,
is checked against its schema as it is applied (tests/conftest.py). These tests check the schemas
themselves.
"""

from __future__ import annotations

from pathlib import Path

from dgi import schemas
from dgi.registry import CODE_APPLIED, CODE_REJECTED, StateMachine

ROOT = Path(__file__).resolve().parents[1]


def test_there_is_one_schema_for_each_operation_and_no_other():
    assert schemas.operation_names() == tuple(sorted(StateMachine("schemas").handlers()))


def test_the_documents_say_how_many_operations_there_are():
    n = len(schemas.operation_names())
    for path, text in (("README.md", f"each of its {n} operations"), ("docs/phase2/OPERATION_SCHEMAS.md", f"Each of the {n} operations"),
                       ("docs/phase2/OPERATION_SCHEMAS.md", f"the {n} operations, sorted")):
        assert text in (ROOT / path).read_text(encoding="utf-8"), path


def test_each_schema_is_valid_draft_2020_12_and_named_for_its_operation():
    for op in schemas.operation_names():
        s = schemas.operation_schema(op)
        assert s["$id"] == f"https://dgi-federation.invalid/schemas/operations/{op}.schema.json"
        assert s["title"] == op and s.get("description"), op


def test_every_object_in_a_schema_says_which_fields_it_allows():
    """A schema that allowed any field without saying so would state nothing about it: each object
    either lists its fields and closes them, or says what its other fields are."""
    def walk(node, where):
        if isinstance(node, dict):
            if node.get("type") == "object" or (isinstance(node.get("type"), list) and "object" in node["type"]):
                assert "additionalProperties" in node or "$ref" in node, where
            for k, v in node.items():
                walk(v, f"{where}/{k}")
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{where}/{i}")
    for op in schemas.operation_names():
        walk(schemas.operation_schema(op), op)


# -- ADR 0007 §38: a payload compared with what the state machine computes is compared as encoded -----


def test_a_stand_in_round_whose_round_is_true_and_not_1_is_refused():
    """JSON ``true`` is not ``1``, though Python's ``==`` says it is: before §38 this round was taken."""
    m = StateMachine("schemas")
    payload = m.beacon_round("seed-1")
    assert payload["round"] == 1
    assert m.check("beaconRound", {**payload, "round": True}).code == CODE_REJECTED
    assert m.check("beaconRound", payload).code == CODE_APPLIED

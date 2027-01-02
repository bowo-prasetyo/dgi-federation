"""JSON Schemas for DGI protocol payloads."""

from __future__ import annotations

import json
import re
from functools import cache, lru_cache
from importlib import resources
from itertools import islice
from typing import Any

from jsonschema import Draft202012Validator, ValidationError, validators
from referencing import Registry, Resource

SCHEMA_NAMES = ("checkpoint", "capability_grant", "node_registration", "provenance_update", "verification_record",
                "operation_common", "gateway_request", "incident_record", "node_message", "message_collection", "copy_request")


MAX_ERRORS = 20  # a large payload can have as many as it has items, and finding each takes time (ADR 0007 §47)


class SchemaError(ValueError):
    pass


def _ecma(pattern: str) -> re.Pattern[str]:
    """A schema ``pattern`` as JSON Schema means it (ECMA-262, without flags), in Python: ``$`` matches
    only at the end, never before a final newline, and ``\\d`` and ``\\w`` are ASCII. Each ``$`` outside a
    character class becomes ``\\Z`` (ADR 0007 §42)."""
    out, i, in_class = [], 0, False
    while i < len(pattern):
        c = pattern[i]
        if c == "\\":
            out.append(pattern[i:i + 2])
            i += 2
            continue
        if in_class:
            in_class = c != "]"
        elif c == "[":
            in_class = True
        elif c == "$":
            c = "\\Z"
        out.append(c)
        i += 1
    return re.compile("".join(out), re.ASCII)


_ecma_cached = cache(_ecma)


def _pattern(validator, pattern, instance, schema):
    if validator.is_type(instance, "string") and not _ecma_cached(pattern).search(instance):
        yield ValidationError(f"{instance!r} does not match {pattern!r}")


def _unique(validator, unique, instance, schema):
    if unique and validator.is_type(instance, "array") and \
            len({json.dumps(item, sort_keys=True) for item in instance}) != len(instance):
        yield ValidationError("has an item twice")


# ``uniqueItems`` is ours too: the stock one compares each item with each other, so an unsigned operation of 38 KB took a
# validator 9 seconds, and one of ten times the size a hundred times as long (ADR 0007 §47).
# Draft 2020-12, with ``pattern`` as the specification means it: Python's ``re`` lets ``$`` match before a
# final newline, so the stock validator took ``"node-1\n"`` as an identifier (ADR 0007 §42).
Validator = validators.extend(Draft202012Validator, {"pattern": _pattern, "uniqueItems": _unique})


@lru_cache(maxsize=None)
def load_schema(name: str) -> dict[str, Any]:
    if name not in SCHEMA_NAMES:
        raise KeyError(f"unknown schema {name!r}")
    text = resources.files(__package__).joinpath(f"{name}.schema.json").read_text(encoding="utf-8")
    schema = json.loads(text)
    Draft202012Validator.check_schema(schema)
    return schema


@lru_cache(maxsize=None)
def _validator(name: str) -> Draft202012Validator:
    return Validator(load_schema(name))


def validate(name: str, payload: Any) -> None:
    """Raise :class:`SchemaError` listing the first ``MAX_ERRORS`` violations, or return None."""
    errors = sorted(islice(_validator(name).iter_errors(payload), MAX_ERRORS), key=lambda e: list(e.absolute_path))
    if errors:
        lines = [f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}" for e in errors]
        raise SchemaError(f"{name} payload invalid:\n  " + "\n  ".join(lines))


# -- operation payloads ------------------------------------------------------------------------
# One schema per operation the state machine takes, in ``operations/``: the shape of every payload
# it applies (docs/phase2/OPERATION_SCHEMAS.md). A specification checked by the tests, not a rule:
# the state machine validates payloads itself, and a payload that fits its schema may still be
# refused. A payload the state machine applies always fits it.


def operation_names() -> tuple[str, ...]:
    """Every operation with a schema, sorted."""
    folder = resources.files(__package__).joinpath("operations")
    return tuple(sorted(f.name.removesuffix(".schema.json") for f in folder.iterdir()
                        if f.name.endswith(".schema.json")))


@cache
def operation_schema(operation: str) -> dict[str, Any]:
    if operation not in operation_names():
        raise KeyError(f"no schema for operation {operation!r}")
    text = resources.files(__package__).joinpath("operations", f"{operation}.schema.json").read_text(encoding="utf-8")
    schema = json.loads(text)
    Draft202012Validator.check_schema(schema)
    return schema


@cache
def _registry() -> Registry:
    """Every schema, by its ``$id``, so an operation's schema may refer to the others."""
    found = [load_schema(n) for n in SCHEMA_NAMES] + [operation_schema(op) for op in operation_names()]
    return Registry().with_resources((s["$id"], Resource.from_contents(s)) for s in found)


@cache
def _operation_validator(operation: str) -> Draft202012Validator:
    return Validator(operation_schema(operation), registry=_registry())


def validate_operation(operation: str, payload: Any) -> None:
    """Raise :class:`SchemaError` if ``payload`` does not fit ``operation``'s schema."""
    errors = sorted(_operation_validator(operation).iter_errors(payload), key=lambda e: list(e.absolute_path))
    if errors:
        lines = [f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message[:200]}" for e in errors]
        raise SchemaError(f"{operation} payload does not fit its schema:\n  " + "\n  ".join(lines))

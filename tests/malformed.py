"""Malformed copies of an operation's payload, and the check that the state machine only ever refuses
them (ADR 0007 §37 item 4).

A copy changes one thing in a payload the state machine would apply: a value anywhere in it is
replaced by one of another type or value, a field is deleted, or an object gains a field. Every
copy is valid canonical JSON, so the orderer's structure check lets it through to the state machine.
Each must be refused with a ``RegistryError``; any other exception would stop the node (§10.5), and
in a block, every validator.
"""

from __future__ import annotations

import copy
import os
from collections.abc import Iterator
from typing import Any

from dgi import schemas
from dgi.registry import RegistryError, deadline_sensitive, used_id

# Every JSON type, and values at the edges: no float, which the orderer refuses before the state machine.
REPLACEMENTS: tuple[Any, ...] = (None, True, 0, -1, 2 ** 64, "", "x", [], ["x"], {}, {"x": 1})
LIST_ITEMS = 3  # the items of a list whose copies are made; the rest are like them


def _paths(value: Any, path: tuple = ()) -> Iterator[tuple]:
    yield path
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _paths(v, path + (k,))
    elif isinstance(value, list):
        for i, v in enumerate(value[:LIST_ITEMS]):
            yield from _paths(v, path + (i,))


def _at(value: Any, path: tuple) -> Any:
    for k in path:
        value = value[k]
    return value


def _replaced(payload: Any, path: tuple, new: Any) -> Any:
    if not path:
        return new
    out = copy.deepcopy(payload)
    _at(out, path[:-1])[path[-1]] = new
    return out


def _deleted(payload: Any, path: tuple) -> Any:
    out = copy.deepcopy(payload)
    del _at(out, path[:-1])[path[-1]]
    return out


def mutants(payload: Any) -> Iterator[tuple[str, Any]]:
    """Each malformed copy of ``payload``, with where and how it differs."""
    for path in list(_paths(payload)):
        where = "/".join(map(str, path)) or "<payload>"
        here = _at(payload, path)
        for new in REPLACEMENTS:
            if type(new) is not type(here) or new != here:
                yield f"{where} = {new!r}", _replaced(payload, path, new)
        if path and isinstance(path[-1], str):
            yield f"{where} deleted", _deleted(payload, path)
        if isinstance(here, dict):
            yield f"{where} with an extra field", _replaced(payload, path, {**here, "zz_extra": 1})


def check_fits(operation: str, payload: Any) -> None:
    """``payload``, which the state machine accepts, fits ``operation``'s schema."""
    try:
        schemas.validate_operation(operation, payload)
    except schemas.SchemaError as e:
        raise AssertionError(f"the state machine accepts a payload its schema refuses: {e}") from e


def check_malformed(machine: Any, operation: str, payload: Any) -> int:
    """Validate every malformed copy of ``payload`` against ``machine``'s current state, as ``apply``
    and ``check`` would, and read it as the orderer does; return how many were checked. Raises
    ``AssertionError`` naming the first copy that raises anything but a ``RegistryError``. Validation
    changes nothing, so the state is as it was."""
    n = 0
    for how, copy_ in mutants(payload):
        n += 1
        try:
            used_id(operation, copy_)
            deadline_sensitive(operation, copy_)
            machine.role_of(operation, copy_)
            machine._validate(operation, copy_)
        except RegistryError:
            continue
        except Exception as e:
            raise AssertionError(f"{operation} with {how} raised {type(e).__name__}: {e} "
                                 "(a malformed payload must be refused, ADR 0007 §37)") from e
        if os.environ.get("DGI_CHECK_SCHEMAS") == "1":
            check_fits(operation, copy_)  # accepted, so it must fit the schema
    return n

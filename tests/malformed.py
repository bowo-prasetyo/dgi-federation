"""Malformed copies of an operation's payload, and the check that the state machine only ever refuses
them (ADR 0007 §37 item 4).

A copy changes one thing in a payload the state machine would apply: a value anywhere in it is
replaced by one of another type or value, a field is deleted, an object gains a field, or a text gains
a final newline, which a pattern ending in ``$`` would let through in Python (ADR 0007 §42), or something gains
a large text, which no operation may carry where nothing reads it (ADR 0007 §48). One kind changes two
(ADR 0019 §19, :func:`_strangers`). Every
copy is valid canonical JSON, so the orderer's structure check lets it through to the state machine.
Each must be refused with a ``RegistryError``; any other exception would stop the node (§10.5), and
in a block, every validator.

A copy whose change is inside a signed body fails its signature check first, so the checks behind the
signature never see it. The re-signed pass (ADR 0007 §41 item 3) signs each such copy again with the
key that signed the original, as the holder of that key could, so those checks are reached too. The
suite's signatures are logged as they are made (:func:`log_signatures`). A signed body is a part of the
payload, or a part without its ``signatures``, as a checkpoint's signers sign it.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
from collections.abc import Iterator
from typing import Any

from dgi import schemas
from dgi.canonical import MAX_NESTING, CanonicalizationError, canonical_bytes
from dgi.keys import KeyPair
from dgi.registry import RegistryError, Unforeseen, deadline_sensitive, used_id

# Every JSON type, and values at the edges: no float, which the orderer refuses before the state machine.
REPLACEMENTS: tuple[Any, ...] = (None, True, 0, -1, 2 ** 64, "", "x", [], ["x"], {}, {"x": 1},
                                json.loads("[" * MAX_NESTING + "]" * MAX_NESTING))
BIG = "x" * 20_000  # more than any limit of §48, and no more than that, since there are many copies
LARGE = "a large text"  # how a copy with BIG in it is named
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
        if isinstance(here, str) and here:  # ADR 0007 §42
            yield f"{where} with a final newline", _replaced(payload, path, here + "\n")
        if isinstance(here, str):  # ADR 0007 §48
            yield f"{where} = {LARGE}", _replaced(payload, path, BIG)
            yield f"{where} followed by {LARGE}", _replaced(payload, path, here + BIG)
        if isinstance(here, list):
            yield f"{where} with {LARGE} added", _replaced(payload, path, [*here, BIG])
        if isinstance(here, dict):
            yield f"{where} with {LARGE} as a field", _replaced(payload, path, {**here, "zz_extra": BIG})
            yield f"{where} with {LARGE} as a field's name", _replaced(payload, path, {**here, BIG: "x"})
    yield from _strangers(payload)


def _strangers(payload: Any) -> Iterator[tuple[str, Any]]:
    """Two changes at once (ADR 0019 §19): somebody the state doesn't know, with a key that isn't one. For whoever it
    knows, a key that differs from the recorded one is refused before anything looks at what it is."""
    body = payload.get("body") if isinstance(payload, dict) else None
    if not isinstance(body, dict):
        return
    keys = [k for k in body if "key" in k]
    for who in [k for k in body if k == "subject" or k.endswith("_id")]:
        for k in keys:
            for new in REPLACEMENTS:
                yield f"body/{who} unknown and body/{k} = {new!r}", {**payload, "body": {**body, who: "nobody-knows-it", k: new}}


def check_fits(operation: str, payload: Any) -> None:
    """``payload``, which the state machine accepts, fits ``operation``'s schema."""
    try:
        schemas.validate_operation(operation, payload)
    except schemas.SchemaError as e:
        raise AssertionError(f"the state machine accepts a payload its schema refuses: {e}") from e


def check_bounded(operation: str, how: str) -> None:
    """No copy that the state machine accepts has a large text in it (ADR 0007 §48). One that a rule has to read whole, such
    as an answer, is bound by a hash, so a copy of it is refused anyway."""
    assert LARGE not in how, f"{operation} with {how} is accepted: what it says there has no limit (ADR 0007 §48)"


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
        except RegistryError as e:
            if isinstance(e, Unforeseen):  # refused, but by the net under the rules (ADR 0007 §47)
                raise AssertionError(  # noqa: TRY004
                    f"{operation} with {how} raised {type(e.__cause__).__name__}: {e.__cause__} (only the net of ADR 0007 §47 refused it)") from e
            continue
        except Exception as e:
            raise AssertionError(f"{operation} with {how} raised {type(e).__name__}: {e} "
                                 "(a malformed payload must be refused, ADR 0007 §37)") from e
        if os.environ.get("DGI_CHECK_SCHEMAS") == "1":
            check_fits(operation, copy_)  # accepted, so it must fit the schema
        check_bounded(operation, how)
    return n


# -- the re-signed pass (ADR 0007 §41 item 3) ---------------------------------------------------

# signature -> (the key that made it, network id, purpose, a digest of the canonical body it signs)
SIGNED: dict[str, tuple[KeyPair, str, str, bytes]] = {}
_sign = KeyPair.sign  # the real one, for re-signing without logging


def _digest(value: Any) -> bytes | None:
    try:
        return hashlib.sha256(canonical_bytes(value)).digest()
    except (CanonicalizationError, TypeError, ValueError):
        return None


def log_signatures() -> None:
    """Log every signature the suite makes, so the re-signed pass can make the same one again."""
    def sign(self: KeyPair, network_id: str, purpose: str, body: Any) -> str:
        sig = _sign(self, network_id, purpose, body)
        digest = _digest(body)
        if digest is not None:
            SIGNED[sig] = (self, network_id, purpose, digest)
        return sig

    KeyPair.sign = sign  # type: ignore[method-assign]


def _unsigned(part: dict) -> dict:
    """A part without its ``signatures``: what each of them signs, as for a checkpoint
    (``operations.checkpoint_signing_body``)."""
    return {k: v for k, v in part.items() if k != "signatures"}


def _body_at(value: Any, path: tuple, derived: bool) -> Any:
    here = _at(value, path)
    return _unsigned(here) if derived else here


def _signatures(payload: Any) -> list[tuple[tuple, tuple, bool, tuple[KeyPair, str, str]]]:
    """Each signature in ``payload`` that the suite made over a part of it: (the signature's path, the
    signed part's path, whether the part is signed without its ``signatures``, how it was made)."""
    paths = list(_paths(payload))
    digests: dict[bytes, tuple[tuple, bool]] = {}
    for p in paths:
        here = _at(payload, p)
        if isinstance(here, dict | list):
            digests.setdefault(_digest(here) or b"", (p, False))
        if isinstance(here, dict) and "signatures" in here:
            digests.setdefault(_digest(_unsigned(here)) or b"", (p, True))
    out = []
    for p in paths:
        here = _at(payload, p)
        if isinstance(here, str) and here in SIGNED:
            key, net, purpose, digest = SIGNED[here]
            if digest in digests:
                out.append((p, *digests[digest], (key, net, purpose)))
    return out


def resigned_mutants(payload: Any) -> Iterator[tuple[str, Any]]:
    """Each malformed copy of ``payload`` whose change is inside a signed part, with every signature
    over that part made again over the changed part."""
    signed = _signatures(payload)
    if not signed:
        return
    for how, copy_ in mutants(payload):
        changed = _changed_path(payload, copy_)
        if changed is None:
            continue
        redo = [(sp, bp, derived, how_made) for sp, bp, derived, how_made in signed if changed[:len(bp)] == bp
                and changed[:len(sp)] != sp and not (derived and changed[:len(bp) + 1] == bp + ("signatures",))]
        if not redo:
            continue
        try:
            for sp, bp, derived, (key, net, purpose) in redo:
                copy_ = _replaced(copy_, sp, _sign(key, net, purpose, _body_at(copy_, bp, derived)))
        except (CanonicalizationError, TypeError, ValueError, KeyError, IndexError, AttributeError):
            continue  # the changed part cannot be signed, or is no longer an object, or the signature was deleted
        yield f"{how}, signed again", copy_


def _changed_path(a: Any, b: Any, path: tuple = ()) -> tuple | None:
    """Where ``b`` first differs from ``a``: the shortest path to a differing value."""
    if type(a) is not type(b):
        return path
    if isinstance(a, dict):
        if a.keys() != b.keys():
            return path
        for k in a:
            if a[k] != b[k] or type(a[k]) is not type(b[k]):
                return _changed_path(a[k], b[k], path + (k,))
        return None
    if isinstance(a, list):
        if len(a) != len(b):
            return path
        for i, (x, y) in enumerate(zip(a, b)):
            if x != y or type(x) is not type(y):
                return _changed_path(x, y, path + (i,))
        return None
    return None if a == b else path


def check_other_network(machine: Any, operation: str, payload: Any) -> None:
    """The same payload on another network with the very same state: a branch starts as one (ADR 0017, check 10 of §6)."""
    own = machine.network_id
    machine.network_id = f"{own}-0"
    try:
        machine._validate(operation, payload)
    except RegistryError:
        return
    finally:
        machine.network_id = own
    raise AssertionError(f"{operation} of one network is taken in another")


def check_resigned(machine: Any, operation: str, payload: Any) -> int:
    """As :func:`check_malformed`, for the re-signed copies of ``payload``; return how many."""
    n = 0
    for how, copy_ in resigned_mutants(payload):
        n += 1
        try:
            used_id(operation, copy_)
            deadline_sensitive(operation, copy_)
            machine.role_of(operation, copy_)
            machine._validate(operation, copy_)
        except RegistryError as e:
            if isinstance(e, Unforeseen):  # refused, but by the net under the rules (ADR 0007 §47)
                raise AssertionError(  # noqa: TRY004
                    f"{operation} with {how} raised {type(e.__cause__).__name__}: {e.__cause__} (only the net of ADR 0007 §47 refused it)") from e
            continue
        except Exception as e:
            raise AssertionError(f"{operation} with {how} raised {type(e).__name__}: {e} "
                                 "(a malformed payload must be refused, even signed, ADR 0007 §41)") from e
        if os.environ.get("DGI_CHECK_SCHEMAS") == "1":
            check_fits(operation, copy_)
        check_bounded(operation, how)
    return n


# -- an operator that has replaced its key (ADR 0019 §6 check 10) ---------------------------------

def signed_how(operation: str, payload: Any) -> tuple:
    """Some operations are signed in more than one way: by the validators or an operator, or by a second operator too."""
    body = payload.get("body") if isinstance(payload, dict) else None
    body = body if isinstance(body, dict) else {}
    return operation, str(body.get("authority")), "member" in body


def signed_by_operators(machine: Any, payload: Any) -> dict[str, str]:
    """The operators whose key signed a part of ``payload``: key -> operator, but for a key that two of them have."""
    state = machine.state
    signers = {SIGNED[v][0].public for p in _paths(payload) if isinstance(v := _at(payload, p), str) and v in SIGNED}
    whose = {k: [op for op, held in state.operators.items() if held == k] for k in sorted(signers) if k not in state.former_operator_keys}
    return {k: ops[0] for k, ops in whose.items() if len(ops) == 1}


def check_replaced_key(machine: Any, operation: str, payload: Any) -> int:
    """``payload``, which the state machine would apply, in the same state but for one thing: an operator whose key signed it has
    replaced that key. As it is, it must be refused. Signed anew by the new key, it must be taken. It must also be refused if only
    another operator that had the same key has replaced it (§16). Return for how many operators that was tried."""
    state = machine.state
    keys, former = state.operators, state.former_operator_keys
    n = 0
    for old, op in signed_by_operators(machine, payload).items():
        new = KeyPair.from_seed(hashlib.sha256(f"instead of {old}".encode()).digest())
        anew = _signed_anew(payload, old, new)
        if operation == "recordWithdrawal":  # who takes the role over is drawn from the signature: as it is asked for, without that
            anew = {k: anew[k] for k in ("body", "signature")}
        former[old] = {"another operator": 1}
        try:
            machine._validate(operation, payload)
        except RegistryError as e:
            assert "has replaced it" in str(e) or "has been replaced" in str(e), f"{operation}: {e}"
        else:
            raise AssertionError(f"{operation}: a key that another operator has replaced still signs for operator {op}")
        finally:
            del former[old]
        keys[op], former[old] = new.public, {op: 1}
        try:
            try:
                machine._validate(operation, payload)
            except RegistryError:
                pass
            else:
                raise AssertionError(f"{operation}: the key that operator {op} has replaced still signs")
            try:
                machine._validate(operation, anew)
            except RegistryError as e:
                raise AssertionError(f"{operation}: operator {op} can't do this any more with its new key: {e}") from e
        finally:
            keys[op] = old
            del former[old]
        n += 1
    return n


def _signed_anew(payload: Any, old: str, new: KeyPair) -> Any:
    """``payload`` with the new key wherever it says the old one, and every signature made again, those inside a signed part first."""
    def swapped(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: swapped(v) for k, v in value.items()}
        if isinstance(value, list):
            return [swapped(v) for v in value]
        return new.public if value == old else value

    out = swapped(payload)
    for sp, bp, derived, (key, net, purpose) in sorted(_signatures(payload), key=lambda s: -len(s[1])):
        out = _replaced(out, sp, _sign(new if key.public == old else key, net, purpose, _body_at(out, bp, derived)))
    return out

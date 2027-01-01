from __future__ import annotations

import os
from pathlib import Path

import pytest

from dgi.config import build_federation, load_config
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent

# Every block of every test checks its incremental app hash against a full hash of the state
# (ADR 0007 §11.6 item 5, dgi.orderer.StateHasher).
os.environ.setdefault("DGI_CHECK_APP_HASH", "1")
# Every operation applied in every test is validated again at once and must be refused by the
# one-time key it used up (ADR 0007 Amendment 13, dgi.registry.ONE_TIME_KEYS).
os.environ.setdefault("DGI_CHECK_REPLAY", "1")
# In each test module, the first application of each operation also has its malformed copies checked:
# each must be refused, never raise anything else (ADR 0007 §37 item 4, tests/malformed.py). So must
# each copy changed inside a signed part and signed again with the same key (§41 item 3).
os.environ.setdefault("DGI_CHECK_MALFORMED", "1")
# Every payload applied in every test, and every malformed copy the state machine would accept, fits its
# operation's schema (src/dgi/schemas/operations, docs/phase2/OPERATION_SCHEMAS.md).
os.environ.setdefault("DGI_CHECK_SCHEMAS", "1")

MALFORMED_CHECKED: dict[str, int] = {}  # operation -> malformed copies checked, over the session
RESIGNED_CHECKED: dict[str, int] = {}  # operation -> of them, copies signed again (§41 item 3)
_malformed_seen: set[str] = set()  # the operations checked in the current module
REPLACED_CHECKED: dict[str, int] = {}  # operation -> times tried with an operator's key replaced just before (ADR 0019 §6 check 10)
_replaced_seen: set[tuple] = set()


def _check_malformed_on_apply() -> None:
    from malformed import (
        check_fits,
        check_malformed,
        check_other_network,
        check_replaced_key,
        check_resigned,
        log_signatures,
        signed_by_operators,
        signed_how,
    )

    from dgi.operator_keys import ROTATE
    from dgi.registry import (
        CODE_APPLIED,
        INCLUSION_REPORTS,
        RegistryError,
        StateMachine,
    )

    real = StateMachine.apply
    if os.environ.get("DGI_CHECK_MALFORMED") == "1":
        log_signatures()

    def apply(self, operation, payload, context):
        if operation != INCLUSION_REPORTS and isinstance(operation, str) and operation in self.handlers() \
                and operation not in _malformed_seen and self._block is not None \
                and os.environ.get("DGI_CHECK_MALFORMED") == "1":
            try:
                self._validate(operation, payload)
            except RegistryError:
                pass  # only a payload the state would apply has its copies checked
            else:
                _malformed_seen.add(operation)
                MALFORMED_CHECKED[operation] = MALFORMED_CHECKED.get(operation, 0) + \
                    check_malformed(self, operation, payload)
                check_other_network(self, operation, payload)
                RESIGNED_CHECKED[operation] = RESIGNED_CHECKED.get(operation, 0) + \
                    check_resigned(self, operation, payload)
        if operation != INCLUSION_REPORTS and isinstance(operation, str) and operation in self.handlers() \
                and signed_how(operation, payload) not in _replaced_seen and operation != ROTATE \
                and self._block is not None and os.environ.get("DGI_CHECK_MALFORMED") == "1" and signed_by_operators(self, payload):
            try:
                self._validate(operation, payload)
            except RegistryError:
                pass
            else:
                if n := check_replaced_key(self, operation, payload):
                    _replaced_seen.add(signed_how(operation, payload))
                    REPLACED_CHECKED[operation] = REPLACED_CHECKED.get(operation, 0) + n
        result = real(self, operation, payload, context)
        if os.environ.get("DGI_CHECK_SCHEMAS") == "1" and result.code == CODE_APPLIED \
                and operation != INCLUSION_REPORTS:
            check_fits(operation, payload)
            check_fits(operation, self.entries[-1]["entry"]["payload"])  # the full payload, as recorded
        return result

    StateMachine.apply = apply


class _NotToBeRead:
    """In the place of a part of the state that gives no power: whoever looks at it fails the test."""

    def __init__(self, name: str, why: str) -> None:
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "why", why)

    def _read(self, *_a, **_k):
        raise AssertionError(f"another rule reads {object.__getattribute__(self, 'name')}: {object.__getattribute__(self, 'why')}")

    __getattr__ = __getitem__ = __setitem__ = __delitem__ = __contains__ = __iter__ = __len__ = __bool__ = __eq__ = _read
    __hash__ = None


def _nothing_else_reads(names: tuple[str, ...], why: str, operations: tuple[str, ...], own: tuple[str, ...]) -> None:
    """In every test, the operations and the blocks' starts and ends run with these fields of the state out of reach, but for the
    ``operations`` and the methods (``own``) that are about them. So nothing else can depend on what they say."""
    from functools import wraps

    from dgi.registry import StateMachine

    first, held = names[0], f"kept_{names[0]}"

    def hidden(real, unless=lambda *a: False):
        @wraps(real)
        def run(self, *a, **kw):
            fields = self.state.__dict__
            if unless(*a) or isinstance(fields[first], _NotToBeRead):
                return real(self, *a, **kw)
            kept = {n: fields[n] for n in names}
            fields.update({n: _NotToBeRead(n, why) for n in names})
            setattr(self, held, kept)
            try:
                return real(self, *a, **kw)
            finally:
                fields.update(getattr(self, held))
        return run

    def shown(real):
        @wraps(real)
        def run(self, *a, **kw):
            fields = self.state.__dict__
            if not isinstance(fields[first], _NotToBeRead):
                return real(self, *a, **kw)
            fields.update(getattr(self, held))
            try:
                return real(self, *a, **kw)
            finally:
                setattr(self, held, {n: fields[n] for n in names})
                fields.update({n: _NotToBeRead(n, why) for n in names})
        return run

    StateMachine.apply = hidden(StateMachine.apply, lambda operation, *_: operation in operations)
    StateMachine.begin_block, StateMachine.end_block = hidden(StateMachine.begin_block), hidden(StateMachine.end_block)
    for name in own:
        setattr(StateMachine, name, shown(getattr(StateMachine, name)))


def _what_gives_no_power() -> None:
    from dgi.offices import OPERATIONS
    from dgi.statements import STATEMENT_OPERATIONS
    from dgi.transfers import TRANSFER
    from dgi.treasury import FIELDS, TREASURY_OPERATIONS

    # ADR 0018 §3, check 12 of §6. An operator that leaves the network is no candidate any more.
    _nothing_else_reads(
        ("offices", "office_candidacies", "office_supported", "office_candidates", "office_served", "office_draw",
         "office_statements", "office_period"), "an office gives no power (ADR 0018 §3)",
        (*OPERATIONS, *STATEMENT_OPERATIONS, "leaveNetwork"), ("_run_offices", "_office_schedule"))
    # ADR 0019 §3, check 11 of §6.
    _nothing_else_reads(FIELDS, "a balance decides nothing but whether its owner can pay (ADR 0019 §3)", (*TREASURY_OPERATIONS, TRANSFER),
                        ("_run_treasury", "_treasury_schedule", "_run_grants", "_withdraw_grant",
                         # What is paid for work (§3.3). Only _check_payment tells the other rules anything.
                         "_check_payment", "_lock_payment", "_work_drawn", "_role_delivered", "_answer_missed", "_delivered_settled",
                         "_await_attestation", "_payment_schedule", "_work_ended", "_count_votes"))


def _coins_add_up_after_every_block() -> None:
    """In every test (ADR 0019 §3.2 item 4, check 2 of §6)."""
    from dgi.registry import StateMachine

    real = StateMachine.end_block

    def end_block(self):
        real(self)
        self.check_coins()

    StateMachine.end_block = end_block


# What dgi do asks of the ledger, by the field of the body. ``version`` of declareReady is the release's own.
_FROM_THE_LEDGER = ("number", "version", "last_change", "since", "criteria_hash")


def _the_ledger_names_what_an_operation_needs() -> None:
    """In every test, whenever an operation that a person sends is accepted, its node would have named the same numbers and
    versions beforehand (ADR 0020 §3.1 item 2, :mod:`dgi.operator_view`)."""
    from dgi.do import PERSON
    from dgi.operator_view import missing
    from dgi.registry import StateMachine

    real = StateMachine.apply

    def apply(self, operation, payload, *a, **kw):
        body = payload.get("body") if isinstance(payload, dict) else None
        if operation not in PERSON or not isinstance(body, dict):
            return real(self, operation, payload, *a, **kw)
        names = [n for n in _FROM_THE_LEDGER if body.get(n) is not None and (n, operation) != ("version", "declareReady")]
        said = {k: v for k, v in body.items() if k not in names}
        bars = operation in ("containNodes", "releaseNodes")
        try:
            if bars:
                said["nodes"] = [n["node_id"] for n in body["nodes"]]
            found = missing(self, operation, said)
        except (TypeError, KeyError, AttributeError):  # a malformed one, which is refused
            found = None
        result = real(self, operation, payload, *a, **kw)
        if getattr(result, "code", 1) == 0:
            assert found is not None and {n: found.get(n) for n in names} == {n: body[n] for n in names}, (operation, found, body)
            # A bar that was signed earlier leaves out a node that has changed since (ADR 0012): its version is an older one.
            assert not bars or all(n["version"] <= found["nodes"][n["node_id"]] for n in body["nodes"]) \
                and any(n["version"] == found["nodes"][n["node_id"]] for n in body["nodes"])
        return result

    StateMachine.apply = apply


if os.environ["DGI_CHECK_MALFORMED"] == "1" or os.environ["DGI_CHECK_SCHEMAS"] == "1":
    _check_malformed_on_apply()
_what_gives_no_power()
_coins_add_up_after_every_block()
_the_ledger_names_what_an_operation_needs()


@pytest.fixture(autouse=True, scope="module")
def _malformed_per_module():
    _malformed_seen.clear()
    _replaced_seen.clear()
    yield


def pytest_terminal_summary(terminalreporter):
    if os.environ.get("DGI_CHECK_MALFORMED") != "1" or not MALFORMED_CHECKED:
        return
    from dgi.registry import StateMachine

    every = set(StateMachine("summary").handlers())
    missing = sorted(every - set(MALFORMED_CHECKED))
    terminalreporter.write_line(
        f"malformed payloads (ADR 0007 §37): {sum(MALFORMED_CHECKED.values())} copies of {len(MALFORMED_CHECKED)} "
        f"of {len(every)} operations refused" + (f"; not applied in these tests: {', '.join(missing)}" if missing else ""))
    resigned = {op for op, n in RESIGNED_CHECKED.items() if n}
    terminalreporter.write_line(
        f"signed again (ADR 0007 §41): {sum(RESIGNED_CHECKED.values())} copies of {len(resigned)} operations refused"
        + (f"; none signed again for: {', '.join(sorted(set(MALFORMED_CHECKED) - resigned))}"
           if set(MALFORMED_CHECKED) - resigned else ""))
    terminalreporter.write_line(
        f"an operator's key replaced (ADR 0019 §6): {len(REPLACED_CHECKED)} operations; "
        f"no operator's key signed: {', '.join(sorted(set(MALFORMED_CHECKED) - set(REPLACED_CHECKED)))}")


@pytest.fixture(scope="session")
def tasks():
    return load_tasks(ROOT / "benchmarks" / "phase1-smoke.jsonl")


@pytest.fixture(scope="session")
def task_map(tasks):
    return {t.task_id: t for t in tasks}


@pytest.fixture
def mock_config():
    return load_config(ROOT / "configs" / "genesis-mock.toml")


@pytest.fixture
def fed(mock_config, tasks):
    return build_federation(mock_config, tasks)

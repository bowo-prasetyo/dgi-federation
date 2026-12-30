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


def _check_malformed_on_apply() -> None:
    from malformed import (
        check_fits,
        check_malformed,
        check_other_network,
        check_resigned,
        log_signatures,
    )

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
        result = real(self, operation, payload, context)
        if os.environ.get("DGI_CHECK_SCHEMAS") == "1" and result.code == CODE_APPLIED \
                and operation != INCLUSION_REPORTS:
            check_fits(operation, payload)
            check_fits(operation, self.entries[-1]["entry"]["payload"])  # the full payload, as recorded
        return result

    StateMachine.apply = apply


class _NotToBeRead:
    """In the place of what the state says about the Presidium: whoever looks at it fails the test."""

    def __init__(self, name: str) -> None:
        object.__setattr__(self, "name", name)

    def _read(self, *_a, **_k):
        raise AssertionError(f"a rule that isn't about offices reads {object.__getattribute__(self, 'name')}: "
                             "an office gives no power (ADR 0018 §3)")

    __getattr__ = __getitem__ = __setitem__ = __delitem__ = __contains__ = __iter__ = __len__ = __bool__ = __eq__ = _read
    __hash__ = None


def _nothing_else_reads_the_offices() -> None:
    """In every test, the operations and the ends of blocks run with the offices out of reach, but for the offices' own rules.
    So nothing else can depend on who holds one (ADR 0018 §3, check 12 of §6)."""
    from functools import wraps

    from dgi.offices import OPERATIONS
    from dgi.registry import StateMachine
    from dgi.statements import STATEMENT_OPERATIONS

    names = ("offices", "office_candidacies", "office_supported", "office_candidates", "office_served", "office_draw",
             "office_statements", "office_period")

    def hidden(real, unless=lambda *a: False):
        @wraps(real)
        def run(self, *a, **kw):
            fields = self.state.__dict__
            if unless(*a) or isinstance(fields["offices"], _NotToBeRead):
                return real(self, *a, **kw)
            kept = {n: fields[n] for n in names}
            fields.update({n: _NotToBeRead(n) for n in names})
            self.offices_kept = kept
            try:
                return real(self, *a, **kw)
            finally:
                fields.update(self.offices_kept)
        return run

    def shown(real):
        @wraps(real)
        def run(self, *a, **kw):
            fields = self.state.__dict__
            if not isinstance(fields["offices"], _NotToBeRead):
                return real(self, *a, **kw)
            fields.update(self.offices_kept)
            try:
                return real(self, *a, **kw)
            finally:
                self.offices_kept = {n: fields[n] for n in names}
                fields.update({n: _NotToBeRead(n) for n in names})
        return run

    # An operator that leaves the network is no candidate any more.
    StateMachine.apply = hidden(StateMachine.apply, lambda operation, *_: operation in (*OPERATIONS, *STATEMENT_OPERATIONS, "leaveNetwork"))
    StateMachine.begin_block, StateMachine.end_block = hidden(StateMachine.begin_block), hidden(StateMachine.end_block)
    StateMachine._run_offices, StateMachine._office_schedule = shown(StateMachine._run_offices), shown(StateMachine._office_schedule)


if os.environ["DGI_CHECK_MALFORMED"] == "1" or os.environ["DGI_CHECK_SCHEMAS"] == "1":
    _check_malformed_on_apply()
_nothing_else_reads_the_offices()


@pytest.fixture(autouse=True, scope="module")
def _malformed_per_module():
    _malformed_seen.clear()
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

"""The libraries that take part in judging a block (ADR 0016 §14): one exact list, in the source and so under its hash, and
what a validator does whose own differ. ``tests/test_restart_genesis.py`` starts the validator's process itself."""

from __future__ import annotations

import ast
import re
import sys
import tomllib
from importlib import metadata
from pathlib import Path

import pytest
from test_validators import NET

from dgi import environment, versions
from dgi.canonical import hash_value
from dgi.config import build_federation, load_config
from dgi.environment import (
    CHECKERS,
    LIBRARIES,
    OPENSSL,
    EnvironmentMismatch,
    check,
    is_environment,
    pinned,
)
from dgi.keys import KeyPair
from dgi.operations import build_attestation
from dgi.rule_changes import build_ready

ROOT = Path(__file__).parents[1]
# What a listed library needs and the list leaves out: only used to build cffi, and only names for type checkers.
LEFT_OUT = {"pycparser", "typing-extensions"}
# What the source imports and no block depends on: a real model provider.
NOT_JUDGING = {"anthropic"}


def name_of(requirement: str) -> str:
    return re.match(r"[A-Za-z0-9._-]+", requirement)[0].lower().replace("_", "-")


@pytest.fixture
def here(monkeypatch):
    """Make this process one with these library versions (None: not installed), and the validators' hash seed."""
    def set_to(**changed: str | None) -> None:
        libraries = {k: v for k, v in {**LIBRARIES, **changed}.items() if v is not None}
        monkeypatch.setattr(environment, "current", lambda: {**pinned_here, "libraries": libraries})
    pinned_here = pinned()
    set_to()
    return set_to


# -- the list -------------------------------------------------------------------------------------------------------------------------

def test_the_package_requires_exactly_the_listed_versions():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    required = [*project["dependencies"], *project["optional-dependencies"]["cometbft"]]
    exact = {name_of(r): r.split("==")[1] for r in required if "==" in r}
    assert len(exact) == len(required) and not set(CHECKERS) & set(LIBRARIES)
    assert exact == {**CHECKERS, **{k: v for k, v in LIBRARIES.items() if k != OPENSSL}}


def test_this_process_has_the_listed_versions():
    assert environment.checker_not_as_made_for() == []
    missing = [] if "protobuf" in environment.installed() else ["protobuf"]  # as in CI's Python jobs; only a validator needs it
    assert environment.not_as_made_for() == [f"{k} isn't installed, and must be {LIBRARIES[k]!r}" for k in missing]


def test_no_library_that_the_source_uses_is_left_out():
    provides = metadata.packages_distributions()
    used = set()
    for path in (ROOT / "src" / "dgi").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module] if isinstance(node, ast.ImportFrom) and not node.level else []
            used |= {n.split(".")[0] for n in names}
    used -= {*sys.stdlib_module_names, "dgi", "google", "gogoproto", "tendermint"}  # google: protobuf, which CI has in one job only
    found = {name_of(d) for n in used for d in provides.get(n, [n])}
    assert found - set(LIBRARIES) == NOT_JUDGING
    needs = {name_of(r) for k in environment.installed() if k != OPENSSL for r in metadata.requires(k) or [] if "extra ==" not in r}
    assert needs - set(LIBRARIES) <= LEFT_OUT


def test_nothing_that_runs_the_tests_is_left_out():
    needs = {name_of(r) for k in CHECKERS for r in metadata.requires(k) or []
             if "extra ==" not in r and "win32" not in r and 'python_version < "3.11"' not in r}
    assert needs <= set(CHECKERS)


def test_the_list_is_under_the_hash_of_the_source():
    files = Path(environment.__file__).parent
    assert (files / "libraries.json").is_file() and files == Path(versions.__file__).parent  # source_hash takes every .json there


# -- a process that differs ------------------------------------------------------------------------------------------------------------

def test_a_process_with_another_version_of_any_library_is_refused(here):
    check(pinned())
    for name, version in LIBRARIES.items():
        here(**{name: "0.0.1"})
        with pytest.raises(EnvironmentMismatch, match=f"{re.escape(name)}: '0.0.1', not '{re.escape(version)}'"):
            check(pinned())
        here(**{name: None})  # or its installation record is gone, and nothing says which version it is
        with pytest.raises(EnvironmentMismatch, match=f"{re.escape(name)} isn't installed, and must be '{re.escape(version)}'"):
            check(pinned())


def test_a_genesis_names_what_the_release_is_made_for_not_what_is_here(monkeypatch):
    monkeypatch.setattr(environment, "installed", lambda: {**LIBRARIES, "sympy": "0.0.1"})
    assert pinned()["libraries"] == LIBRARIES
    with pytest.raises(EnvironmentMismatch, match="sympy: '0.0.1', not"):
        check(pinned())


def test_what_is_installed_is_read_once(monkeypatch):
    before = environment.installed()
    monkeypatch.setattr(metadata, "version", lambda name: "0.0.1")
    assert environment.installed() == before == environment.current()["libraries"]


def test_a_missing_library_is_left_out(monkeypatch):
    def version(name: str) -> str:
        if name == "protobuf":
            raise metadata.PackageNotFoundError(name)
        return "1"
    monkeypatch.setattr(metadata, "version", version)
    got = environment.installed.__wrapped__()
    assert "protobuf" not in got and got["sympy"] == "1" and got[OPENSSL].startswith("OpenSSL")


def test_a_release_runs_for_the_libraries_it_is_made_for_and_those_it_replaces(here, monkeypatch):
    old = {**{k: v for k, v in LIBRARIES.items() if k != "cffi"}, "cryptography": "42.0.0"}  # and it had one fewer
    named = {**pinned(), "libraries": old}
    with pytest.raises(EnvironmentMismatch, match="made for cffi '.*', not None; .*made for cryptography '.*', not '42.0.0'"):
        check(named)
    monkeypatch.setattr(environment, "REPLACES", [{"sympy": "1"}, old])
    check(named)  # a correction: the network named the old ones, and its validators can change one at a time
    here(cryptography="42.0.0")
    with pytest.raises(EnvironmentMismatch, match="cryptography: '42.0.0', not"):  # but this release has only its own
        check(named)
    here()
    other = {**named, "python": "9.9"}
    with pytest.raises(EnvironmentMismatch, match="python: '.*', not '9.9'"):
        check(other)


def test_only_the_libraries_voted_on_are_ready(here, monkeypatch):
    monkeypatch.setattr(versions, "KNOWN", {1: (), 2: ()})
    version = {"number": 2, "source_hash": versions.RUNNING, "environment": pinned()}

    def ready(**changed) -> dict:
        return build_ready(NET, operator_id="op", operator_key=KeyPair.from_seed(b"1" * 32), change_id="rc-1", number=1,
                           version={**version, **changed})
    assert ready()["body"]["ready"] is True
    shell = {**pinned(), "pythonhashseed": ""}
    monkeypatch.setattr(environment, "current", lambda: shell)
    ready()  # an operator's shell: the validator's own process checks its hash seed
    with pytest.raises(EnvironmentMismatch, match="pythonhashseed: '', not '0'"):
        check(pinned())
    here(cryptography="42.0.0")
    with pytest.raises(ValueError, match="another environment: cryptography: '42.0.0', not"):
        ready()
    for name in LIBRARIES:
        here(**{name: None})
        with pytest.raises(ValueError, match=f"another environment: {re.escape(name)} isn't installed"):
            ready()
    here()
    old = {**LIBRARIES, "cryptography": "42.0.0"}
    monkeypatch.setattr(environment, "REPLACES", [old])
    with pytest.raises(ValueError, match="another environment: this release is made for cryptography"):
        ready(environment={**pinned(), "libraries": old})


# -- a checker that differs (§15) ----------------------------------------------------------------------------------------------------

@pytest.fixture
def packages(monkeypatch):
    """Make the installed packages these ones (None: not installed)."""
    real = metadata.version

    def set_to(**changed: str | None) -> None:
        def version(name: str) -> str:
            if name in changed and changed[name] is None:
                raise metadata.PackageNotFoundError(name)
            return changed.get(name) or real(name)
        monkeypatch.setattr(metadata, "version", version)
    return set_to


def attest() -> dict:
    return build_attestation(NET, workflow_id="wf-1", checker_id="ck", checker_key=KeyPair.from_seed(b"2" * 32), outcomes={})


def test_a_checker_with_another_version_of_anything_signs_nothing(here, packages):
    assert attest()["signature"]
    for name, version in CHECKERS.items():
        for other in ("0.0.1", "999.0"):  # a newer one can judge otherwise too
            packages(**{name: other})
            with pytest.raises(EnvironmentMismatch, match=f"checker needs exactly .*{name}: '{other}', not '{re.escape(version)}'"):
                attest()
        packages(**{name: None})
        with pytest.raises(EnvironmentMismatch, match=f"{name} isn't installed"):
            attest()
    packages()
    for name in LIBRARIES:  # sympy decides the formulas that are left to checkers
        here(**{name: "0.0.1"})
        with pytest.raises(EnvironmentMismatch, match=f"{re.escape(name)}: '0.0.1', not"):
            attest()
        here(**{name: None})
        if name == "protobuf":  # it only carries CometBFT's messages
            assert attest()["signature"]
            continue
        with pytest.raises(EnvironmentMismatch, match=f"{re.escape(name)} isn't installed"):
            attest()


def test_a_validator_does_not_look_at_what_checkers_use(here, packages):
    packages(pytest="0.0.1", pluggy=None)
    check(pinned())
    assert not set(pinned()["libraries"]) & set(CHECKERS)


def test_a_federation_whose_checkers_differ_does_not_start(packages, tmp_path):
    packages(pytest="8.0.0")
    with pytest.raises(EnvironmentMismatch, match="pytest: '8.0.0', not"):
        build_federation(load_config(ROOT / "configs" / "genesis-mock.toml"), [], state_dir=tmp_path / "state")
    assert not (tmp_path / "state").exists()  # nothing was registered, and nothing started


# -- what a genesis or a proposal may name -------------------------------------------------------------------------------------------

def test_the_form_of_an_environment():
    good = pinned()
    assert is_environment(good)
    assert is_environment({**good, "libraries": {**LIBRARIES, "numpy": "2.0"}})  # a later release can need more, or fewer
    assert is_environment({**good, "libraries": {"sympy": "1"}})
    assert is_environment({**good, "libraries": {f"l{i}": "1" for i in range(64)}})
    for bad in (None, {}, {**good, "more": "1"}, {k: v for k, v in good.items() if k != "libraries"}, {**good, "python": 3},
                {**good, "python": ""}, {**good, "pythonhashseed": "1"}, {**good, "libraries": {}}, {**good, "libraries": ["sympy"]},
                {**good, "libraries": {f"l{i}": "1" for i in range(65)}}, {**good, "libraries": {"sympy": 1}},
                {**good, "libraries": {"sympy": ""}}, {**good, "libraries": {"": "1"}}, {**good, "libraries": {"sympy": "1" * 65}},
                {**good, "libraries": {"s" * 65: "1"}},
                {"mpmath": "1.3.0", "python": "3.13", "pythonhashseed": "0", "sympy": "1.14.0"}):  # as it was before §14
        assert not is_environment(bad), bad
        with pytest.raises(EnvironmentMismatch, match="must name the environment"):
            check(bad)
        assert not versions.is_version({"number": 2, "source_hash": hash_value("x"), "environment": bad})

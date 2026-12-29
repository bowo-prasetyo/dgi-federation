"""The environment the state machine's results depend on (ADR 0007 §11.5 item 3, ADR 0016 §14).

Every validator must judge a block alike, and libraries take part in that: they check signatures, schemas, beacon rounds
and formulas. So the genesis, and each new version of the software, names the environment it needs: the Python version,
``PYTHONHASHSEED=0`` and the exact version of each library. A validator whose process differs refuses to start
(:func:`check`).

``libraries.json`` is what this release is made for. It is part of the source, so the source's hash covers it. ``openssl``
isn't a package: it is the OpenSSL that ``cryptography`` was built with. **To change a library:** change it there and in
``pyproject.toml``. If the results stay the same, add the libraries before the change to ``replaces``: then a network that
names those runs this release too, and its validators can change to it one at a time.

``checkers`` in the same file is another list: what a checker runs a solution's tests with (ADR 0016 §15). No block depends on
it, since no validator runs those tests, so the environment doesn't name it and a validator doesn't look at it. A checker needs
both lists (:func:`check_checker`).
"""

from __future__ import annotations

import json
import os
import sys
from functools import cache
from importlib import metadata
from pathlib import Path
from typing import Any

KEYS = ("libraries", "python", "pythonhashseed")
HASH_SEED = "0"
OPENSSL = "openssl"
# Only carries CometBFT's messages, so a checker can do without it. A validator can't.
NOT_FOR_CHECKERS = ("protobuf",)
MAX_LIBRARIES = 64
_FILE = json.loads((Path(__file__).parent / "libraries.json").read_text(encoding="utf-8"))
LIBRARIES: dict[str, str] = _FILE["libraries"]
REPLACES: list[dict[str, str]] = _FILE["replaces"]
CHECKERS: dict[str, str] = _FILE["checkers"]


class EnvironmentMismatch(RuntimeError):
    """The process's environment is not the one the genesis names: the validator must not run."""


@cache
def installed() -> dict[str, str]:
    """The version of each of this release's libraries in this process, read once. One that isn't installed is left out, and
    so is one without its installation record, which may still be there to import: nothing says which version it is."""
    out = {}
    for name in LIBRARIES:
        if name == OPENSSL:
            from cryptography.hazmat.backends.openssl import backend

            out[name] = backend.openssl_version_text()
            continue
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
    return out


def current() -> dict[str, Any]:
    """This process's environment."""
    return {"python": f"{sys.version_info.major}.{sys.version_info.minor}",
            "pythonhashseed": os.environ.get("PYTHONHASHSEED", ""), "libraries": installed()}


def pinned() -> dict[str, Any]:
    """The environment that a new genesis names, or a proposal of this release: the libraries it is made for, this Python
    version, and ``PYTHONHASHSEED=0``."""
    return {**current(), "pythonhashseed": HASH_SEED, "libraries": dict(LIBRARIES)}


def is_environment(value: Any) -> bool:
    """Whether this has the form of an environment. Which libraries it names is up to the release that needs it."""
    def text(v: Any) -> bool:
        return isinstance(v, str) and 0 < len(v) <= 64

    return (isinstance(value, dict) and set(value) == set(KEYS) and text(value["python"]) and value["pythonhashseed"] == HASH_SEED
            and isinstance(value["libraries"], dict) and 0 < len(value["libraries"]) <= MAX_LIBRARIES
            and all(text(k) and text(v) for k, v in value["libraries"].items()))


def describe(env: dict[str, Any]) -> str:
    named = {"python": env["python"], "pythonhashseed": env["pythonhashseed"], **env["libraries"]}
    return ", ".join(f"{k} {named[k]}" for k in sorted(named))


def _differs(wanted: dict[str, str], here: dict[str, str]) -> list[str]:
    return [f"{k}: {here[k]!r}, not {v!r}" if k in here else f"{k} isn't installed, and must be {v!r}"
            for k, v in sorted(wanted.items()) if here.get(k) != v]


def not_as_made_for() -> list[str]:
    """Which libraries of this process aren't those that this release is made for, the missing ones too."""
    return _differs(LIBRARIES, current()["libraries"])


def checker_not_as_made_for() -> list[str]:
    """Why this process can't attest what it checked: a library, or a package that runs the tests, isn't the one that this
    release is made for. The packages are looked up each time: every test run is a new process, which takes what is there."""
    libraries, packages = current()["libraries"], {}
    for name in CHECKERS:
        try:
            packages[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
    needed = {k: v for k, v in LIBRARIES.items() if k in libraries or k not in NOT_FOR_CHECKERS}
    return _differs(needed, libraries) + _differs(CHECKERS, packages)


def check_checker() -> None:
    """Refuse to work as a checker unless this process has exactly what this release checks with."""
    if differ := checker_not_as_made_for():
        raise EnvironmentMismatch("a checker needs exactly the versions its release is made for (ADR 0016 §15): " + "; ".join(differ))


def differences(named: dict[str, Any], *, exactly: bool = False, seed: bool = True) -> list[str]:
    """Why this process can't run in the environment ``named``: another Python version or hash seed, a library that isn't
    the one this release is made for, or a release made for other libraries that doesn't say that it replaces those.
    ``exactly``: replacing them isn't enough. ``seed``: whether the hash seed counts."""
    here = current()
    out = [f"{k}: {here[k]!r}, not {named[k]!r}" for k in ("python", "pythonhashseed")
           if here[k] != named[k] and (seed or k != "pythonhashseed")]
    out += not_as_made_for()
    libraries = named["libraries"]
    if libraries != LIBRARIES and (exactly or libraries not in REPLACES):
        out += [f"this release is made for {k} {LIBRARIES.get(k)!r}, not {libraries.get(k)!r}"
                for k in sorted({*libraries, *LIBRARIES}) if libraries.get(k) != LIBRARIES.get(k)]
    return out


def check(named: Any) -> None:
    """Refuse to run unless this process can run in the environment ``named``."""
    if not is_environment(named):
        raise EnvironmentMismatch("the genesis must name the environment: python, pythonhashseed "
                                  f"({HASH_SEED!r}) and libraries, the exact version of each (ADR 0016 §14), not {named!r}")
    if differ := differences(named):
        raise EnvironmentMismatch("this process's environment is not the one the genesis names (ADR 0007 §11.5 "
                                  "item 3): " + "; ".join(differ))

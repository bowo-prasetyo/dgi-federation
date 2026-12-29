"""The environment the state machine's results depend on (ADR 0007 §11.5 item 3, ADR 0016 §14).

Every validator must judge a block alike, and libraries take part in that: they check signatures, schemas, beacon rounds
and formulas. So the genesis, and each new version of the software, names the environment it needs: the Python version,
``PYTHONHASHSEED=0`` and the exact version of each library. A validator whose process differs refuses to start
(:func:`check`).

``libraries.json`` is what this release is made for. It is part of the source, so the source's hash covers it. ``openssl``
isn't a package: it is the OpenSSL that ``cryptography`` was built with. **To change a library:** change it there and in
``pyproject.toml``. If the results stay the same, add the libraries before the change to ``replaces``: then a network that
names those runs this release too, and its validators can change to it one at a time.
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
MAX_LIBRARIES = 64
_FILE = json.loads((Path(__file__).parent / "libraries.json").read_text(encoding="utf-8"))
LIBRARIES: dict[str, str] = _FILE["libraries"]
REPLACES: list[dict[str, str]] = _FILE["replaces"]


class EnvironmentMismatch(RuntimeError):
    """The process's environment is not the one the genesis names: the validator must not run."""


@cache
def installed() -> dict[str, str]:
    """The version of each of this release's libraries in this process, read once. One that isn't installed is left out:
    what needs it can't run at all (only ``protobuf`` is optional, for a process that isn't a validator)."""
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


def not_as_made_for() -> list[str]:
    """Which libraries of this process aren't those that this release is made for."""
    here = current()["libraries"]
    return [f"{k}: {here[k]!r}, not {v!r}" for k, v in sorted(LIBRARIES.items()) if k in here and here[k] != v]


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

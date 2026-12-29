"""The environment the state machine's results depend on (ADR 0007 §11.5 item 3).

The bounded comparison runs inside consensus, so every validator must run it in the same
environment: the Python version, the versions of sympy and mpmath, and ``PYTHONHASHSEED=0``. They
are part of the application's version (§5.4): the genesis names them, and a validator whose
process differs in any of them refuses to start (:func:`check`).
"""

from __future__ import annotations

import os
import sys
from typing import Any

KEYS = ("mpmath", "python", "pythonhashseed", "sympy")
HASH_SEED = "0"


class EnvironmentMismatch(RuntimeError):
    """The process's environment is not the one the genesis names: the validator must not run."""


def current() -> dict[str, str]:
    """This process's environment, as the genesis names one."""
    import mpmath
    import sympy
    return {"mpmath": mpmath.__version__, "python": f"{sys.version_info.major}.{sys.version_info.minor}",
            "pythonhashseed": os.environ.get("PYTHONHASHSEED", ""), "sympy": sympy.__version__}


def pinned() -> dict[str, str]:
    """The environment a new genesis names: this one's versions, and ``PYTHONHASHSEED=0``."""
    return {**current(), "pythonhashseed": HASH_SEED}


def differences(named: dict[str, str]) -> list[str]:
    """What of this process's environment isn't as ``named``."""
    here = current()
    return [f"{k}: {here[k]!r}, not {named[k]!r}" for k in KEYS if here[k] != named[k]]


def check(named: Any) -> None:
    """Refuse to run unless this process's environment is exactly ``named``."""
    if not isinstance(named, dict) or set(named) != set(KEYS):
        raise EnvironmentMismatch(f"the genesis must name the environment ({', '.join(KEYS)}; ADR 0007 §11.5 "
                                  f"item 3), not {named!r}")
    if named["pythonhashseed"] != HASH_SEED:
        raise EnvironmentMismatch(f"the genesis names PYTHONHASHSEED={named['pythonhashseed']!r}; it must be "
                                  f"{HASH_SEED!r}")
    if differ := differences(named):
        raise EnvironmentMismatch("this process's environment is not the one the genesis names (ADR 0007 §11.5 "
                                  "item 3): " + "; ".join(differ))

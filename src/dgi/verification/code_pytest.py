"""Software verification adapter: run a candidate solution against tests (spec §4.5).

WARNING: this runs model-produced code in a subprocess with resource limits,
a temporary working directory, an isolated interpreter (``-I``) and a minimal
environment. That is containment against accidents, **not a security sandbox**:
the code can still reach the filesystem and network. Running it is therefore
opt-in (``allow_code_execution``). Use a real sandbox (container, gVisor,
Firecracker) before pointing this at untrusted models or the public network.

Results are cached per process, keyed on everything that determines them: the
solution, the tests, the module name, the label and the resource limits.
Starting a fresh interpreter for each check is by far the slowest step, and the
same answer is often checked several times (repeated samples, baselines and
the federation checking the same text, scoring). A solution whose behaviour
depends on time or randomness is judged once per process; such code would give
an unreliable verdict either way.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from collections import OrderedDict
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from .base import CheckResult

TIMEOUT_SECONDS = 30
MEMORY_LIMIT_BYTES = 1024 * 1024 * 1024
CPU_LIMIT_SECONDS = 20


def _limits(memory_limit: int, cpu_limit: int) -> None:  # pragma: no cover - runs in the child process
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (memory_limit, memory_limit))
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_limit, cpu_limit))
    except (ImportError, ValueError, OSError):
        pass


CACHE_SIZE = 4096


@dataclass
class CacheStats:
    hits: int = 0
    misses: int = 0
    size: int = 0


_cache: OrderedDict[tuple, CheckResult] = OrderedDict()
_stats = CacheStats()


def run_tests(solution: str, tests: str, *, module_name: str = "solution", label: str = "visible") -> CheckResult:
    """Run ``tests`` against ``solution``; identical requests are answered from the cache.

    ``error`` results (pytest could not run properly) are never cached, since
    they may be transient. ``passed`` and ``failed``, including timeouts, are.
    """
    key = (solution, tests, module_name, label, TIMEOUT_SECONDS, MEMORY_LIMIT_BYTES, CPU_LIMIT_SECONDS)
    if key in _cache:
        _cache.move_to_end(key)
        _stats.hits += 1
        return _cache[key]
    _stats.misses += 1
    result = _execute(*key)
    if result.outcome != "error":
        _cache[key] = result
        if len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)
    _stats.size = len(_cache)
    return result


def cache_stats() -> CacheStats:
    return CacheStats(_stats.hits, _stats.misses, len(_cache))


def clear_cache() -> None:
    _cache.clear()
    _stats.hits = _stats.misses = _stats.size = 0


def _execute(solution: str, tests: str, module_name: str, label: str,
             timeout: int, memory_limit: int, cpu_limit: int) -> CheckResult:
    method = f"pytest:{label}-tests"
    with tempfile.TemporaryDirectory(prefix="dgi-verify-") as tmp:
        root = Path(tmp)
        (root / f"{module_name}.py").write_text(solution, encoding="utf-8")
        (root / f"test_{label}.py").write_text(tests, encoding="utf-8")
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONDONTWRITEBYTECODE": "1", "HOME": tmp}
        cmd = [sys.executable, "-I", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--rootdir", tmp, tmp]
        try:
            proc = subprocess.run(
                cmd, cwd=tmp, env=env, capture_output=True, text=True, timeout=timeout,
                preexec_fn=partial(_limits, memory_limit, cpu_limit) if os.name == "posix" else None,
            )
        except subprocess.TimeoutExpired:
            return CheckResult("failed", method, f"timed out after {timeout}s")
        summary = _summary(proc.stdout + proc.stderr)
        if proc.returncode == 0:
            return CheckResult("passed", method, summary)
        if proc.returncode in (1, 2):  # tests failed / collection error (e.g. syntax error in solution)
            return CheckResult("failed", method, summary)
        return CheckResult("error", method, f"pytest exited with {proc.returncode}: {summary}")


_DURATION = re.compile(r"\s+in\s+[0-9.]+s(\s+\([0-9:]+\))?")


def _summary(output: str) -> str:
    """Pytest's final summary line without the wall-clock duration.

    The detail goes into a signed synthesis record, so it must not depend on
    how fast the machine is: ``"1 passed in 0.01s"`` becomes ``"1 passed"``.
    """
    lines = output.strip().splitlines()
    return _DURATION.sub("", lines[-1]).strip("= ").strip() if lines else ""

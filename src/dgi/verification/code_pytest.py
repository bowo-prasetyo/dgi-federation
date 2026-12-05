"""Software verification adapter: run a candidate solution against tests (spec §4.5).

WARNING: this runs model-produced code in a subprocess with resource limits,
a temporary working directory, an isolated interpreter (``-I``) and a minimal
environment. That is containment against accidents, **not a security sandbox**:
the code can still reach the filesystem and network. Running it is therefore
opt-in (``allow_code_execution``). Use a real sandbox (container, gVisor,
Firecracker) before pointing this at untrusted models or the public network.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from .base import CheckResult

TIMEOUT_SECONDS = 30
MEMORY_LIMIT_BYTES = 1024 * 1024 * 1024
CPU_LIMIT_SECONDS = 20


def _limits() -> None:  # pragma: no cover - runs in the child process
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT_BYTES, MEMORY_LIMIT_BYTES))
        resource.setrlimit(resource.RLIMIT_CPU, (CPU_LIMIT_SECONDS, CPU_LIMIT_SECONDS))
    except (ImportError, ValueError, OSError):
        pass


def run_tests(solution: str, tests: str, *, module_name: str = "solution", label: str = "visible") -> CheckResult:
    method = f"pytest:{label}-tests"
    with tempfile.TemporaryDirectory(prefix="dgi-verify-") as tmp:
        root = Path(tmp)
        (root / f"{module_name}.py").write_text(solution, encoding="utf-8")
        (root / f"test_{label}.py").write_text(tests, encoding="utf-8")
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONDONTWRITEBYTECODE": "1", "HOME": tmp}
        cmd = [sys.executable, "-I", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--rootdir", tmp, tmp]
        try:
            proc = subprocess.run(
                cmd, cwd=tmp, env=env, capture_output=True, text=True, timeout=TIMEOUT_SECONDS,
                preexec_fn=_limits if os.name == "posix" else None,
            )
        except subprocess.TimeoutExpired:
            return CheckResult("failed", method, f"timed out after {TIMEOUT_SECONDS}s")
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

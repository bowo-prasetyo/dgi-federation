"""Software verification adapter: run a candidate solution against tests (spec §4.5).

Model-written code runs in a fresh interpreter (``-I``), in a temporary working
directory, with CPU, memory and time limits and a minimal environment. Running
it at all is opt-in (``allow_code_execution``).

By default it also runs inside a **bubblewrap** sandbox (``code_sandbox =
"bubblewrap"``): no network, the system and the Python installation mounted
read-only, a private ``/tmp``, its own process, IPC and host-name namespaces,
and the working directory as the only writable place. The sandbox dies with
the checker. This stops the code from reading the operator's files, reaching
the network or changing anything outside its working directory.

What it does not stop: the code shares the host kernel, so a kernel exploit
escapes it; no seccomp filter narrows the system calls; and there is no limit
on the number of processes, so a fork bomb can load the machine until the time
limit kills the whole sandbox. ``code_sandbox = "none"`` runs the code with
the limits only, which is containment against accidents, not a sandbox.

Nothing outside the check decides it: pytest loads no plugin that happens to be installed
(``PYTEST_DISABLE_PLUGIN_AUTOLOAD``), and an empty ``pytest.ini`` beside the tests keeps it from
using one in a directory above, such as ``/tmp``. Either could turn a failure into a pass. A checker
attests only with the exact pytest of its release (ADR 0016 §15).

The setting is process-wide, like the limits: :func:`use_sandbox` sets it,
and ``load_config`` calls it for a config that turns code execution on.

Results are cached per process, keyed on everything that determines them: the
solution, the tests, the module name, the label, the resource limits and the
sandbox. Starting a fresh interpreter for each check is by far the slowest
step, and the same answer is often checked several times (repeated samples,
baselines and the federation checking the same text, scoring). A solution
whose behaviour depends on time or randomness is judged once per process; such
code would give an unreliable verdict either way.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from collections import OrderedDict
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from .base import CheckResult

TIMEOUT_SECONDS = 30
MEMORY_LIMIT_BYTES = 1024 * 1024 * 1024
CPU_LIMIT_SECONDS = 20

SANDBOXES = ("bubblewrap", "none")
ISOLATION = {
    "bubblewrap": "bubblewrap sandbox: no network, read-only system, private /tmp, own process namespace; "
                  "shares the host kernel, no seccomp filter, no process-count limit",
    "none": "subprocess with rlimits (not a security sandbox)",
}
# Pytest's own switch: load no installed third-party plugin. Set in both sandboxes: bubblewrap clears the environment.
NO_PLUGINS = ("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
_sandbox = "bubblewrap"
_probe: tuple[bool, str] | None = None


class SandboxUnavailable(RuntimeError):
    """The configured sandbox cannot run on this machine."""


def sandbox() -> str:
    """The sandbox model-written code runs in, for this process."""
    return _sandbox


def use_sandbox(name: str) -> None:
    """Run model-written code in sandbox ``name`` from now on, in this process.

    ``"bubblewrap"`` is checked first, and refused with the reason when it
    cannot run here, so a run fails before it starts rather than on its first
    code task.
    """
    global _sandbox
    if name not in SANDBOXES:
        raise ValueError(f"code_sandbox must be one of {', '.join(SANDBOXES)}; got {name!r}")
    if name == "bubblewrap":
        ok, reason = sandbox_status()
        if not ok:
            raise SandboxUnavailable(
                f"the bubblewrap sandbox cannot run here: {reason}. Install it (for example "
                "`apt-get install -y bubblewrap`) and check with `dgi check-sandbox`, or set "
                '[verification] code_sandbox = "none" to run model-written code without a sandbox.')
    _sandbox = name


def sandbox_status() -> tuple[bool, str]:
    """Whether bubblewrap can run Python here, and why not; probed once per process."""
    global _probe
    if _probe is None:
        _probe = _check_bubblewrap()
    return _probe


def _check_bubblewrap() -> tuple[bool, str]:
    if shutil.which("bwrap") is None:
        return False, "the bwrap command is not installed"
    with tempfile.TemporaryDirectory(prefix="dgi-sandbox-check-") as tmp:
        cmd = _bubblewrap(tmp, [sys.executable, "-I", "-c", "import pytest"])
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT_SECONDS, check=False)
        except (OSError, subprocess.TimeoutExpired) as e:
            return False, str(e)
    if proc.returncode != 0:
        lines = (proc.stderr or proc.stdout).strip().splitlines()
        return False, lines[-1] if lines else f"bwrap exited with {proc.returncode}"
    return True, "ok"


def _python_paths() -> list[str]:
    """Directories the interpreter and its installed packages live in, outside /usr."""
    paths = {sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix,
             os.path.dirname(os.path.realpath(sys.executable))}
    for key in ("stdlib", "platstdlib", "purelib", "platlib"):
        paths.add(sysconfig.get_paths()[key])
    real = sorted({os.path.realpath(x) for x in paths if x and os.path.isdir(x)})
    out: list[str] = []
    for x in real:
        if x == "/usr" or x.startswith("/usr/") or any(x.startswith(o + "/") for o in out):
            continue
        out.append(x)
    return out


def _bubblewrap(work: str, inner: list[str]) -> list[str]:
    """``inner`` run in a bubblewrap sandbox whose only writable directory is ``work``, seen as /work."""
    cmd = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
           "--ro-bind", "/usr", "/usr", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]
    for path in ("/bin", "/sbin", "/lib", "/lib32", "/lib64"):
        if os.path.islink(path):
            cmd += ["--symlink", os.readlink(path), path]
        elif os.path.isdir(path):
            cmd += ["--ro-bind", path, path]
    for path in ("/etc/alternatives", "/etc/ld.so.cache", "/etc/ld.so.conf", "/etc/ld.so.conf.d"):
        cmd += ["--ro-bind-try", path, path]
    for path in _python_paths():
        cmd += ["--ro-bind", path, path]
    cmd += ["--bind", work, "/work", "--chdir", "/work",
            "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "HOME", "/work",
            "--setenv", "PYTHONDONTWRITEBYTECODE", "1", "--setenv", *NO_PLUGINS]
    return cmd + inner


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
    if not (isinstance(module_name, str) and module_name.isascii() and module_name.isidentifier()):  # a stranger's, and part of a path
        return CheckResult("error", f"pytest:{label}-tests", "the module's name isn't a name")
    key = (solution, tests, module_name, label, TIMEOUT_SECONDS, MEMORY_LIMIT_BYTES, CPU_LIMIT_SECONDS, _sandbox)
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
             timeout: int, memory_limit: int, cpu_limit: int, sandbox_name: str) -> CheckResult:
    method = f"pytest:{label}-tests"
    if sandbox_name == "bubblewrap":
        ok, reason = sandbox_status()
        if not ok:
            return CheckResult("error", method, f"bubblewrap sandbox unavailable: {reason}")
    with tempfile.TemporaryDirectory(prefix="dgi-verify-") as tmp:
        root = Path(tmp)
        (root / f"{module_name}.py").write_text(solution, encoding="utf-8")
        (root / f"test_{label}.py").write_text(tests, encoding="utf-8")
        (root / "pytest.ini").write_text("", encoding="utf-8")  # the nearest one wins: none from a directory above
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONDONTWRITEBYTECODE": "1", "HOME": tmp,
               NO_PLUGINS[0]: NO_PLUGINS[1]}
        if sandbox_name == "bubblewrap":
            cmd = _bubblewrap(tmp, [sys.executable, "-I", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                                    "--rootdir", "/work", "/work"])
        else:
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

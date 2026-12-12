"""The sandbox model-written code runs in (code_pytest, [verification] code_sandbox)."""

import os
from pathlib import Path

import pytest

from dgi.config import load_config, verification_policy
from dgi.verification import code_pytest

ROOT = Path(__file__).resolve().parent.parent
GENESIS = ROOT / "configs" / "genesis-mock.toml"

# CI sets DGI_REQUIRE_SANDBOX so that these tests fail there instead of being skipped.
needs_bubblewrap = pytest.mark.skipif(not code_pytest.sandbox_status()[0] and not os.environ.get("DGI_REQUIRE_SANDBOX"),
                                      reason=f"bubblewrap cannot run here: {code_pytest.sandbox_status()[1]}")


@pytest.fixture(autouse=True)
def _restore_sandbox():
    before, probe = code_pytest._sandbox, code_pytest._probe
    yield
    code_pytest._sandbox, code_pytest._probe = before, probe
    code_pytest.clear_cache()


def _config(tmp_path, sandbox_line: str) -> Path:
    path = tmp_path / "cfg.toml"
    path.write_text(GENESIS.read_text().replace("allow_code_execution = true",
                                                f"allow_code_execution = true\n{sandbox_line}"))
    return path


@needs_bubblewrap
def test_code_cannot_reach_the_network_or_the_checker_files():
    tests = f'''import os, socket
from solution import add

def test_add():
    assert add(1, 2) == 3

def test_no_network():
    try:
        socket.create_connection(("1.1.1.1", 53), timeout=3)
    except OSError:
        return
    raise AssertionError("network reachable")

def test_repository_hidden():
    assert not os.path.exists({str(ROOT)!r})
'''
    code_pytest.use_sandbox("bubblewrap")
    result = code_pytest.run_tests("def add(a, b):\n    return a + b\n", tests)
    assert (result.outcome, result.detail) == ("passed", "3 passed")


@needs_bubblewrap
def test_code_cannot_write_outside_its_working_directory(tmp_path):
    target = tmp_path / "written-by-model-code"
    solution = f"""try:
    open({str(target)!r}, "w").write("x")
except OSError:
    pass
def ok():
    return True
"""
    code_pytest.use_sandbox("bubblewrap")
    result = code_pytest.run_tests(solution, "from solution import ok\ndef test_ok():\n    assert ok()\n")
    assert result.outcome == "passed"
    assert not target.exists()


@needs_bubblewrap
def test_a_wrong_solution_still_fails_inside_the_sandbox():
    code_pytest.use_sandbox("bubblewrap")
    result = code_pytest.run_tests("def add(a, b):\n    return a - b\n",
                                   "from solution import add\ndef test_add():\n    assert add(1, 2) == 3\n")
    assert result.outcome == "failed"


def test_an_unavailable_sandbox_is_refused_at_config_load(tmp_path):
    code_pytest._probe = (False, "the bwrap command is not installed")
    with pytest.raises(code_pytest.SandboxUnavailable, match='code_sandbox = "none"'):
        load_config(_config(tmp_path, ""))  # bubblewrap is the default


def test_an_unavailable_sandbox_gives_an_error_not_a_verdict():
    code_pytest._probe = (False, "the bwrap command is not installed")
    code_pytest._sandbox = "bubblewrap"
    result = code_pytest.run_tests("def f():\n    return 1\n", "from solution import f\ndef test_f():\n    assert f()\n")
    assert result.outcome == "error" and "unavailable" in result.detail
    assert code_pytest.cache_stats().size == 0  # an error is never cached


def test_none_is_accepted_and_recorded_in_the_policy(tmp_path):
    code_pytest._probe = (False, "the bwrap command is not installed")
    cfg = load_config(_config(tmp_path, 'code_sandbox = "none"'))
    assert cfg.code_sandbox == "none" and code_pytest.sandbox() == "none"
    assert verification_policy(cfg)["code_isolation"] == code_pytest.ISOLATION["none"]


def test_an_unknown_sandbox_is_refused(tmp_path):
    with pytest.raises(ValueError, match="code_sandbox must be one of"):
        load_config(_config(tmp_path, 'code_sandbox = "docker"'))


def test_the_sandbox_is_part_of_the_cache_key():
    code_pytest._probe = (False, "the bwrap command is not installed")
    code_pytest._sandbox = "none"
    tests = "from solution import f\ndef test_f():\n    assert f()\n"
    assert code_pytest.run_tests("def f():\n    return 1\n", tests).outcome == "passed"
    code_pytest._sandbox = "bubblewrap"
    assert code_pytest.run_tests("def f():\n    return 1\n", tests).outcome == "error"  # not served from the cache

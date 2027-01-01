"""A requester that is started again, checks of what strangers wrote, and the blocks in a file (ADR 0020 §13)."""

from __future__ import annotations

import io
import json
import resource
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from dgi import asking
from dgi.asking import Checker, checked_apart, reason_of
from dgi.config import _key, build_federation, load_config
from dgi.keys import KeyPair
from dgi.tasks import load_tasks
from dgi.verification.code_pytest import run_tests
from dgi.workflow import NotChecked

ROOT = Path(__file__).resolve().parent.parent
TASKS = {t.task_id: t for t in load_tasks(ROOT / "benchmarks" / "phase1-smoke.jsonl")}


class Killed(BaseException):
    """The end of the process, at any point."""


def federation(acceptance: str = "default", **kw):
    c = load_config(ROOT / "configs" / "pool-mock.toml")
    return build_federation(replace(c, selection=replace(c.selection, acceptance=acceptance)), list(TASKS.values()), **kw)


STEPS = ("register_workflow", "append_beacon", "record_role_assignment", "record_checkpoint", "publish_answer", "reveal_checks",
         "attest_checks", "assign_corroboration", "submit_synthesis")


@pytest.mark.parametrize("acceptance, task", [("default", "math-001"), ("default", "general-001"), ("high_stakes", "general-002")])
def test_a_requester_that_ends_anywhere_goes_on_where_it_was(acceptance, task, monkeypatch):
    """Ended after each of its operations in turn, and started again each time: one workflow, nothing is done twice, and the same
    comes of it as if nothing had happened."""
    fed, done = federation(acceptance), []
    registry, wid = fed.registry, fed.workflow._workflow_id(TASKS[task])

    def then_killed(name: str, real):
        def run(*a, **kw):
            real(*a, **kw)
            done.append(name)
            raise Killed
        return run
    for name in STEPS:
        monkeypatch.setattr(registry, name, then_killed(name, getattr(registry, name)))
    while not registry.any_workflow(wid).syntheses if "register_workflow" in done else True:
        with pytest.raises(Killed):
            fed.workflow.run(TASKS[task], wid)
        assert len(done) < 30
    usual = federation(acceptance).workflow.run(TASKS[task])
    count = {name: done.count(name) for name in STEPS}
    assert len(registry.state.workflows) + len(registry.machine.archive) == 1
    assert {n for n, c in count.items() if c > 1} <= {"append_beacon", "record_checkpoint", "publish_answer", "attest_checks"}, count
    assert count["publish_answer"] == (2 if task == "math-001" else 0) and count["assign_corroboration"] == (acceptance == "high_stakes"), count
    assert count["record_checkpoint"] == usual.model_calls and count["attest_checks"] == (2 if task == "math-001" else 0)
    record = registry.any_workflow(wid).syntheses[-1]["record"]
    assert {k: record[k] for k in ("status", "accepted_from", "accepted_answer")} == {k: usual.record[k] for k in ("status", "accepted_from", "accepted_answer")}


def asked(task: str = "math-001", patience: int = 3):
    """A federation whose checks are others' to attest, and a workflow that has come so far."""
    fed = federation(clock=True)
    fed.workflow.others_check = True
    fed.workflow.selection = replace(fed.workflow.selection, deadline=patience)
    fed.registry.orderer.follow = lambda: None
    wid = fed.workflow._workflow_id(TASKS[task])
    try:
        return fed, wid, fed.workflow.run(TASKS[task], wid)
    except NotChecked as e:
        return fed, wid, e


def checkers(fed, **changes) -> list[Checker]:
    config = replace(load_config(ROOT / "configs" / "pool-mock.toml"), **changes)
    return [Checker(fed.registry, c, _key(config, None, f"checker-{c}"), config, say=lambda _: None) for c, _ in config.checkers]


def test_others_check_and_the_requester_waits_for_them_and_not_for_ever():
    fed, wid, said = asked()
    assert isinstance(said, NotChecked) and wid in str(said) and fed.registry.workflow(wid).ended_at is None
    one, two = checkers(fed)
    assert one.waiting() == [wid] and one.step() == 1 and one.waiting() == [] and one.step() == 0
    assert checkers(fed)[0].waiting() == [] and checkers(fed)[1].waiting() == [wid]  # also once they were started again
    with pytest.raises(NotChecked):  # one of two isn't enough
        fed.workflow.run(TASKS["math-001"], wid)
    assert two.step() == 1 and two.step() == 0
    assert fed.workflow.run(TASKS["math-001"], wid).status == federation().workflow.run(TASKS["math-001"]).status
    assert checkers(fed)[0].waiting() == []
    # The ledger decides a comparison by itself, and nobody is waited for.
    fed, wid, result = asked("general-001")
    assert result.workflow_id == wid and checkers(fed)[0].step() == 0


def test_nobody_checks_what_was_stopped():
    fed, wid, _ = asked()
    (one, _), wf = checkers(fed), fed.registry.workflow(wid)
    assert one.waiting() == [wid]
    wf.stopped = {"at": 1}
    assert one.waiting() == []


def test_a_checker_says_who_it_is_and_leaves_code_to_those_who_run_it():
    fed, wid, _ = asked("code-001")
    config = load_config(ROOT / "configs" / "pool-mock.toml")
    key = _key(config, None, "checker-checker-1")
    for who, k, c, why in (("nobody", key, config, "isn't registered"), ("checker-1", KeyPair.from_seed(b"x" * 32), config, "another key"),
                           ("checker-1", key, replace(config, allow_code_execution=False), "another environment")):
        with pytest.raises(ValueError, match=why):
            Checker(fed.registry, who, k, c)
    one, two = checkers(fed)
    one.allow_code = False
    assert one.step() == 0 and wid in one.seen and not fed.registry.workflow(wid).checks["attestations"]
    assert two.step() == 1


# -- what strangers wrote --------------------------------------------------------------------------------------------------------

def test_a_check_gives_apart_what_it_gives_here():
    for task in ("math-001", "math-005", "math-008"):
        t = TASKS[task]
        for answer in (t.mock["correct"], *t.mock["distractors"], None, 7):
            assert checked_apart(t.verifier, answer, False) == json.loads(json.dumps(asking.check_result_dict(asking.check(t, answer, allow_code_execution=False))))
    assert checked_apart(TASKS["code-001"].verifier, "x", False)["outcome"] == "skipped"


def test_a_check_that_would_take_the_machine_ends(monkeypatch):
    monkeypatch.setattr(asking, "CHECK_SECONDS", 3)
    began = time.monotonic()
    found = checked_apart({"type": "sympy_equivalent", "expression": "9**9**9", "variables": ["x"]}, "9**9**9 + 1", False)
    assert found == {"outcome": "error", "method": "sympy_equivalent", "detail": "the check took too much time or memory", "complete": False}
    assert time.monotonic() - began < 30
    # Its memory is limited before it reads what it is to check.
    took = []
    monkeypatch.setattr("resource.setrlimit", lambda *a: took.append(a))
    monkeypatch.setattr("sys.stdin", io.StringIO("no JSON"))
    with pytest.raises(ValueError):
        asking._check_here()
    assert took == [(resource.RLIMIT_AS, (asking.CHECK_BYTES, asking.CHECK_BYTES))]


def test_a_check_does_not_get_what_the_checker_was_started_with(monkeypatch):
    """Such as the file with its password."""
    monkeypatch.setenv("DGI_KEY_PASSWORD_FILE", "/secret")
    monkeypatch.setattr(asking.subprocess, "run", lambda *a, env, **kw: SimpleNamespace(returncode=0, stdout=json.dumps(sorted(env))))
    assert set(checked_apart({"type": "sympy_roots"}, "1", False)) <= {"PATH", "PYTHONPATH", "PYTHONHASHSEED"}


@pytest.mark.parametrize("name", ["../../away", "/tmp/away", "a/b", "a.b", "", "import x", "é", 7, None])
def test_the_tests_of_a_stranger_stay_in_their_directory(name):
    """The task names the module, which becomes a file."""
    found = run_tests("x = 1", "def test_x(): pass", module_name=name)
    assert found.outcome == "error" and "module" in found.detail, found


@pytest.mark.parametrize("wf, why", [
    ({}, None), ({"syntheses": [1], "stopped": {"at": 1}}, None), ({"stopped": {"at": 1}}, "stopped by the validators"),
    ({"checks": {"missed_reveal": 5, "missed_synthesis": None}}, "reveal the checks"), ({"checks": {"missed_synthesis": 0}}, "synthesis was missed"),
    ({"claim": {"outcome": "unproved"}}, "prove its claim"), ({"claim": {"outcome": None}}, None), ({"outcome": "insufficient"}, "too few nodes"),
    ({"outcome": "unassigned"}, "draw never came"), ({"outcome": "assigned"}, None)])
def test_why_a_workflow_has_no_result(wf, why):
    found = reason_of(SimpleNamespace(**{"syntheses": [], "stopped": None, "checks": None, "claim": None, "outcome": None, **wf}))
    assert found is None if why is None else why in found

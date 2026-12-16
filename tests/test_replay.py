"""Record answers once, replay them for many draws (dgi.replay)."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from dgi.config import build_federation, load_config
from dgi.eval import run_eval
from dgi.eval.experiment import experiment_markdown, run_experiment
from dgi.providers import ModelProvider, ProviderError
from dgi.replay import CacheMismatch, ReplayMiss, cache_path, plan_size, record, replay_providers
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def pool_config():
    return load_config(ROOT / "configs" / "pool-mock.toml")


@pytest.fixture(scope="module")
def hard_tasks():
    return load_tasks(ROOT / "benchmarks" / "hard-60.jsonl")


def test_replayed_experiment_equals_the_live_one(pool_config, hard_tasks, tmp_path):
    tasks = hard_tasks[:24]
    stats = record(pool_config, tasks, tmp_path)
    assert sum(stats["live_calls"].values()) == stats["calls_planned"] == plan_size(pool_config, tasks, 3)
    live = run_experiment(pool_config, tasks, seeds=2)
    replayed = run_experiment(pool_config, tasks, seeds=2, providers=replay_providers(pool_config, tmp_path))
    assert replayed["configurations"] == live["configurations"]
    assert replayed["answers_replayed"] and not live["answers_replayed"]
    assert "Answers replayed" in experiment_markdown(replayed)


def test_replayed_eval_equals_the_live_one(pool_config, hard_tasks, tmp_path):
    tasks = hard_tasks[:15]
    record(pool_config, tasks, tmp_path)
    live = run_eval(build_federation(pool_config, tasks), tasks)
    fed = build_federation(pool_config, tasks, providers=replay_providers(pool_config, tmp_path))
    replayed = run_eval(fed, tasks)
    for key in ("summary", "paired", "rescue", "reviewer_behaviour", "federation_status_counts"):
        assert replayed[key] == live[key], key  # baselines too: node A's three samples were recorded
    assert replayed["answers_replayed"]
    # Provenance tells replayed answers apart from live ones.
    assert fed.nodes["node-a"].spec.model.provenance_id != \
        build_federation(pool_config, tasks).nodes["node-a"].spec.model.provenance_id


def test_recording_resumes_after_a_cut_off_write(pool_config, hard_tasks, tmp_path):
    tasks = hard_tasks[:6]
    first = record(pool_config, tasks, tmp_path)
    path = cache_path(tmp_path, "node-b")
    lines = path.read_text().splitlines()
    path.write_text("\n".join(lines[:5]) + "\n" + lines[5][:20])  # disconnected mid-write
    again = record(pool_config, tasks, tmp_path)
    assert again["live_calls"]["node-b"] == len(lines) - 5  # only the lost calls are made again
    assert sum(v for k, v in again["live_calls"].items() if k != "node-b") == 0
    assert first["calls_planned"] == again["calls_planned"]


def test_a_time_budget_stops_cleanly_and_a_rerun_resumes(pool_config, hard_tasks, tmp_path, monkeypatch):
    import itertools

    import dgi.replay as replay_mod
    tasks = hard_tasks[:6]
    clock = itertools.count()  # each look at the clock is one "second" later
    monkeypatch.setattr(replay_mod.time, "monotonic", lambda: float(next(clock)))
    first = record(pool_config, tasks, tmp_path, stop_after=10)
    assert first["complete"] is False and 0 < first["calls_done"] < first["calls_planned"]
    assert sum(first["live_calls"].values()) == first["calls_done"]
    monkeypatch.undo()
    rest = record(pool_config, tasks, tmp_path)
    assert rest["complete"] is True and rest["calls_done"] == rest["calls_planned"]
    assert sum(rest["live_calls"].values()) == rest["calls_planned"] - first["calls_done"]  # nothing asked twice
    assert rest["from_cache"] == first["calls_done"]


def test_nodes_are_not_asked_for_kinds_they_cannot_handle(pool_config, hard_tasks, tmp_path):
    record(pool_config, hard_tasks, tmp_path)
    code_ids = {t.task_id for t in hard_tasks if t.kind == "code"}
    f_ids = {json.loads(line)["task_id"] for line in cache_path(tmp_path, "node-f").read_text().splitlines()[1:]}
    assert f_ids and code_ids and not (f_ids & code_ids)
    a_ids = {json.loads(line)["task_id"] for line in cache_path(tmp_path, "node-a").read_text().splitlines()[1:]}
    assert code_ids <= a_ids


def test_unrecorded_requests_fail_loudly(pool_config, hard_tasks, tmp_path):
    record(pool_config, hard_tasks[:3], tmp_path)
    providers = replay_providers(pool_config, tmp_path)
    with pytest.raises(ReplayMiss, match="dgi record"):
        providers["node-a"].solve(hard_tasks[10])
    with pytest.raises(ReplayMiss):
        providers["node-a"].review(hard_tasks[0], {"answer": "not what anyone said", "rationale": ""})


def test_a_changed_setup_is_refused(pool_config, hard_tasks, tmp_path):
    record(pool_config, hard_tasks[:3], tmp_path)
    changed = replace(pool_config, nodes=[replace(n, provider={**n.provider, "error_rate": 999})
                                          if n.spec.node_id == "node-c" else n for n in pool_config.nodes])
    with pytest.raises(CacheMismatch, match="node-c"):
        replay_providers(changed, tmp_path)
    with pytest.raises(CacheMismatch, match="different model behaviour"):
        record(changed, hard_tasks[:3], tmp_path)  # never mixed into one cache
    renamed = replace(pool_config, nodes=[replace(n, spec=replace(n.spec, model=replace(n.spec.model, model_id="x")))
                                          if n.spec.node_id == "node-c" else n for n in pool_config.nodes])
    with pytest.raises(CacheMismatch, match="holds answers of"):
        replay_providers(renamed, tmp_path)


class Flaky(ModelProvider):
    """Fails on one task; counts calls."""

    def __init__(self, model_id, bad_task):
        self.model_id, self.bad_task, self.calls = model_id, bad_task, 0

    def solve(self, task, *, sample=0):
        self.calls += 1
        if task.task_id == self.bad_task:
            raise ProviderError("model returned no JSON")
        return {"answer": "x", "rationale": "r"}

    def review(self, task, hypothesis):
        self.calls += 1
        return {"verdict": "accept", "concerns": []}


def test_recorded_failures_replay_as_the_same_failure(pool_config, hard_tasks, tmp_path):
    tasks = hard_tasks[:3]
    live = {n.spec.node_id: Flaky(n.spec.model.model_id, tasks[1].task_id) for n in pool_config.nodes}
    record(pool_config, tasks, tmp_path, providers=live)
    calls = sum(p.calls for p in live.values())
    record(pool_config, tasks, tmp_path, providers=live)
    assert sum(p.calls for p in live.values()) == calls  # failures are recorded too, not retried
    providers = replay_providers(pool_config, tmp_path, check_behaviour=False)
    with pytest.raises(ProviderError, match="no JSON"):
        providers["node-a"].solve(tasks[1])
    assert providers["node-a"].solve(tasks[0])["answer"] == "x"
    # The workflow sees the failure exactly as it would live: the holder replies 'no answer' and its
    # role moves on to the next node of the same draw (ADR 0004).
    fed = build_federation(pool_config, tasks, providers=providers)
    r = fed.workflow.run(tasks[1])
    wf = fed.registry.workflow(r.workflow_id)
    assert r.withdrawals >= 1 and {w["reason"] for w in wf.withdrawals} == {"no_answer"}


# ---------------------------------------------------------------------------
# Warm-up: records carried over from another recording (ADR 0001 §14.7.6)
# ---------------------------------------------------------------------------

def test_a_warm_up_replayed_from_two_recordings_equals_the_live_one(pool_config, hard_tasks, tmp_path):
    warm, measured = hard_tasks[:16], hard_tasks[16:28]
    record(pool_config, warm, tmp_path / "warm")
    record(pool_config, measured, tmp_path / "test")
    providers = replay_providers(pool_config, tmp_path / "test", extra_dirs=(tmp_path / "warm",))
    kw = {"seeds": 2, "configurations": ("A", "D", "F")}
    live = run_experiment(pool_config, measured, warm_tasks=warm, **kw)
    replayed = run_experiment(pool_config, measured, warm_tasks=warm, providers=providers, **kw)
    assert replayed["configurations"] == live["configurations"]
    assert replayed["tasks"] == 12 and replayed["warm_up_tasks"] == 16
    assert "Records carried over" in experiment_markdown(replayed)
    assert "Records carried over" not in experiment_markdown(run_experiment(pool_config, measured, **kw))


def test_a_warm_up_runs_first_and_is_not_measured(pool_config, hard_tasks):
    from dgi.eval.experiment import run_once

    warm, measured = hard_tasks[:10], hard_tasks[10:16]
    cold = run_once(pool_config, measured, label="s1")
    warmed = run_once(pool_config, measured, label="s1", warm_tasks=warm)
    assert [r["task_id"] for r in warmed["rows"]] == [t.task_id for t in measured]
    assert warmed["ledger"]["height"] > cold["ledger"]["height"]  # the warm-up workflows are in the ledger
    assert warmed["measures"]["model_calls"] == sum(r["calls"] for r in warmed["rows"])
    with pytest.raises(ValueError, match="share ids"):
        run_once(pool_config, measured, label="s1", warm_tasks=measured[:1])


def test_a_warm_up_needs_its_answers_recorded(pool_config, hard_tasks, tmp_path):
    warm, measured = hard_tasks[:4], hard_tasks[4:8]
    record(pool_config, measured, tmp_path)
    with pytest.raises(ReplayMiss):
        run_experiment(pool_config, measured, seeds=1, configurations=("A",), warm_tasks=warm,
                       providers=replay_providers(pool_config, tmp_path))


def test_recordings_that_disagree_are_not_merged(pool_config, hard_tasks, tmp_path):
    record(pool_config, hard_tasks[:3], tmp_path / "one")
    record(pool_config, hard_tasks[:3], tmp_path / "two")
    path = cache_path(tmp_path / "two", "node-a")
    lines = path.read_text(encoding="utf-8").splitlines()
    entry = json.loads(lines[1])
    entry["result"] = {"answer": "something else", "rationale": "r"}
    path.write_text("\n".join([lines[0], json.dumps(entry), *lines[2:]]) + "\n", encoding="utf-8")
    with pytest.raises(CacheMismatch, match="different answers"):
        replay_providers(pool_config, tmp_path / "one", extra_dirs=(tmp_path / "two",))
    replay_providers(pool_config, tmp_path / "one", extra_dirs=(tmp_path / "one",))  # the same entries agree
    changed = replace(pool_config, nodes=[replace(n, provider={**n.provider, "error_rate": 999})
                                          if n.spec.node_id == "node-c" else n for n in pool_config.nodes])
    record(changed, hard_tasks[3:5], tmp_path / "other")
    with pytest.raises(CacheMismatch, match="node-c"):
        replay_providers(pool_config, tmp_path / "one", extra_dirs=(tmp_path / "other",))


def test_the_cli_replays_a_warm_up(tmp_path, capsys):
    from dgi.cli import main

    config = str(ROOT / "configs" / "pool-mock.toml")
    warm, test = tmp_path / "warm.jsonl", tmp_path / "test.jsonl"
    lines = [x for x in (ROOT / "benchmarks" / "hard-60.jsonl").read_text(encoding="utf-8").splitlines()
             if x.strip() and not x.startswith("//")]
    for path, part in ((warm, lines[:6]), (test, lines[6:10])):
        path.write_text("\n".join(part) + "\n", encoding="utf-8")
        assert main(["record", "--config", config, "--tasks", str(path), "--cache", str(tmp_path / path.stem)]) == 0
    capsys.readouterr()
    args = ["experiment", "--config", config, "--tasks", str(test), "--seeds", "1", "--configurations", "A,F",
            "--warm-up-tasks", str(warm)]
    assert main(args + ["--warm-up-replay", str(tmp_path / "warm")]) == 2  # no --replay
    assert main(args + ["--replay", str(tmp_path / "test"), "--warm-up-replay", str(tmp_path / "warm")]) == 0
    out = capsys.readouterr().out
    assert "Records carried over" in out and "6 warm-up tasks" in out


def test_a_recording_with_more_nodes_than_the_config_is_refused(pool_config, hard_tasks, tmp_path):
    # A six-model recording replayed with a five-model config must not silently drop the sixth node.
    from dgi.eval.gating import gating_comparison
    from dgi.eval.reviews import review_audit

    record(pool_config, hard_tasks[:3], tmp_path)
    fewer = replace(pool_config, nodes=[n for n in pool_config.nodes if n.spec.node_id != "node-c"])
    with pytest.raises(CacheMismatch, match="holds answers of node-c, which this config does not have"):
        replay_providers(fewer, tmp_path)
    with pytest.raises(CacheMismatch, match="node-c"):
        review_audit(fewer, hard_tasks[:3], tmp_path)
    with pytest.raises(CacheMismatch, match="node-c"):
        gating_comparison(fewer, hard_tasks[:3], tmp_path, resamples=10)
    replay_providers(pool_config, tmp_path)  # the full config still replays


def test_code_tasks_are_recorded_without_running_code_and_checked_later(pool_config, hard_tasks, tmp_path,
                                                                        monkeypatch):
    # Kaggle records (no sandbox there), a sandboxed machine replays and checks (the "Replay a recording" workflow).
    from dgi.verification import code_pytest

    code = [t for t in hard_tasks if t.kind == "code"][:2]
    some = code + [t for t in hard_tasks if t.kind != "code"][:2]
    off = replace(pool_config, allow_code_execution=False)

    record(off, some, tmp_path / "without")
    assert not any(t.task_id in cache_path(tmp_path / "without", "node-a").read_text() for t in code)

    def must_not_run(*args, **kwargs):
        raise AssertionError("recording ran model-written code")
    monkeypatch.setattr(code_pytest, "_execute", must_not_run)
    shown = []
    stats = record(off, some, tmp_path / "with", code_tasks=True, progress=shown.append)
    assert stats["complete"]
    assert stats["calls_planned"] == stats["calls_done"] == plan_size(off, some, 3, code_tasks=True)
    assert shown[-1].startswith(f"[{stats['calls_done']}/{stats['calls_planned']}]")  # the counter ends at its total
    assert all(t.task_id in cache_path(tmp_path / "with", "node-a").read_text() for t in code)
    assert plan_size(off, some, 3, code_tasks=True) > plan_size(off, some, 3)

    monkeypatch.undo()
    code_pytest.clear_cache()
    replay_cfg = replace(pool_config, allow_code_execution=True)
    report = run_eval(build_federation(replay_cfg, some, providers=replay_providers(replay_cfg, tmp_path / "with")),
                      some)
    assert report["skipped_tasks"] == []  # the code tasks are scored, not skipped
    assert code_pytest.cache_stats().misses > 0  # their answers were run, here, in the sandbox

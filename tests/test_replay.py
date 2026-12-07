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
    # The workflow sees the failure exactly as it would live: an answer of None, with the error recorded.
    fed = build_federation(pool_config, tasks, providers=providers)
    r = fed.workflow.run(tasks[1])
    assert r.hypothesis_answer is None
    assert any("provider error: model returned no JSON" in lim for lim in r.record["limitations"])

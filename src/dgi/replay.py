"""Record model answers once; replay them for many role-assignment draws.

The role-assignment experiment (ADR 0001 §9.1) compares configurations over
many seeds. Run live, that is thousands of model calls, and with roles
rotating per task almost every call goes to a different model. But a model at
a fixed temperature and seed gives the same answer to the same prompt, and the
only thing a draw changes is *who* answers *which* role. So:

1. ``dgi record`` asks every node, once, for everything any draw could ask of
   it: its answer to every task (``solve``), and its review of every other
   node's answer to every task (``review``). Answers are appended to one cache
   file per node, flushed after each call, so a run that is cut off resumes
   where it stopped. Calls are grouped by node, so a GPU that holds one model
   at a time loads each model about twice.
2. ``--replay DIR`` (on ``dgi experiment``, ``dgi eval`` and ``dgi run``) serves
   those answers instead of calling the models. Any number of seeds then runs
   on a CPU in minutes.

This is exactly how the mock experiment works, with real answers. Two things
must stay true, and are checked rather than assumed:

* **The prompts must be the ones recorded.** Cache keys are hashes of the
  exact prompt text (task and, for reviews, the reviewed answer), and each
  cache file records the node's model behaviour (prompts and inference
  settings, as in its provenance). Replay refuses a cache whose behaviour
  differs from the config's.
* **Nothing is invented.** A request the cache cannot answer raises
  :class:`ReplayMiss`; it is never turned into a model error or a default.

Replayed answers are labelled in provenance (``served_via``) and in reports.
Sampling at temperature 0 is close to, not exactly, deterministic on a GPU;
recording fixes one sample per prompt, so replayed runs are exactly
repeatable, but a fresh live run could differ slightly.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Callable

from .canonical import hash_value
from .config import FederationConfig
from .node import solution_content
from .providers import ModelProvider, ProviderError, build_provider
from .providers.base import review_prompt, solve_prompt
from .tasks import Task

CACHE_FORMAT = "dgi-answer-cache/1"
SERVED_VIA = "replay:" + CACHE_FORMAT


class ReplayMiss(LookupError):
    """The cache holds no answer for this request. Never treated as a model error."""


class CacheMismatch(ValueError):
    """A cache was recorded for a different node, model or behaviour."""


def _digest(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def solve_key(task: Task, sample: int) -> str:
    return hash_value({"kind": "solve", "prompt": _digest(solve_prompt(task)), "sample": sample})


def review_key(task: Task, hypothesis: dict[str, Any]) -> str:
    return hash_value({"kind": "review", "prompt": _digest(review_prompt(task, hypothesis))})


def _header(node_id: str, model_id: str, behaviour: dict[str, Any]) -> dict[str, Any]:
    return {"format": CACHE_FORMAT, "node_id": node_id, "model_id": model_id, "behaviour": behaviour,
            "behaviour_hash": hash_value(behaviour)}


class AnswerCache:
    """One node's recorded answers: a JSONL file, header first, appended and flushed per entry."""

    def __init__(self, path: Path, header: dict[str, Any] | None = None) -> None:
        self.path = path
        self.entries: dict[str, dict[str, Any]] = {}
        self.header: dict[str, Any] | None = None
        if path.exists() and path.read_text(encoding="utf-8").strip():
            lines = path.read_text(encoding="utf-8").splitlines()
            for i, line in enumerate(lines):
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    if i == len(lines) - 1:
                        break  # a write cut off by a disconnect: that call is simply made again
                    raise ValueError(f"{path}: line {i + 1} is not valid JSON")
                if self.header is None:
                    self.header = obj["header"]
                else:
                    self.entries[obj["key"]] = obj
        if header is not None:
            if self.header is None:
                path.parent.mkdir(parents=True, exist_ok=True)
                self._write({"header": header})
                self.header = header
            elif self.header["behaviour_hash"] != header["behaviour_hash"] or \
                    self.header["node_id"] != header["node_id"]:
                raise CacheMismatch(
                    f"{path} was recorded for {self.header['node_id']} with different model behaviour (prompts or "
                    "inference settings). Answers from different setups must not be mixed: use another cache "
                    "directory.")
        if self.header is None:
            raise ValueError(f"{path} is missing or empty")

    def _write(self, obj: dict[str, Any]) -> None:
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def get(self, key: str) -> dict[str, Any] | None:
        return self.entries.get(key)

    def put(self, key: str, kind: str, task_id: str, *, result: dict[str, Any] | None = None,
            error: str | None = None) -> None:
        entry = {"key": key, "kind": kind, "task_id": task_id, "result": result, "error": error}
        self._write(entry)
        self.entries[key] = entry


def _answer(entry: dict[str, Any]) -> dict[str, Any]:
    if entry["error"] is not None:
        raise ProviderError(entry["error"])  # the recorded call failed: replay the same failure
    return dict(entry["result"])


class RecordingProvider(ModelProvider):
    """Serves cached answers, and calls the live model (recording the answer) for the rest."""

    def __init__(self, inner: ModelProvider, cache: AnswerCache) -> None:
        self.inner, self.cache, self.model_id = inner, cache, inner.model_id
        self.live_calls = 0

    def describe(self) -> dict[str, Any]:
        return self.inner.describe()

    def _call(self, key: str, kind: str, task: Task, fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        entry = self.cache.get(key)
        if entry is None:
            self.live_calls += 1
            try:
                result = fn()
            except ProviderError as e:
                self.cache.put(key, kind, task.task_id, error=str(e))
                raise
            self.cache.put(key, kind, task.task_id, result=result)
            return dict(result)
        return _answer(entry)

    def solve(self, task: Task, *, sample: int = 0) -> dict[str, Any]:
        return self._call(solve_key(task, sample), "solve", task, lambda: self.inner.solve(task, sample=sample))

    def review(self, task: Task, hypothesis: dict[str, Any]) -> dict[str, Any]:
        return self._call(review_key(task, hypothesis), "review", task, lambda: self.inner.review(task, hypothesis))


class ReplayProvider(ModelProvider):
    """Serves recorded answers only. Its behaviour, for provenance, is the recorded
    model's, marked as replayed."""

    def __init__(self, cache: AnswerCache) -> None:
        self.cache = cache
        self.model_id = cache.header["model_id"]

    def describe(self) -> dict[str, Any]:
        rec = self.cache.header["behaviour"]
        return {"prompts": rec["prompts"], "inference": {**rec["inference"], "served_via": SERVED_VIA}}

    def _get(self, key: str, what: str, task: Task) -> dict[str, Any]:
        entry = self.cache.get(key)
        if entry is None:
            raise ReplayMiss(f"{self.cache.header['node_id']} has no recorded {what} for task {task.task_id} in "
                             f"{self.cache.path}. Run `dgi record` with the same config and tasks first.")
        return _answer(entry)

    def solve(self, task: Task, *, sample: int = 0) -> dict[str, Any]:
        return self._get(solve_key(task, sample), f"answer (sample {sample})", task)

    def review(self, task: Task, hypothesis: dict[str, Any]) -> dict[str, Any]:
        return self._get(review_key(task, hypothesis), "review of this hypothesis", task)


def cache_path(cache_dir: Path, node_id: str) -> Path:
    return cache_dir / f"{node_id}.jsonl"


def _live(cfg: FederationConfig) -> dict[str, ModelProvider]:
    return {n.spec.node_id: build_provider(n.spec.model.model_id, n.spec.model.family, n.provider) for n in cfg.nodes}


def replay_providers(cfg: FederationConfig, cache_dir: Path, *, check_behaviour: bool = True) -> dict[str, ModelProvider]:
    """Replay providers for every node, refusing caches recorded under another setup."""
    out: dict[str, ModelProvider] = {}
    for n in cfg.nodes:
        path = cache_path(cache_dir, n.spec.node_id)
        if not path.exists():
            raise FileNotFoundError(f"no recorded answers for {n.spec.node_id}: {path}")
        cache = AnswerCache(path)
        if cache.header["node_id"] != n.spec.node_id or cache.header["model_id"] != n.spec.model.model_id:
            raise CacheMismatch(f"{path} holds answers of {cache.header['node_id']} ({cache.header['model_id']}), "
                                f"not {n.spec.node_id} ({n.spec.model.model_id})")
        if check_behaviour:
            live = build_provider(n.spec.model.model_id, n.spec.model.family, n.provider).describe()
            if hash_value(live) != cache.header["behaviour_hash"]:
                raise CacheMismatch(f"{path}: {n.spec.node_id}'s prompts or inference settings differ from those the "
                                    "answers were recorded with, so the replay would not show what this config does.")
        out[n.spec.node_id] = ReplayProvider(cache)
    return out


def recording_tasks(cfg: FederationConfig, tasks: list[Task]) -> list[Task]:
    return [t for t in tasks if t.kind != "code" or cfg.allow_code_execution]


def plan_size(cfg: FederationConfig, tasks: list[Task], baseline_samples: int) -> int:
    """Calls a complete recording needs (cached ones included)."""
    tasks = recording_tasks(cfg, tasks)
    can = {n.spec.node_id: set(n.spec.capabilities) for n in cfg.nodes}
    solves = sum(1 for t in tasks for n in can if t.kind in can[n]) + \
        sum(baseline_samples - 1 for t in tasks if t.kind in can[cfg.baseline_node_id()])
    reviews = sum(1 for t in tasks for r in can for h in can if r != h and t.kind in can[r] and t.kind in can[h])
    return solves + reviews


def record(cfg: FederationConfig, tasks: list[Task], cache_dir: Path, *, baseline_samples: int = 3,
           providers: dict[str, ModelProvider] | None = None,
           progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Record everything any draw could ask of any node. Resumable; returns call counts.

    Order: every node's answers (node by node), then every node's reviews of the
    other nodes' answers (reviewer by reviewer), so each model is loaded about
    twice even on a GPU that holds one model at a time. Tasks a node does not
    declare a capability for are skipped: no draw assigns them to it.
    """
    if baseline_samples < 1:
        raise ValueError("baseline_samples must be at least 1")
    tasks = recording_tasks(cfg, tasks)
    live = providers or _live(cfg)
    rec: dict[str, RecordingProvider] = {}
    for n in cfg.nodes:
        node_id = n.spec.node_id
        inner = live[node_id]
        cache = AnswerCache(cache_path(cache_dir, node_id), _header(node_id, n.spec.model.model_id, inner.describe()))
        rec[node_id] = RecordingProvider(inner, cache)
    caps = {n.spec.node_id: set(n.spec.capabilities) for n in cfg.nodes}
    model = {n.spec.node_id: n.spec.model.model_id for n in cfg.nodes}
    baseline = cfg.baseline_node_id()
    total, done = plan_size(cfg, tasks, baseline_samples), 0

    def tick(label: str) -> None:
        nonlocal done
        done += 1
        if progress:
            progress(f"[{done}/{total}] {label}")

    answers: dict[tuple[str, str], dict[str, Any]] = {}
    for node_id, provider in rec.items():  # phase 1: answers
        for t in tasks:
            if t.kind not in caps[node_id]:
                continue
            answers[(node_id, t.task_id)] = solution_content(t, provider, model[node_id])
            tick(f"{node_id} solves {t.task_id}")
            if node_id == baseline:
                for s in range(1, baseline_samples):
                    solution_content(t, provider, model[node_id], sample=s)
                    tick(f"{node_id} solves {t.task_id} (baseline sample {s})")
    for reviewer, provider in rec.items():  # phase 2: reviews of every other node's answer
        for t in tasks:
            if t.kind not in caps[reviewer]:
                continue
            for author in rec:
                if author == reviewer or (author, t.task_id) not in answers:
                    continue
                try:
                    provider.review(t, answers[(author, t.task_id)])
                except ProviderError:
                    pass  # recorded; replay raises the same error, as the live workflow would see it
                tick(f"{reviewer} reviews {author}'s answer to {t.task_id}")
    return {"tasks": len(tasks), "calls_planned": total,
            "live_calls": {n: p.live_calls for n, p in rec.items()},
            "from_cache": total - sum(p.live_calls for p in rec.values())}


def uses_replay(providers: dict[str, ModelProvider]) -> bool:
    return any(isinstance(p, ReplayProvider) for p in providers.values())

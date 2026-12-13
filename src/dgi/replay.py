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
import time
from pathlib import Path
from typing import Any, Callable

from .canonical import hash_value
from .config import FederationConfig
from .node import solution_content
from .providers import ModelProvider, ProviderError, build_provider
from .providers.base import parse_reply, review_prompt, solve_prompt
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
            error: str | None = None, raw: str | None = None, served: str | None = None) -> None:
        entry: dict[str, Any] = {"key": key, "kind": kind, "task_id": task_id, "result": result, "error": error}
        if raw is not None:  # the reply as the model wrote it, so it can be parsed again (`dgi reparse`)
            entry["raw"], entry["served"] = raw, served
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
            if hasattr(self.inner, "last_raw"):
                self.inner.last_raw = None
            try:
                result = fn()
            except ProviderError as e:
                self.cache.put(key, kind, task.task_id, error=str(e), raw=e.raw, served=e.served)
                raise
            self.cache.put(key, kind, task.task_id, result=result, raw=getattr(self.inner, "last_raw", None),
                           served=result.get("served_model"))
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


def check_recording_nodes(cfg: FederationConfig, cache_dir: Path) -> None:
    """Refuse a recording that holds answers of nodes the config does not have.

    Replaying a six-model recording with a five-model config would silently
    leave the sixth node out, so every pair and triple with it would be missing
    from the results without any sign of it.
    """
    configured = {n.spec.node_id for n in cfg.nodes}
    extra = sorted(f.stem for f in Path(cache_dir).glob("*.jsonl") if f.stem not in configured)
    if extra:
        raise CacheMismatch(f"{cache_dir} holds answers of {', '.join(extra)}, which this config does not have: "
                            "replay a recording with the config it was recorded with (a recording whose folder "
                            "ends in -pool6 needs configs/colab-pool6.example.toml).")


def _live(cfg: FederationConfig) -> dict[str, ModelProvider]:
    return {n.spec.node_id: build_provider(n.spec.model.model_id, n.spec.model.family, n.provider) for n in cfg.nodes}


def replay_providers(cfg: FederationConfig, cache_dir: Path, *, check_behaviour: bool = True,
                     extra_dirs: tuple[Path, ...] = ()) -> dict[str, ModelProvider]:
    """Replay providers for every node, refusing caches recorded under another setup.

    ``extra_dirs`` are further recordings of the same nodes (e.g. of warm-up
    tasks) whose answers are served too. They must have been recorded with the
    same model behaviour, and an entry recorded in two of them must agree.
    """
    for d in (cache_dir, *extra_dirs):
        check_recording_nodes(cfg, d)
    out: dict[str, ModelProvider] = {}
    for n in cfg.nodes:
        caches = []
        for d in (cache_dir, *extra_dirs):
            path = cache_path(d, n.spec.node_id)
            if not path.exists():
                raise FileNotFoundError(f"no recorded answers for {n.spec.node_id}: {path}")
            cache = AnswerCache(path)
            if cache.header["node_id"] != n.spec.node_id or cache.header["model_id"] != n.spec.model.model_id:
                raise CacheMismatch(f"{path} holds answers of {cache.header['node_id']} ({cache.header['model_id']}), "
                                    f"not {n.spec.node_id} ({n.spec.model.model_id})")
            if check_behaviour:
                live = build_provider(n.spec.model.model_id, n.spec.model.family, n.provider).describe()
                if hash_value(live) != cache.header["behaviour_hash"]:
                    raise CacheMismatch(f"{path}: {n.spec.node_id}'s prompts or inference settings differ from those "
                                        "the answers were recorded with, so the replay would not show what this "
                                        "config does.")
            caches.append(cache)
        merged = caches[0]
        for other in caches[1:]:
            if other.header["behaviour_hash"] != merged.header["behaviour_hash"]:
                raise CacheMismatch(f"{other.path} and {merged.path} were recorded for {n.spec.node_id} with "
                                    "different model behaviour: answers from different setups must not be mixed.")
            for key, entry in other.entries.items():
                have = merged.entries.get(key)
                if have is not None and (have["result"], have["error"]) != (entry["result"], entry["error"]):
                    raise CacheMismatch(f"{other.path} and {merged.path} record different answers for the same "
                                        f"call ({entry['task_id']}).")
                merged.entries.setdefault(key, entry)
        out[n.spec.node_id] = ReplayProvider(merged)
    return out


def recording_tasks(cfg: FederationConfig, tasks: list[Task], *, code_tasks: bool = False) -> list[Task]:
    """The tasks a recording covers: code tasks only if the config runs code, or if ``code_tasks``.

    Recording never runs model-written code; it only asks the models. ``code_tasks``
    records their answers to code tasks on a machine that will not run them, so
    they can be checked later where the sandbox works (``dgi record --code-tasks``).
    """
    return [t for t in tasks if t.kind != "code" or cfg.allow_code_execution or code_tasks]


def plan_size(cfg: FederationConfig, tasks: list[Task], baseline_samples: int, *, code_tasks: bool = False) -> int:
    """Calls a complete recording needs (cached ones included)."""
    tasks = recording_tasks(cfg, tasks, code_tasks=code_tasks)
    can = {n.spec.node_id: set(n.spec.capabilities) for n in cfg.nodes}
    solves = sum(1 for t in tasks for n in can if t.kind in can[n]) + \
        sum(baseline_samples - 1 for t in tasks if t.kind in can[cfg.baseline_node_id()])
    reviews = sum(1 for t in tasks for r in can for h in can if r != h and t.kind in can[r] and t.kind in can[h])
    return solves + reviews


def answer_behaviour(behaviour: dict[str, Any]) -> dict[str, Any]:
    """The part of a node's recorded behaviour that determines its answers (``solve``).

    Everything except the review prompt: inference settings, the solve system
    prompt and the solve template. Answers recorded under one review prompt
    are the answers the node gives under another.
    """
    prompts = behaviour.get("prompts")
    if prompts is None:
        return behaviour
    return {"inference": behaviour.get("inference"), "solve_system": prompts.get("solve_system"),
            "solve_template": (prompts.get("templates") or {}).get("solve_prompt")}


def carry_answers(cfg: FederationConfig, src: Path, dest: Path,
                  providers: dict[str, ModelProvider] | None = None) -> dict[str, int]:
    """Start a new recording with the answers (not the reviews) of an earlier one.

    For re-recording only the reviews after a review-prompt change, so the
    new reviews judge exactly the answers the old ones did. Each node's
    answers are carried only if everything that determines them is unchanged
    (:func:`answer_behaviour`); otherwise :class:`CacheMismatch` is raised and
    nothing is written for that node. ``dest`` must not hold a recording yet.
    """
    if dest.resolve() == src.resolve():
        raise ValueError("carry the answers into a new directory; the earlier recording is kept as it was")
    live = providers or _live(cfg)
    olds: dict[str, AnswerCache] = {}
    for n in cfg.nodes:
        node_id = n.spec.node_id
        path = cache_path(src, node_id)
        if not path.exists():
            raise FileNotFoundError(f"no recorded answers for {node_id}: {path}")
        if cache_path(dest, node_id).exists():
            raise FileExistsError(f"{cache_path(dest, node_id)} already exists: carry answers into a new directory")
        old = AnswerCache(path)
        if old.header["node_id"] != node_id or old.header["model_id"] != n.spec.model.model_id:
            raise CacheMismatch(f"{path} holds answers of {old.header['node_id']} ({old.header['model_id']}), "
                                f"not {node_id} ({n.spec.model.model_id})")
        if hash_value(answer_behaviour(old.header["behaviour"])) != \
                hash_value(answer_behaviour(live[node_id].describe())):
            raise CacheMismatch(f"{path}: {node_id}'s inference settings or solve prompt differ from those its "
                                "answers were recorded with, so they are not the answers it would give now.")
        olds[node_id] = old
    carried: dict[str, int] = {}
    for n in cfg.nodes:
        node_id = n.spec.node_id
        old = olds[node_id]
        header = {**_header(node_id, n.spec.model.model_id, live[node_id].describe()),
                  "answers_from": {"behaviour_hash": old.header["behaviour_hash"]}}
        new = AnswerCache(cache_path(dest, node_id), header)
        carried[node_id] = 0
        for e in old.entries.values():
            if e["kind"] != "solve":
                continue
            new.put(e["key"], e["kind"], e["task_id"], result=e["result"], error=e["error"], raw=e.get("raw"),
                    served=e.get("served"))
            carried[node_id] += 1
    return carried


class _OutOfTime(Exception):
    pass


def record(cfg: FederationConfig, tasks: list[Task], cache_dir: Path, *, baseline_samples: int = 3,
           providers: dict[str, ModelProvider] | None = None,
           progress: Callable[[str], None] | None = None,
           stop_after: float | None = None, code_tasks: bool = False) -> dict[str, Any]:
    """Record everything any draw could ask of any node. Resumable; returns call counts.

    Order: every node's answers (node by node), then every node's reviews of the
    other nodes' answers (reviewer by reviewer), so each model is loaded about
    twice even on a GPU that holds one model at a time. Tasks a node does not
    declare a capability for are skipped: no draw assigns them to it.

    ``stop_after`` (seconds) stops before the next call once that much time has
    passed, for hosts that end a session at a fixed limit. The result then says
    ``"complete": false``; recording again into the same directory resumes.
    """
    if baseline_samples < 1:
        raise ValueError("baseline_samples must be at least 1")
    tasks = recording_tasks(cfg, tasks, code_tasks=code_tasks)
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
    total, done = plan_size(cfg, tasks, baseline_samples, code_tasks=code_tasks), 0
    deadline = None if stop_after is None else time.monotonic() + stop_after

    def due() -> None:
        if deadline is not None and time.monotonic() >= deadline:
            raise _OutOfTime

    def tick(label: str) -> None:
        nonlocal done
        done += 1
        if progress:
            progress(f"[{done}/{total}] {label}")

    answers: dict[tuple[str, str], dict[str, Any]] = {}
    complete = True
    try:
        for node_id, provider in rec.items():  # phase 1: answers
            for t in tasks:
                if t.kind not in caps[node_id]:
                    continue
                due()
                answers[(node_id, t.task_id)] = solution_content(t, provider, model[node_id])
                tick(f"{node_id} solves {t.task_id}")
                if node_id == baseline:
                    for s in range(1, baseline_samples):
                        due()
                        solution_content(t, provider, model[node_id], sample=s)
                        tick(f"{node_id} solves {t.task_id} (baseline sample {s})")
        for reviewer, provider in rec.items():  # phase 2: reviews of every other node's answer
            for t in tasks:
                if t.kind not in caps[reviewer]:
                    continue
                for author in rec:
                    if author == reviewer or (author, t.task_id) not in answers:
                        continue
                    due()
                    try:
                        provider.review(t, answers[(author, t.task_id)])
                    except ProviderError:
                        pass  # recorded; replay raises the same error, as the live workflow would see it
                    tick(f"{reviewer} reviews {author}'s answer to {t.task_id}")
    except _OutOfTime:
        complete = False

    live_calls = sum(p.live_calls for p in rec.values())
    return {"tasks": len(tasks), "calls_planned": total, "complete": complete, "calls_done": done,
            "live_calls": {n: p.live_calls for n, p in rec.items()}, "from_cache": done - live_calls}


def uses_replay(providers: dict[str, ModelProvider]) -> bool:
    return any(isinstance(p, ReplayProvider) for p in providers.values())


TRUNCATED = "reply truncated"


def reparse(src: Path, dest: Path) -> dict[str, dict[str, int]]:
    """Parse every recorded reply again with the current parser, into a new cache.

    Only entries that kept the model's reply text (``raw``) can be parsed
    again; a reply cut off at the token limit stays a failure, because the
    answer it would have given is not in it. Nothing is asked of any model.

    An answer that changes, or that failed before and parses now, was never
    reviewed in its new form, so replay would miss those reviews. Run
    ``dgi record`` on the new cache afterwards: it asks only for what is
    missing.
    """
    if dest.resolve() == src.resolve():
        raise ValueError("write the reparsed cache to a new directory; the recording is kept as it was")
    files = sorted(src.glob("*.jsonl"))
    if not files:
        raise FileNotFoundError(f"no recorded answers in {src}")
    dest.mkdir(parents=True, exist_ok=True)
    stats: dict[str, dict[str, int]] = {}
    for path in files:
        out = dest / path.name
        if out.exists():
            raise FileExistsError(f"{out} already exists")
        old = AnswerCache(path)
        header = {**old.header, "reparsed": {"from_format": old.header["format"], "parser": "dgi.providers.base"}}
        new = AnswerCache(out, header)
        s = {"entries": 0, "recovered": 0, "changed": 0, "newly_failed": 0, "still_failed": 0, "no_reply_text": 0}
        for e in old.entries.values():
            s["entries"] += 1
            result, error = e["result"], e["error"]
            if "raw" not in e:
                s["no_reply_text"] += 1
            elif not (error or "").startswith(TRUNCATED):
                try:
                    result, error = parse_reply(e["kind"], e["raw"], e.get("served") or old.header["model_id"]), None
                except ProviderError as err:
                    result, error = None, str(err)
                if e["error"] is not None and error is None:
                    s["recovered"] += 1
                elif e["error"] is None and error is not None:
                    s["newly_failed"] += 1
                elif error is None and result != e["result"]:
                    s["changed"] += 1
            if error is not None:
                s["still_failed"] += 1
            new.put(e["key"], e["kind"], e["task_id"], result=result, error=error, raw=e.get("raw"),
                    served=e.get("served"))
        stats[path.stem] = s
    return stats

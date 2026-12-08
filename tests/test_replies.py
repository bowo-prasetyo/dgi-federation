"""Reading model replies: lenient JSON, kept reply text, `dgi reparse`, varied baseline samples.

From the first real-pool run (hard-60, five 2-8B models): a fifth of the
answers failed, mostly replies with LaTeX backslashes or line breaks inside
JSON strings, and the replies were not kept, so they could not be read again.
"""

import io
import json
from pathlib import Path

import pytest

from dgi.config import load_config
from dgi.providers import ProviderError
from dgi.providers import base as provider_base
from dgi.providers.base import PromptedProvider, parse_json_object, repair_json_escapes
from dgi.replay import cache_path, record, reparse, replay_providers
from dgi.tasks import Task, load_tasks

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("reply, answer", [
    (r'{"answer": "\sqrt{3}", "rationale": "r"}', r"\sqrt{3}"),             # invalid escape: used to fail
    (r'{"answer": "\frac{1}{2}", "rationale": "r"}', r"\frac{1}{2}"),       # valid escape: used to give "\x0crac"
    (r'{"answer": "2 \times 3", "rationale": "r"}', r"2 \times 3"),
    (r'{"answer": "\left(x\right)", "rationale": "r"}', r"\left(x\right)"),
    (r'{"answer": "\\frac{1}{2}", "rationale": "r"}', r"\frac{1}{2}"),      # escaped correctly: unchanged
    ('{"answer": "[1,\n 2]", "rationale": "line one\nline two"}', "[1,\n 2]"),  # literal line breaks
])
def test_replies_small_models_write_are_read(reply, answer):
    assert parse_json_object(reply, ("answer",))["answer"] == answer


def test_ordinary_escapes_are_kept():
    obj = parse_json_object(r'{"answer": "1", "rationale": "first\nthen\ttab \"quoted\""}', ("answer",))
    assert obj["rationale"] == 'first\nthen\ttab "quoted"'
    assert repair_json_escapes(r'"a\nb \\ c é"') == r'"a\nb \\ c é"'


def test_a_repaired_latex_answer_is_checked_as_maths():
    from dgi.verification import check
    task = Task(task_id="t", kind="math", prompt="p", answer_format="", reference={"answer": "1/2"},
                verifier={"type": "sympy_equivalent", "expression": "1/2"})
    answer = parse_json_object(r'{"answer": "\frac{1}{2}"}', ("answer",))["answer"]
    assert check(task, answer, allow_code_execution=False).outcome == "passed"


# ---------------------------------------------------------------------------
# Baseline samples
# ---------------------------------------------------------------------------

def test_extra_samples_vary_seed_and_temperature(monkeypatch):
    import urllib.request

    from dgi.providers.openai_compat import OpenAICompatibleProvider
    sent = []

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout):
        sent.append(json.loads(req.data))
        body = {"model": "m", "choices": [{"finish_reason": "stop", "message": {"content": '{"answer": "1"}'}}]}
        return Resp(json.dumps(body).encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    p = OpenAICompatibleProvider("m", base_url="http://x/v1", temperature="0", seed=1, sample_temperature="0.7")
    task = Task(task_id="t", kind="general", prompt="p", answer_format="a", verifier={"type": "none"})
    for s in range(3):
        p.solve(task, sample=s)
    assert [(x["temperature"], x["seed"]) for x in sent] == [(0.0, 1), (0.7, 2), (0.7, 3)]
    assert p.describe()["inference"]["extra_samples"] == {"temperature": "0.7", "seed": "seed + sample"}


def test_truncated_reply_keeps_its_text(monkeypatch):
    import urllib.request

    from dgi.providers.openai_compat import OpenAICompatibleProvider

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    body = {"model": "m", "choices": [{"finish_reason": "length", "message": {"content": '{"answer": "1, 2, 3'}}]}
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout: Resp(json.dumps(body).encode()))
    task = Task(task_id="t", kind="general", prompt="p", answer_format="a", verifier={"type": "none"})
    with pytest.raises(ProviderError) as e:
        OpenAICompatibleProvider("m", base_url="http://x/v1").solve(task)
    assert e.value.raw == '{"answer": "1, 2, 3'


# ---------------------------------------------------------------------------
# Kept replies and `dgi reparse`
# ---------------------------------------------------------------------------

class ScriptedLLM(PromptedProvider):
    """A chat model with fixed replies: one node writes LaTeX for one task."""

    def __init__(self, model_id, latex_for=None):
        self.model_id, self.latex_for, self.calls = model_id, latex_for, 0

    def _complete(self, system, user, *, sample=0):
        self.calls += 1
        if "Proposed answer:" in user:
            return '{"verdict": "reject", "concerns": ["c"]}', self.model_id
        if self.latex_for and self.latex_for in user:
            return '{"answer": "\\sqrt{4}", "rationale": "r"}', self.model_id
        return '{"answer": "1", "rationale": "r"}', self.model_id


@pytest.fixture
def pool():
    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    tasks = [t for t in load_tasks(ROOT / "benchmarks" / "hard-60.jsonl") if t.kind == "math"][:3]
    return cfg, tasks


def _scripted(cfg, tasks):
    return {n.spec.node_id: ScriptedLLM(n.spec.model.model_id, tasks[0].prompt if n.spec.node_id == "node-a" else None)
            for n in cfg.nodes}


def test_recording_keeps_replies_and_reparse_recovers_failures(pool, tmp_path, monkeypatch):
    cfg, tasks = pool
    # Record with the old parser: no repair of LaTeX backslashes.
    monkeypatch.setattr(provider_base, "repair_json_escapes", lambda text: text)
    record(cfg, tasks, tmp_path / "old", providers=_scripted(cfg, tasks))
    entries = [json.loads(line) for line in cache_path(tmp_path / "old", "node-a").read_text().splitlines()[1:]]
    failed = [e for e in entries if e["error"]]
    # node-a is the baseline node: its answer and its two extra samples of that task all failed.
    assert len(failed) == 3 and all("not valid JSON" in e["error"] for e in failed)
    assert all("raw" in e for e in entries)  # every reply is kept, failed or not
    monkeypatch.undo()

    stats = reparse(tmp_path / "old", tmp_path / "new")
    assert stats["node-a"]["recovered"] == 3 and stats["node-a"]["still_failed"] == 0
    assert sum(s["recovered"] for s in stats.values()) == 3
    assert (tmp_path / "old" / "node-a.jsonl").read_text().count("not valid JSON") == 3  # the original is untouched

    # The recovered answer was never reviewed: recording on the new cache asks for exactly those reviews.
    live = _scripted(cfg, tasks)
    again = record(cfg, tasks, tmp_path / "new", providers=live)
    reviewers = [n.spec.node_id for n in cfg.nodes if n.spec.node_id != "node-a" and "math" in n.spec.capabilities]
    assert sum(again["live_calls"].values()) == len(reviewers)
    assert all(again["live_calls"][r] == 1 for r in reviewers)
    replayed = replay_providers(cfg, tmp_path / "new", check_behaviour=False)
    assert replayed["node-a"].solve(tasks[0])["answer"] == r"\sqrt{4}"


def test_reparse_never_overwrites(pool, tmp_path):
    cfg, tasks = pool
    record(cfg, tasks, tmp_path / "c", providers=_scripted(cfg, tasks))
    with pytest.raises(ValueError):
        reparse(tmp_path / "c", tmp_path / "c")
    reparse(tmp_path / "c", tmp_path / "d")
    with pytest.raises(FileExistsError):
        reparse(tmp_path / "c", tmp_path / "d")


# ---------------------------------------------------------------------------
# The math-60 subset
# ---------------------------------------------------------------------------

def test_math_60_is_every_second_task_of_math_120():
    full = load_tasks(ROOT / "benchmarks" / "math-120.jsonl")
    sub = load_tasks(ROOT / "benchmarks" / "math-60.jsonl")
    assert sub == full[::2]
    assert sorted({t.difficulty for t in sub}) == ["easy", "hard", "medium"]
    assert all(sum(t.difficulty == d for t in sub) == 20 for d in ("easy", "medium", "hard"))


def test_math_60b_is_the_other_half_of_math_120():
    full = load_tasks(ROOT / "benchmarks" / "math-120.jsonl")
    held_out = load_tasks(ROOT / "benchmarks" / "math-60b.jsonl")
    assert held_out == full[1::2]
    sub_ids = {t.task_id for t in load_tasks(ROOT / "benchmarks" / "math-60.jsonl")}
    assert not sub_ids & {t.task_id for t in held_out}
    assert all(sum(t.difficulty == d for t in held_out) == 20 for d in ("easy", "medium", "hard"))

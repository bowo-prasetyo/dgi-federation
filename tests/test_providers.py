from types import SimpleNamespace

import pytest

from dgi.providers import MockProvider, ProviderError, ProviderRefusal, build_provider
from dgi.providers.anthropic_provider import FALLBACK_BETA, AnthropicProvider
from dgi.providers.base import parse_json_object, solve_prompt, strip_fences


def test_parse_json_object_tolerates_fences_and_prose():
    assert parse_json_object('```json\n{"answer": "1"}\n```') == {"answer": "1"}
    assert parse_json_object('Sure! {"answer": "x", "rationale": "r"} hope that helps') == {"answer": "x", "rationale": "r"}
    with pytest.raises(ProviderError):
        parse_json_object("no json here")


def test_strip_fences():
    assert strip_fences("```python\ndef f():\n    pass\n```") == "def f():\n    pass"


def test_prompt_hides_reference_and_mock_fixtures(task_map):
    t = task_map["code-002"]
    prompt = solve_prompt(t)
    assert t.verifier["tests"] in prompt
    assert t.reference["hidden_tests"] not in prompt
    assert t.mock["correct"] not in prompt


def test_mock_is_deterministic_and_rates_are_validated(task_map):
    p = MockProvider("m", "fam", error_rate=500, seed="s")
    t = task_map["math-001"]
    assert p.solve(t) == p.solve(t)
    with pytest.raises(ValueError):
        MockProvider("m", "fam", error_rate=1500)


def test_mock_error_rate_extremes(task_map):
    t = task_map["math-001"]
    assert MockProvider("m", "f", error_rate=0).solve(t)["answer"] == t.mock["correct"]
    assert MockProvider("m", "f", error_rate=1000).solve(t)["answer"] in t.mock["distractors"]


def test_same_family_models_share_errors(tasks):
    """correlation=1000 makes same-family models identical; different families diverge."""
    a = MockProvider("a", "alpha", error_rate=500, correlation=1000, seed="1")
    b = MockProvider("b", "alpha", error_rate=500, correlation=1000, seed="2")
    c = MockProvider("c", "gamma", error_rate=500, correlation=1000, seed="3")
    same = [a.solve(t)["answer"] == b.solve(t)["answer"] for t in tasks]
    diff = [a.solve(t)["answer"] == c.solve(t)["answer"] for t in tasks]
    assert all(same) and not all(diff)


def test_build_provider_rejects_unknown_type():
    with pytest.raises(ValueError):
        build_provider("m", "f", {"type": "carrier-pigeon"})


# -- Anthropic provider, with a fake SDK client (no network) -----------------

class FakeMessages:
    def __init__(self, response):
        self.response, self.calls = response, []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


def fake_client(response):
    messages = FakeMessages(response)
    return SimpleNamespace(messages=messages, beta=SimpleNamespace(messages=messages)), messages


def response(text='{"answer": "[2, 3]", "rationale": "factor"}', stop="end_turn", iterations=None):
    return SimpleNamespace(content=[SimpleNamespace(type="thinking"), SimpleNamespace(type="text", text=text)],
                           stop_reason=stop, stop_details=None, model="claude-opus-5-5",
                           usage=SimpleNamespace(iterations=iterations))


def test_anthropic_provider_request_shape(task_map):
    client, msgs = fake_client(response())
    out = AnthropicProvider(client=client).solve(task_map["math-005"])
    assert out == {"answer": "[2, 3]", "rationale": "factor", "served_model": "claude-opus-5-5"}
    call = msgs.calls[0]
    assert call["model"] == "claude-opus-5-5" and call["betas"] == [FALLBACK_BETA] and call["fallbacks"] == "default"
    assert call["output_config"] == {"effort": "medium"}
    assert "thinking" not in call and "temperature" not in call


def test_anthropic_provider_reports_fallback(task_map):
    client, _ = fake_client(response(iterations=[SimpleNamespace(type="message"), SimpleNamespace(type="fallback_message")]))
    out = AnthropicProvider(client=client).solve(task_map["math-005"])
    assert "fallback" in out["served_model"]


def test_anthropic_provider_refusal_and_truncation(task_map):
    client, _ = fake_client(response(stop="refusal"))
    with pytest.raises(ProviderRefusal):
        AnthropicProvider(client=client).solve(task_map["math-005"])
    client, _ = fake_client(response(stop="max_tokens"))
    with pytest.raises(ProviderError):
        AnthropicProvider(client=client).solve(task_map["math-005"])


def test_anthropic_provider_without_fallbacks(task_map):
    client, msgs = fake_client(response())
    AnthropicProvider(client=client, fallbacks=False).solve(task_map["math-005"])
    assert "betas" not in msgs.calls[0] and "fallbacks" not in msgs.calls[0]


# --- reasoning models (Qwen3, DeepSeek-R1) and OpenAI-compatible options ---

from dgi.providers import build_provider as _build_provider
from dgi.providers.base import ProviderError as _ProviderError
from dgi.providers.base import parse_json_object, strip_reasoning


def test_think_block_with_braces_is_ignored():
    text = '<think>The set {1, 2} and {"answer": "wrong"} are drafts.</think>\n{"answer": "x**2", "rationale": "r"}'
    assert parse_json_object(text, ("answer",))["answer"] == "x**2"


def test_closing_think_tag_only():
    text = 'reasoning {not json} here\n</think>\n\n{"verdict": "accept", "concerns": []}'
    assert parse_json_object(text, ("verdict",))["verdict"] == "accept"


def test_prose_and_stray_braces_before_reply():
    text = 'Consider {a, b}. Final:\n```json\n{"answer": "3", "rationale": "ok"}\n```'
    assert parse_json_object(text, ("answer",))["answer"] == "3"


def test_object_without_required_key_is_skipped():
    text = '{"note": 1} {"answer": "5"}'
    assert parse_json_object(text, ("answer",))["answer"] == "5"


def test_no_json_after_thinking_is_an_error():
    import pytest
    with pytest.raises(_ProviderError):
        parse_json_object("<think>{\"answer\": \"1\"}</think> I cannot answer.", ("answer",))


def test_strip_reasoning_leaves_plain_text():
    assert strip_reasoning('{"answer": "1"}') == '{"answer": "1"}'


def test_openai_compatible_options_from_config():
    p = _build_provider("qwen3:8b", "qwen", {
        "type": "openai_compatible", "base_url": "http://localhost:11434/v1/",
        "max_tokens": 16384, "timeout": 1200, "json_mode": True,
    })
    assert (p.base_url, p.max_tokens, p.timeout, p.json_mode) == ("http://localhost:11434/v1", 16384, 1200, True)


def test_openai_compatible_sends_options(monkeypatch):
    import io
    import json as _json
    import urllib.request

    from dgi.providers.openai_compat import OpenAICompatibleProvider

    sent = {}

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout):
        sent["payload"] = _json.loads(req.data)
        sent["timeout"] = timeout
        body = {"model": "qwen3:8b", "choices": [{"finish_reason": "stop", "message": {
            "content": '<think>try {x}</think>{"answer": "42", "rationale": "r"}'}}]}
        return Resp(_json.dumps(body).encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    p = OpenAICompatibleProvider("qwen3:8b", base_url="http://x/v1", max_tokens=9000, timeout=77, json_mode=True)
    from dgi.tasks import Task
    task = Task(task_id="t", kind="general", prompt="p", answer_format="a", verifier={"type": "none"})
    out = p.solve(task)
    assert out["answer"] == "42" and out["served_model"] == "qwen3:8b"
    assert sent["payload"]["max_tokens"] == 9000 and sent["timeout"] == 77
    assert sent["payload"]["response_format"] == {"type": "json_object"}


def test_one_operator_runs_several_nodes_with_random_keys():
    from pathlib import Path

    from dgi.config import build_federation, load_config
    from dgi.providers import MockProvider
    from dgi.tasks import load_tasks

    root = Path(__file__).resolve().parents[1]
    cfg = load_config(root / "configs" / "colab-ollama.example.toml")
    assert not cfg.deterministic_keys and len({n.spec.operator_id for n in cfg.nodes}) == 1
    mocks = {n.spec.node_id: MockProvider(n.spec.model.model_id, n.spec.model.family) for n in cfg.nodes}
    tasks = load_tasks(root / "benchmarks" / "phase1-smoke.jsonl")
    fed = build_federation(cfg, tasks, providers=mocks)
    record = fed.workflow.run(next(t for t in tasks if t.kind == "math")).record
    assert record["status"] != "reproduced"  # same operator: never independent

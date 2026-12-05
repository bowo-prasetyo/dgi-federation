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

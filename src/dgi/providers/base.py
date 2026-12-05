"""Model provider interface.

A provider answers one *role request* and returns a structured result:

* ``solve`` (hypothesis, independent derivation, baselines) ->
  ``{"answer": str, "rationale": str}``
* ``review`` (adversarial verification) ->
  ``{"verdict": "accept" | "reject" | "unclear", "concerns": [str, ...]}``

Every result also carries ``served_model``: the model that actually produced
it, which can differ from the registered one (e.g. a provider-side fallback).
The workflow records any mismatch as a provenance limitation.
"""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from typing import Any

from ..tasks import Task


class ProviderError(Exception):
    pass


class ProviderRefusal(ProviderError):
    pass


class ModelProvider(ABC):
    model_id: str

    @abstractmethod
    def solve(self, task: Task, *, sample: int = 0) -> dict[str, Any]:
        """Produce an answer without seeing any other node's answer."""

    @abstractmethod
    def review(self, task: Task, hypothesis: dict[str, Any]) -> dict[str, Any]:
        """Adversarially review another node's hypothesis."""


# ---------------------------------------------------------------------------
# Prompting shared by real (LLM-backed) providers
# ---------------------------------------------------------------------------

SOLVE_SYSTEM = """You are one node in a federation of independent AI systems. \
Solve the task yourself. Another system will check your answer with objective tools \
(symbolic computation or tests), so give exactly the answer in the requested format; \
do not hedge inside the answer field.

Reply with one JSON object and nothing else:
{"answer": "<answer in the requested format>", "rationale": "<brief reasoning>"}"""

REVIEW_SYSTEM = """You are the adversarial verifier in a federation of independent AI systems. \
Another system proposed the answer below. Try to break it: look for counterexamples, \
unstated assumptions, missing cases and errors. Accept only if you could not find a problem. \
Your verdict is recorded as a review opinion, not as proof.

Reply with one JSON object and nothing else:
{"verdict": "accept" | "reject" | "unclear", "concerns": ["<specific concern>", ...]}"""


def solve_prompt(task: Task) -> str:
    view = task.public_view()
    parts = [f"Task ({view['kind']}):\n{view['prompt']}", f"Answer format: {view['answer_format']}"]
    if "visible_tests" in view:
        parts.append("Your code must pass these tests (more hidden tests may exist):\n" + view["visible_tests"])
    return "\n\n".join(parts)


def review_prompt(task: Task, hypothesis: dict[str, Any]) -> str:
    return solve_prompt(task) + "\n\nProposed answer:\n" + str(hypothesis.get("answer")) + \
        "\n\nProposer's rationale:\n" + str(hypothesis.get("rationale", ""))


_FENCE = re.compile(r"^```[a-zA-Z0-9_-]*\n(.*?)\n?```$", re.S)


def strip_fences(text: str) -> str:
    m = _FENCE.match(text.strip())
    return m.group(1) if m else text


def parse_json_object(text: str) -> dict[str, Any]:
    """Extract the first JSON object from model text."""
    text = strip_fences(text.strip())
    start = text.find("{")
    if start < 0:
        raise ProviderError("model reply contained no JSON object")
    try:
        obj, _ = json.JSONDecoder().raw_decode(text[start:])
    except json.JSONDecodeError as e:
        raise ProviderError(f"model reply was not valid JSON: {e}") from e
    if not isinstance(obj, dict):
        raise ProviderError("model reply JSON was not an object")
    return obj


def normalize_solution(obj: dict[str, Any]) -> dict[str, Any]:
    answer = obj.get("answer")
    if not isinstance(answer, str):
        answer = json.dumps(answer) if answer is not None else ""
    return {"answer": strip_fences(answer).strip(), "rationale": str(obj.get("rationale", ""))[:4000]}


def normalize_review(obj: dict[str, Any]) -> dict[str, Any]:
    verdict = obj.get("verdict")
    if verdict not in ("accept", "reject", "unclear"):
        verdict = "unclear"
    concerns = obj.get("concerns") or []
    if not isinstance(concerns, list):
        concerns = [str(concerns)]
    return {"verdict": verdict, "concerns": [str(c)[:1000] for c in concerns][:20]}


class PromptedProvider(ModelProvider):
    """Base for providers backed by a chat-style LLM endpoint."""

    @abstractmethod
    def _complete(self, system: str, user: str) -> tuple[str, str]:
        """Return (reply text, model that served the reply)."""

    def solve(self, task: Task, *, sample: int = 0) -> dict[str, Any]:
        text, served = self._complete(SOLVE_SYSTEM, solve_prompt(task))
        return {**normalize_solution(parse_json_object(text)), "served_model": served}

    def review(self, task: Task, hypothesis: dict[str, Any]) -> dict[str, Any]:
        text, served = self._complete(REVIEW_SYSTEM, review_prompt(task, hypothesis))
        return {**normalize_review(parse_json_object(text)), "served_model": served}

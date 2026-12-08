"""Model provider interface.

A provider answers one *role request* and returns a structured result:

* ``solve`` (hypothesis, independent derivation, baselines) ->
  ``{"answer": str, "rationale": str}``
* ``review`` (adversarial verification) ->
  ``{"verdict": "accept" | "reject" | "unclear", "concerns": [str, ...], "own_answer": str}``
  (``own_answer``: the reviewer's own result, worked out before comparing;
  empty when the reply gave none)

Every result also carries ``served_model``: the model that actually produced
it, which can differ from the registered one (e.g. a provider-side fallback).
The workflow records any mismatch as a provenance limitation.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import re
from abc import ABC, abstractmethod
from typing import Any

from ..tasks import Task


class ProviderError(Exception):
    """A call that produced no usable result. ``raw`` keeps the model's reply
    text when there was one (e.g. unparseable or truncated), so it can be
    parsed again later without asking the model again."""

    def __init__(self, message: str = "", *, raw: str | None = None) -> None:
        super().__init__(message)
        self.raw = raw
        self.served: str | None = None


class ProviderRefusal(ProviderError):
    pass


class ModelProvider(ABC):
    model_id: str

    def describe(self) -> dict[str, Any]:
        """What determines this provider's behaviour, for provenance (spec §5.7).

        ``prompts``: the system prompts and templates in use, or None if the
        provider uses none. ``inference``: everything else that changes the
        output (sampling, limits, endpoint, provider type, SDK version).
        Values must be canonical-JSON safe: no floats (send them as strings).
        Never include credentials. Settings that only affect availability,
        such as timeouts, are left out (a routine change under §5.7).
        """
        cls = type(self)
        return {"prompts": None, "inference": {"provider_class": f"{cls.__module__}.{cls.__qualname__}",
                                               "model_id": self.model_id}}

    @abstractmethod
    def solve(self, task: Task, *, sample: int = 0) -> dict[str, Any]:
        """Produce an answer without seeing any other node's answer."""

    @abstractmethod
    def review(self, task: Task, hypothesis: dict[str, Any]) -> dict[str, Any]:
        """Adversarially review another node's hypothesis."""


# ---------------------------------------------------------------------------
# Prompting shared by real (LLM-backed) providers
# ---------------------------------------------------------------------------

# Bump when the prompts or templates below change meaning. Any edit changes
# the system_prompt_hash anyway (it covers the texts and template source);
# the version is a readable label for that change.
PROMPT_TEMPLATE_VERSION = "dgi-prompts/2"

SOLVE_SYSTEM = """You are one node in a federation of independent AI systems. \
Solve the task yourself. Another system will check your answer with objective tools \
(symbolic computation or tests), so give exactly the answer in the requested format; \
do not hedge inside the answer field.

Reply with one JSON object and nothing else:
{"answer": "<answer in the requested format>", "rationale": "<brief reasoning>"}"""

# dgi-prompts/2 review prompt. Version 1 said "Accept only if you could not
# find a problem"; small reviewers then rejected most right answers for their
# rationale, their form, or errors they did not show (docs/results/reviewer-prompt.md).
REVIEW_SYSTEM = """You are the adversarial verifier in a federation of independent AI systems. \
Another system proposed the answer below. Your job is to decide whether its final answer is correct.

1. Work the task out yourself first. Do not trust the proposed answer or its rationale.
2. Compare your result with the proposed answer. Answers that mean the same thing are the same answer, \
whatever their form: unsimplified, rearranged, factored differently or in other notation.
3. Look hard for a real error in the proposed answer: a wrong value, sign, term, factor, root or case.
4. Judge the answer, not the explanation. A short, informal or missing rationale is not an error.

Reply "reject" only if you found a specific error in the proposed answer, and name it in concerns. \
Reply "accept" if your result agrees with the proposed answer and you found no error. \
Reply "unclear" if you cannot tell. Your verdict is recorded as a review opinion, not as proof.

Reply with one JSON object and nothing else:
{"own_answer": "<your own answer, in the requested format>", "verdict": "accept" | "reject" | "unclear", \
"concerns": ["<specific error in the proposed answer>", ...]}"""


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


_THINK_END = "</think>"


def strip_reasoning(text: str) -> str:
    """Remove a reasoning-model "thinking" preamble (``<think> ... </think>``).

    Models such as Qwen3 and DeepSeek-R1 write their reasoning before the
    answer. It often contains braces (sets, code), which must not be mistaken
    for the JSON reply. Some chat templates emit only the closing tag, so
    everything up to the last ``</think>`` is dropped.
    """
    if _THINK_END in text:
        return text.rsplit(_THINK_END, 1)[1]
    return text


def parse_json_object(text: str, required_keys: tuple[str, ...] = ()) -> dict[str, Any]:
    """Extract the reply's JSON object from model text.

    Tries each ``{`` in turn and returns the first JSON object that has at
    least one of ``required_keys`` (any object if none are given). This copes
    with prose or stray braces before the actual reply.

    LaTeX backslashes the model did not escape are repaired first (see
    :func:`repair_json_escapes`); if the repaired text has no valid object,
    the reply as written is tried.
    """
    text = strip_fences(strip_reasoning(text).strip())
    repaired = repair_json_escapes(text)
    try:
        return _first_object(repaired, required_keys)
    except ProviderError:
        if repaired == text:
            raise
    return _first_object(text, required_keys)


# LaTeX commands whose first letter makes a *valid* JSON escape (\b \f \n \r \t \u),
# so "\frac" would silently decode to a form feed and "rac". Listed explicitly:
# a newline followed by ordinary text must stay a newline.
_LATEX_LIKE_ESCAPES = ("frac", "tfrac", "times", "theta", "tanh", "tan", "text", "tau", "to", "right", "rho",
                       "rfloor", "rceil", "rangle", "neq", "nabla", "ne", "nu", "beta", "binom", "bar", "bmod",
                       "big", "underline", "uparrow", "Rightarrow", "Big")
_LATEX_ESCAPE = re.compile(r"(?<!\\)((?:\\\\)*)\\(" + "|".join(sorted(_LATEX_LIKE_ESCAPES, key=len, reverse=True))
                           + r")(?![A-Za-z])")
_INVALID_ESCAPE = re.compile(r'(?<!\\)((?:\\\\)*)\\(?=[^"\\/bfnrtu])')


def repair_json_escapes(text: str) -> str:
    """Double the backslashes of LaTeX written inside JSON strings.

    Small models often write ``\\sqrt{3}`` or ``\\frac{1}{2}`` in a JSON string
    without escaping the backslash. ``\\s`` is not a JSON escape, so the reply
    fails to parse; ``\\f`` is one, so the reply parses into the wrong text (a
    form feed and "rac"). Both are repaired. A correctly escaped backslash is
    left alone, and so is a line break (``\\n``) followed by ordinary text.
    """
    text = _LATEX_ESCAPE.sub(lambda m: m.group(1) + "\\\\" + m.group(2), text)
    return _INVALID_ESCAPE.sub(lambda m: m.group(1) + "\\\\", text)


def _first_object(text: str, required_keys: tuple[str, ...]) -> dict[str, Any]:
    # strict=False: models put literal line breaks and tabs inside strings.
    decoder = json.JSONDecoder(strict=False)
    start = text.find("{")
    if start < 0:
        raise ProviderError("model reply contained no JSON object")
    last_error: Exception | None = None
    while start >= 0:
        try:
            obj, _ = decoder.raw_decode(text[start:])
            if isinstance(obj, dict) and (not required_keys or any(k in obj for k in required_keys)):
                return obj
        except json.JSONDecodeError as e:
            last_error = e
        start = text.find("{", start + 1)
    if last_error is not None:
        raise ProviderError(f"model reply was not valid JSON: {last_error}")
    raise ProviderError(f"model reply had no JSON object with any of {list(required_keys)}")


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
    own = obj.get("own_answer")
    if own is not None and not isinstance(own, str):
        own = json.dumps(own)
    return {"verdict": verdict, "concerns": [str(c)[:1000] for c in concerns][:20],
            "own_answer": strip_fences(own or "").strip()[:4000]}


def _source_hash(fn: Any) -> str:
    return "sha256:" + hashlib.sha256(inspect.getsource(fn).encode()).hexdigest()


def prompt_description() -> dict[str, Any]:
    """The prompts every prompted provider sends, read at call time (so edits are seen)."""
    return {
        "template_version": PROMPT_TEMPLATE_VERSION,
        "solve_system": SOLVE_SYSTEM,
        "review_system": REVIEW_SYSTEM,
        "templates": {"solve_prompt": _source_hash(solve_prompt), "review_prompt": _source_hash(review_prompt)},
    }


class PromptedProvider(ModelProvider):
    """Base for providers backed by a chat-style LLM endpoint."""

    def inference_settings(self) -> dict[str, Any]:
        """Provider-specific settings that change the output. Subclasses extend this."""
        return {}

    def describe(self) -> dict[str, Any]:
        base = super().describe()
        return {"prompts": prompt_description(), "inference": {**base["inference"], **self.inference_settings()}}

    #: The reply text of the last call, kept so a recording can store it.
    last_raw: str | None = None

    @abstractmethod
    def _complete(self, system: str, user: str, *, sample: int = 0) -> tuple[str, str]:
        """Return (reply text, model that served the reply).

        ``sample`` > 0 asks for an extra, independent sample of the same
        prompt (baselines); a provider pinned to one seed must vary it.
        """

    def _ask(self, kind: str, system: str, user: str, *, sample: int = 0) -> dict[str, Any]:
        self.last_raw = None
        text, served = self._complete(system, user, sample=sample)
        self.last_raw = text
        try:
            return parse_reply(kind, text, served)
        except ProviderError as e:
            e.raw, e.served = text, served
            raise

    def solve(self, task: Task, *, sample: int = 0) -> dict[str, Any]:
        return self._ask("solve", SOLVE_SYSTEM, solve_prompt(task), sample=sample)

    def review(self, task: Task, hypothesis: dict[str, Any]) -> dict[str, Any]:
        return self._ask("review", REVIEW_SYSTEM, review_prompt(task, hypothesis))


def parse_reply(kind: str, text: str, served: str) -> dict[str, Any]:
    """A reply's structured result. Also used to parse recorded replies again."""
    if kind == "solve":
        return {**normalize_solution(parse_json_object(text, ("answer",))), "served_model": served}
    if kind == "review":
        return {**normalize_review(parse_json_object(text, ("verdict",))), "served_model": served}
    raise ValueError(f"unknown reply kind {kind!r}")

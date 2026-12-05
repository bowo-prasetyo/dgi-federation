"""Deterministic mock provider for offline tests and harness development.

The mock does no reasoning. It picks either the task's correct fixture answer
or one of its distractors, using hash-based draws so runs are reproducible.

Error correlation is modelled explicitly, because correlated failure is the
central risk the federation must measure (spec §4.3, §16.4 scenario 5):

* each task has a *family-level* draw shared by every model in a family, and
* a *model-level* draw private to the model (and to the sample index).

With probability ``correlation`` a model uses the family draw. Models of the
same family therefore tend to fail on the same tasks **with the same wrong
answer**, which is exactly the case where majority voting goes wrong.

Mock results are only meaningful for testing the pipeline and the metrics.
They say nothing about real models.
"""

from __future__ import annotations

import hashlib
from typing import Any

from ..tasks import Task
from .base import ModelProvider

PER_MILLE = 1000


def _draw(*parts: str) -> float:
    digest = hashlib.sha256("|".join(parts).encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


class MockProvider(ModelProvider):
    def __init__(self, model_id: str, family: str, *, error_rate: int = 300, correlation: int = 700,
                 review_skill: int = 600, seed: str = "0") -> None:
        """Rates are integers in per-mille (spec §8.8: integer units)."""
        for name, value in (("error_rate", error_rate), ("correlation", correlation), ("review_skill", review_skill)):
            if not 0 <= value <= PER_MILLE:
                raise ValueError(f"{name} must be within 0..1000 per-mille")
        self.model_id = model_id
        self.family = family
        self.error_rate = error_rate / PER_MILLE
        self.correlation = correlation / PER_MILLE
        self.review_skill = review_skill / PER_MILLE
        self.seed = seed
        self._rates = {"error_rate": error_rate, "correlation": correlation, "review_skill": review_skill}

    def describe(self) -> dict[str, Any]:
        base = super().describe()
        return {"prompts": None, "inference": {**base["inference"], "provider_type": "mock", "family": self.family,
                                               "seed": self.seed, **self._rates, "sdk": "none"}}

    def _answer(self, task: Task, salt: str) -> str:
        fixtures = task.mock
        correct = fixtures.get("correct", "")
        distractors = fixtures.get("distractors", [])
        use_family = _draw("mix", self.seed, self.model_id, task.task_id, salt) < self.correlation
        scope = ("family", self.family) if use_family else ("model", self.model_id, self.seed, salt)
        if not distractors or _draw("err", *scope, task.task_id) >= self.error_rate:
            return correct
        idx = int(_draw("which", *scope, task.task_id) * len(distractors))
        return distractors[idx]

    def solve(self, task: Task, *, sample: int = 0) -> dict[str, Any]:
        answer = self._answer(task, f"solve-{sample}")
        return {"answer": answer, "rationale": f"[mock {self.model_id}]", "served_model": self.model_id}

    def review(self, task: Task, hypothesis: dict[str, Any]) -> dict[str, Any]:
        """Reject when the hypothesis differs from what this model would have answered.

        With probability ``1 - review_skill`` the reviewer rubber-stamps instead,
        modelling sycophancy.
        """
        if _draw("sycophancy", self.seed, self.model_id, task.task_id) >= self.review_skill:
            return {"verdict": "accept", "concerns": [], "served_model": self.model_id}
        own = self._answer(task, "review")
        if own == hypothesis.get("answer"):
            return {"verdict": "accept", "concerns": [], "served_model": self.model_id}
        return {
            "verdict": "reject",
            "concerns": [f"independent attempt reached a different answer: {own}"],
            "served_model": self.model_id,
        }

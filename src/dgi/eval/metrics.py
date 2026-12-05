"""Scoring against ground truth and summary metrics.

Scoring uses each task's ``reference`` (hidden from nodes). It is separate from
the objective checks the workflow runs: for code tasks the workflow only sees
the visible tests, while scoring also runs hidden tests, so a solution can pass
verification and still be scored wrong. That gap is measured, not hidden.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from ..tasks import Task
from ..verification import answers_equivalent
from ..verification.code_pytest import run_tests
from ..verification.math_sympy import UnsafeExpression, has_form, safe_parse


class Scorer:
    def __init__(self, *, allow_code_execution: bool) -> None:
        self.allow_code_execution = allow_code_execution
        self._cache: dict[tuple[str, str], bool | None] = {}

    def is_correct(self, task: Task, answer: str | None) -> bool | None:
        """True/False, or None when the task cannot be scored in this run."""
        if answer is None:
            return False
        key = (task.task_id, answer)
        if key not in self._cache:
            self._cache[key] = self._score(task, answer)
        return self._cache[key]

    def _score(self, task: Task, answer: str) -> bool | None:
        ref = task.reference
        if task.kind == "code":
            if not self.allow_code_execution:
                return None
            return run_tests(answer, ref["hidden_tests"], module_name=task.verifier.get("module", "solution"),
                             label="hidden").outcome == "passed"
        if task.kind == "general":
            accepted = ref.get("accepted_answers") or [ref.get("answer", "")]
            return any(answers_equivalent(task, answer, a) for a in accepted)
        form = task.verifier.get("form")
        if form:
            try:
                if not has_form(safe_parse(answer), form):
                    return False
            except UnsafeExpression:
                return False
        return bool(answers_equivalent(task, answer, ref["answer"]))


@dataclass
class ArmOutcome:
    task_id: str
    answer: str | None  # the answer the arm commits to; None = abstained
    correct: bool | None
    calls: int
    detail: dict[str, Any]


def summarize(outcomes: list[ArmOutcome]) -> dict[str, Any]:
    n = len(outcomes)
    scored = [o for o in outcomes if o.correct is not None or o.answer is None]
    answered = [o for o in scored if o.answer is not None]
    correct = [o for o in answered if o.correct]
    wrong = [o for o in answered if o.correct is False]
    return {
        "tasks": n,
        "unscored": n - len(scored),
        "answered": len(answered),
        "abstained": len(scored) - len(answered),
        "correct": len(correct),
        "wrong_but_accepted": len(wrong),
        "accuracy": _ratio(len(correct), len(scored)),
        "precision": _ratio(len(correct), len(answered)),
        "coverage": _ratio(len(answered), len(scored)),
        "model_calls": sum(o.calls for o in outcomes),
    }


def _ratio(a: int, b: int) -> float | None:
    return round(a / b, 4) if b else None


def error_correlation(pairs: list[tuple[bool, bool]]) -> float | None:
    """Phi coefficient between two error indicators (True = wrong). None if undefined."""
    n = len(pairs)
    if n == 0:
        return None
    n11 = sum(1 for a, b in pairs if a and b)
    n10 = sum(1 for a, b in pairs if a and not b)
    n01 = sum(1 for a, b in pairs if not a and b)
    n00 = n - n11 - n10 - n01
    denom = math.sqrt((n11 + n10) * (n01 + n00) * (n11 + n01) * (n10 + n00))
    if denom == 0:
        return None
    return round((n11 * n00 - n10 * n01) / denom, 4)


def paired_comparison(a: list[bool | None], b: list[bool | None]) -> dict[str, Any]:
    """Compare two arms task by task (abstaining or unscored counts as not correct).

    Only tasks where exactly one arm is correct carry information. The p-value
    is the exact two-sided McNemar (sign) test on those tasks: the chance of a
    split at least this uneven if neither arm were better.
    """
    only_a = sum(1 for x, y in zip(a, b) if x is True and y is not True)
    only_b = sum(1 for x, y in zip(a, b) if y is True and x is not True)
    n = only_a + only_b
    p = None
    if n:
        k = min(only_a, only_b)
        p = min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)
        p = round(p, 4)
    return {"only_first_correct": only_a, "only_second_correct": only_b, "p_value": p}

"""Objective verification adapters.

``check`` dispatches on the task's ``verifier.type``. Agreement between models
is never an objective check: tasks with ``type = "none"`` return
``not_applicable`` and the workflow cannot mark them supported (spec §4.5).
"""

from __future__ import annotations

from typing import Any

from ..tasks import Task
from . import answers, bounded, math_sympy
from .base import CheckResult
from .code_pytest import run_tests

__all__ = ["CheckResult", "agreement", "answers_equivalent", "check"]


def check(task: Task, answer: str | None, *, allow_code_execution: bool) -> CheckResult:
    """Run the task's objective check on an answer.

    The answer is model output, so its shape is never trusted: if a checker
    raises on it, the result is ``error`` (the check could not decide), never
    an exception that stops the run.
    """
    try:
        return _check(task, answer, allow_code_execution=allow_code_execution)
    except Exception as e:  # noqa: BLE001 - any checker failure on model output
        return CheckResult("error", task.verifier.get("type", "none"),
                           f"the checker could not evaluate this answer ({type(e).__name__}: {str(e)[:200]})")


def _check(task: Task, answer: str | None, *, allow_code_execution: bool) -> CheckResult:
    v = task.verifier
    vtype = v.get("type", "none")
    if answer is None or not str(answer).strip():
        return CheckResult("failed", f"{vtype}", "no answer produced")
    if vtype == "sympy_antiderivative":
        return math_sympy.check_antiderivative(answer, v["integrand"], v.get("variable", "x"))
    if vtype == "sympy_roots":
        return math_sympy.check_roots(answer, v["equation"], v.get("variable", "x"),
                                      complete=v.get("complete", True), domain=v.get("domain", "complex"))
    if vtype == "integer_condition":
        return math_sympy.check_integer_condition(answer, v["conditions"], v.get("variable", "n"),
                                                  v.get("upper_bound", 10**6))
    if vtype == "sympy_equivalent":
        return math_sympy.check_equivalent(answer, v["expression"], v.get("form"))
    if vtype == "pytest":
        if not allow_code_execution:
            return CheckResult("skipped", "pytest:visible-tests", "code execution disabled by configuration")
        return run_tests(answer, v["tests"], module_name=v.get("module", "solution"))
    if vtype == "none":
        return CheckResult("not_applicable", "none", "no objective verification method for this task")
    return CheckResult("error", vtype, f"unknown verifier type {vtype!r}")


# The verifier fields answer comparison reads (``_equivalent``, ``answers.canonical``): how to compare
# two answers, never what the right one is. A workflow registers them (ADR 0006), so the registry can
# recompute agreement without the reference answer or hidden tests.
COMPARISON_KEYS = ("type", "variable", "answer_type", "choices")


def comparison_spec(task: Task) -> dict[str, Any]:
    """How two answers to ``task`` are compared: the verifier's comparison fields only (ADR 0006)."""
    return {k: task.verifier[k] for k in COMPARISON_KEYS if k in task.verifier}


def comparison_task(task_id: str, kind: str, spec: dict[str, Any]) -> Task:
    """A stand-in task that compares answers as the registered spec says, and can do nothing else."""
    return Task(task_id=task_id, kind=kind, prompt="", answer_format="", verifier=dict(spec))


def check_is_derivable(spec: dict[str, Any]) -> bool:
    """Can a check's outcome be worked out from the registered comparison spec alone (ADR 0006 §7)?

    Only where the task has no objective check (type ``none``): the outcome is then
    ``not_applicable``, or ``failed`` for an empty answer, and needs no reference answer. Every
    other check needs the reference answer or hidden tests.
    """
    return spec.get("type", "none") == "none"


def agreement(spec: dict[str, Any], a: Any, b: Any, *, beacon: bounded.Beacon | None = None) -> bool | None:
    """Whether two answers agree, as a synthesis records it. ``None``: that isn't decided.

    Every validator works this out of texts that nodes wrote, so it takes bounded work and calls no sympy (ADR 0007 §47).
    Outside the state machine, :func:`answers_equivalent` decides more, in time that nothing bounds.
    """
    if not isinstance(a, str) or not isinstance(b, str):
        return None
    vtype = spec.get("type", "none")
    if vtype in bounded.AGREE_TYPES:
        return bounded.agree(vtype, a, b, beacon=beacon)
    if vtype == "pytest":
        return None  # two programs cannot be compared for equivalence in general
    if spec.get("answer_type"):
        try:
            return answers.equivalent(spec, a, b)
        except (ValueError, TypeError, AttributeError):
            return None  # the requester registered a type or choices that mean nothing
    return _normalize(a) == _normalize(b)


def can_differ(spec: dict[str, Any]) -> bool:
    """Could :func:`agreement` tell that two answers differ? Never for programs."""
    return spec.get("type", "none") != "pytest"


def answers_equivalent(task: Task, a: str | None, b: str | None) -> bool | None:
    """Whether two candidate answers agree. ``None`` means agreement cannot be determined.

    Agreement is recorded as a signal; it is never treated as evidence of truth.
    If comparing the two raises, agreement cannot be determined. Not for the state machine: :func:`agreement`.
    """
    try:
        return _equivalent(task, a, b)
    except Exception:  # noqa: BLE001 - model output of any shape
        return None


def _equivalent(task: Task, a: str | None, b: str | None) -> bool | None:
    if a is None or b is None:
        return None
    vtype = task.verifier.get("type", "none")
    var = task.verifier.get("variable", "x")
    if vtype == "sympy_antiderivative":
        return math_sympy.answers_equivalent(a, b, up_to_constant=True, variable=var)
    if vtype == "sympy_roots":
        return math_sympy.answers_equivalent(a, b, as_set=True, variable=var)
    if vtype in ("sympy_equivalent", "integer_condition"):
        return math_sympy.answers_equivalent(a, b)
    if vtype == "pytest":
        return None  # two programs cannot be compared for equivalence in general
    if task.verifier.get("answer_type"):
        return answers.equivalent(task.verifier, a, b)  # compared as the declared type
    return _normalize(a) == _normalize(b)


def _normalize(text: str) -> str:
    return " ".join(text.lower().strip().rstrip(".").split())

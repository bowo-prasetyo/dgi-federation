"""Benchmark / research task definitions.

A task separates three things that must never be confused:

* ``verifier`` - the *objective check* a node may run on a candidate answer
  (symbolic computation, visible tests). This is what the workflow uses.
* ``reference`` - ground truth used **only by the evaluation harness** to
  score outcomes. The workflow never reads it.
* ``mock`` - canned correct/incorrect answers used only by the mock provider,
  so the pipeline can be exercised deterministically without model calls.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

TaskKind = Literal["math", "code", "general"]


@dataclass(frozen=True)
class Task:
    task_id: str
    kind: TaskKind
    prompt: str
    answer_format: str
    verifier: dict[str, Any]
    reference: dict[str, Any] = field(default_factory=dict)
    mock: dict[str, Any] = field(default_factory=dict)
    category: str = ""    # e.g. "antiderivative"; used only to break down evaluation results
    difficulty: str = ""  # e.g. "easy" | "medium" | "hard"; likewise
    track: str = ""       # e.g. "complete-check" | "partial-check" | "code"; likewise

    def public_view(self) -> dict[str, Any]:
        """What nodes are allowed to see: no reference answer, no mock fixtures."""
        view = {"task_id": self.task_id, "kind": self.kind, "prompt": self.prompt, "answer_format": self.answer_format}
        if self.verifier.get("type") == "pytest":
            view["visible_tests"] = self.verifier["tests"]
        return view

    @classmethod
    def from_public_view(cls, view: dict[str, Any]) -> Task:
        """The task as a node sees it, from :meth:`public_view`. It has no way to check an answer but the tests
        shown to it."""
        verifier = {"type": "pytest", "tests": view["visible_tests"]} if "visible_tests" in view else {"type": "none"}
        return cls(view["task_id"], view["kind"], view["prompt"], view["answer_format"], verifier)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Task":
        from .verification import answers

        if d.get("kind") not in ("math", "code", "general"):
            raise ValueError(f"task {d.get('task_id')}: unknown kind {d.get('kind')!r}")
        verifier = d.get("verifier", {"type": "none"})
        # Read with .get below: anything but an object is refused here, as a ValueError (ADR 0007 §41).
        if not isinstance(verifier, dict) or not isinstance(d.get("reference", {}), dict):
            raise ValueError(f"task {d.get('task_id')}: verifier and reference must be objects")  # noqa: TRY004
        reference = d.get("reference", {})
        if "accepted_answers" in reference:  # in any other form it would be passed over when an answer is scored
            accepted = reference["accepted_answers"]
            if not isinstance(accepted, list) or not accepted or not all(isinstance(a, str) for a in accepted):
                raise ValueError(f"task {d.get('task_id')}: accepted_answers is a list of texts, and not empty")
        try:
            answers.validate(verifier)
        except ValueError as e:
            raise ValueError(f"task {d.get('task_id')}: {e}") from e
        if verifier.get("answer_type"):
            # Scoring compares each reference answer as the declared type: one that cannot be read
            # as it would score every answer wrong, so it is a mistake in the task.
            ref = d.get("reference", {})
            for a in ref.get("accepted_answers") or [ref.get("answer")]:
                if a is not None and (not isinstance(a, str) or answers.canonical(verifier, a) is None):
                    raise ValueError(f"task {d.get('task_id')}: reference answer {a!r} is not a "
                                     f"{verifier['answer_type']}")
        return cls(
            task_id=d["task_id"],
            kind=d["kind"],
            prompt=d["prompt"],
            answer_format=d.get("answer_format", ""),
            verifier=verifier,
            reference=d.get("reference", {}),
            mock=d.get("mock", {}),
            category=str(d.get("category", "")),
            difficulty=str(d.get("difficulty", "")),
            track=str(d.get("track", "")),
        )


def load_tasks(path: Path) -> list[Task]:
    tasks = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip() and not line.lstrip().startswith("//"):
            try:
                tasks.append(Task.from_dict(json.loads(line)))
            except (json.JSONDecodeError, KeyError) as e:
                raise ValueError(f"{path}:{n}: {e}") from e
    ids = [t.task_id for t in tasks]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{path}: duplicate task ids")
    return tasks

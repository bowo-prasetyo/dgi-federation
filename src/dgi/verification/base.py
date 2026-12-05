from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal

Outcome = Literal["passed", "failed", "error", "not_applicable", "skipped"]


@dataclass(frozen=True)
class CheckResult:
    """Result of one objective check.

    ``passed`` means the answer satisfied the check, within the check's stated
    coverage. It is evidence, not proof of universal correctness (spec §4.8).
    """

    outcome: Outcome
    method: str
    detail: str = ""
    complete: bool = False  # True when the check fully decides correctness for this task class

    def to_dict(self) -> dict[str, str]:
        d = asdict(self)
        d.pop("complete")
        return d

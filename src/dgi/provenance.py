"""Model, runtime and node provenance records (spec §4.4, §5).

A missing or undisclosed lineage is recorded as ``unknown``. It is never
treated as evidence of independence (spec §4.4).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from .canonical import hash_value

LineageStatus = Literal["declared", "partial", "unknown"]


@dataclass(frozen=True)
class ModelProvenance:
    model_id: str
    family: str
    provider: str
    version: str = "unspecified"
    architecture: str = "unknown"
    # Known base/parent/distillation ancestors. Empty + status "unknown" means "we do not know".
    known_ancestors: tuple[str, ...] = ()
    lineage_status: LineageStatus = "unknown"
    weights_hash: str | None = None
    system_prompt_hash: str | None = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["known_ancestors"] = list(self.known_ancestors)
        return {k: v for k, v in d.items() if v is not None}

    @property
    def provenance_id(self) -> str:
        """Content-derived version id: a material change produces a new id (spec §5.7)."""
        return hash_value(self.to_dict())


@dataclass(frozen=True)
class RuntimeProvenance:
    runtime_id: str
    version: str
    image_digest: str | None = None
    sandbox: str = "none"

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}

    @property
    def provenance_id(self) -> str:
        return hash_value(self.to_dict())


@dataclass(frozen=True)
class NodeSpec:
    """Static configuration of one federation node."""

    node_id: str
    operator_id: str
    role: str
    model: ModelProvenance
    runtime: RuntimeProvenance
    infrastructure: tuple[str, ...] = field(default=())  # e.g. ("cloud:provider-x", "region:eu-1")

    @property
    def agent_id(self) -> str:
        return f"{self.node_id}/agent-{self.role}"

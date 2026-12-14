"""Model, runtime and node provenance records (spec §4.4, §5).

A missing or undisclosed lineage is recorded as ``unknown``. It is never
treated as evidence of independence (spec §4.4).

Provenance must describe what the node *actually runs*, not only which model
it names: the same weights behind a different system prompt or sampling
setup are a different agent (spec §5.7 lists system prompt and policy hash
changes as material). Two kinds of field therefore exist:

* **declared** by the operator in the node config (model id, family,
  lineage, weights hash, container image, ...), and
* **derived** by the software from the live setup: the system prompts and
  prompt templates in use, the provider's inference settings and endpoint,
  the DGI source code, dependency versions and the verification policy.
  Derived fields cannot be set from the config.

Any change to either kind yields a new provenance id. Phase 1 records it
in the registry as a new provenance version (``updateProvenance``).

Limitation: all of this is self-reported. A dishonest operator can publish
the hashes of a setup it does not run. Hashes make honest changes visible and
lies detectable by audit; enforcing them needs attestation or reproduction
checks (later phases).
"""

from __future__ import annotations

import hashlib
import platform
from dataclasses import asdict, dataclass, field, replace
from importlib import metadata
from pathlib import Path
from typing import Any, Literal

from .canonical import hash_value

LineageStatus = Literal["declared", "partial", "unknown"]
# What the lineage source says about training on other models' outputs (spec §4.3, §4.4).
SyntheticData = Literal["none_stated", "teachers_named", "teachers_unnamed"]
SYNTHETIC_DATA_VALUES = ("none_stated", "teachers_named", "teachers_unnamed")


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
    # Where the lineage declaration comes from (a model card or report URL, with the date it was read).
    lineage_source: str | None = None
    # Whether that source says the model was trained on other models' outputs, and which ones it names.
    # None means not recorded. Named teachers count as ancestry for independence (dgi.diversity);
    # unnamed ones are disclosed as a warning.
    synthetic_data: SyntheticData | None = None
    synthetic_teachers: tuple[str, ...] | None = None
    # Derived from the provider actually in use (see with_behaviour):
    system_prompt_hash: str | None = None       # system prompts + prompt templates
    prompt_template_version: str | None = None  # readable label for the above
    inference_config_hash: str | None = None    # sampling, token limits, endpoint, provider type, SDK
    provider_sdk: str | None = None             # readable, e.g. "anthropic 0.70.0"

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["known_ancestors"] = list(self.known_ancestors)
        if self.synthetic_teachers is not None:
            d["synthetic_teachers"] = list(self.synthetic_teachers)
        return {k: v for k, v in d.items() if v is not None}

    def with_behaviour(self, description: dict[str, Any]) -> "ModelProvenance":
        """Fill the derived fields from a provider's ``describe()`` output."""
        prompts = description.get("prompts")
        inference = description["inference"]
        return replace(
            self,
            system_prompt_hash=hash_value(prompts) if prompts is not None else None,
            prompt_template_version=prompts.get("template_version") if prompts is not None else None,
            inference_config_hash=hash_value(inference),
            provider_sdk=str(inference.get("sdk", "none")),
        )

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
    # Derived (see derive_runtime):
    software_hash: str | None = None                          # hash of the DGI package source
    dependencies: tuple[tuple[str, str], ...] = ()            # (name, version), sorted
    verification_policy: tuple[tuple[str, str | int | bool], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        d = {k: v for k, v in asdict(self).items() if v is not None}
        d["dependencies"] = dict(self.dependencies)
        d["verification_policy"] = dict(self.verification_policy)
        if not d["dependencies"]:
            del d["dependencies"]
        if not d["verification_policy"]:
            del d["verification_policy"]
        return d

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
    # Kinds of task the node declares it can handle (ADR 0001 §4.4).
    capabilities: tuple[str, ...] = field(default=("math", "code", "general"))

    @property
    def agent_id(self) -> str:
        # ``role`` is only a config preference for fixed assignment (ADR 0001): roles are
        # task-scoped and recorded per contribution, not part of a node's identity.
        return f"{self.node_id}/agent-{self.role}" if self.role else f"{self.node_id}/agent"


# ---------------------------------------------------------------------------
# Derived runtime provenance
# ---------------------------------------------------------------------------

PACKAGE_DIR = Path(__file__).resolve().parent
DEPENDENCIES = ("cryptography", "jsonschema", "sympy", "pytest")


def software_hash(root: Path = PACKAGE_DIR) -> str:
    """Hash of the package's own source files (code, schemas), so any code change is visible.

    Not cached: it must see files that change while a process runs, and it is cheap.
    """
    base = Path(root)
    files = sorted(p for p in base.rglob("*") if p.is_file() and p.suffix in (".py", ".json")
                   and "__pycache__" not in p.parts)
    listing = {p.relative_to(base).as_posix(): "sha256:" + hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    return hash_value(listing)


def dependency_versions() -> tuple[tuple[str, str], ...]:
    found = [("python", platform.python_version())]
    for name in DEPENDENCIES:
        try:
            found.append((name, metadata.version(name)))
        except metadata.PackageNotFoundError:
            found.append((name, "not installed"))
    return tuple(sorted(found))


def derive_runtime(declared: RuntimeProvenance, verification_policy: dict[str, str | int | bool]) -> RuntimeProvenance:
    from . import __version__

    return replace(declared, version=__version__, software_hash=software_hash(),
                   dependencies=dependency_versions(),
                   verification_policy=tuple(sorted(verification_policy.items())))


def provenance_differences(old: dict[str, Any], new: dict[str, Any], prefix: str) -> list[str]:
    """Names of the fields that differ between two provenance records, for error messages."""
    out = []
    for k in sorted(set(old) | set(new)):
        a, b = old.get(k), new.get(k)
        if a == b:
            continue
        if isinstance(a, dict) and isinstance(b, dict):
            out += provenance_differences(a, b, f"{prefix}.{k}")
        else:
            out.append(f"{prefix}.{k}")
    return out

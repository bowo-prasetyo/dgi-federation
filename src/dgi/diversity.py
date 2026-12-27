"""Verification diversity metadata (spec §4.3, §4.6, §9.6).

Descriptive only. It records known relationships between participants and
deliberately produces **no score**: a number here would quickly become an
authority signal, which spec §4.6 forbids. Unknown lineage is reported as
unknown, never as independent.
"""

from __future__ import annotations

from itertools import combinations
from typing import TYPE_CHECKING, Any, Callable, Iterable

if TYPE_CHECKING:
    from .registry import NodeRecord


def _teacher_links(a: NodeRecord, b: NodeRecord) -> list[str]:
    """Named synthetic-data teachers of ``a`` that are ``b`` or something ``b`` descends from or was taught by."""
    teachers = set(a.model.get("synthetic_teachers", []))
    b_side = (set(b.model.get("known_ancestors", [])) | set(b.model.get("synthetic_teachers", []))
              | {b.model["model_id"], b.model.get("family", "")})
    return sorted(teachers & b_side)


def pair_relationships(a: "NodeRecord", b: "NodeRecord", *, same_group: bool = False,
                       undeclared: Iterable[str] = ()) -> dict[str, Any]:
    """``same_group``: one owner has both, as the ledger knows it. ``undeclared``: which of their operators have
    said nothing about their owner, where the genesis asks them to (ADR 0014 §3.1 items 3 and 5)."""
    ancestors_a = set(a.model.get("known_ancestors", [])) | {a.model["model_id"]}
    ancestors_b = set(b.model.get("known_ancestors", [])) | {b.model["model_id"]}
    extra: dict[str, Any] = {}
    # Recorded only when a config declares synthetic data, so records from configs without it are unchanged.
    shared_teachers = sorted(set(_teacher_links(a, b)) | set(_teacher_links(b, a)))
    if shared_teachers:
        extra["shared_synthetic_teachers"] = shared_teachers
    unnamed = [r.node_id for r in (a, b) if r.model.get("synthetic_data") == "teachers_unnamed"]
    if unnamed:
        extra["synthetic_teachers_unnamed"] = unnamed
    # Recorded only when it is so: records of networks where nobody declares a group are unchanged.
    if same_group and a.operator_id != b.operator_id:
        extra["same_group"] = True
    if undeclared:
        extra["undeclared_operators"] = sorted(set(undeclared))
    return {
        "a": a.node_id,
        "b": b.node_id,
        "same_operator": a.operator_id == b.operator_id,
        "same_model_family": a.model.get("family") == b.model.get("family"),
        "same_provider": a.model.get("provider") == b.model.get("provider"),
        "same_runtime": a.runtime_provenance_id == b.runtime_provenance_id,
        "shared_known_ancestors": sorted(ancestors_a & ancestors_b),
        "lineage_unknown": a.model.get("lineage_status") != "declared"
                           or b.model.get("lineage_status") != "declared",
        "shared_infrastructure": sorted(set(a.infrastructure) & set(b.infrastructure)),
        **extra,
    }


def independence(pair: dict[str, Any]) -> dict[str, Any]:
    """Whether two nodes are *established* as independent for reproduction purposes.

    This is a yes/no gate with stated reasons, not a score. Independence is
    established only when the record rules out the relationships most likely
    to produce shared errors (spec §4.3):

    * the same operator, or two of one group (one party controls both answers, ADR 0014),
    * an operator that has said nothing about its owner, where the genesis asks it to,
    * the same model family,
    * shared known ancestry (base model, fine-tune or distillation),
    * undeclared lineage on either side: unknown is never assumed independent (spec §4.4),
    * a named synthetic-data teacher of one that is the other, or shares its ancestry: distillation is
      ancestry.

    Synthetic data from teachers the source does not name is disclosed as a warning but does not block
    it: the pool configs' rule is that a model card naming the base model and its maker is a declared
    lineage, and nearly every card mentions synthetic data without naming its source.

    Shared hosting or a shared provider are recorded in the diversity metadata
    but do not block it: they are common-failure risks for availability, not
    evidence that two models reason alike.
    """
    reasons = []
    if pair["same_operator"]:
        reasons.append("same operator")
    if pair.get("same_group"):
        reasons.append("operators of one group")
    if pair.get("undeclared_operators"):
        reasons.append("nothing declared about the owner of: " + ", ".join(pair["undeclared_operators"]))
    if pair["same_model_family"]:
        reasons.append("same model family")
    if pair["shared_known_ancestors"]:
        reasons.append("shared ancestry: " + ", ".join(pair["shared_known_ancestors"]))
    if pair["lineage_unknown"]:
        reasons.append("lineage not fully declared")
    if pair.get("shared_synthetic_teachers"):
        reasons.append("shared synthetic-data teacher: " + ", ".join(pair["shared_synthetic_teachers"]))
    return {"a": pair["a"], "b": pair["b"], "established": not reasons, "reasons": reasons}


def describe(records: Iterable["NodeRecord"],
             related: Callable[[NodeRecord, NodeRecord], dict[str, Any]] = pair_relationships) -> dict[str, Any]:
    recs = sorted(records, key=lambda r: r.node_id)
    pairs = [related(a, b) for a, b in combinations(recs, 2)]
    warnings = []
    for p in pairs:
        shared = [k for k in ("same_operator", "same_group", "same_model_family", "same_provider") if p.get(k)]
        if shared or p["shared_known_ancestors"] or p["shared_infrastructure"]:
            warnings.append(f"{p['a']}/{p['b']} are not independent along: "
                            + ", ".join(shared + (["ancestry"] if p["shared_known_ancestors"] else [])
                                        + (["infrastructure"] if p["shared_infrastructure"] else [])))
        if p["lineage_unknown"]:
            warnings.append(f"{p['a']}/{p['b']}: lineage not fully declared; independence unknown")
        if p.get("shared_synthetic_teachers"):
            warnings.append(f"{p['a']}/{p['b']}: trained on outputs of the same model: "
                            + ", ".join(p["shared_synthetic_teachers"]))
    for r in recs:
        if r.model.get("synthetic_data") == "teachers_unnamed":
            warnings.append(f"{r.node_id}: trained partly on other models' outputs, which its lineage source "
                            "does not name; a shared teacher with another node cannot be ruled out")
    return {"pairs": pairs, "warnings": warnings}

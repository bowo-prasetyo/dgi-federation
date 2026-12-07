"""Verification diversity metadata (spec §4.3, §4.6, §9.6).

Descriptive only. It records known relationships between participants and
deliberately produces **no score**: a number here would quickly become an
authority signal, which spec §4.6 forbids. Unknown lineage is reported as
unknown, never as independent.
"""

from __future__ import annotations

from itertools import combinations
from typing import TYPE_CHECKING, Any, Iterable

if TYPE_CHECKING:
    from .registry import NodeRecord


def pair_relationships(a: "NodeRecord", b: "NodeRecord") -> dict[str, Any]:
    ancestors_a = set(a.model.get("known_ancestors", [])) | {a.model["model_id"]}
    ancestors_b = set(b.model.get("known_ancestors", [])) | {b.model["model_id"]}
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
    }


def independence(pair: dict[str, Any]) -> dict[str, Any]:
    """Whether two nodes are *established* as independent for reproduction purposes.

    This is a yes/no gate with stated reasons, not a score. Independence is
    established only when the record rules out the relationships most likely
    to produce shared errors (spec §4.3):

    * the same operator (one party controls both answers),
    * the same model family,
    * shared known ancestry (base model, fine-tune or distillation),
    * undeclared lineage on either side: unknown is never assumed independent (spec §4.4).

    Shared hosting or a shared provider are recorded in the diversity metadata
    but do not block it: they are common-failure risks for availability, not
    evidence that two models reason alike.
    """
    reasons = []
    if pair["same_operator"]:
        reasons.append("same operator")
    if pair["same_model_family"]:
        reasons.append("same model family")
    if pair["shared_known_ancestors"]:
        reasons.append("shared ancestry: " + ", ".join(pair["shared_known_ancestors"]))
    if pair["lineage_unknown"]:
        reasons.append("lineage not fully declared")
    return {"a": pair["a"], "b": pair["b"], "established": not reasons, "reasons": reasons}


def describe(records: Iterable["NodeRecord"]) -> dict[str, Any]:
    recs = sorted(records, key=lambda r: r.node_id)
    pairs = [pair_relationships(a, b) for a, b in combinations(recs, 2)]
    warnings = []
    for p in pairs:
        shared = [k for k in ("same_operator", "same_model_family", "same_provider") if p[k]]
        if shared or p["shared_known_ancestors"] or p["shared_infrastructure"]:
            warnings.append(f"{p['a']}/{p['b']} are not independent along: "
                            + ", ".join(shared + (["ancestry"] if p["shared_known_ancestors"] else [])
                                        + (["infrastructure"] if p["shared_infrastructure"] else [])))
        if p["lineage_unknown"]:
            warnings.append(f"{p['a']}/{p['b']}: lineage not fully declared; independence unknown")
    return {"pairs": pairs, "warnings": warnings}

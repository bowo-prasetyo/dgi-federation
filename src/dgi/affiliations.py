"""Which operators have one owner and how good the evidence is (ADR 0014 §3.1), and what they depend on (§3.2).

A group means common control: whoever is in one counts as one, wherever a rule asks for different operators.
An operator gets into a group by its own word, with a member's signature unless it starts one, or by a finding
of the validators (:mod:`dgi.validators`). These functions read the state, and change nothing.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any

from . import diversity

if TYPE_CHECKING:  # pragma: no cover
    from .consensus import ConsensusParams
    from .state import NodeRecord, RegistryState

# No identifier holds a "/", so no operator's id reads as a group.
GROUP_PREFIX = "group/"
GUESTS = "guests/"  # what all guests together count as (ADR 0020 §3.2, :mod:`dgi.guests`)
CHALLENGED, ATTESTED, DECLARED, UNDECLARED = EVIDENCE_LEVELS = ("challenged", "attested", "declared", "undeclared")

# What an operator can depend on (§3.2 item 7). ``keys``: key management or identity. ``software``: who builds what
# it runs. A company is named by its domain.
KINDS = ("hosting", "region", "network", "dns", "keys", "software", "model_api")
MAX_NAMES = 16  # of one kind
_NAME = re.compile(r"^(?=.{1,100}\Z)[a-z0-9]([a-z0-9.-]*[a-z0-9])?\Z")


def owner(operator_id: str, group: str | None) -> str:
    """What an operator counts as: its group, or itself where it stands alone."""
    return GROUP_PREFIX + group if group else operator_id


def owner_of(state: RegistryState, operator_id: str) -> str:
    return owner(operator_id, state.validator_affiliations.get(operator_id, {}).get("group"))


def owners(state: RegistryState, operators: Iterable[str]) -> set[str]:
    return {owner_of(state, op) for op in operators}


def members(state: RegistryState, group: str) -> list[str]:
    return sorted(op for op, aff in state.validator_affiliations.items() if aff["group"] == group)


def challenged(state: RegistryState, operator_id: str) -> bool:
    """Is a finding about its owner proposed, and still open?"""
    return any(p["kind"] == "affiliation" and "group" in p and p["operator_id"] == operator_id
               for p in state.validator_proposals.values())


def silent(state: RegistryState, operator_id: str) -> bool:
    """It has said nothing about itself, and the validators have found nothing about its owner."""
    aff = state.validator_affiliations.get(operator_id)
    return aff is None or not aff["version"] and aff["evidence_hash"] is None


def dependencies_error(said: Any) -> str | None:
    """Why ``said`` doesn't say what an operator depends on: {kind: names, sorted}. No names: it says that there is
    none. A kind left out is undisclosed."""
    if not isinstance(said, dict) or not set(said) <= set(KINDS):
        return f"dependencies are listed by kind, of {', '.join(KINDS)}"
    for kind, names in said.items():
        if not isinstance(names, list) or len(names) > MAX_NAMES \
                or not all(isinstance(n, str) and _NAME.match(n) for n in names) or names != sorted(set(names)):
            return (f"{kind} is a sorted list of at most {MAX_NAMES} different lower-case names, such as a company's "
                    "domain")
    return None


def dependencies_of(state: RegistryState, operator_id: str) -> dict[str, list[str]]:
    """What an operator depends on, by kind: what the validators found, before what it says itself. A kind that is
    not here is undisclosed, which never means that there is none (§3.2 item 7)."""
    aff = state.validator_affiliations.get(operator_id)
    return {} if aff is None else {**aff["dependencies"], **(aff["found"] or {"dependencies": {}})["dependencies"]}


def evidence_level(state: RegistryState, operators: Iterable[str]) -> str:
    """What is known about who controls these operators, the first level that applies (§3.1 item 5)."""
    ops = sorted(set(operators))
    if any(challenged(state, op) for op in ops):
        return CHALLENGED
    if not ops or any(silent(state, op) for op in ops):
        return UNDECLARED
    if all(state.validator_affiliations[op]["evidence_hash"] is not None for op in ops):
        return ATTESTED
    return DECLARED


def ticket(entry: dict[str, Any]) -> str:
    """What an entry of a frozen pool is drawn as: its operator, or its operator's group, or all guests, as it was then."""
    return GUESTS if entry.get("guest") else owner(entry["operator_id"], entry.get("group"))


def pool_now(state: RegistryState, params: ConsensusParams, pool: list[dict[str, Any]],
             counts: Callable[[str], str] | None = None) -> list[dict[str, Any]]:
    """The frozen pool with the owners as they are now (§3.1 item 4). Tickets keep the groups that the pool was
    frozen with: once the seed is known, an operator could look for a group name that draws well. ``counts``: what an operator
    counts as, where guests count as one (:meth:`dgi.guests.GuestRules.counting`)."""
    out = []
    for e in pool:
        now = counts(e["operator_id"]) if counts is not None else owner_of(state, e["operator_id"])
        marks: dict[str, Any] = {} if now == ticket(e) else {"owner": now}
        if params.declared_operators and silent(state, e["operator_id"]):
            marks["undeclared"] = True
        out.append({**e, **marks} if marks else e)
    return out


def relationships(state: RegistryState, params: ConsensusParams, a: NodeRecord, b: NodeRecord,
                  counts: Callable[[str], str] | None = None) -> dict[str, Any]:
    """:func:`dgi.diversity.pair_relationships`, with what the ledger knows of the two nodes' operators."""
    who = [counts(op) if counts is not None else owner_of(state, op) for op in (a.operator_id, b.operator_id)]
    return diversity.pair_relationships(
        a, b, same_group=who[0] == who[1],
        undeclared=[op for op in (a.operator_id, b.operator_id) if params.declared_operators and silent(state, op)])


def independence_now(state: RegistryState, params: ConsensusParams, holders: dict[str, NodeRecord],
                     counts: Callable[[str], str] | None = None) -> dict[str, Any]:
    """What a workflow keeps when its last role closes (§3.1 item 4): how its contributors are related, whether
    the two solvers are independent and on what evidence, and whether the third solver is of both."""
    solvers = [holders[r] for r in ("hypothesis", "derivation")]
    main = [rec for role, rec in holders.items() if role != "corroboration"]

    def related(a: NodeRecord, b: NodeRecord) -> dict[str, Any]:
        return relationships(state, params, a, b, counts)

    out = {"diversity": diversity.describe(main, related),
           "models": {role: rec.model["model_id"] for role, rec in holders.items() if role != "corroboration"},
           "solvers": {**diversity.independence(related(*solvers)),
                       "evidence_level": evidence_level(state, [r.operator_id for r in solvers])}}
    third = holders.get("corroboration")
    if third is not None:
        out["third"] = sorted({f"{r['b']}: {reason}" for r in (diversity.independence(related(third, s)) for s in solvers)
                               for reason in r["reasons"]})
    return out

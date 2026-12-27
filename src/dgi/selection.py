"""Task-scoped role selection (ADR 0001 §4, Phase 1).

Pure, deterministic functions. Anyone holding the frozen pool, the seed and the
workflow's requirements can recompute a draw, and the registry does exactly
that before it accepts a ``roleAssignment`` or ``recordWithdrawal`` record.

The draw (ADR 0001 §4.2) is rendezvous hashing over **operators**, then over the
chosen operator's nodes::

    rank(role, o) = H(seed | workflow_id | role | o.operator_id)

The assignment is the first one, in rank order (hypothesis, then derivation,
then review), that satisfies every constraint. The same ranking is the
replacement order when a selected node withdraws (§4.3): there is never a new
draw and never a new seed.

Constraints are never relaxed silently (§4.5). When they cannot be met, the
outcome is ``insufficient``; only under the ``run_weaker`` policy does the
workflow run anyway, and then every constraint it broke is listed in
``weakened`` and travels into the synthesis record, which caps the status.

Phase 1 limits, stated rather than hidden:

* the seed comes from a stand-in beacon: round *r* is ``H(beacon_seed | r)``,
  recorded in the ledger. Like a real beacon (for example drand) its values do
  not depend on the ledger's contents, so a requester cannot steer them by
  choosing what to register. Unlike one, anyone who knows the beacon seed can
  compute every future round, so it is **not manipulation-resistant**
  (``RANDOMNESS_SOURCE``);
* operator independence is only **declared** (ADR 0001 §7): one person may run
  every "operator" in a local pool.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass, field
from fractions import Fraction
from math import comb
from types import SimpleNamespace
from typing import Any

from . import diversity
from .affiliations import owner

SELECTION_PROTOCOL = "protocol:role-selection:v1"
RANDOMNESS_SOURCE = "local-standin-beacon"
ROLES = ("hypothesis", "derivation", "review")
# Drawn only when a workflow's acceptance policy needs a third independent solver for an agreed
# answer (ADR 0005), after the other three roles have contributed. Not part of the draw of ROLES.
CORROBORATION = "corroboration"
MODES = ("fixed", "random", "constrained", "eligible", "eligible_contributors", "paired_contributors",
         "complementary_pairs", "rescue_pairs")
ELIGIBLE_MODES = ("eligible", "eligible_contributors", "paired_contributors",
                  "complementary_pairs", "rescue_pairs")  # modes with reviewer eligibility
CONTRIBUTOR_MODES = ("eligible_contributors", "paired_contributors",
                     "complementary_pairs", "rescue_pairs")  # modes with contributor eligibility
PAIRED_MODES = ("paired_contributors", "complementary_pairs", "rescue_pairs")  # modes with F's paired contributor rule
CO_FAILURE_MODES = ("complementary_pairs", "rescue_pairs")  # pools carry the co-failure records
INDEPENDENCE_LEVELS = ("default", "strict")
POLICIES = ("wait", "run_weaker", "cancel")
TASK_KINDS = ("math", "code", "general")
# Config role names accepted for fixed assignment; "synthesis" is the pre-ADR name of
# the node that also produced the derivation.
FIXED_ROLE_ALIASES = {"hypothesis": "hypothesis", "derivation": "derivation", "synthesis": "derivation",
                      "review": "review"}

# Constraint names, as they appear in ledger records.
C_CAPABILITY = "capability_match"
C_DISTINCT_NODES = "distinct_nodes"
C_DER_OPERATOR = "derivation_operator_differs_from_hypothesis"
C_REV_OPERATOR = "review_operator_differs_from_hypothesis"
C_ALL_OPERATORS = "all_operators_distinct"
C_DER_INDEPENDENT = "derivation_independent_of_hypothesis"
C_REVIEWER_ELIGIBLE = "reviewer_eligible"
C_CONTRIBUTOR_ELIGIBLE = "contributor_eligible"
# Configuration G (ADR 0001 §16): a preference, never a requirement.
C_PAIR_UNCORRELATED = "derivation_errors_not_correlated_with_hypothesis"
# Configuration H (ADR 0001 §19): a preference, never a requirement.
C_PAIR_RESCUES = "derivation_not_shown_to_rescue_hypothesis_worse"
# Not a constraint on an assignment but on the pool: fewer than the minimum number of
# operators have a node eligible to solve (ADR 0001 §14.2, item 3).
C_CONTRIBUTOR_POOL = "contributor_pool"

STRUCTURAL = (C_CAPABILITY, C_DISTINCT_NODES)  # never weakened
# The liveness gate (ADR 0004): a node whose roles moved on without its answer in more
# than ``max_missed_permille`` of its role grants, once it has ``min_assigned`` of them, is
# not drawn. Content-blind: every kind of task and every role counts the same.
LIVENESS_DEFAULT = {"min_assigned": 20, "max_missed_permille": 250}
# A node over the gate is tried again, one role at a time, once this many heights have passed since its last
# liveness event (ADR 0012 §3.1 item 4). So one that never answers costs a deadline once in a while, not in
# every workflow.
LIVENESS_REST = 1_000
MIN_LIVE_OPERATORS = 3  # one per role: below this the gate re-admits nodes


# The shortest deadline a workflow may set (ADR 0007 §10.6.3 item 9): the grant becomes final,
# the operation reaches the validators before their next precommit, and it is forced into the
# block after.
MIN_DEADLINE = 3


@dataclass(frozen=True)
class SelectionConfig:
    """The ``[selection]`` table of a federation config.

    ``mode`` is one of the four configurations of the ADR 0001 §9.1 experiment:

    * ``fixed`` (A): roles come from the config's ``role`` fields, as before ADR 0001;
    * ``random`` (B): the draw, with only the structural constraints;
    * ``constrained`` (C): the draw with the §4.4 independence constraints;
    * ``eligible`` (D): C plus reviewer eligibility from performance records;
    * ``eligible_contributors`` (E): D plus contributor eligibility for the two solving
      roles (ADR 0001 §14, Amendment 1);
    * ``paired_contributors`` (F): D plus the revised contributor rule of ADR 0001 §14.7:
      a node is judged against its co-solvers on the same tasks, excluded only when
      a sign test shows it is weaker, and re-admitted to keep the minimum pool.
      The default since ADR 0001 §14.8.
    * ``complementary_pairs`` (G): F plus a preference against pairs whose errors are
      correlated: the derivation contributor is drawn, where the pool allows, from nodes
      whose past answers did not fail together with the hypothesis contributor's more
      often than chance (ADR 0001 §16). An experiment configuration.
    """

    mode: str = "paired_contributors"  # the default since ADR 0001 §14.8
    independence: str = "default"
    insufficient_policy: str = "run_weaker"
    seed_delay: int = 1
    beacon_seed: str = ""  # stand-in beacon seed; empty: the network id
    reviewer_min_reviews: int = 10
    reviewer_max_missed_permille: int = 700
    reviewer_max_false_rejection_permille: int = 300
    contributor_min_contributions: int = 20
    contributor_min_right_permille: int = 300
    contributor_min_operators: int = 3
    contributor_paired_min_discordant: int = 10
    contributor_paired_max_p_permille: int = 50
    pair_min_pairs: int = 20
    pair_max_p_permille: int = 50
    rescue_min_failures: int = 5  # fixed before any run of H (ADR 0001 §19.2)
    rescue_max_p_permille: int = 50
    fixed_roles: dict[str, str] = field(default_factory=dict)  # role -> node_id; mode "fixed" only
    acceptance: str = "default"  # the acceptance policy, by name (ADR 0003, dgi.acceptance.POLICIES)
    deadline: int | None = None  # ledger heights a role holder has to contribute (ADR 0004); None: GRANT_TTL
    liveness_min_assigned: int = LIVENESS_DEFAULT["min_assigned"]
    liveness_max_missed_permille: int = LIVENESS_DEFAULT["max_missed_permille"]

    def __post_init__(self) -> None:
        for name, value, options in (("mode", self.mode, MODES), ("independence", self.independence,
                                                                    INDEPENDENCE_LEVELS),
                                     ("insufficient_policy", self.insufficient_policy, POLICIES)):
            if value not in options:
                raise ValueError(f"selection.{name} must be one of {options}, not {value!r}")
        from . import acceptance

        acceptance.named(self.acceptance)  # raises on an unknown policy
        if self.deadline is not None and self.deadline < MIN_DEADLINE:
            raise ValueError(f"selection.deadline must be at least {MIN_DEADLINE} ledger heights "
                             "(ADR 0007 §10.6.3 item 9)")
        if self.mode == "fixed" and set(self.fixed_roles) != set(ROLES):
            raise ValueError("selection mode 'fixed' needs one node per role "
                             "(nodes with role = hypothesis, review and derivation/synthesis)")

    def requirements(self, task_kind: str) -> dict[str, Any]:
        req: dict[str, Any] = {"mode": self.mode, "independence": self.independence,
                               "insufficient_policy": self.insufficient_policy, "task_kind": task_kind}
        if self.mode == "fixed":
            req["fixed_roles"] = dict(self.fixed_roles)
        if self.mode in ELIGIBLE_MODES:
            req["reviewer_eligibility"] = {
                "min_reviews": self.reviewer_min_reviews,
                "max_missed_permille": self.reviewer_max_missed_permille,
                "max_false_rejection_permille": self.reviewer_max_false_rejection_permille}
        if self.mode == "eligible_contributors":
            req["contributor_eligibility"] = {
                "min_contributions": self.contributor_min_contributions,
                "min_right_permille": self.contributor_min_right_permille,
                "min_operators": self.contributor_min_operators}
        if self.mode in PAIRED_MODES:
            req["paired_contributor_eligibility"] = {
                "min_discordant": self.contributor_paired_min_discordant,
                "max_p_permille": self.contributor_paired_max_p_permille,
                "min_operators": self.contributor_min_operators}
        if self.mode == "complementary_pairs":
            req["pair_complementarity"] = {"min_pairs": self.pair_min_pairs,
                                           "max_p_permille": self.pair_max_p_permille}
        if self.mode == "rescue_pairs":
            req["pair_rescue"] = {"min_failures": self.rescue_min_failures,
                                  "max_p_permille": self.rescue_max_p_permille}
        if self.acceptance != "default":
            # The rules themselves go in the ledger, not only a name. The default is left out,
            # so registrations (and their hashes) written before ADR 0003 are unchanged.
            from . import acceptance

            req["acceptance"] = acceptance.named(self.acceptance)
        # ADR 0004. Both are left out at their defaults, so registrations (and their hashes)
        # written before it are unchanged.
        if self.deadline is not None:
            req["deadline"] = self.deadline
        liveness = {"min_assigned": self.liveness_min_assigned,
                    "max_missed_permille": self.liveness_max_missed_permille}
        if liveness != LIVENESS_DEFAULT:
            req["liveness"] = liveness
        return req


def constraints_for(requirements: dict[str, Any]) -> list[str]:
    """The constraints a workflow's requirements impose, in a fixed order."""
    mode, independence = requirements["mode"], requirements["independence"]
    out = list(STRUCTURAL)
    if mode in ("fixed", "constrained") + ELIGIBLE_MODES:
        # Fixed assignment is judged by the same rules as a draw, so a config that
        # breaks them is labelled weaker rather than passed off as constrained.
        out += [C_DER_OPERATOR, C_REV_OPERATOR]
        if independence == "strict":
            out += [C_ALL_OPERATORS, C_DER_INDEPENDENT]
    if mode in ELIGIBLE_MODES:
        out.append(C_REVIEWER_ELIGIBLE)
    if mode in CONTRIBUTOR_MODES:
        out.append(C_CONTRIBUTOR_ELIGIBLE)
    return out


def preferences_for(requirements: dict[str, Any]) -> list[str]:
    """Constraints the draw tries first and drops, without weakening anything, if the pool cannot meet them.

    Under default independence an independent derivation contributor is not
    required (without one the outcome can be at most ``supported``, ADR 0001
    §4.4), but the draw looks for one first, so that ``reproduced`` stays
    reachable whenever the pool allows it.
    """
    prefs = []
    if requirements["mode"] in ("constrained",) + ELIGIBLE_MODES and requirements["independence"] == "default":
        prefs.append(C_DER_INDEPENDENT)
    if requirements["mode"] == "complementary_pairs":
        prefs.append(C_PAIR_UNCORRELATED)  # dropped first if the pool cannot meet both
    if requirements["mode"] == "rescue_pairs":
        prefs.append(C_PAIR_RESCUES)  # dropped first if the pool cannot meet both
    return prefs


def rank_key(seed: str, workflow_id: str, role: str, key: str) -> str:
    return hashlib.sha256(f"DGI-ROLE-DRAW|{seed}|{workflow_id}|{role}|{key}".encode()).hexdigest()


# ---------------------------------------------------------------------------
# Pool entries
# ---------------------------------------------------------------------------

def _ticket(entry: dict[str, Any]) -> str:
    """What the entry is drawn as: its operator, or its operator's group when the pool was frozen."""
    return owner(entry["operator_id"], entry.get("group"))


def _owner(entry: dict[str, Any]) -> str:
    """What the entry counts as now (:func:`dgi.affiliations.pool_now`), wherever a rule asks for different
    operators (ADR 0014 §3.1 items 3 and 4)."""
    return entry.get("owner", _ticket(entry))


def _all_of(pool: list[dict[str, Any]], operators: Iterable[str]) -> set[str]:
    """These operators, and every other of the pool with an owner of theirs."""
    ops = set(operators)
    theirs = {_owner(e) for e in pool if e["operator_id"] in ops}
    return ops | {e["operator_id"] for e in pool if _owner(e) in theirs}


def _regrouped(pool: list[dict[str, Any]], result: dict[str, Any]) -> None:
    """Name in the result who counts as something else than when the pool was frozen, if anyone does, so that the
    draw can be computed again from its record and the pool."""
    if changed := {e["operator_id"]: e["owner"] for e in pool if "owner" in e}:
        result["regrouped"] = changed


def _as_record(entry: dict[str, Any]) -> SimpleNamespace:
    """The attributes :func:`dgi.diversity.pair_relationships` reads."""
    return SimpleNamespace(node_id=entry["node_id"], operator_id=entry["operator_id"], model=entry["model"],
                           runtime_provenance_id=entry["runtime_provenance_id"],
                           infrastructure=entry["infrastructure"])


def independent(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """``diversity.independence`` stays the single definition (ADR 0001 §4.4)."""
    return diversity.independence(diversity.pair_relationships(
        _as_record(a), _as_record(b), same_group=_owner(a) == _owner(b),
        undeclared=[e["operator_id"] for e in (a, b) if e.get("undeclared")]))


def reviewer_eligible(entry: dict[str, Any], requirements: dict[str, Any]) -> bool:
    """Published, deterministic thresholds (ADR 0001 §6.3); not a ranking.

    Evidence comes from reviews of hypotheses that got a *definitive* objective
    result (Phase 1's stand-in for hidden calibration tasks), kept per kind of
    task. The two error rates are judged separately, each over the cases where
    it can occur, because one rate over all reviews flatters a reviewer that
    accepts everything whenever most hypotheses happen to be right:

    * missed errors: wrong hypotheses not rejected (accepted, or "unclear");
    * false rejections: right hypotheses rejected.

    A rate counts only once it rests on ``min_reviews`` cases. Until then the
    node is a newcomer for that rate: eligible for default workflows, so it
    can build a record, but not for strict ones.
    """
    rules = requirements["reviewer_eligibility"]
    rec = entry.get("review_records", {}).get(requirements["task_kind"], {})
    get = lambda k: rec.get(k, 0)
    wrong_seen = get("correct_rejections") + get("missed_errors") + get("unclear_on_wrong")
    right_seen = get("false_rejections") + get("correct_accepts") + get("unclear_on_right")
    checks = ((wrong_seen, get("missed_errors") + get("unclear_on_wrong"), rules["max_missed_permille"]),
              (right_seen, get("false_rejections"), rules["max_false_rejection_permille"]))
    for seen, bad, limit in checks:
        if seen < rules["min_reviews"]:
            if requirements["independence"] == "strict":
                return False
            continue
        if bad * 1000 > limit * seen:
            return False
    return True


def contributor_eligible(entry: dict[str, Any], requirements: dict[str, Any]) -> bool:
    """May this node be drawn for hypothesis or derivation? (ADR 0001 §14.2.)

    A published threshold, not a ranking. The evidence is the node's contribution
    records for this kind of task, hypothesis and derivation pooled (both are an
    independent solution of the task), counting only contributions whose objective
    check was definitive: failed, or passed a complete check. Until the node has
    ``min_contributions`` of them it is a newcomer: eligible for default workflows,
    so it can build a record, and not for strict ones.
    """
    rules = requirements["contributor_eligibility"]
    records = entry.get("contribution_records", {})
    right = wrong = 0
    for role in ("hypothesis", "derivation"):
        rec = records.get(role, {}).get(requirements["task_kind"], {})
        right += rec.get("passed_complete_check", 0) + rec.get("sealed_right", 0)  # sealed: ADR 0001 §18
        wrong += rec.get("failed_check", 0) + rec.get("sealed_wrong", 0)
    if right + wrong < rules["min_contributions"]:
        return requirements["independence"] != "strict"
    return right * 1000 >= rules["min_right_permille"] * (right + wrong)


def contributor_pool_met(pool: list[dict[str, Any]], requirements: dict[str, Any]) -> bool:
    """Do enough distinct operators (or groups of them) have a node eligible to solve this kind of task?

    A draw over fewer is a fixed assignment that anyone can predict (ADR 0001 §14.2, item 3).
    """
    kind = requirements["task_kind"]
    operators = {_owner(e) for e in pool
                 if kind in e["capabilities"] and contributor_eligible(e, requirements)}
    return len(operators) >= requirements["contributor_eligibility"]["min_operators"]


# Configuration F: the revised rule (ADR 0001 §14.7)

def paired_record(entry: dict[str, Any], task_kind: str) -> tuple[int, int]:
    """(won, lost): workflows where the node was right and its co-solver wrong, and the reverse.

    Only workflows where both answers got a definitive objective result count
    (:mod:`dgi.records`, ``pairing``). Both answers solve the same task, so task
    difficulty cancels out: a run of hard tasks lowers every node's share of right
    answers, but not its record against the node it was paired with.

    Withdrawals, answers not given and missed deadlines never count here: they are
    liveness events, not results (ADR 0004, which replaces ADR 0001 §15's lost pair).
    The liveness gate (:func:`live_pool`) is what keeps them from paying off.
    """
    rec = entry.get("pairing_records", {}).get(task_kind, {})
    return rec.get("won", 0), rec.get("lost", 0)


def sign_test_p(won: int, lost: int) -> Fraction:
    """Exact one-sided sign test: the chance of ``won`` or fewer wins in ``won + lost``
    even contests. Kept as an exact fraction, so every member computes the same result."""
    n = won + lost
    return Fraction(sum(comb(n, i) for i in range(won + 1)), 2 ** n)


def paired_excluded(entry: dict[str, Any], requirements: dict[str, Any]) -> bool:
    """Does the node's paired record show, on its own, that it is the weaker solver?

    A published test, not a ranking: with at least ``min_discordant`` decided pairs,
    the node is excluded when the one-sided sign test gives p <= ``max_p_permille``/1000.
    Below ``min_discordant`` it is a newcomer: eligible for default workflows, not for
    strict ones.
    """
    rules = requirements["paired_contributor_eligibility"]
    won, lost = paired_record(entry, requirements["task_kind"])
    if won + lost < rules["min_discordant"]:
        return requirements["independence"] == "strict"
    return sign_test_p(won, lost) * 1000 <= rules["max_p_permille"]


def paired_eligible(pool: list[dict[str, Any]], requirements: dict[str, Any]) -> tuple[set[str], list[str]]:
    """The node ids eligible to solve, and those re-admitted to keep the minimum pool.

    If fewer than ``min_operators`` operators have an eligible node, excluded nodes are
    re-admitted (default independence only) in order of the weakest evidence against
    them: the highest sign-test p first, then node id, until the minimum is met. Strict
    workflows re-admit no one. If the minimum still cannot be met, the set falls short
    and the caller reports ``contributor_pool``.
    """
    rules = requirements["paired_contributor_eligibility"]
    kind = requirements["task_kind"]
    capable = [e for e in pool if kind in e["capabilities"]]
    eligible = {e["node_id"] for e in capable if not paired_excluded(e, requirements)}
    readmitted: list[str] = []

    def operators() -> int:
        return len({_owner(e) for e in capable if e["node_id"] in eligible})

    if operators() < rules["min_operators"] and requirements["independence"] == "default":
        waiting = sorted((e for e in capable if e["node_id"] not in eligible),
                         key=lambda e: (-sign_test_p(*paired_record(e, kind)), e["node_id"]))
        for e in waiting:
            if operators() >= rules["min_operators"]:
                break
            if _owner(e) in {_owner(x) for x in capable if x["node_id"] in eligible}:
                continue  # its operator already counts: re-admitting it would not widen the draw
            eligible.add(e["node_id"])
            readmitted.append(e["node_id"])
    return eligible, readmitted


# Configuration G: pairs whose errors are correlated (ADR 0001 §16)

def co_failure_record(a: dict[str, Any], b: dict[str, Any], task_kind: str) -> tuple[int, int, int, int]:
    """(pairs, a wrong, b wrong, both wrong) over the workflows where ``a`` and ``b`` were the two
    solvers and both answers got a definitive objective result (:mod:`dgi.records`, ``co_failure``)."""
    rec = a.get("co_failure_records", {}).get(b["node_id"], {}).get(task_kind, {})
    return rec.get("pairs", 0), rec.get("self_wrong", 0), rec.get("other_wrong", 0), rec.get("both_wrong", 0)


def co_failure_p(pairs: int, a_wrong: int, b_wrong: int, both_wrong: int) -> Fraction:
    """Exact one-sided test (Fisher's, on the 2x2 table of right and wrong answers) that the two
    nodes fail together more often than their own error counts make chance: the probability of
    ``both_wrong`` or more shared failures, given how often each was wrong. An exact fraction."""
    total = comb(pairs, b_wrong)
    if total == 0:
        return Fraction(1)
    top = min(a_wrong, b_wrong)
    return Fraction(sum(comb(a_wrong, k) * comb(pairs - a_wrong, b_wrong - k)
                        for k in range(both_wrong, top + 1)), total)


def rescue_p(n_d: int, s_d: int, n_rest: int, s_rest: int) -> Fraction:
    """Exact one-sided test (Fisher's) that partner d rescues a hypothesis node less often than its
    other partners: over the workflows where the hypothesis node was wrong, d was right ``s_d`` times
    in ``n_d``, the others ``s_rest`` in ``n_rest``. The probability of ``s_d`` or fewer rescues by d,
    given the totals. An exact fraction (ADR 0001 §19)."""
    n, k = n_d + n_rest, s_d + s_rest
    total = comb(n, n_d)
    if total == 0:
        return Fraction(1)
    return Fraction(sum(comb(k, x) * comb(n - k, n_d - x) for x in range(max(0, n_d - (n - k)), min(s_d, k) + 1)),
                    total)


def poor_rescuer(h: dict[str, Any], d: dict[str, Any], requirements: dict[str, Any]) -> bool:
    """Configuration H (ADR 0001 §19): do the records show that ``d`` rescues ``h`` less often than
    ``h``'s other partners do? Read from ``h``'s co-failure records: over the workflows where the two
    solved together and ``h`` was wrong, how often ``d`` was right. A published test, not a score:
    with at least ``min_failures`` such workflows, p <= ``max_p_permille``/1000."""
    rules, kind = requirements["pair_rescue"], requirements["task_kind"]
    recs = h.get("co_failure_records", {})

    def counts(node_id: str) -> tuple[int, int]:
        rec = recs.get(node_id, {}).get(kind, {})
        wrong = rec.get("self_wrong", 0)
        return wrong, wrong - rec.get("both_wrong", 0)

    n_d, s_d = counts(d["node_id"])
    if n_d < rules["min_failures"]:
        return False
    rest = [counts(other) for other in recs if other != d["node_id"]]
    n_rest, s_rest = sum(x[0] for x in rest), sum(x[1] for x in rest)
    return rescue_p(n_d, s_d, n_rest, s_rest) * 1000 <= rules["max_p_permille"]


def poor_rescuers(pool: list[dict[str, Any]], requirements: dict[str, Any]) -> list[str]:
    """Every ordered pair of the pool the test shows to rescue poorly, as ``h>d``: recorded with the draw."""
    ids = sorted(pool, key=lambda e: e["node_id"])
    return [f"{h['node_id']}>{d['node_id']}" for h in ids for d in ids
            if h is not d and poor_rescuer(h, d, requirements)]


def correlated(a: dict[str, Any], b: dict[str, Any], requirements: dict[str, Any]) -> bool:
    """Do the two nodes' past answers show errors that coincide beyond chance? A published test,
    not a score: with at least ``min_pairs`` shared workflows, p <= ``max_p_permille``/1000."""
    rules = requirements["pair_complementarity"]
    pairs, a_wrong, b_wrong, both = co_failure_record(a, b, requirements["task_kind"])
    if pairs < rules["min_pairs"]:
        return False
    return co_failure_p(pairs, a_wrong, b_wrong, both) * 1000 <= rules["max_p_permille"]


def correlated_pairs(pool: list[dict[str, Any]], requirements: dict[str, Any]) -> list[str]:
    """Every pair of the pool the test shows to be correlated, as ``a|b``: recorded with the draw."""
    ids = sorted(pool, key=lambda e: e["node_id"])
    return [f"{a['node_id']}|{b['node_id']}" for i, a in enumerate(ids) for b in ids[i + 1:]
            if correlated(a, b, requirements)]


def violations(assignment: dict[str, dict[str, Any]], constraints: Iterable[str],
               requirements: dict[str, Any]) -> list[str]:
    """Constraints a (possibly partial) assignment breaks, in the given order."""
    kind = requirements["task_kind"]
    h, d, r = (assignment.get(role) for role in ROLES)
    out = []
    for c in constraints:
        bad = False
        if c == C_CAPABILITY:
            bad = any(e is not None and kind not in e["capabilities"] for e in (h, d, r))
        elif c == C_DISTINCT_NODES:
            ids = [e["node_id"] for e in (h, d, r) if e is not None]
            bad = len(ids) != len(set(ids))
        elif c == C_DER_OPERATOR:
            bad = h is not None and d is not None and _owner(h) == _owner(d)
        elif c == C_REV_OPERATOR:
            bad = h is not None and r is not None and _owner(h) == _owner(r)
        elif c == C_ALL_OPERATORS:
            ops = [_owner(e) for e in (h, d, r) if e is not None]
            bad = len(ops) != len(set(ops))
        elif c == C_DER_INDEPENDENT:
            bad = h is not None and d is not None and not independent(h, d)["established"]
        elif c == C_REVIEWER_ELIGIBLE:
            bad = r is not None and not reviewer_eligible(r, requirements)
        elif c == C_PAIR_UNCORRELATED:
            bad = h is not None and d is not None and correlated(h, d, requirements)
        elif c == C_PAIR_RESCUES:
            bad = h is not None and d is not None and poor_rescuer(h, d, requirements)
        elif c == C_CONTRIBUTOR_ELIGIBLE:
            if requirements["mode"] in PAIRED_MODES:
                # Set by _annotate: paired eligibility depends on the whole pool.
                bad = any(e is not None and not e["solver_eligible"] for e in (h, d))
            else:
                bad = any(e is not None and not contributor_eligible(e, requirements) for e in (h, d))
        else:
            raise ValueError(f"unknown constraint {c!r}")
        if bad:
            out.append(c)
    return out


# ---------------------------------------------------------------------------
# The draw
# ---------------------------------------------------------------------------

def liveness_rate(entry: dict[str, Any]) -> tuple[int, int]:
    """(missed, assigned): the node's liveness events and role grants (ADR 0004, :mod:`dgi.records`)."""
    rec = entry.get("liveness_records", {})
    return sum(rec.get(k, 0) for k in ("withdrawn", "no_answer", "missed_deadline", "withheld_answer")), \
        rec.get("assigned", 0)


def live_excluded(entry: dict[str, Any], requirements: dict[str, Any]) -> bool:
    rules = requirements.get("liveness", LIVENESS_DEFAULT)
    missed, assigned = liveness_rate(entry)
    return assigned >= rules["min_assigned"] and missed * 1000 > rules["max_missed_permille"] * assigned


def live_pool(pool: list[dict[str, Any]], requirements: dict[str, Any],
              on_trial: frozenset[str] = frozenset()) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """The liveness gate (ADR 0004): the pool to draw from, the node ids left out, and those re-admitted.

    A published threshold on how often a node's roles moved on without its answer, not a
    judgement of its answers. A left-out node in ``on_trial`` is re-admitted: it may earn its way
    back, one role at a time (ADR 0012 §3.1 item 4). If fewer than ``MIN_LIVE_OPERATORS`` operators are left, left-out
    nodes are re-admitted, the lowest share of missed roles first (then node id), until the
    minimum is met. A fixed assignment is never gated: it has no draw to keep a node out of.
    """
    if requirements["mode"] == "fixed":
        return pool, [], []
    out = {e["node_id"] for e in pool if live_excluded(e, requirements)}
    readmitted = sorted(out & on_trial)
    out -= on_trial
    if out:
        def operators() -> set[str]:
            return {_owner(e) for e in pool if e["node_id"] not in out}

        waiting = sorted((e for e in pool if e["node_id"] in out),
                         key=lambda e: (Fraction(*liveness_rate(e)), e["node_id"]))
        for e in waiting:
            if len(operators()) >= MIN_LIVE_OPERATORS:
                break
            if _owner(e) in operators():
                continue
            out.discard(e["node_id"])
            readmitted.append(e["node_id"])
    return [e for e in pool if e["node_id"] not in out], sorted(out), readmitted


def rankings(pool: list[dict[str, Any]], seed: str, workflow_id: str) -> dict[str, list[str]]:
    """Per role: operators, or groups of them, in rank order (lowest hash first), each with one ticket however many
    operators it holds. Also the replacement order."""
    operators = sorted({_ticket(e) for e in pool})
    return {role: sorted(operators, key=lambda o: rank_key(seed, workflow_id, role, o)) for role in ROLES}


def _candidates(pool: list[dict[str, Any]], seed: str, workflow_id: str, role: str,
                ranking: list[str], excluded: set[str]) -> list[dict[str, Any]]:
    """Nodes for a role, ordered by the rank of their operator or group, then by node rank within it."""
    out = []
    for ticket in ranking:
        nodes = [e for e in pool if _ticket(e) == ticket and e["operator_id"] not in excluded
                 and role not in e.get("barred", ())]
        out += sorted(nodes, key=lambda e: rank_key(seed, workflow_id, role, e["node_id"]))
    return out


def _search(pool, seed, workflow_id, ranks, constraints, requirements, fixed: dict[str, dict[str, Any]],
            excluded: set[str]) -> dict[str, dict[str, Any]] | None:
    """First assignment in rank order (lexicographic over roles) satisfying ``constraints``."""
    options = []
    for role in ROLES:
        if role in fixed:
            options.append([fixed[role]])
        else:
            options.append(_candidates(pool, seed, workflow_id, role, ranks[role], excluded))

    def extend(i: int, partial: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]] | None:
        if i == len(ROLES):
            return partial
        for entry in options[i]:
            trial = {**partial, ROLES[i]: entry}
            if not violations(trial, constraints, requirements):
                found = extend(i + 1, trial)
                if found is not None:
                    return found
        return None

    return extend(0, {})


def _preferred_search(pool, seed, workflow_id, ranks, constraints, requirements, fixed, excluded):
    """Try the preferences, dropping the last first: all of them, then all but the last, ..., then none."""
    prefs = preferences_for(requirements)
    for k in range(len(prefs), 0, -1):
        found = _search(pool, seed, workflow_id, ranks, constraints + prefs[:k], requirements, fixed, excluded)
        if found is not None:
            return found
    return _search(pool, seed, workflow_id, ranks, constraints, requirements, fixed, excluded)


def _summary(assignment: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    return [{"role": role, "node_id": assignment[role]["node_id"], "operator_id": assignment[role]["operator_id"]}
            for role in ROLES]


def _notes(assignment: dict[str, dict[str, Any]] | None) -> list[str]:
    if not assignment:
        return []
    ind = independent(assignment["hypothesis"], assignment["derivation"])
    if ind["established"]:
        return []
    return ["hypothesis and derivation contributors are not established as independent ("
            + "; ".join(ind["reasons"]) + "): the outcome can be at most 'supported'"]


def _skip(pool: list[dict[str, Any]], excluded_nodes: frozenset[str], barred: dict[str, tuple[str, ...]],
          roles: tuple[str, ...], result: dict[str, Any]) -> list[dict[str, Any]]:
    """Leave out the nodes of the frozen pool that the validators have suspended (ADR 0007 §36.3 item 7,
    ADR 0012 §3.1 item 2), and those kept out of every role in ``roles``. One kept out of some of them stays, marked
    with those ``barred``: by its operator when the pool was frozen, or by the validators now (ADR 0012 §3.2). The
    result names either only when there are some, so draws without them are unchanged."""
    skipped = sorted(e["node_id"] for e in pool if e["node_id"] in excluded_nodes)
    if skipped:
        result["inactive_nodes"] = skipped
    out, named = [], {}
    for e in pool:
        kept_out = {*e.get("barred", ()), *barred.get(e["node_id"], ())} & set(roles)
        if kept_out:
            named[e["node_id"]] = sorted(kept_out)
        if e["node_id"] not in excluded_nodes and kept_out != set(roles):
            out.append({**e, "barred": sorted(kept_out)} if kept_out else e)
    if named:
        result["barred_roles"] = named
    return out


def draw(pool: list[dict[str, Any]], seed: str, workflow_id: str, requirements: dict[str, Any],
         excluded_nodes: frozenset[str] = frozenset(), on_trial: frozenset[str] = frozenset(),
         barred: dict[str, tuple[str, ...]] | None = None) -> dict[str, Any]:
    """Compute the role assignment for a workflow. Pure and deterministic. ``excluded_nodes``: nodes
    of the pool that the validators have suspended, which keep their place in the rankings but are not
    drawn. ``on_trial``: nodes over the liveness gate that may be drawn all the same. ``barred``: node -> the
    roles that the validators keep it out of."""
    constraints = constraints_for(requirements)
    ranks = rankings(pool, seed, workflow_id)
    result: dict[str, Any] = {"constraints_applied": constraints, "preferences": preferences_for(requirements),
                              "rankings": ranks, "weakened": [], "unmet": []}
    _regrouped(pool, result)
    pool = _skip(pool, excluded_nodes, barred or {}, ROLES, result)
    # The liveness gate first, so that F's minimum pool and re-admission count only nodes
    # that can be drawn (ADR 0004).
    pool = _gate(pool, requirements, result, on_trial)
    pool, readmitted = _annotate(pool, requirements)
    if readmitted is not None:
        result["readmitted"] = readmitted
    if requirements["mode"] == "complementary_pairs":
        result["correlated_pairs"] = correlated_pairs(pool, requirements)
    if requirements["mode"] == "rescue_pairs":
        result["poor_rescuers"] = poor_rescuers(pool, requirements)
    by_id = {e["node_id"]: e for e in pool}

    if requirements["mode"] == "fixed":
        fixed_ids = requirements["fixed_roles"]
        missing = [f"{role}: node {fixed_ids[role]} is not an Active node at the pool height"
                   for role in ROLES if fixed_ids[role] not in by_id]
        missing += [f"{role}: node {fixed_ids[role]} is contained" for role in ROLES
                    if role in by_id.get(fixed_ids[role], {}).get("barred", ())]
        if missing:
            return {**result, "outcome": "insufficient", "assignments": [], "unmet": missing, "notes": []}
        chosen: dict[str, dict[str, Any]] | None = {role: by_id[fixed_ids[role]] for role in ROLES}
        broken = violations(chosen, constraints, requirements)
    else:
        searched, pool_broken = _pool_rules(pool, constraints, requirements)
        chosen = _preferred_search(pool, seed, workflow_id, ranks, searched, requirements, {}, set())
        broken = []
        if chosen is None:
            # Which constraints stand in the way: the ones the structural-only draw breaks.
            chosen = _search(pool, seed, workflow_id, ranks, list(STRUCTURAL), requirements, {}, set())
            broken = violations(chosen, searched, requirements) if chosen else list(STRUCTURAL)
        broken = pool_broken + broken

    return _finish(result, chosen, broken, requirements)


def _gate(pool: list[dict[str, Any]], requirements: dict[str, Any], result: dict[str, Any],
          on_trial: frozenset[str]) -> list[dict[str, Any]]:
    """Apply the liveness gate; record it in ``result`` only when it left a node out or re-admitted one,
    so draws over pools without liveness events are unchanged (ADR 0004)."""
    live, out, back = live_pool(pool, requirements, on_trial)
    if out or back:
        result["liveness_excluded"] = out
        result["liveness_readmitted"] = back
    return live


def _can_solve(pool: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The nodes not kept out of both solving roles: only they count towards a pool of solvers."""
    return [e for e in pool if not {"hypothesis", "derivation"} <= set(e.get("barred", ()))]


def _annotate(pool: list[dict[str, Any]],
              requirements: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str] | None]:
    """Configuration F: mark each entry ``solver_eligible`` (a copy; the frozen pool is unchanged).

    Returns the pool to search and the re-admitted node ids, or ``None`` for other modes.
    """
    if requirements["mode"] not in PAIRED_MODES:
        return pool, None
    eligible, readmitted = paired_eligible(_can_solve(pool), requirements)
    return [{**e, "solver_eligible": e["node_id"] in eligible} for e in pool], readmitted


def _pool_rules(pool: list[dict[str, Any]], constraints: list[str],
                requirements: dict[str, Any]) -> tuple[list[str], list[str]]:
    """The constraints to search with, and the pool-level constraints already broken.

    When too few operators are eligible to solve, the contributor threshold is not
    applied to the few that are left: ``contributor_pool`` is reported as unmet, and
    under ``run_weaker`` the draw runs without the threshold and is labelled weaker.
    Under F the pool is short only if re-admission (``paired_eligible``) cannot fill it.
    """
    if C_CONTRIBUTOR_ELIGIBLE not in constraints:
        return constraints, []
    if requirements["mode"] in PAIRED_MODES:
        kind = requirements["task_kind"]
        ops = {_owner(e) for e in pool if kind in e["capabilities"] and e["solver_eligible"]}
        met = len(ops) >= requirements["paired_contributor_eligibility"]["min_operators"]
    else:
        met = contributor_pool_met(_can_solve(pool), requirements)
    if not met:
        return [c for c in constraints if c != C_CONTRIBUTOR_ELIGIBLE], [C_CONTRIBUTOR_POOL]
    return constraints, []


def _finish(result: dict[str, Any], chosen: dict[str, dict[str, Any]] | None, broken: list[str],
            requirements: dict[str, Any]) -> dict[str, Any]:
    if chosen is None or any(c in STRUCTURAL for c in broken):
        unmet = broken or list(STRUCTURAL)
        return {**result, "outcome": "insufficient", "assignments": [], "unmet": unmet, "notes": []}
    if not broken:
        return {**result, "outcome": "assigned", "assignments": _summary(chosen), "notes": _notes(chosen)}
    if requirements["insufficient_policy"] == "run_weaker":
        return {**result, "outcome": "assigned_weaker", "assignments": _summary(chosen), "weakened": broken,
                "notes": _notes(chosen)}
    return {**result, "outcome": "insufficient", "assignments": [], "unmet": broken, "notes": []}


def replacement(pool: list[dict[str, Any]], seed: str, workflow_id: str, requirements: dict[str, Any],
                current: list[dict[str, str]], role: str, excluded_operators: set[str],
                excluded_nodes: frozenset[str] = frozenset(),
                on_trial: frozenset[str] = frozenset(),
                barred: dict[str, tuple[str, ...]] | None = None) -> dict[str, Any]:
    """Deterministic replacement for ``role`` (ADR 0001 §4.3).

    The next operator in the role's ranking that satisfies the constraints given
    the other roles. The operator of a node whose role moved on (a withdrawal, no answer or a
    missed deadline, ADR 0004) is excluded from the whole workflow, with the rest of its group.
    """
    constraints = constraints_for(requirements)
    ranks = rankings(pool, seed, workflow_id)
    result: dict[str, Any] = {"constraints_applied": constraints, "preferences": preferences_for(requirements),
                              "weakened": [], "unmet": []}
    _regrouped(pool, result)
    excluded_operators = _all_of(pool, excluded_operators)
    # The current holders keep their roles even if the gate would leave them out now.
    by_id = {e["node_id"]: e for e in _annotate(pool, requirements)[0]}
    fixed = {a["role"]: by_id[a["node_id"]] for a in current if a["role"] != role}
    pool = _skip(pool, excluded_nodes, barred or {}, (role,), result)
    pool, _ = _annotate(_gate(pool, requirements, result, on_trial), requirements)
    if requirements["mode"] == "fixed":
        # A fixed assignment has no ranking to fall back on: the role cannot be refilled.
        return {**result, "outcome": "insufficient", "assignments": [],
                "unmet": [f"{role}: fixed assignment has no replacement"], "notes": []}
    searched, pool_broken = _pool_rules(pool, constraints, requirements)
    # What a group formed since the draw has broken between the other roles, no choice for this one repairs. The
    # draw is weaker for it, and every other constraint still holds.
    before = {r: {k: v for k, v in e.items() if k != "owner"} for r, e in fixed.items()}
    lost = set(violations(fixed, searched, requirements)) - set(violations(before, searched, requirements))
    pool_broken += [c for c in searched if c in lost]
    searched = [c for c in searched if c not in lost]
    chosen = _preferred_search(pool, seed, workflow_id, ranks, searched, requirements, fixed, excluded_operators)
    broken: list[str] = []
    if chosen is None:
        chosen = _search(pool, seed, workflow_id, ranks, list(STRUCTURAL), requirements, fixed, excluded_operators)
        broken = violations(chosen, searched, requirements) if chosen else list(STRUCTURAL)
    broken = pool_broken + broken
    out = _finish(result, chosen, broken, requirements)
    out.pop("rankings", None)
    return out


def corroborator(pool: list[dict[str, Any]], seed: str, workflow_id: str, requirements: dict[str, Any],
                 current: list[dict[str, str]], excluded_operators: set[str],
                 excluded_nodes: frozenset[str] = frozenset(),
                 on_trial: frozenset[str] = frozenset(),
                 barred: dict[str, tuple[str, ...]] | None = None) -> dict[str, Any]:
    """The third independent solver for an agreed answer (ADR 0005). Pure and deterministic.

    The draw's own ranking for the role ``corroboration``, over operators that hold no role in
    the workflow and are not excluded, nor share a group with one that does or is, and over nodes that can solve this kind of task and are
    established as independent of both the hypothesis and the derivation contributors. The
    liveness gate applies, and under F a node F keeps out of solving is taken only if no other is
    left. The same function gives the replacement when the third solver's role moves on (ADR 0004).
    """
    result: dict[str, Any] = {"constraints_applied": [C_CAPABILITY, "operator_holds_no_role",
                                                      "independent_of_hypothesis_and_derivation"],
                              "weakened": [], "unmet": []}
    _regrouped(pool, result)
    by_id = {e["node_id"]: e for e in pool}
    taken = _all_of(pool, {a["operator_id"] for a in current} | set(excluded_operators))
    holders = {a["role"]: by_id[a["node_id"]] for a in current if a["role"] in ROLES}
    pool = _skip(pool, excluded_nodes, barred or {}, (CORROBORATION,), result)
    pool, _ = _annotate(_gate(pool, requirements, result, on_trial), requirements)
    kind = requirements["task_kind"]
    rank = sorted({_ticket(e) for e in by_id.values()},
                  key=lambda o: rank_key(seed, workflow_id, CORROBORATION, o))
    options = [e for e in _candidates(pool, seed, workflow_id, CORROBORATION, rank, taken)
               if kind in e["capabilities"]
               and all(independent(e, holders[r])["established"] for r in ("hypothesis", "derivation"))]
    preferred = [e for e in options if e.get("solver_eligible", True)]
    chosen = (preferred or options or [None])[0]
    if chosen is None:
        return {**result, "outcome": "insufficient", "assignments": [],
                "unmet": ["no node independent of both contributors, under an operator with no role here"]}
    if not chosen.get("solver_eligible", True):
        result["weakened"] = [C_CONTRIBUTOR_ELIGIBLE]
    return {**result, "outcome": "assigned",
            "assignments": [{"role": CORROBORATION, "node_id": chosen["node_id"], "operator_id": chosen["operator_id"]}]}

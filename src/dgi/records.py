"""Performance records: public counts per node, role and kind of task (ADR 0001 §6).

Records, not scores. They are counted by the registry from synthesis records in
the ledger, so anyone replaying the ledger gets the same numbers, and they are
never combined into one number (spec §4.6).

A review is *calibrated* when the hypothesis it reviewed got a definitive
objective result: it failed a check (a failed check is definitive, even a
partial one), or it passed a **complete** check. Only then is the right verdict
known. Every such task acts as a calibration task. On tasks without a check, a
hidden calibration set with sealed answers (ADR 0001 §17, §18) settles the same
after its reveal: :func:`apply_sealed_score`.
"""

from __future__ import annotations

from typing import Any

REVIEW_FIELDS = ("reviews", "calibrated", "correct_rejections", "missed_errors", "unclear_on_wrong",
                 "correct_accepts", "false_rejections", "unclear_on_right")
CONTRIBUTION_FIELDS = ("contributions", "passed_complete_check", "passed_partial_check", "failed_check",
                       "no_check", "provider_errors")
# Per node and kind of task, against the co-solver of the same workflow (ADR 0001 §14.7).
# ``pairs``: both answers got a definitive result; ``won``: this node right, the other
# wrong; ``lost``: the reverse.
PAIRING_FIELDS = ("pairs", "won", "lost")
# Per node, over every kind of task (ADR 0004): role grants issued to the node, and the
# liveness events that moved a role on to another node. Silence is a liveness event, not
# an epistemic result, so these never enter the review, contribution or pairing records.
# ``withdrawn``: its operator declined the role; ``no_answer``: the node replied without
# an answer or a verdict (for example its model failed); ``missed_deadline``: nothing was
# recorded before the grant expired.
# A missed answer (ADR 0007 §11.5.2 item 1): the node contributed, then its answer's text was not on
# the ledger by the answer deadline. Counted like the others, and kept apart from them as withheld
# after answering. Its counter is added to a node's record only when it first happens, so records
# without one are unchanged.
WITHHELD_ANSWER = "withheld_answer"
LIVENESS_EVENTS = ("withdrawn", "no_answer", "missed_deadline", WITHHELD_ANSWER)
LIVENESS_FIELDS = ("assigned", "withdrawn", "no_answer", "missed_deadline")
LAST_EVENT = "last_event"  # not a count: the height of the node's last liveness event
# Per ordered pair of nodes and kind of task, over the workflows where the two were the
# hypothesis and derivation contributors and both answers got a definitive result: how
# often each was wrong, and how often both were (ADR 0001 §16). Kept for both orders.
CO_FAILURE_FIELDS = ("pairs", "self_wrong", "other_wrong", "both_wrong")
SOLVING_ROLES = ("hypothesis", "derivation")


def apply_assigned(records: dict[str, Any], *, node_id: str) -> None:
    """Count one role grant issued to a node (ADR 0004)."""
    _bump(records.setdefault("liveness", {}), (node_id,), LIVENESS_FIELDS, ["assigned"])


def apply_liveness(records: dict[str, Any], *, node_id: str, reason: str, height: int) -> None:
    """Count one liveness event: a role that moved on without the node's answer (ADR 0004). ``height``, where it
    was counted, is kept: a node over the liveness gate rests from its last event (ADR 0012 §3.1 item 4)."""
    if reason not in LIVENESS_EVENTS:
        raise ValueError(f"unknown liveness event {reason!r}")
    _bump(records.setdefault("liveness", {}), (node_id,), LIVENESS_FIELDS, [])
    counters = records["liveness"][node_id]
    counters[reason] = counters.get(reason, 0) + 1
    counters[LAST_EVENT] = height


def _bump(table: dict[str, Any], keys: tuple[str, ...], fields: tuple[str, ...], updates: list[str]) -> None:
    node = table
    for k in keys[:-1]:
        node = node.setdefault(k, {})
    counters = node.setdefault(keys[-1], {f: 0 for f in fields})
    for u in updates:
        counters[u] += 1


def definitive(check: dict[str, Any]) -> bool | None:
    """True/False if the check settles correctness, None if it does not."""
    if check["outcome"] == "failed":
        return False
    if check["outcome"] == "passed" and check.get("complete", False):
        return True
    return None


def review_updates(hypothesis_check: dict[str, Any], verdict: str) -> list[str]:
    updates = ["reviews"]
    truth = definitive(hypothesis_check)
    if truth is None:
        return updates
    updates.append("calibrated")
    if verdict == "unclear":
        updates.append("unclear_on_right" if truth else "unclear_on_wrong")
    elif truth is False:
        updates.append("correct_rejections" if verdict == "reject" else "missed_errors")
    else:
        updates.append("false_rejections" if verdict == "reject" else "correct_accepts")
    return updates


def contribution_updates(check: dict[str, Any], had_error: bool) -> list[str]:
    updates = ["contributions"]
    if had_error:
        updates.append("provider_errors")
    if check["outcome"] == "passed":
        updates.append("passed_complete_check" if check.get("complete", False) else "passed_partial_check")
    elif check["outcome"] == "failed":
        updates.append("failed_check")
    else:
        updates.append("no_check")
    return updates


def apply_synthesis(records: dict[str, Any], *, task_kind: str, holders: dict[str, str],
                    record: dict[str, Any]) -> None:
    """Count one workflow's outcome. ``holders`` maps role -> node_id. For a workflow with a real
    check the solvers are counted at settlement instead (:func:`apply_settlement`), and the
    synthesis counts only the review (:func:`apply_review`)."""
    checks = {c["subject"]: c for c in record["objective_checks"]}
    errors = {lim.split(" provider error")[0] for lim in record["limitations"] if " provider error: " in lim}
    apply_review(records, task_kind=task_kind, reviewer=holders["review"], record=record)
    apply_settlement(records, task_kind=task_kind, holders=holders, checks=checks, errors=errors)


def apply_review(records: dict[str, Any], *, task_kind: str, reviewer: str, record: dict[str, Any]) -> None:
    """Count one review, and its calibration if the hypothesis's outcome settles correctness."""
    checks = {c["subject"]: c for c in record["objective_checks"]}
    _bump(records.setdefault("review", {}), (reviewer, task_kind), REVIEW_FIELDS,
          review_updates(checks["hypothesis"], record["review"]["verdict"]))


def apply_settlement(records: dict[str, Any], *, task_kind: str, holders: dict[str, str],
                     checks: dict[str, dict[str, Any]], errors: set[str]) -> None:
    """Count the solvers of one workflow from their check outcomes (ADR 0007 §11.5.2 item 3): each
    contribution, and the pair if both answers got a definitive result. ``checks`` maps solving
    role -> check result; a role without one (its answer was missed) is not counted. ``errors``:
    the roles whose answer carries a provider error."""
    # The review table is made first, as when the synthesis counted everything, so records keep
    # the order of their tables (and reports their bytes) now that solvers count before reviews.
    records.setdefault("review", {})
    for role in SOLVING_ROLES:
        if role in checks:
            _bump(records.setdefault("contribution", {}), (holders[role], role, task_kind), CONTRIBUTION_FIELDS,
                  contribution_updates(checks[role], role in errors))
    if all(role in checks for role in SOLVING_ROLES):
        _apply_pair(records, task_kind, holders, definitive(checks["hypothesis"]), definitive(checks["derivation"]))


# Added to a node's contribution record for its kind of task only once a sealed answer
# scored it, so records (and pool hashes) of ledgers without sealed sets are unchanged.
SEALED_CONTRIBUTION_FIELDS = ("sealed_right", "sealed_wrong")


def apply_sealed_score(records: dict[str, Any], *, task_kind: str, holders: dict[str, str], verdict: str,
                       hyp: bool | None, der: bool | None, settled: dict[str, bool | None] | None = None) -> None:
    """Count a workflow on a task without a check, scored against its sealed answer (ADR 0001 §18).

    ``settled`` is what the synthesis already settled per role (:func:`definitive` of its
    check: on a task without a check, only a missing answer, which fails). The synthesis
    counted those, and the base counts of the review and both contributions. The sealed
    score settles only the rest: the review's calibration, if the hypothesis was not
    settled; each unsettled answer right or wrong; and the pair and co-failure records,
    from both together, exactly as a complete check would have counted them.
    """
    settled = settled or {}
    s_hyp, s_der = settled.get("hypothesis"), settled.get("derivation")
    if s_hyp is None and hyp is not None:
        _bump(records.setdefault("review", {}), (holders["review"], task_kind), REVIEW_FIELDS,
              review_updates({"outcome": "passed" if hyp else "failed", "complete": True}, verdict)[1:])
    for role, right, already in (("hypothesis", hyp, s_hyp), ("derivation", der, s_der)):
        if already is None and right is not None:
            _bump(records.setdefault("contribution", {}), (holders[role], role, task_kind), CONTRIBUTION_FIELDS, [])
            counters = records["contribution"][holders[role]][role][task_kind]
            for f in SEALED_CONTRIBUTION_FIELDS:
                counters.setdefault(f, 0)
            counters["sealed_right" if right else "sealed_wrong"] += 1
    if s_hyp is None or s_der is None:  # both settled: the synthesis already counted the pair
        _apply_pair(records, task_kind, holders, hyp if s_hyp is None else s_hyp, der if s_der is None else s_der)


def _apply_pair(records: dict[str, Any], task_kind: str, holders: dict[str, str], hyp: bool | None,
                der: bool | None) -> None:
    if hyp is not None and der is not None:
        for me, mine, theirs in (("hypothesis", hyp, der), ("derivation", der, hyp)):
            updates = ["pairs"] + (["won"] if mine and not theirs else ["lost"] if theirs and not mine else [])
            _bump(records.setdefault("pairing", {}), (holders[me], task_kind), PAIRING_FIELDS, updates)
        for me, other, mine, theirs in ((holders["hypothesis"], holders["derivation"], hyp, der),
                                        (holders["derivation"], holders["hypothesis"], der, hyp)):
            updates = ["pairs"] + (["self_wrong"] if not mine else []) + (["other_wrong"] if not theirs else []) \
                + (["both_wrong"] if not mine and not theirs else [])
            _bump(records.setdefault("co_failure", {}), (me, other, task_kind), CO_FAILURE_FIELDS, updates)

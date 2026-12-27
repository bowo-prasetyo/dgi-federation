"""Acceptance: whether a workflow's answer is accepted, as a policy apart from its status (ADR 0003).

A status says what happened: the evidence (spec §4.7). Acceptance says whether the
answer meets the requester's policy for using it. They used to be one thing: every
status that named an answer accepted it. Now the synthesis names a *candidate*
answer from the evidence, and the policy decides whether it is accepted. An answer
can be ``agreed`` without being accepted.

A candidate reaches acceptance by one of three routes:

* ``complete_check``: it passed a complete objective check (the hypothesis, or the
  derivation after the hypothesis failed). A complete check settles correctness,
  so every policy accepts it.
* ``partial_check``: it passed only a partial check.
* ``agreed``: there is no check, and an independent derivation reproduced it
  (ADR 0002 Part B).

For the last two the policy names a rule:

* ``always``: accept;
* ``no_rejection``: accept unless the reviewer's verdict on the hypothesis is reject; a
  review with no verdict is no review, so it never passes this rule (ADR 0004);
* ``reviewer_accepts``: accept only if the reviewer's verdict is accept;
* ``never``: do not accept.

The review is of the hypothesis. A derivation accepted after a refutation was not
reviewed, so on a partial check only ``always`` accepts it.

**The floor.** No policy accepts what the default does not: nothing refuted,
disputed or inconclusive is ever a candidate, and the default accepts every
candidate the evidence names. A policy can only be stricter. The default is the
Phase 1 behaviour, so ledgers written before ADR 0003 read the same.
"""

from __future__ import annotations

from typing import Any

RULES = ("always", "no_rejection", "reviewer_accepts", "never", "third_agrees")
# ``third_agrees`` (ADR 0005): a third node, independent of both and blind to their answers, gave an
# equivalent answer. Only for ``agreed``: a partial check has no second agreement to corroborate.
THIRD_RULE = "third_agrees"
VERDICTS = ("accept", "reject", "unclear")  # what a review that was given can say
ROUTES = ("complete_check", "partial_check", "agreed")
POLICY_KEYS = ("partial_check", "agreed")

DEFAULT: dict[str, str] = {"partial_check": "always", "agreed": "no_rejection"}
POLICIES: dict[str, dict[str, str]] = {
    "default": DEFAULT,
    # An example of a stricter requester: nothing on a partial check, and agreement only with
    # the reviewer's accept verdict (the most precise rule measured on the hard no-check
    # questions, docs/results/nocheck-targeted.md).
    "strict": {"partial_check": "never", "agreed": "reviewer_accepts"},
    # Risk-based profiles (ADR 0003 §7): the more consequential the result, and the easier it is
    # for nodes to share the same error, the stronger the evidence acceptance needs. A requester
    # picks one per workflow; the protocol does not classify tasks.
    "reviewed": {"partial_check": "reviewer_accepts", "agreed": "reviewer_accepts"},  # most work
    # Legal, medical, financial, safety, science. Agreement counts only when a third independent
    # solver confirms it (ADR 0005); nothing is accepted on a partial check.
    "high_stakes": {"partial_check": "never", "agreed": THIRD_RULE},
}


def validate(policy: Any) -> None:
    if not isinstance(policy, dict) or set(policy) != set(POLICY_KEYS) \
            or not all(policy[k] in RULES for k in POLICY_KEYS):
        raise ValueError(f"an acceptance policy names a rule for each of {POLICY_KEYS}, one of {RULES}")
    if policy["partial_check"] == THIRD_RULE:
        raise ValueError(f"{THIRD_RULE!r} applies to 'agreed' only")


def needs_third(policy: dict[str, str]) -> bool:
    """Does an agreed answer under ``policy`` need a third independent solver (ADR 0005)?"""
    return policy.get("agreed") == THIRD_RULE


def named(name: str) -> dict[str, str]:
    if name not in POLICIES:
        raise ValueError(f"unknown acceptance policy {name!r}; known: {', '.join(POLICIES)}")
    return dict(POLICIES[name])


def name_of(policy: dict[str, str]) -> str:
    return next((n for n, p in POLICIES.items() if p == policy), "custom")


def policy_of(requirements: dict[str, Any]) -> dict[str, str]:
    """The policy a workflow registered; the default when its requirements name none."""
    return dict(requirements.get("acceptance", DEFAULT))


def _rule_allows(rule: str, verdict: str, *, reviewed: bool) -> bool:
    if rule == "always":
        return True
    if rule == "never" or not reviewed:
        return False
    if rule == "no_rejection":
        return verdict != "reject"
    return verdict == "accept"  # reviewer_accepts


def decide(policy: dict[str, str], *, status: str, candidate_from: str | None, checks: dict[str, dict[str, Any]],
           verdict: str, third: bool | None = None, differing: bool = False) -> dict[str, Any]:
    """Whether the candidate is accepted under ``policy``.

    ``checks`` maps subject (hypothesis, derivation) to its recorded check (``outcome``,
    ``complete``); ``verdict`` is the effective review verdict on the hypothesis; ``third``
    whether a third independent solver agreed with the candidate (ADR 0005), None if none was asked;
    ``differing`` whether the candidate's check outcome was attested with a differing attestation,
    which ``high_stakes`` does not accept (ADR 0007 §11.6 item 8).
    """
    if candidate_from is None:
        return {"route": None, "accepted": False, "reason": f"'{status}' names no candidate answer"}
    check = checks[candidate_from]
    if status == "agreed":
        route = "agreed"
    elif check["outcome"] == "passed" and check.get("complete", False):
        route = "complete_check"
    elif check["outcome"] == "passed":
        route = "partial_check"
    else:  # not reachable from the status rules; refuse rather than guess
        return {"route": None, "accepted": False, "reason": "the candidate passed no check and is not agreed"}
    if differing and name_of(policy) == "high_stakes":
        return {"route": route, "accepted": False, "reason": "high_stakes does not accept an outcome a checker "
                "attested differently (ADR 0007 §11.6 item 8)"}
    if route == "complete_check":
        return {"route": route, "accepted": True, "reason": "a complete objective check settles correctness"}
    if route == "agreed" and verdict == "reject":  # 'agreed' excludes a rejection; such a record is inconsistent
        return {"route": route, "accepted": False, "reason": "agreed, but the reviewer rejected it: not agreed"}
    if route == "agreed" and verdict not in VERDICTS:  # ADR 0004: silence is not a review, under any rule
        return {"route": route, "accepted": False, "reason": "agreed, but not reviewed: silence is not agreement"}
    rule = policy[route]
    if rule == THIRD_RULE:  # route 'agreed': validate() keeps it off partial checks
        ok = third is True
        why = "a third independent solver agreed" if ok else (
            "no third independent solver answered" if third is None else "the third independent solver did not agree")
        return {"route": route, "accepted": ok, "reason": f"{route}, rule {rule}: {why}"}
    # A review with no verdict is no review (ADR 0004): silence is never read as "no rejection".
    reviewed = candidate_from == "hypothesis" and verdict in VERDICTS
    accepted = _rule_allows(rule, verdict, reviewed=reviewed)
    why = {"always": "the policy accepts it",
           "never": "the policy does not accept it",
           "no_rejection": "the reviewer did not reject it" if accepted else
           ("the reviewer rejected it" if reviewed else "it was not reviewed"),
           "reviewer_accepts": "the reviewer accepted it" if accepted else
           ("the reviewer's verdict was not accept" if reviewed else "it was not reviewed")}[rule]
    return {"route": route, "accepted": accepted, "reason": f"{route}, rule {rule}: {why}"}


def entry(policy: dict[str, str], *, status: str, candidate: str | None, candidate_from: str | None,
          checks: dict[str, dict[str, Any]], verdict: str, third: bool | None = None,
          differing: bool = False) -> dict[str, Any]:
    """The ``acceptance`` entry of a synthesis record."""
    return {"policy": dict(policy), "candidate_answer": candidate, "candidate_from": candidate_from,
            **decide(policy, status=status, candidate_from=candidate_from, checks=checks, verdict=verdict,
                     third=third, differing=differing)}


def differing_of(record: dict[str, Any], candidate_from: str | None) -> bool:
    """Whether the record's outcome for ``candidate_from`` was attested with a differing attestation."""
    return bool(candidate_from and record.get("outcomes", {}).get(candidate_from, {}).get("differing", 0))


def third_of(record: dict[str, Any]) -> bool | None:
    """Whether the record's third independent solver agreed (ADR 0005), None if none was asked."""
    cor = record.get("corroboration")
    return None if cor is None else third_counts(cor)


def third_counts(corroboration: dict[str, Any]) -> bool:
    """It agreed, and nothing links it to either solver since it was drawn (ADR 0014 §3.1 item 4)."""
    return bool(corroboration["agrees"]) and "not_independent" not in corroboration


def recheck(record: dict[str, Any], policy: dict[str, str]) -> str | None:
    """Why a recorded synthesis does not follow ``policy``, or None if it does (for the registry)."""
    acc = record.get("acceptance")
    if acc is None:
        return None if policy == DEFAULT else "the workflow registered an acceptance policy; the record has none"
    if acc["policy"] != policy:
        return "the record's acceptance policy is not the one the workflow registered"
    checks = {c["subject"]: c for c in record["objective_checks"]}
    expected = decide(policy, status=record["status"], candidate_from=acc["candidate_from"], checks=checks,
                      verdict=record["review"]["verdict"], third=third_of(record),
                      differing=differing_of(record, acc["candidate_from"]))
    if (acc["route"], acc["accepted"]) != (expected["route"], expected["accepted"]):
        return f"the acceptance decision does not follow the policy (expected {expected['reason']})"
    accepted = (acc["candidate_answer"], acc["candidate_from"]) if acc["accepted"] else (None, None)
    if (record["accepted_answer"], record["accepted_from"]) != accepted:
        return "accepted_answer must be the candidate when it is accepted, and empty otherwise"
    return None


def would_accept(record: dict[str, Any], policy: dict[str, str]) -> bool:
    """What ``policy`` would have accepted from a recorded synthesis (for reports comparing policies)."""
    acc = record.get("acceptance")
    candidate_from = acc["candidate_from"] if acc else record.get("accepted_from")
    if record.get("status") not in ("supported", "reproduced", "refuted", "agreed", "disputed", "inconclusive"):
        return False
    checks = {c["subject"]: c for c in record["objective_checks"]}
    return decide(policy, status=record["status"], candidate_from=candidate_from, checks=checks,
                  verdict=record["review"]["verdict"], third=third_of(record),
                  differing=differing_of(record, candidate_from))["accepted"]

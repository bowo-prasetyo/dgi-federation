"""What an operator asks its own node (ADR 0020 §3.1 items 2 and 4): the numbers and versions that its next operation must
name (:func:`missing`), and how it stands, with the votes that wait for it (:func:`standing`).

Both only read the state. The node that answers is the operator's own, and ``dgi do`` shows every field before it signs."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from .admission import on_trial
from .affiliations import owner_of
from .gateways import current_version
from .nodes import BY_VALIDATORS
from .validators import latest_power, power_at

if TYPE_CHECKING:  # pragma: no cover
    from .registry import StateMachine

NONE_YET = {"number": 0}


def _number(book: str) -> Callable[[Any, dict[str, Any]], dict[str, Any]]:
    return lambda m, said: {"number": getattr(m.state, book).get(said.get("operator_id"), NONE_YET)["number"] + 1}


def _life(m: Any, said: dict[str, Any]) -> dict[str, Any]:
    return {"valid_until": m.state.height + m.params.application_life}


def _window(m: Any, said: dict[str, Any]) -> dict[str, Any]:
    return {"valid_until": m.state.height + m.params.validator_proposal_window}


def _on(books: tuple[str, ...], name: str, votes: tuple[str, ...]) -> Callable:
    """The next number of a vote or an answer on something open."""
    def find(m: Any, said: dict[str, Any]) -> dict[str, Any]:
        item = next((found for b in books if (found := getattr(m.state, b).get(said.get(name))) is not None), None)
        if item is None:
            return {}
        return {"number": max(item[v].get(said.get("operator_id"), NONE_YET)["number"] for v in votes if v in item) + 1}
    return find


def _application(m: Any, said: dict[str, Any]) -> dict[str, Any] | None:
    books = (m.state.validator_applications, m.state.member_applications)
    return next((b[said["application_id"]] for b in books if said.get("application_id") in b), None)


def _answer(m: Any, said: dict[str, Any]) -> dict[str, Any]:
    app = _application(m, said)
    return {} if app is None else {"number": app["answers"] + 1}


def _node(m: Any, said: dict[str, Any]) -> dict[str, Any]:
    rec = m.state.nodes.get(said.get("node_id"))
    if rec is None:
        return {}
    by_validators = said.get("authority") == BY_VALIDATORS
    return {"version": rec.validators_version if by_validators else rec.operator_version,
            **(_window(m, said) if by_validators else {})}


def _named_nodes(m: Any, said: dict[str, Any]) -> dict[str, Any]:
    """``nodes`` may be a list of ids: each gets the version that the operation must name."""
    named, by_validators = said.get("nodes"), said.get("authority") == BY_VALIDATORS
    found = _window(m, said) if by_validators else {}
    if isinstance(named, list) and all(isinstance(n, str) and n in m.state.nodes for n in named):
        records = {n: m.state.nodes[n] for n in named}
        found["nodes"] = {n: r.validators_version if by_validators else r.operator_version for n, r in records.items()}
    return found


def _validator(m: Any, said: dict[str, Any]) -> dict[str, Any]:
    rec = m.state.validators.get(said.get("validator_key"))
    return {} if rec is None else {"last_change": rec["last_change"]}


def _own_validator(m: Any, said: dict[str, Any]) -> dict[str, Any]:
    """Of one's own validator, if there is only one."""
    if "validator_key" not in said:
        mine = [k for k, r in m.state.validators.items()
                if r["operator_id"] == said.get("operator_id") and r["status"] != "exited"]
        if len(mine) != 1:
            return {}
        said = {**said, "validator_key": mine[0]}
    return {"validator_key": said["validator_key"], **_validator(m, said)}


def _membership(field: str, who: str = "operator_id") -> Callable:
    def find(m: Any, said: dict[str, Any]) -> dict[str, Any]:
        rec = m.state.governance_members.get(said.get(who))
        return {} if rec is None else {field: rec[field]}
    return find


def _office(m: Any, said: dict[str, Any]) -> dict[str, Any]:
    office = m.state.offices.get(said.get("office"))
    if office is None or office["holder"] is None:
        return {}
    return {"since": office["since"], "number": office["votes"].get(said.get("operator_id"), NONE_YET)["number"] + 1}


def _own_office(m: Any, said: dict[str, Any]) -> dict[str, Any]:
    name = m.office_of(said.get("operator_id"))
    return {} if name is None or said.get("candidacy_id") is not None else {"since": m.state.offices[name]["since"]}


def _statement(m: Any, said: dict[str, Any]) -> dict[str, Any]:
    name = m.office_of(said.get("operator_id"))
    if name is None:
        return {}
    office = m.state.offices[name]
    return {"since": office["since"], "number": office["said"] + 1,
            "valid_until": m.state.height + m.params.office_report_period}


def _statement_answer(m: Any, said: dict[str, Any]) -> dict[str, Any]:
    statement = m.state.office_statements.get(said.get("statement_id"))
    if statement is None:
        return {}
    mine = m.group_of(said.get("operator_id"))
    return {"number": max((a["number"] for who, a in statement["answers"].items() if m.group_of(who) == mine), default=0) + 1}


def _presence(m: Any, said: dict[str, Any]) -> dict[str, Any]:
    return {"number": m.state.operator_presence.get(said.get("operator_id"), NONE_YET)["number"] + 1}


def _affiliation(m: Any, said: dict[str, Any]) -> dict[str, Any]:
    return {"version": m.state.validator_affiliations.get(said.get("operator_id"), {"version": 0})["version"] + 1}


def _finding(m: Any, said: dict[str, Any]) -> dict[str, Any]:
    return {"version": m.state.validator_affiliations.get(said.get("subject"), {"findings": 0})["findings"] + 1, **_window(m, said)}


def _rule_change(m: Any, said: dict[str, Any]) -> dict[str, Any]:
    """Each change names the value in force, so that it can't be a change of something else meanwhile."""
    found = _number("rule_proposers")(m, said)
    changes = said.get("changes")
    if isinstance(changes, list) and all(isinstance(c, dict) and c.get("name") in m.state.rules_in_force for c in changes):
        found["changes"] = [{"from": m.rule(c["name"]), **c} for c in changes]
    return found


def _ready(m: Any, said: dict[str, Any]) -> dict[str, Any]:
    change = m.state.rule_changes.get(said.get("change_id"))
    if change is None or "ready" not in change:
        return {}
    return {"number": change["ready"].get(said.get("operator_id"), NONE_YET)["number"] + 1,
            "version": change["changes"][0]["to"]}


def _provenance(m: Any, said: dict[str, Any]) -> dict[str, Any]:
    rec = m.state.nodes.get(said.get("node_id"))
    return {} if rec is None else {"current": {k: getattr(rec, k) for k in (
        "model", "runtime", "model_provenance_id", "runtime_provenance_id", "provenance_version")}}


def _validators_vote(m: Any, said: dict[str, Any]) -> dict[str, Any]:
    """Validators vote on a member's application too, while there are too few members: counted apart from the members'."""
    book, votes = (m.state.member_applications, "validator_votes") if said.get("application_id") in m.state.member_applications \
        else (m.state.validator_applications, "votes")
    app = book.get(said.get("application_id"))
    return {} if app is None else {"number": app[votes].get(said.get("validator_key"), NONE_YET)["number"] + 1}


def _all(*parts: Callable) -> Callable:
    return lambda m, said: {k: v for part in parts for k, v in part(m, said).items()}


# What the state says of an operation's fields, by the parameters of its builder.
FROM_STATE: dict[str, Callable[[Any, dict[str, Any]], dict[str, Any]]] = {
    "announceAbsence": _own_office,
    "answerChallenge": _answer,
    "answerStatement": _statement_answer,
    "applyMember": _all(_number("member_applicants"), _life, lambda m, said: {"criteria_hash": m.member_criteria}),
    "applyValidator": _all(_number("validator_applicants"), _life, lambda m, said: {"criteria_hash": m.validator_criteria}),
    "containNodes": _named_nodes,
    "declareAffiliation": _affiliation,
    "declareReady": _ready,
    "exitNode": _node,
    "exitValidator": _own_validator,
    "joinNetwork": _presence,
    "leaveMembership": _membership("since"),
    "leaveNetwork": _presence,
    "leaveOffice": _own_office,
    "proposeAffiliation": _finding,
    "proposeGatewayPolicy": _all(lambda m, said: {"version": current_version(m.state) + 1}, _window),
    "proposeMemberRemoval": _all(_membership("since", "subject"), _life),
    "proposeRuleChange": _rule_change,
    "proposeTreasuryGrant": _number("treasury_proposers"),
    "proposeValidatorPower": _all(_validator, _window),
    "proposeValidatorRemoval": _all(_validator, _window),
    "publishStatement": _statement,
    "reinstateNode": _node,
    "releaseNodes": _named_nodes,
    "renewMembership": _membership("until"),
    "revokeCapability": _window,
    "rotateKey": _node,
    "rotateValidatorKey": _own_validator,
    "standForOffice": _all(_number("office_candidates"), _life),
    "stopWorkflow": _window,
    "suspendNode": _node,
    "transferCoins": lambda m, said: {"number": m.state.coins_sent.get(said.get("operator_id"), 0) + 1},
    "updateProvenance": _provenance,
    "voteAsMember": _on(("member_removals", "member_applications"), "ballot_id", ("votes",)),
    "voteOnApplication": _validators_vote,
    "voteOnCandidate": _on(("office_candidacies",), "candidacy_id", ("votes",)),
    "voteOnHolder": _office,
    "voteOnRuleChange": _on(("rule_changes",), "change_id", ("votes", "stops")),
    "vouchFor": _all(_number("vouchers"), lambda m, said: {"subject_key": key} if (key := m.state.operators.get(said.get("subject"))) else {}),
    "withdrawVouch": _number("vouchers"),
    "voteOnTreasuryGrant": _on(("treasury_grants",), "grant_id", ("votes", "stops")),
}


def missing(m: StateMachine, operation: str, said: dict[str, Any]) -> dict[str, Any]:
    """The fields of ``operation`` that are not ``said``, as far as the state names them. ``operator_key``: the public key that
    will sign; it names the operator too, if it is the key of only one."""
    found: dict[str, Any] = {}
    if "operator_id" not in said and "operator_key" in said:
        mine = [op for op, key in m.state.operators.items() if key == said["operator_key"]]
        if len(mine) == 1:
            found["operator_id"] = mine[0]
    if operation in FROM_STATE:
        found |= FROM_STATE[operation](m, {**found, **said})
    return {k: v for k, v in found.items() if k not in said or k in ("nodes", "changes")}


# -- how an operator stands ---------------------------------------------------------------------------------------

def outlook(m: StateMachine) -> dict[str, Any]:
    """What every node looks out for: the rules' version and one that is accepted, how long the terms are, and the validators with their power."""
    ahead = [{"change_id": cid, "effective_at": c["effective_at"], "ready_by": c["ready_by"], "version": c["changes"][0]["to"]}
             for cid, c in m.state.rule_changes.items() if c["accepted"] and "ready" in c]
    return {"height": m.state.height, "versions_ahead": ahead, "member_term": m.params.member_term,
            "validator_term": m.params.validator_term, "validators": {k: latest_power(r) for k, r in m.state.validators.items()
                                                                       if r["status"] != "exited"}}


def waiting(m: StateMachine, op: str) -> list[dict[str, Any]]:
    """What is open for this operator's vote, and has none of it yet: {"id", "kind", "operation", "until", "about"}. ``until``:
    the height before which it counts, as far as it is known."""
    s, h = m.state, m.state.height + 1
    out: list[dict[str, Any]] = []

    def add(what: str, kind: str, operation: str, until: int | None, about: str) -> None:
        out.append({"id": what, "kind": kind, "operation": operation, "until": until, "about": about})

    def open_(app: dict[str, Any]) -> bool:
        return h > app["applied_at"] + m.params_at(app["applied_at"]).application_notice

    counted = m.counted_members(h) if s.governance_members else []
    few = m.too_few(counted)
    mine = {k for k, r in s.validators.items() if r["operator_id"] == op and r["status"] == "active" and power_at(r, h) > 0}
    for aid, app in s.validator_applications.items():
        if open_(app) and any(k in m.voters(app["operator_id"], h) and k not in app["votes"] for k in mine):
            add(aid, "application of a validator", "voteOnApplication", app["valid_until"], app["operator_id"])
    for aid, app in s.member_applications.items():
        if not open_(app):
            continue
        if few and any(k in m.voters(app["operator_id"], h) and k not in app["validator_votes"] for k in mine):
            add(aid, "application of a member", "voteOnApplication", app["valid_until"], app["operator_id"])
        if not few and op in m.member_voters(app["operator_id"], counted) and op not in app["votes"]:
            add(aid, "application of a member", "voteAsMember", app["valid_until"], app["operator_id"])
    for rid, r in s.member_removals.items():
        if not few and op in m.member_voters(r["operator_id"], counted) and op not in r["votes"]:
            add(rid, "removal of a member", "voteAsMember", r["valid_until"], r["operator_id"])
    for cid, c in s.office_candidacies.items():
        if open_(c) and op in m.member_voters(c["operator_id"], counted) and op not in c["votes"]:
            add(cid, "candidacy for an office", "voteOnCandidate", c["valid_until"], c["operator_id"])
    for pid, p in s.validator_proposals.items():
        if mine - set(p["approvals"]):  # also of one's own proposal: making it approves nothing
            add(pid, f"proposal of a validator ({p['kind']})", "approveValidatorChange", p["valid_until"], p["proposer"])
    for book, kind, operation in ((s.rule_changes, "change of the rules", "voteOnRuleChange"),
                                  (s.treasury_grants, "grant from the treasury", "voteOnTreasuryGrant")):
        for cid, c in book.items():
            if not c["accepted"] and h > c["opens"] and op not in c["votes"] \
                    and any(op in voters for voters in m.electorate(h, c["proposed_at"]).values()):
                add(cid, kind, operation, c["closes"], c["proposer"])
            if c["accepted"] and "ready" in c and mine and op not in c["ready"]:
                add(cid, "a new version waits for the validators", "declareReady", c["ready_by"], c["proposer"])
    return sorted(out, key=lambda w: (w["until"] is None, w["until"], w["id"]))


def standing(m: StateMachine, op: str) -> dict[str, Any] | None:
    """How a registered operator stands; None: there is none of this id."""
    s, h = m.state, m.state.height + 1
    if op not in s.operators:
        return None
    office = m.office_of(op) if s.offices else None
    member = s.governance_members.get(op)
    left = s.operator_presence.get(op, {}).get("away_since")
    return {
        "operator_id": op, "height": s.height, "public_key": s.operators[op], "left_at": left, "owner": owner_of(s, op),
        "coins": s.accounts.get(op, 0), "nodes": {n: m.node_status(n, h) for n, r in s.nodes.items() if r.operator_id == op},
        "gateways": {g: r["stopped_at"] for g, r in s.gateways.items() if r["operator_id"] == op},
        "validators": {k: {"status": r["status"], "power": latest_power(r), "trial": on_trial(r), "last_change": r["last_change"],
                           "term_ends": _term_end(m, k)}
                       for k, r in s.validators.items() if r["operator_id"] == op and r["status"] != "exited"},
        "member": None if member is None else {"since": member["since"], "until": member["until"],
                                               "rests": m.member_standing(h).get(op)},
        "office": None if office is None else {"name": office, **{k: s.offices[office][k] for k in ("since", "ends")}},
        # None: here there are no guests (ADR 0020 §3.2).
        "guest": m.is_guest(op) if m.params.guests else None, "vouched_by": m.vouched_by(op),
        "vouches_for": list(s.vouchers.get(op, {"for": []})["for"]),
        "waiting": [] if left is not None else waiting(m, op)}


def _term_end(m: Any, key: str) -> int | None:
    if not m.has_terms:
        return None
    return next((seat["ends"] for seat in m.seat_report() if seat.get("validator_key") == key), None)

"""The governance report (ADR 0016 §3.5): who the members are and which of them count, who applied, how everybody voted
and who didn't, who was to be removed, who never accepted a newcomer, the rules in force and since when, and every change
of them that was proposed. A pure computation from the blocks.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from .admission import ANSWER, CHALLENGE, WITHDRAW
from .admission import VOTE as VALIDATOR_VOTE
from .admissions_report import EXPIRED, NOTICE, VOTING, WITHDRAWN
from .affiliations import KINDS, dependencies_of, evidence_level, owners
from .canonical import hash_value
from .consensus import Genesis
from .gateway.reconcile import replay
from .membership import (
    APPLY,
    REMOVE,
    REMOVED,
    RENEW,
    VOTE,
    member_application_id,
    removal_id,
)
from .rule_changes import (
    ACCEPTED,
    NOT_READY,
    PROPOSE,
    PROPOSED,
    READY,
    REFUSED,
    REVIEW,
    STOPPED,
    change_id,
)
from .rule_changes import VOTE as CHANGE_VOTE
from .validators import power_at

ADMITTED = "admitted"
WAITING = "waiting"  # an accepted change that isn't in force yet
AWAITS_VALIDATORS = "awaits_validators"  # a new version after its wait: too few are ready so far
DROPPED = "dropped"  # a proposal to remove a member whose membership ended otherwise


class _Governance:
    def __init__(self) -> None:
        self.members: list[dict[str, Any]] = []  # every membership there has been
        self.applications: dict[str, dict[str, Any]] = {}
        self.removals: dict[str, dict[str, Any]] = {}
        self.changes: dict[str, dict[str, Any]] = {}
        self.entries = 0

    def block(self, machine: Any, height: int) -> None:
        state, withdrawn = machine.state, set()
        proposed = {cid: found for how, cid, found in machine.rule_events if how == PROPOSED}
        for entry in machine.entries[self.entries:]:
            operation, body = entry["entry"]["operation"], entry["entry"]["payload"].get("body")
            if operation == APPLY:
                self._applied(machine, body, height)
            elif operation == REMOVE:
                rid = removal_id(body)
                self.removals[rid] = {
                    "removal_id": rid, "proposed_at": height, "proposer": body["operator_id"], "status": VOTING, "ended_at": None,
                    **{k: body[k] for k in ("subject", "reason_code", "evidence_hash", "valid_until")}, "votes": [], "count": None}
            elif operation == PROPOSE:
                cid = change_id(body)
                self.changes[cid] = {
                    "change_id": cid, "proposed_at": height, "proposer": body["operator_id"], "status": NOTICE, "ended_at": None,
                    "why": None, **{k: body[k] for k in ("number", "kind", "changes", "document_hash")}, **proposed[cid],
                    "reviews": [], "votes": [], "count": None, "stop_count": None}
                if "ready_by" in proposed[cid]:  # a new version (§3.3)
                    self.changes[cid] |= {"ready": [], "ready_count": None}
            elif operation == REVIEW:
                self.changes[body["change_id"]]["reviews"].append(
                    {"operator_id": body["operator_id"], "height": height, "review_hash": body["review_hash"]})
            elif operation == CHANGE_VOTE:
                self.changes[body["change_id"]]["votes"].append({"operator_id": body["operator_id"], **_said(body, height)})
            elif operation == READY:
                self.changes[body["change_id"]]["ready"].append(
                    {"operator_id": body["operator_id"], "height": height, "ready": body["ready"]})
            elif operation == RENEW:
                self._current(body["operator_id"])["renewed"].append(height)
            elif operation == VOTE:
                book = self.removals if body["ballot_id"] in self.removals else self.applications
                book[body["ballot_id"]]["votes"].append({"operator_id": body["operator_id"], **_said(body, height)})
            elif operation in (CHALLENGE, ANSWER, WITHDRAW, VALIDATOR_VOTE) and body["application_id"] in self.applications:
                row = self.applications[body["application_id"]]
                if operation == CHALLENGE:
                    row["challenges"].append({"operator_id": body["operator_id"], **_said(body, height)})
                elif operation == ANSWER:
                    row["answers"].append(_said(body, height))
                elif operation == VALIDATOR_VOTE:
                    row["votes"].append({"operator_id": state.validators[body["validator_key"]]["operator_id"],
                                         "validator_key": body["validator_key"], **_said(body, height)})
                else:
                    withdrawn.add(row["application_id"])
        self.entries = len(machine.entries)
        self._ballots(machine, height, withdrawn)
        self._changes(machine, height)
        self._memberships(machine, height)

    def _applied(self, machine: Any, body: dict[str, Any], height: int) -> None:
        op, aid = body["operator_id"], member_application_id(body)
        depends = dependencies_of(machine.state, op)
        self.applications[aid] = {
            "application_id": aid, **{k: body[k] for k in ("operator_id", "number", "criteria_hash", "disclosure_hash",
                                                           "valid_until")},
            "applied_at": height, "status": NOTICE, "ended_at": None, "challenges": [], "answers": [], "votes": [],
            "group": machine.state.validator_affiliations[op]["group"], "evidence": evidence_level(machine.state, [op]),
            "dependencies": depends, "undisclosed": [k for k in KINDS if k not in depends], "count": None}

    def _ballots(self, machine: Any, height: int, withdrawn: set[str]) -> None:
        """The last count of a ballot is the one that decided it, or that of the last block in which it was open."""
        state, counted = machine.state, machine.counted_members(height)
        decided = {e[1]: e[2] for e in machine.member_events if e[0] == "decided"}
        for aid, row in self.applications.items():
            if row["ended_at"] is not None:
                continue
            if aid in state.member_applications:
                if height > row["applied_at"] + machine.params_at(row["applied_at"]).application_notice:
                    row["status"], row["count"] = VOTING, machine.member_tally(state.member_applications[aid], counted, height)
                continue
            row["ended_at"], row["count"] = height, decided.get(aid, row["count"])
            row["status"] = ADMITTED if aid in decided else WITHDRAWN if aid in withdrawn or height < row["valid_until"] else EXPIRED
        for rid, row in self.removals.items():
            if row["ended_at"] is not None:
                continue
            if rid in state.member_removals:
                row["count"] = machine.removal_tally(state.member_removals[rid], counted)
                continue
            row["ended_at"], row["count"] = height, decided.get(rid, row["count"])
            row["status"] = REMOVED if rid in decided else EXPIRED if height == row["valid_until"] else DROPPED

    def _changes(self, machine: Any, height: int) -> None:
        """The count of a change is the one made at the end of its vote, or before that, as it stands now."""
        for how, cid, found in machine.rule_events:
            if how == PROPOSED:
                continue
            row = self.changes[cid]
            if how == ACCEPTED:
                row["count"] = found
                continue
            row["status"], row["ended_at"] = how, height
            if how == REFUSED:
                row["count"] = found
            elif how == STOPPED:
                row["stop_count"] = found
            elif how == NOT_READY:
                row["ready_count"] = found
            else:
                row["why"] = found
        for cid, now in dict(machine.state.rule_changes.items()).items():
            row = self.changes[cid]
            if now["accepted"]:
                row["status"], row["stop_count"] = WAITING, machine.stop_tally(now, height)
                if "ready" in now:
                    row["ready_count"] = machine.ready_tally(now, height)
                    if height >= now["effective_at"]:
                        row["status"] = AWAITS_VALIDATORS
            elif height > now["opens"]:
                row["status"], row["count"] = VOTING, machine.change_tally(now, height)

    def _current(self, op: str) -> dict[str, Any]:
        return next(m for m in reversed(self.members) if m["operator_id"] == op)

    def _memberships(self, machine: Any, height: int) -> None:
        for how, op, *_ in machine.member_events:
            if how != "decided":
                m = self._current(op)
                m["ended_at"], m["how"] = height, how
        held = machine.state.governance_members
        running = {m["operator_id"]: m for m in self.members if m["ended_at"] is None}
        for op, now in sorted(held.items()):
            if op in running:
                running[op]["until"] = now["until"]
            else:
                self.members.append({"operator_id": op, "since": now["since"], "until": now["until"], "renewed": [],
                                     "ended_at": None, "how": None})

    def voters(self) -> dict[str, dict[str, Any]]:
        """Each member that could vote on an application or a removal, with its last vote on each."""
        out: dict[str, dict[str, Any]] = {}
        for bid, row in (*self.applications.items(), *self.removals.items()):
            if row["count"] is None or row["count"].get("decided_by") == "validators":
                continue
            last = {v["operator_id"]: v["vote"] for v in row["votes"] if "validator_key" not in v}
            for op in sorted({*last, *row["count"]["not_voted"]}):
                how = last.get(op, "not_voted")
                mine = out.setdefault(op, {"yes": 0, "no": 0, "not_voted": 0, "on": []})
                mine[how] += 1
                mine["on"].append({"ballot_id": bid, "vote": how})
        return dict(sorted(out.items()))


def _said(body: dict[str, Any], height: int) -> dict[str, Any]:
    return {"height": height, **{k: body[k] for k in ("vote", "reason_code", "evidence_hash") if body.get(k) is not None}}


def governance(genesis: Genesis, blocks: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """The report, as of the last block. Its flags: fewer members count than the network needs, and a
    change waits to take effect."""
    book = _Governance()
    for height, _, machine in replay(genesis, blocks):
        book.block(machine, height)
    height, state = machine.state.height, machine.state
    report: dict[str, Any] = {"network_id": genesis.chain_id, "height": height, "flags": [],
                              "member_criteria": None, "members": [], "applications": [], "removals": [], "voters": {},
                              "rules": {}, "changes": []}
    if genesis.governance is not None:
        standing = machine.member_standing(height)
        for m in book.members:
            if m["ended_at"] is None:
                op = m["operator_id"]
                m |= {"counts": standing[op] is None, "rests": standing[op], "owner": machine.group_of(op),
                      "evidence": evidence_level(state, [op])}
        counted = [op for op, rests in standing.items() if rests is None]
        voters = book.voters()
        report |= {
            "member_criteria": machine.member_criteria, "members": book.members, "changes": list(book.changes.values()),
            "rules": {name: {"value": held[-1][1], "since": held[-1][0], "before": held[:-1]}
                      for name, held in sorted(state.rules_in_force.items())},
            "applications": list(book.applications.values()), "removals": list(book.removals.values()), "voters": voters,
            "count": {"members": len(standing), "counting": len(counted), "needed": machine.params.min_members,
                      "from_the_genesis": sum(state.governance_members[op]["since"] == genesis.start for op in counted),
                      "validator_owners": len(owners(state, (r["operator_id"] for r in state.validators.values()
                                                             if power_at(r, height) > 0)))},
            "never_accepted_a_newcomer": [op for op, mine in voters.items() if (votes := [
                v["vote"] for v in mine["on"] if v["ballot_id"] in book.applications]) and "yes" not in votes]}
        if machine.too_few(counted):
            report["flags"].append(f"{len(counted)} members count, fewer than the {machine.params.min_members} needed: the "
                                   "validators decide who becomes one, nobody is removed, and no rule can change")
        for row in book.changes.values():
            if row["status"] in (WAITING, AWAITS_VALIDATORS) and "ready" in row:
                new, n = row["changes"][0]["to"], row["ready_count"]
                report["flags"].append(
                    f"change {row['change_id']}: version {new['number']} of the rules starts from height {row['effective_at']} on, "
                    f"once more than two thirds of the validators' power is ready ({n['ready']} of {n['of']} now), and not after "
                    f"height {row['ready_by']}. A node that can't run it stops there")
            elif row["status"] == WAITING:
                report["flags"].append(f"change {row['change_id']} of {', '.join(c['name'] for c in row['changes'])} takes effect "
                                       f"at height {row['effective_at']}, unless more than half of a group stops it")
    return {**report, "report_hash": hash_value(report)}

"""The report on the Presidium (ADR 0018 §3.2 item 15): who held each office and how it left it, the candidates, the votes and
the draws, and every statement with its answers. It computes again what each office's report says it is based on, and shows the
calls after which nothing happened. A pure computation from the blocks.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from .admissions_report import admissions
from .affiliations import KINDS, dependencies_of
from .canonical import hash_value
from .consensus import OFFICES, Genesis
from .dependency_report import dependencies
from .gateway.reconcile import replay
from .governance_report import governance
from .incident_report import incidents
from .nodes import node_status
from .offices import AGAINST, STAND, candidacy_id
from .offices import VOTE as CANDIDATE_VOTE
from .statements import (
    ANSWER,
    CALL,
    PUBLISH,
    REPORT,
    statement_id,
)
from .validators import power_at
from .work_report import work

OPEN = "open"
# What the basis of a report turns out to be. Copies are shown by the gateways' logs, which the blocks don't have.
SAME, DIFFERS, NEEDS_LOGS = "same", "differs", "needs_the_gateways_logs"
FROM_THE_BLOCKS: dict[str, Callable[[Genesis, Iterable[dict[str, Any]]], dict[str, Any]]] = {
    "admissions": admissions, "dependencies": dependencies, "governance": governance, "incidents": incidents, "work": work}
# The operations that do what a call asks for. None: the ledger doesn't show it.
FOLLOWS: dict[str, tuple[str, ...] | None] = {
    "second_look": ("assignCorroboration", "attestChecks", "recordCheckpoint", "recordSynthesis", "registerWorkflow", "stopWorkflow"),
    "repairs": ("activateNode", "approveValidatorChange", "exitGateway", "exitNode", "exitValidator", "proposeGatewayPolicy",
                "proposeValidatorRemoval", "reinstateNode", "rotateKey", "rotateOperatorKey", "rotateValidatorKey"),
    "variety": ("applyValidator", "declareAffiliation", "exitGateway", "proposeGatewayPolicy", "registerNode", "updateProvenance"),
    "candidates": ("applyMember", "applyValidator", "standForOffice"),
    "reviewers": ("challengeApplication", "reviewRuleChange"),
    "votes": ("approveValidatorChange", "voteAsMember", "voteOnApplication", "voteOnCandidate", "voteOnHolder", "voteOnRuleChange",
              "voteOnTreasuryGrant"),
    "containment": ("approveValidatorChange", "containNodes", "revokeCapability", "stopWorkflow", "suspendNode"),
    "end_of_containment": ("approveValidatorChange", "reinstateNode", "releaseNodes"),
    "renewal": ("approveValidatorChange", "containNodes", "suspendNode"), "review": None, "copies": None,
    "changes": ("proposeRuleChange",), "reasons": None,
    "second_thoughts": ("voteAsMember", "voteOnApplication", "voteOnCandidate", "voteOnHolder", "voteOnRuleChange",
                        "voteOnTreasuryGrant")}


def _names(value: Any, wanted: str) -> bool:
    """Does ``wanted`` stand anywhere in the payload?"""
    if isinstance(value, dict):
        return any(_names(v, wanted) for v in value.values())
    if isinstance(value, list):
        return any(_names(v, wanted) for v in value)
    return value == wanted


def _vote(body: dict[str, Any], height: int) -> dict[str, Any]:
    return {"operator_id": body["operator_id"], "height": height,
            **{k: body[k] for k in ("vote", "reason_code", "evidence_hash") if body[k] is not None}}


class _Presidium:
    def __init__(self) -> None:
        self.terms: list[dict[str, Any]] = []
        self.candidacies: dict[str, dict[str, Any]] = {}
        self.statements: dict[str, dict[str, Any]] = {}
        self.draws: list[dict[str, Any]] = []
        self.chairs: list[dict[str, Any]] = []
        self.entries = 0

    def _term(self, office: str) -> dict[str, Any]:
        return next(t for t in reversed(self.terms) if t["office"] == office)

    def block(self, machine: Any, height: int) -> None:
        calls = [s for s in self.statements.values() if s["kind"] == CALL and height < s["valid_until"]]
        for entry in machine.entries[self.entries:]:
            operation, payload = entry["entry"]["operation"], entry["entry"]["payload"]
            for s in calls:
                if operation in (FOLLOWS[s["call"]] or ()) and (s["about"] is None or _names(payload, s["about"]["id"])):
                    s["followed_by"].append({"height": height, "operation": operation})
            body = payload.get("body")
            if operation == STAND:
                cid = candidacy_id(body)
                self.candidacies[cid] = {"candidacy_id": cid, **{k: body[k] for k in (
                    "operator_id", "offices", "number", "document_hash", "valid_until")}, "applied_at": height, "status": OPEN,
                    "ended_at": None, "votes": [], "count": None}
            elif operation == CANDIDATE_VOTE:
                self.candidacies[body["candidacy_id"]]["votes"].append(_vote(body, height))
            elif operation == AGAINST:
                self._term(body["office"])["votes"].append(_vote(body, height))
            elif operation == PUBLISH:
                self._published(machine, body, height)
                calls += [self.statements[statement_id(body)]] if body["kind"] == CALL else []
            elif operation == ANSWER:
                self.statements[body["statement_id"]]["answers"].append(
                    {"operator_id": body["operator_id"], "height": height, "answer": body["answer"], "reasons_hash": body["reasons_hash"]})
        self.entries = len(machine.entries)
        self._events(machine, height)
        counted = machine.counted_members(height)
        for cid, c in dict(machine.state.office_candidacies.items()).items():
            self.candidacies[cid]["count"] = machine.candidate_tally(c, counted)
        chair = machine.chair()
        who = None if chair is None else machine.state.offices[chair]["holder"]
        if not self.chairs and chair is None or self.chairs and (self.chairs[-1]["office"], self.chairs[-1]["operator_id"]) == (chair, who):
            return
        self.chairs.append({"from": height + 1, "office": chair, "operator_id": who})

    def _published(self, machine: Any, body: dict[str, Any], height: int) -> None:
        node = next(rec for nid, rec in machine.state.nodes.items() if nid == body["node_id"])
        sid = statement_id(body)
        self.statements[sid] = {
            "statement_id": sid, **{k: body[k] for k in ("kind", "office", "operator_id", "node_id", "document_hash", "valid_until",
                                                         "basis", "call", "to", "about")},
            "model": node.model, "published_at": height, "ended_at": None, "status": OPEN, "answers": [], "offices": {},
            "of_the_presidium": False}
        if body["kind"] == CALL:
            self.statements[sid]["followed_by"] = []

    def _events(self, machine: Any, height: int) -> None:
        for how, what, *more in machine.office_events:
            if how == "holds":
                self.terms.append({"office": what, "operator_id": more[0], "since": height + 1, "ends": None, "ended_at": None, "how": None,
                                   "missed": [], "votes": []})
            elif how == "left":
                self._term(what).update(ended_at=height, how=more[1])
            elif how == "missed":
                self._term(what)["missed"].append(height)
            elif how == "ended":
                self.candidacies[what].update(status=more[0], ended_at=height)
            elif how == "listed":
                self.draws.append(what)
            elif how == "closed":
                self.statements[what].update(status=more[0], ended_at=height)
                self._answered(machine, self.statements[what], more[1])
        draw = next((d for _, d in machine.state.office_draw.items()), None)
        if draw is not None and self.draws and self.draws[-1]["number"] == draw["number"]:
            self.draws[-1] = draw
        for sid, now in dict(machine.state.office_statements.items()).items():
            self._answered(machine, self.statements[sid], now)
        for name, office in dict(machine.state.offices.items()).items():
            if office["holder"] is not None:
                self._term(name)["ends"] = office["ends"]

    @staticmethod
    def _answered(machine: Any, row: dict[str, Any], now: dict[str, Any]) -> None:
        row["offices"], row["of_the_presidium"] = {n: a["answer"] for n, a in sorted(now["offices"].items())}, machine.of_the_presidium(now)
        last = {who: a["answer"] for who, a in now["answers"].items()}
        for a in ("agree", "disagree"):
            row[f"{a}s"] = sorted(who for who, said in last.items() if said == a)


def _again(genesis: Genesis, records: list[dict[str, Any]], book: _Presidium) -> None:
    """Compute again, from the blocks up to the height that it names, what each report says it is based on. A basis is the
    report that the blocks give, without any gateway's log and without ``--since``."""
    made: dict[tuple[str, int], str] = {}
    for s in book.statements.values():
        if s["kind"] != REPORT:
            continue
        name, height = s["basis"]["report"], s["basis"]["height"]
        make = FROM_THE_BLOCKS.get(name)
        if make is None:
            s["basis_is"] = NEEDS_LOGS
            continue
        if (name, height) not in made:
            made[name, height] = make(genesis, [r for r in records if r["height"] <= height])["report_hash"]
        s["basis_is"] = SAME if made[name, height] == s["basis"]["hash"] else DIFFERS


def _now(machine: Any, height: int) -> dict[str, Any]:
    """The offices as of the last block, and what their holders have in common."""
    state, chair, out = machine.state, machine.chair(), {}
    offices = dict(state.offices.items())
    for name in OFFICES if offices else ():
        o = offices[name]
        op = o["holder"]
        out[name] = {
            "operator_id": op, "owner": op and machine.group_of(op), "chair": name == chair,
            **{k: o[k] for k in ("since", "ends", "empty_since", "next", "absent_until", "missed")},
            "absent": op is not None and machine.is_absent(name, height),
            "against": machine.holder_tally(o, height) if op else None,
            "nodes": {nid: rec.model for nid, rec in state.nodes.items() if rec.operator_id == op and node_status(rec, height) == "Active"}}
    holders = {name: o["operator_id"] for name, o in out.items() if o["operator_id"]}
    running = {r["operator_id"] for r in state.validators.values() if power_at(r, height) > 0}
    shared: dict[str, dict[str, list[str]]] = {}
    for kind in KINDS:
        by: dict[str, list[str]] = {}
        for name, op in holders.items():
            for provider in dependencies_of(state, op).get(kind) or ():
                by.setdefault(provider, []).append(name)
        if by := {p: names for p, names in sorted(by.items()) if len(names) > 1}:
            shared[kind] = by
    return {"offices": out, "chair": chair, "empty": [n for n, o in out.items() if not o["operator_id"]],
            "with_a_validator": [n for n, op in holders.items() if op in running], "share_a_provider": shared}


def presidium(genesis: Genesis, blocks: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """The report, as of the last block. Its flags: reports that were missed, a report whose basis isn't what the blocks show,
    and calls after which nothing happened."""
    records, book = list(blocks), _Presidium()
    for height, _, machine in replay(genesis, records):
        book.block(machine, height)
    _again(genesis, records, book)
    height, flags = machine.state.height, []
    for t in book.terms:
        flags += [f"{t['operator_id']} missed the report of {t['office']} in the period that ended at height {h}" for h in t["missed"]]
    for s in book.statements.values():
        if s.get("basis_is") == DIFFERS:
            flags.append(f"statement {s['statement_id']} of {s['office']}: the blocks up to height {s['basis']['height']} don't give "
                         f"the {s['basis']['report']} report that it names")
        if s["kind"] == CALL and FOLLOWS[s["call"]] is None:
            s["followed_by"] = None
        if s["kind"] == CALL and s["ended_at"] is not None and s["followed_by"] == []:
            flags.append(f"call {s['statement_id']} of {s['office']} for {s['call']}: nothing of it happened until its time was up")
    report = {"network_id": genesis.chain_id, "height": height, **_now(machine, height), "terms": book.terms, "chairs": book.chairs,
              "candidacies": list(book.candidacies.values()), "draws": book.draws, "statements": list(book.statements.values()),
              "flags": flags}
    return {**report, "report_hash": hash_value(report)}



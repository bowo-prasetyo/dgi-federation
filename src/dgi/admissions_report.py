"""The admissions report (ADR 0015 §3.1 item 9): who applied to become a validator, what was said about it, who voted
how and who didn't, and how each trial ended. Where validators have terms, also every draw and every seat (§3.2 item 16).
A pure computation from the blocks.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from .admission import ANSWER, APPLY, CHALLENGE, VOTE, WITHDRAW, application_id
from .affiliations import KINDS, dependencies_of, evidence_level
from .canonical import hash_value
from .consensus import Genesis
from .gateway.reconcile import replay

# How an application stands, or ended. After ACCEPTED, "trial" says how it went on.
NOTICE, VOTING, ACCEPTED, WITHDRAWN, EXPIRED = "notice", "voting", "accepted", "withdrawn", "expired"
# One for another term: it was drawn again, or its validator left its seat.
RENEWED, LEFT = "renewed", "left"


class _Admissions:
    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}
        self.entries = 0
        self.draws: list[dict[str, Any]] = []

    def block(self, machine: Any, height: int) -> None:
        withdrawn = set()
        for entry in machine.entries[self.entries:]:
            operation, payload = entry["entry"]["operation"], entry["entry"]["payload"]
            if operation == APPLY:
                self._applied(machine, payload["body"], height)
            elif operation in (CHALLENGE, ANSWER, VOTE, WITHDRAW):
                body = payload["body"]
                if body["application_id"] not in self.rows:
                    continue  # to become a member: that is dgi.governance_report's
                row = self.rows[body["application_id"]]
                if operation == WITHDRAW:
                    withdrawn.add(row["application_id"])
                    continue
                kind, named = {CHALLENGE: ("challenges", ("operator_id", "reason_code", "evidence_hash")),
                               ANSWER: ("answers", ("evidence_hash",)),
                               VOTE: ("votes", ("validator_key", "vote", "reason_code", "evidence_hash"))}[operation]
                said = {"height": height, **{k: body[k] for k in named if body[k] is not None}}
                if operation == VOTE:
                    said["operator_id"] = machine.state.validators[body["validator_key"]]["operator_id"]
                row[kind].append(said)
        self.entries = len(machine.entries)
        still = machine.state.validator_applications
        for aid, row in self.rows.items():
            if row["ended_at"] is not None:
                continue
            opens = row["applied_at"] + machine.params_at(row["applied_at"]).application_notice
            if height > opens:
                self._count(machine, row, height)
            if aid in still:
                row["status"] = NOTICE if height <= opens else VOTING
                continue
            row["ended_at"] = height
            draw = machine.state.validator_draw
            row["status"] = WITHDRAWN if aid in withdrawn else ACCEPTED if self._trial(machine, aid) is not None else \
                RENEWED if draw is not None and draw["winner"] == aid else EXPIRED if height >= row["valid_until"] else LEFT
        draw = machine.state.validator_draw
        if draw is not None:
            if not self.draws or self.draws[-1]["number"] != draw["number"]:
                self.draws.append(draw)
            self.draws[-1] = draw

    @staticmethod
    def _trial(machine: Any, aid: str) -> dict[str, Any] | None:
        return next((t for r in machine.state.validators.values() if (t := r.get("trial")) and t["application_id"] == aid), None)

    def _applied(self, machine: Any, body: dict[str, Any], height: int) -> None:
        op, aid = body["operator_id"], application_id(body)
        depends = dependencies_of(machine.state, op)
        self.rows[aid] = {
            "application_id": aid, **{k: body[k] for k in ("operator_id", "validator_key", "power", "number",
                                                           "criteria_hash", "disclosure_hash", "valid_until")},
            "applied_at": height, "status": NOTICE, "ended_at": None, "challenges": [], "answers": [], "votes": [],
            "group": machine.state.validator_affiliations[op]["group"], "evidence": evidence_level(machine.state, [op]),
            "dependencies": depends, "undisclosed": [k for k in KINDS if k not in depends],
            "count": None, "trial": None}
        if machine.has_terms:  # an applicant that has the seat asks for another term
            self.rows[aid]["renewal"] = body["validator_key"] in machine.state.validators

    @staticmethod
    def _count(machine: Any, row: dict[str, Any], height: int) -> None:
        """The votes that count, and who has cast none, as of this block."""
        power, last = machine.voters(row["operator_id"], height), {v["validator_key"]: v["vote"] for v in row["votes"]}
        row["count"] = {
            "power": sum(power.values()), **{x: sum(p for k, p in power.items() if last.get(k) == x) for x in ("yes", "no")},
            "not_voted": [{"validator_key": k, "operator_id": machine.state.validators[k]["operator_id"]}
                          for k in sorted(power) if k not in last]}
        row["count"]["enough"] = machine.enough(row["count"]["yes"], row["count"]["power"])

    def finish(self, machine: Any) -> None:
        for row in self.rows.values():
            if row["status"] == ACCEPTED:
                trial = self._trial(machine, row["application_id"])
                row["trial"] = {k: trial[k] for k in ("blocks", "signed", "result", "ended")}

    def voters(self) -> dict[str, dict[str, Any]]:
        """Each operator that could vote, with its last vote on every application that came to a vote."""
        out: dict[str, dict[str, Any]] = {}
        for row in self.rows.values():
            seen = {v["operator_id"]: v for v in row["votes"]}  # the last one counts
            silent = {} if row["count"] is None else {v["operator_id"]: None for v in row["count"]["not_voted"]}
            for op, vote in {**silent, **seen}.items():
                mine = out.setdefault(op, {"yes": 0, "no": 0, "not_voted": 0, "on": []})
                how = "not_voted" if vote is None else vote["vote"]
                mine[how] += 1
                mine["on"].append({"application_id": row["application_id"], "vote": how,
                                   "height": None if vote is None else vote["height"]})
        return dict(sorted(out.items()))


def _seats(genesis: Genesis, machine: Any, book: _Admissions) -> dict[str, Any]:
    """What the spec worries about (§3.2 item 16)."""
    seats = machine.seat_report()
    holders = {s["operator_id"] for s in seats}
    newcomers = {aid for aid, row in book.rows.items() if not row["renewal"]}
    asked = {op: [v["vote"] for v in mine["on"] if v["application_id"] in newcomers] for op, mine in book.voters().items()}
    return {"seats": seats, "draws": book.draws,
            "genesis_operators": {"at_first": len(genesis.validator_operators),
                                  "still_there": sorted(o for _, o, _ in genesis.validator_operators if o in holders)},
            "never_accepted_a_newcomer": [op for op, votes in asked.items() if votes and "yes" not in votes],
            "flags": [f"seat {s['seat']} is overdue since height {s['overdue_since']}, and {s['operator_id']} still has it"
                      for s in seats if s["overdue_since"] is not None and not s["changing"]]}


def admissions(genesis: Genesis, blocks: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """The report, as of the last block."""
    book = _Admissions()
    for height, _, machine in replay(genesis, blocks):
        book.block(machine, height)
    book.finish(machine)
    report = {"network_id": genesis.chain_id, "height": machine.state.height, "criteria": machine.validator_criteria,
              "applications": list(book.rows.values()), "voters": book.voters()}
    if machine.has_terms:
        report |= _seats(genesis, machine, book)
    return {**report, "report_hash": hash_value(report)}

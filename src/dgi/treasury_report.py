"""The report on the coin and the treasury (ADR 0019 §3.2): how many coins there are and where, each account and what was paid into
it, and every grant with its votes. A pure computation from the blocks.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from .admissions_report import NOTICE, VOTING
from .affiliations import owner_of
from .canonical import hash_value
from .consensus import Genesis
from .gateway.reconcile import replay
from .governance_report import WAITING, _said
from .rule_changes import ACCEPTED, PROPOSED, REFUSED, STOPPED
from .treasury import NOW, PAID, PROPOSE, VOTE, coins_of, grant_id, total


class _Treasury:
    def __init__(self) -> None:
        self.grants: dict[str, dict[str, Any]] = {}
        self.periods: list[dict[str, Any]] = []
        self.received: dict[str, list[dict[str, Any]]] = {}
        self.entries = 0

    def block(self, machine: Any, height: int) -> None:
        proposed = {gid: found for how, gid, found in machine.treasury_events if how == PROPOSED}
        for entry in machine.entries[self.entries:]:
            operation, body = entry["entry"]["operation"], entry["entry"]["payload"].get("body")
            if operation == PROPOSE:
                gid = grant_id(body)
                self.grants[gid] = {
                    "grant_id": gid, "proposer": body["operator_id"], "proposed_at": height, "status": NOTICE, "ended_at": None,
                    "why": None, "amount": total(body["payments"]), **{k: body[k] for k in ("number", "purpose", "payments", "document_hash")},
                    **proposed[gid], "votes": [], "count": None, "stop_count": None}
            elif operation == VOTE:
                self.grants[body["grant_id"]]["votes"].append({"operator_id": body["operator_id"], **_said(body, height)})
        self.entries = len(machine.entries)
        for how, gid, found in machine.treasury_events:
            if gid is None:
                self.periods.append({**{k: machine.state.treasury[NOW][k] for k in ("period", "from", "ends", "start")}, "new": found, "granted": 0})
                continue
            if how == PROPOSED:
                continue
            row = self.grants[gid]
            if how == ACCEPTED:
                row["count"] = found
                continue
            row["status"], row["ended_at"] = how, height
            if how in (REFUSED, STOPPED):
                row["count" if how == REFUSED else "stop_count"] = found
            else:
                row["why"] = found
            if how == PAID:
                for p in row["payments"]:
                    self.received.setdefault(p["operator_id"], []).append({"height": height, "grant_id": gid, "amount": p["amount"]})
        for gid, now in dict(machine.state.treasury_grants.items()).items():
            row = self.grants[gid]
            if now["accepted"]:
                row["status"], row["stop_count"] = WAITING, machine.stop_tally(now, height)
            elif height > now["opens"]:
                row["status"], row["count"] = VOTING, machine.grant_tally(now, height)
        if self.periods:
            self.periods[-1]["granted"] = machine.state.treasury[NOW]["granted"]


def treasury(genesis: Genesis, blocks: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """The report, as of the last block. Amounts are millionths of a coin, and the coin is this network's: one of another
    network, a branch included, is another coin (§3.5). Its flag: a grant waits, and can still be stopped."""
    book = _Treasury()
    for height, _, machine in replay(genesis, blocks):
        book.block(machine, height)
    state, params = machine.state, machine.params
    now = state.treasury[NOW] if params.coin else None
    report: dict[str, Any] = {
        "network_id": genesis.chain_id, "height": state.height, "coin": params.coin,
        "flags": [f"grant {gid} is accepted, and pays at height {g['effective_at']} unless it is stopped"
                  for gid, g in book.grants.items() if g["status"] == WAITING],
        "coins": None if now is None else {
            "all": coins_of(state), "at_the_start": params.coin_supply, "new": now["new"], "treasury": now["balance"],
            "accounts": sum(state.accounts.values())},
        "this_period": None if now is None else {
            "from": now["from"], "ends": now["ends"], "granted": now["granted"], "grants_at_most": machine.grant_limit()},
        "periods": book.periods,
        "accounts": [{"operator_id": op, "owner": owner_of(state, op), "balance": b, "left_the_network": machine.is_away(op),
                      "received": book.received.get(op, [])} for op, b in sorted(state.accounts.items())],
        "grants": list(book.grants.values())}
    return {**report, "report_hash": hash_value(report)}

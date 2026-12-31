"""The report on the coin and the treasury (ADR 0019 §3.2): how many coins there are and where, each account and what was paid into
it or from it, every workflow that somebody paid for (§3.3), and every grant with its votes. A pure computation from the blocks.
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
from .payments import LOCKED, RETURNED, ROLE, SHARES, WORK_EVENTS
from .rule_changes import ACCEPTED, PROPOSED, REFUSED, STOPPED
from .transfers import TRANSFERRED
from .treasury import NOW, PAID, PROPOSE, VOTE, coins_of, grant_id, locked, total


class _Treasury:
    def __init__(self) -> None:
        self.grants: dict[str, dict[str, Any]] = {}
        self.periods: list[dict[str, Any]] = []
        self.received: dict[str, list[dict[str, Any]]] = {}
        self.work: dict[str, dict[str, Any]] = {}
        self.moved: dict[str, dict[str, int]] = {}  # operator -> what came in or went out, by why
        self.transfers: list[dict[str, Any]] = []
        self.entries = 0
        self.under_way: set[str] = set()

    def _moves(self, op: str, why: str, amount: int) -> None:
        row = self.moved.setdefault(op, dict.fromkeys(("for_work", "for_validating", "for_requests", "fees", "from_others", "to_others"), 0))
        row[why] += amount

    def _paid(self, how: str, wid: str | None, found: dict[str, Any], height: int) -> None:
        """What was paid for work, and to validators (§3.3)."""
        if how == SHARES:
            self.periods[-1]["shared"] = found
            for op in found["to"]:
                self._moves(op, "for_validating", found["each"])
            return
        if how == LOCKED:
            self.work[wid] = {"workflow_id": wid, "operator_id": found["operator_id"], "registered_at": height, "price": found["price"],
                              "roles": found["roles"], "fee": found["fee"], "extra": found["extra"], "paid": [], "returned": 0, "ended_at": None}
            self.under_way.add(wid)  # it can end in this very block (§14)
            self._moves(found["operator_id"], "for_requests", -found["price"] * found["roles"])
            self._moves(found["operator_id"], "fees", -found["fee"] - found["extra"])
        elif how == ROLE:
            self.work[wid]["paid"].append({"height": height, **found})
            if found["to"] is not None:
                self._moves(found["to"], "for_work", found["amount"])
        elif how == RETURNED:
            self.work[wid]["returned"] = found["amount"]
            self._moves(found["operator_id"], "for_requests", found["amount"])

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
            if how in WORK_EVENTS:
                self._paid(how, gid, found, height)
                continue
            if how == TRANSFERRED:
                self.transfers.append({"height": height, **found})
                self._moves(found["from"], "to_others", -found["amount"])
                self._moves(found["to"], "from_others", found["amount"])
                continue
            if gid is None:
                self.periods.append({**{k: machine.state.treasury[NOW][k] for k in ("period", "from", "ends", "start")}, "new": found, "granted": 0, "fees": 0, "shared": None})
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
            self.periods[-1] |= {k: machine.state.treasury[NOW][k] for k in ("granted", "fees")}
        for wid in self.under_way - set(machine.state.coins_locked):
            self.work[wid]["ended_at"] = height
        self.under_way = set(machine.state.coins_locked)


def treasury(genesis: Genesis, blocks: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """The report, as of the last block. Amounts are millionths of a coin, and the coin is this network's: one of another
    network, a branch included, is another coin (§3.5). Its flag: a grant waits, and can still be stopped."""
    book = _Treasury()
    for height, _, machine in replay(genesis, blocks):
        book.block(machine, height)
    state, params = machine.state, machine.params
    now = state.treasury[NOW] if params.coin else None
    report: dict[str, Any] = {
        "network_id": genesis.chain_id, "height": state.height, "coin": params.coin, "coins_can_be_passed_on": params.coin_transfers,
        "flags": [f"grant {gid} is accepted, and pays at height {g['effective_at']} unless it is stopped"
                  for gid, g in book.grants.items() if g["status"] == WAITING],
        "coins": None if now is None else {
            "all": coins_of(state), "at_the_start": params.coin_supply, "new": now["new"], "treasury": now["balance"],
            "accounts": sum(state.accounts.values()), "locked_for_work": sum(locked(x) for x in state.coins_locked.values()),
            "fees_to_share": now["fees"]},
        "this_period": None if now is None else {
            "from": now["from"], "ends": now["ends"], "granted": now["granted"], "grants_at_most": machine.grant_limit(),
            "blocks_signed": dict(sorted(state.blocks_signed.items()))},
        "prices": None if now is None else {"role": params.coin_role_price, "fee": params.coin_fee, "fee_now": machine.work_fee()},
        "periods": book.periods,
        "accounts": [{"operator_id": op, "owner": owner_of(state, op), "balance": state.accounts.get(op, 0),
                      "left_the_network": machine.is_away(op), "received": book.received.get(op, []), "moved": book.moved.get(op),
                      "key_replaced_at": sorted(h for held in state.former_operator_keys.values() for o, h in held.items() if o == op)}
                     for op in sorted({*state.accounts, *book.received, *book.moved})],
        "transfers": book.transfers, "work": list(book.work.values()),
        "grants": list(book.grants.values())}
    return {**report, "report_hash": hash_value(report)}

"""The coin and the treasury (ADR 0019 §3.2).

A network has a coin only if its genesis says so, or if both groups introduce it by a change of a rule. Then there are
accounts, one for each operator that was paid something, and a treasury, in which all coins begin. Nobody holds a key to it:
coins leave it by a grant, on which the validators vote with their power and the members with one vote each. No operation
takes coins from an account.

A balance decides nothing but whether its owner can pay. So nothing outside this module reads one, or a grant; the tests keep
them out of reach of everything else.

:class:`TreasuryRules` is mixed into :class:`dgi.registry.StateMachine`, and follows its rules, as :mod:`dgi.validators` does.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .affiliations import silent
from .canonical import hash_value
from .consensus import MAX_COINS, ConsensusParams, GenesisError
from .keys import KeyPair
from .presence import WITHDRAWN
from .rule_changes import (
    ABSTAIN,
    ACCEPTED,
    INVALID,
    KEEP,
    MEMBERS,
    NO,
    OBJECTION_CODES,
    PROPOSED,
    REFUSED,
    STOP,
    STOPPED,
    YES,
    times_of,
)
from .validators import _error, _int, _signed

if TYPE_CHECKING:  # pragma: no cover
    from .registry import RegistryState

PROPOSE, VOTE = TREASURY_OPERATIONS = ("proposeTreasuryGrant", "voteOnTreasuryGrant")
PURPOSES = ("gateways_and_storage", "research", "security", "software", "validators", "work_requests")
MAX_PAYMENTS = 16  # in one grant
SHARE = 10  # grants of one period take at most the tenth part of what the treasury held when it began
NOW = "now"  # the one key of ``treasury``
PAID = "paid"  # how a grant ends, besides REFUSED, INVALID, STOPPED and WITHDRAWN
# In the schedule.
COUNT, EFFECT = "treasuryCount", "treasuryPays"
FIELDS = ("accounts", "treasury", "treasury_grants", "treasury_proposers", "treasury_grants_objected", "coins_locked", "work_undrawn",
          "blocks_signed", "coins_sent")


def build_grant(network_id: str, *, operator_id: str, operator_key: KeyPair, number: int, purpose: str,
                payments: dict[str, int], document_hash: str) -> dict[str, Any]:
    """``proposeTreasuryGrant``. ``number``: the next of the operator's proposals. ``payments``: operator_id -> how much, in
    millionths of a coin. ``document_hash``: of the document with the reasons, and any interest that the proposer has in it."""
    return _signed(network_id, PROPOSE, {
        "network_id": network_id, "operator_id": operator_id, "number": number, "purpose": purpose,
        "payments": [{"operator_id": op, "amount": payments[op]} for op in sorted(payments)], "document_hash": document_hash},
        operator_key)


def build_grant_vote(network_id: str, *, operator_id: str, operator_key: KeyPair, grant_id: str, number: int, vote: str,
                     reason_code: str | None = None, evidence_hash: str | None = None) -> dict[str, Any]:
    """``voteOnTreasuryGrant``: as ``voteOnRuleChange``."""
    return _signed(network_id, VOTE, {"network_id": network_id, "operator_id": operator_id, "grant_id": grant_id,
                                      "number": number, "vote": vote, "reason_code": reason_code,
                                      "evidence_hash": evidence_hash}, operator_key)


def grant_id(body: dict[str, Any]) -> str:
    return "tg-" + hash_value({"operation": PROPOSE, "body": body}).split(":", 1)[1][:32]


def total(payments: list[dict[str, Any]]) -> int:
    return sum(p["amount"] for p in payments)


def locked(lock: dict[str, Any]) -> int:
    """What is still locked for a workflow (§3.3 item 11)."""
    return lock["price"] * (lock["roles"] - len(lock["settled"]))


def add_to(accounts: dict[str, int], op: str, amount: int) -> None:
    """An account that is empty isn't there."""
    if balance := accounts.get(op, 0) + amount:
        accounts[op] = balance
    else:
        accounts.pop(op, None)


def coins_of(state: RegistryState) -> int:
    """All coins there are, wherever they are."""
    return sum(state.accounts.values()) + sum(locked(x) for x in state.coins_locked.values()) \
        + (state.treasury[NOW]["balance"] + state.treasury[NOW]["fees"] if state.treasury else 0)


def coins_go_along(params: ConsensusParams, state: RegistryState) -> None:
    """The coins of an ancestor, in the first state of a branch with these parameters: all as they are, or none (§3.5)."""
    if not params.coin:
        state.accounts, state.treasury = {}, {}
    elif state.treasury and coins_of(state) != params.coin_supply:
        raise GenesisError(f"coin_supply is {params.coin_supply}, and {coins_of(state)} go along: a branch takes all coins as they "
                           "are, or has none (ADR 0019 §3.5)")


class TreasuryRules:
    """The operations of §3.2, and what happens without one."""

    state: RegistryState
    params: ConsensusParams
    network_id: str
    start: int
    # For the report, not state: (what became of a grant, its id, the count, the reason, or when it was
    # proposed its times), or ("period", None, its new coins), or what :mod:`dgi.payments` tells about work and validators.
    treasury_events: list[tuple[str, str | None, Any]]

    def _init_treasury(self) -> None:
        self.treasury_events = []
        self._run_treasury(self.start + 1)

    # -- reading ---------------------------------------------------------------------------------------------
    def grant_limit(self) -> int:
        """What the grants of this period take at most."""
        return self.state.treasury[NOW]["start"] // SHARE

    def grant_tally(self, grant: dict[str, Any], height: int) -> dict[str, Any]:
        """How the vote stands, in each group. All who may vote are counted, those whose owner would be paid too: only their
        yes counts for nothing. If they weren't counted, naming its opponents would give a proposal a majority."""
        paid, out = self._paid(grant), {}
        for group, voters in self.electorate(height, grant["proposed_at"]).items():  # type: ignore[attr-defined]
            said = {op: None if self.is_away(op) else grant["votes"].get(op, {}).get("vote") for op in voters}  # type: ignore[attr-defined]
            own = {op for op in voters if self.group_of(op) in paid}  # type: ignore[attr-defined]
            count = {YES: sum(voters[op] for op in voters if said[op] == YES and op not in own),
                     **{v: sum(voters[op] for op in voters if said[op] == v) for v in (NO, ABSTAIN)}}
            all_ = sum(voters.values())
            # Too few are left of those who were members (ADR 0016 §3.1 item 6).
            enough = 2 * count[YES] > all_ and (group != MEMBERS or len(voters) >= self.params.min_members)
            out[group] = {**count, "of": all_, "enough": enough, "would_be_paid": sorted(own),
                          "not_voted": sorted(op for op in voters if said[op] is None)}
        return out

    def _paid(self, grant: dict[str, Any]) -> set[str]:
        """The owners that a grant would pay."""
        return {self.group_of(p["operator_id"]) for p in grant["payments"]}  # type: ignore[attr-defined]

    def _over(self, payments: list[dict[str, Any]], before: int = 0) -> str | None:
        """Why the treasury can't pay this now, after ``before`` in the same period."""
        if before + total(payments) <= self.grant_limit():
            return None
        return (f"{total(payments)}, after {before} in this period, is more than a tenth of what the treasury held when it "
                f"began: {self.grant_limit()} (ADR 0019 §3.2 item 9)")

    # -- the operations -----------------------------------------------------------------------------------------
    def _coin_body(self, payload: Any, keys: set[str], what: str) -> dict[str, Any]:
        body = self._body(payload, {"network_id", "operator_id"} | keys, {"operator_signature"}, what)  # type: ignore[attr-defined]
        if not self.params.coin:
            raise _error("this network has no coin (ADR 0019 §3)")
        return body

    def _validate_grant(self, payload: Any):
        body = self._coin_body(payload, {"number", "purpose", "payments", "document_hash"}, "treasury grant")
        op, h = self._operator_signed(body, payload, PROPOSE), self._exec_height()  # type: ignore[attr-defined]
        self._enough_members(h)  # type: ignore[attr-defined]
        self._participant(op, h, h + 1)  # type: ignore[attr-defined]
        self._next(body["number"], self.state.treasury_proposers.get(op, {"number": 0})["number"],  # type: ignore[attr-defined]
                   f"operator {op}'s proposals")
        self._evidence(body["document_hash"], "document_hash")  # type: ignore[attr-defined]
        own = self.group_of(op)  # type: ignore[attr-defined]
        for gid, g in self.state.treasury_grants.items():
            if not g["accepted"] and self.group_of(g["proposer"]) == own:  # type: ignore[attr-defined]
                raise _error(f"operator {g['proposer']} has grant {gid} open: an owner has one at a time")
        if body["purpose"] not in PURPOSES:
            raise _error(f"purpose is one of {PURPOSES}")
        payments = body["payments"]
        if not isinstance(payments, list) or not 1 <= len(payments) <= MAX_PAYMENTS:
            raise _error(f"a grant pays 1 to {MAX_PAYMENTS} operators")
        for p in payments:
            if not isinstance(p, dict) or set(p) != {"operator_id", "amount"} or not isinstance(p["operator_id"], str):
                raise _error("a payment is {operator_id, amount}")
            if not _int(p["amount"]) or p["amount"] < 1:
                raise _error("an amount is a positive integer, in millionths of a coin")
        named = [p["operator_id"] for p in payments]
        if named != sorted(set(named)):
            raise _error("payments are in the order of their operators, each named once")
        for who in named:
            if who not in self.state.operators:
                raise _error(f"operator {who} is not registered")
            self._not_left(who)  # type: ignore[attr-defined]
            if silent(self.state, who):
                raise _error(f"nobody has said who owns operator {who}: then those who vote don't know whom they pay. It says so "
                             "with declareAffiliation")
        if over := self._over(payments):
            raise _error(over)
        gid = grant_id(body)
        opens = h + self.params.setting_notice
        closes = opens + self.params.setting_voting
        effective_at = closes + self.params.setting_wait + 1

        def commit() -> None:
            self.state.treasury_grants[gid] = {
                "proposer": op, "purpose": body["purpose"], "payments": payments, "document_hash": body["document_hash"],
                "proposed_at": h, "opens": opens, "closes": closes, "effective_at": effective_at, "accepted": False,
                "votes": {}, "stops": {}}
            self.treasury_events.append((PROPOSED, gid, times_of(self.state.treasury_grants[gid])))
            self.state.treasury_proposers[op] = {"number": body["number"], "open": gid}
            self._schedule(closes + 1, COUNT, gid)  # type: ignore[attr-defined]
        return commit

    def _validate_grant_vote(self, payload: Any):
        body = self._coin_body(payload, {"grant_id", "number", "vote", "reason_code", "evidence_hash"}, "vote on a grant")
        op, h, vote = self._operator_signed(body, payload, VOTE), self._exec_height(), body["vote"]  # type: ignore[attr-defined]
        gid = body["grant_id"]
        grant = self.state.treasury_grants.get(gid) if isinstance(gid, str) else None
        if grant is None:
            raise _error(f"no open grant {gid}")
        if h <= grant["opens"]:
            raise _error(f"the vote on {gid} opens after height {grant['opens']}: until then there is time to look")
        self._participant(op, h, grant["proposed_at"])  # type: ignore[attr-defined]
        self._next(body["number"], max(grant[b].get(op, {"number": 0})["number"] for b in ("votes", "stops")),  # type: ignore[attr-defined]
                   "this operator's votes on it")
        if vote not in ((STOP, KEEP) if grant["accepted"] else (YES, NO, ABSTAIN)):
            raise _error("a vote is yes, no or abstain; once a grant is accepted, stop or keep")
        if vote == YES and self.group_of(op) in self._paid(grant):  # type: ignore[attr-defined]
            raise _error(f"{gid} would pay the owner of operator {op}, which can't say yes to it (ADR 0019 §11.2)")
        if vote in (NO, STOP):
            self._reason_given(body, OBJECTION_CODES)  # type: ignore[attr-defined]
        elif body["reason_code"] is not None or body["evidence_hash"] is not None:
            raise _error("only no and stop give a reason")
        book = "stops" if grant["accepted"] else "votes"

        def commit() -> None:
            self.state.treasury_grants[gid][book][op] = {"number": body["number"], "vote": vote}
            if vote == STOP:  # only these can be stopped: the others are never looked at
                self.state.treasury_grants_objected[gid] = None
        return commit

    # -- without an operation --------------------------------------------------------------------------------------
    def _run_treasury(self, height: int) -> None:
        """At the start of block ``height``, once its rules are in force: the coin begins, or a new period does."""
        if not self.params.coin:
            return
        now, new = self.state.treasury.get(NOW), 0
        if now is None:
            now = {"balance": self.params.coin_supply, "new": 0, "period": 0, "ends": height - 1, "fees": 0}
        if height <= now["ends"]:
            return
        if now["period"]:
            new = min(self.params.coin_new, MAX_COINS - self.params.coin_supply - now["new"])
        left = self._share_fees(now) if now["period"] else now["fees"]  # type: ignore[attr-defined]
        balance = now["balance"] + left + new
        self.state.treasury[NOW] = {
            "balance": balance, "new": now["new"] + new, "period": now["period"] + 1, "from": height,
            "ends": height + self.params.coin_period - 1, "start": balance, "granted": 0, "fees": 0}
        self._checked.clear()  # type: ignore[attr-defined]  (what check() found was about the period before)
        self.treasury_events.append(("period", None, new))

    def _end_grant(self, gid: str, how: str, why: Any) -> None:
        grant = self.state.treasury_grants.pop(gid)
        self.state.treasury_grants_objected.pop(gid, None)
        if not grant["accepted"]:
            self.state.treasury_proposers[grant["proposer"]]["open"] = None
        self.treasury_events.append((how, gid, why))

    def _withdraw_grant(self, op: str) -> None:
        """Its proposer left the network. An accepted one is no longer the proposer's, and goes on."""
        if (gid := self.state.treasury_proposers.get(op, {}).get("open")) is not None:
            self._end_grant(gid, WITHDRAWN, f"operator {op}, which proposed it, left the network")

    def _treasury_schedule(self, kind: str, gid: str, height: int) -> bool:
        """What is due at the start of block ``height``; False if it isn't about the treasury."""
        if kind not in (COUNT, EFFECT):
            return False
        grant = self.state.treasury_grants.get(gid)
        if grant is None:
            return True  # it has ended
        if kind == EFFECT:
            self._pay(gid, grant)
            return True
        tally = self.grant_tally(grant, height)
        if not all(g["enough"] for g in tally.values()):
            self._end_grant(gid, REFUSED, tally)
            return True
        self.treasury_events.append((ACCEPTED, gid, tally))
        if over := self._over(grant["payments"]):
            self._end_grant(gid, INVALID, over)
            return True
        self.state.treasury_proposers[grant["proposer"]]["open"] = None
        grant["accepted"] = True
        self._schedule(grant["effective_at"], EFFECT, gid)  # type: ignore[attr-defined]
        return True

    def _pay(self, gid: str, grant: dict[str, Any]) -> None:
        now, payments = self.state.treasury[NOW], grant["payments"]
        if over := self._over(payments, now["granted"]):
            self._end_grant(gid, INVALID, over)
            return
        now["balance"], now["granted"] = now["balance"] - total(payments), now["granted"] + total(payments)
        for p in payments:  # also one that has left the network since: it keeps what it has, and this was decided
            add_to(self.state.accounts, p["operator_id"], p["amount"])
        self._end_grant(gid, PAID, None)

    def _run_grants(self, height: int) -> None:
        """At the end of the block: the waiting grants that more than half of a group wants stopped."""
        for gid in sorted(self.state.treasury_grants_objected):
            tally = self.stop_tally(self.state.treasury_grants[gid], height)  # type: ignore[attr-defined]
            if any(g["enough"] for g in tally.values()):
                self._end_grant(gid, STOPPED, tally)

    # -- for check_indexes ---------------------------------------------------------------------------------------------
    def check_coins(self) -> None:
        """All coins that there are, are somewhere, and nobody has less than none (item 4)."""
        s = self.state
        if not self.params.coin:
            if any(getattr(s, name) for name in FIELDS):
                raise RuntimeError("there are coins, and the network has none")
            return
        now = s.treasury[NOW]
        if any(not _int(b) or b < 1 or op not in s.operators for op, b in s.accounts.items()) or now["balance"] < 0 or now["fees"] < 0:
            raise RuntimeError("an account is empty, or nobody's")
        if coins_of(s) != self.params.coin_supply + now["new"]:
            raise RuntimeError(f"there are {coins_of(s)} coins, and {self.params.coin_supply + now['new']} were made")
        if now["granted"] > self.grant_limit():
            raise RuntimeError("the grants of a period took more than a tenth of the treasury")

    def check_treasury(self) -> None:
        self.check_coins()
        s = self.state
        if not self.params.coin:
            return
        self.check_payments()  # type: ignore[attr-defined]
        if not s.treasury[NOW]["from"] <= s.height + 1 <= s.treasury[NOW]["ends"] + 1:
            raise RuntimeError("the period of the treasury is over, or hasn't begun")
        due = {(int(at), kind, name) for at, entries in s.schedule.items() for kind, name, *_ in entries}
        if any(((g["effective_at"], EFFECT, gid) if g["accepted"] else (g["closes"] + 1, COUNT, gid)) not in due
               for gid, g in s.treasury_grants.items()):
            raise RuntimeError("a grant is not scheduled")
        if {gid: g["proposer"] for gid, g in s.treasury_grants.items() if not g["accepted"]} != {
                p["open"]: op for op, p in s.treasury_proposers.items() if p["open"] is not None}:
            raise RuntimeError("treasury_proposers differs from the open grants")
        if not {gid for gid, g in s.treasury_grants.items() if any(v["vote"] == STOP for v in g["stops"].values())} \
                <= set(s.treasury_grants_objected) <= {gid for gid, g in s.treasury_grants.items() if g["accepted"]}:
            raise RuntimeError("treasury_grants_objected misses a grant, or names one that isn't waiting")

    def _treasury_handlers(self) -> dict[str, Any]:
        return {PROPOSE: self._validate_grant, VOTE: self._validate_grant_vote}

"""Paying for work and for validators (ADR 0019 §3.3).

Where there is a coin, the operator that registered a requester pays for its work: one price for each role, the same for
everybody, and a fee. The price of all roles is locked when the work is registered. Each role is paid as soon as nothing can
change what came of it, so a requester that goes silent holds nobody's pay back. What is wrong or withheld goes to the
treasury, never back to the requester; what nobody did goes back.

:class:`PaymentRules` is mixed into :class:`dgi.registry.StateMachine`. The rules about work call it at fixed points, and it
tells them one thing only: whether the registration is paid for.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from . import acceptance, records, selection
from .affiliations import owner_of
from .consensus import MAX_COINS, ConsensusParams
from .treasury import NOW, add_to, locked
from .validators import _error, _int

if TYPE_CHECKING:  # pragma: no cover
    from .registry import RegistryState
    from .state import WorkflowState

PAY_AT_MOST = "pay_at_most"  # in the registration of a workflow
# In the schedule: nobody has attested the answers of a workflow in time.
UNATTESTED = "workUnattested"
# For the report, among ``treasury_events``: (what, the workflow or None, what it says).
LOCKED, ROLE, RETURNED, SHARES = WORK_EVENTS = ("locked", "role", "returned", "shares")


class PaymentRules:
    """What §3.3 does, at the points at which the other rules call it."""

    state: RegistryState
    params: ConsensusParams
    treasury_events: list[tuple[str, str | None, Any]]

    # -- what it costs (item 11) -------------------------------------------------------------------------------------
    def work_load(self) -> int:
        """The roles that count for the fee: those with a deadline, and those of paid work that is still to be drawn. Without the
        latter, whoever registers first and has it drawn later would fill the cap at the usual fee."""
        return self.open_role_count() + len(selection.ROLES) * len(self.state.work_undrawn)  # type: ignore[attr-defined]

    def work_fee(self) -> int:
        """It doubles with each eighth of the cap on open roles, from half of it on."""
        load, cap = self.work_load(), self.params.g_max
        return self.params.coin_fee * (1 if 2 * load < cap else 2 ** (1 + (2 * load - cap) * 4 // cap))

    def work_cost(self, requirements: dict[str, Any]) -> dict[str, int]:
        """What a workflow registered now costs. ``extra``: what the fee is above the usual one."""
        roles = len(selection.ROLES) + acceptance.needs_third(acceptance.policy_of(requirements))
        price, fee, now = self.params.coin_role_price, self.params.coin_fee, self.work_fee()
        return {"price": price, "roles": roles, "fee": fee, "extra": now - fee, "total": roles * price + now}

    def _check_payment(self, body: dict[str, Any]) -> dict[str, int] | None:
        """What the registration of a workflow costs, if its requester can and will pay it. None where there is no coin."""
        if not self.params.coin:
            if PAY_AT_MOST in body:
                raise _error(f"this network has no coin: a registration says no {PAY_AT_MOST} (ADR 0019 §3)")
            return None
        most = body.get(PAY_AT_MOST)
        if not _int(most) or not 0 < most <= MAX_COINS:
            raise _error(f"{PAY_AT_MOST} is what the requester pays at most, in millionths of a coin (ADR 0019 §3.3 item 11)")
        op = self.state.requester_operators.get(body["requester_id"])
        if op is None:
            raise _error(f"no operator has registered requester {body['requester_id']}: nobody pays for its work (ADR 0019 §3.3 item 11)")
        cost = self.work_cost(body["requirements"])
        if cost["total"] > most:
            raise _error(f"it costs {cost['total']} now, and the requester pays {most} at most (ADR 0019 §3.3 item 11)")
        if cost["total"] > (has := self.state.accounts.get(op, 0)):
            raise _error(f"it costs {cost['total']}, and operator {op} has {has} (ADR 0019 §3.3 item 11)")
        return cost

    def _lock_payment(self, body: dict[str, Any], cost: dict[str, int] | None) -> None:
        if cost is None:
            return
        wid, op, now = body["workflow_id"], self.state.requester_operators[body["requester_id"]], self.state.treasury[NOW]
        add_to(self.state.accounts, op, -cost["total"])
        now["fees"], now["balance"] = now["fees"] + cost["fee"], now["balance"] + cost["extra"]
        self.state.coins_locked[wid] = {"operator_id": op, "price": cost["price"], "roles": cost["roles"], "settled": []}
        self.state.work_undrawn[wid] = None
        self.treasury_events.append((LOCKED, wid, {"operator_id": op, **cost}))

    def _work_drawn(self, wid: str) -> None:
        self.state.work_undrawn.pop(wid, None)

    # -- what becomes of each role (item 12) ----------------------------------------------------------------------------------
    def _role_settled(self, wf: WorkflowState, role: str, earned: bool) -> None:
        """Its price goes to the operator of the node that did it, or to the treasury. Once."""
        lock = self.state.coins_locked.get(wf.workflow_id)
        if lock is None or role in lock["settled"]:
            return
        lock["settled"] = [*lock["settled"], role]
        to = wf.holder(role)["operator_id"] if earned else None
        if to is None:
            self.state.treasury[NOW]["balance"] += lock["price"]
        else:
            add_to(self.state.accounts, to, lock["price"])
        self.treasury_events.append((ROLE, wf.workflow_id, {"role": role, "to": to, "amount": lock["price"]}))

    def _role_delivered(self, wf: WorkflowState, role: str) -> None:
        """A review is paid whatever it says, and where there is no check nothing more will be known."""
        if wf.checks is None or role not in records.SOLVING_ROLES:
            self._role_settled(wf, role, True)

    def _answer_missed(self, wf: WorkflowState, role: str, stored: bool) -> None:
        """Nobody published it. If gateways signed that they had it, its author held nothing back (ADR 0013 §3.1 item 4)."""
        self._role_settled(wf, role, stored)

    def _delivered_settled(self, wf: WorkflowState) -> None:
        """Every role that was done, by what is known now: an answer that failed its check isn't paid, one without a result is."""
        for role in sorted(wf.contributed):
            found = None if wf.checks is None else wf.checks["outcomes"].get(role)
            self._role_settled(wf, role, found is None or found["result"]["outcome"] != "failed")

    def _await_attestation(self, wf: WorkflowState, height: int) -> None:
        """Checkers have as long as a synthesis has. After that the check gave no result, as far as pay goes: it has no other end."""
        if wf.workflow_id in self.state.coins_locked:
            self._schedule(height + self._window(wf, "synthesis_deadline"), UNATTESTED, wf.workflow_id)  # type: ignore[attr-defined]

    def _payment_schedule(self, kind: str, wid: str) -> bool:
        if kind != UNATTESTED:
            return False
        if wid in self.state.coins_locked:
            self._delivered_settled(self.state.workflows[wid])
        return True

    def _work_ended(self, wf: WorkflowState) -> None:
        """What was done is paid, and the rest goes back."""
        wid = wf.workflow_id
        if wid not in self.state.coins_locked:
            return
        self._delivered_settled(wf)
        self._work_drawn(wid)
        lock = self.state.coins_locked.pop(wid)
        if back := locked(lock):
            add_to(self.state.accounts, lock["operator_id"], back)
            self.treasury_events.append((RETURNED, wid, {"operator_id": lock["operator_id"], "amount": back}))

    # -- validators (item 13) -----------------------------------------------------------------------------------------------------
    def _count_votes(self, signers: tuple[str, ...] | None) -> None:
        """Each block names who signed the one before. An operator with several validators counts once."""
        if not self.params.coin or signers is None:
            return
        signed = set(signers)
        for op in sorted({rec["operator_id"] for rec in self.state.validators.values() if rec["address"] in signed}):
            self.state.blocks_signed[op] = self.state.blocks_signed.get(op, 0) + 1

    def _share_fees(self, now: dict[str, int]) -> int:
        """At the end of a period: half of its usual fees, in equal parts for each owner with a validator that signed at least half
        of its blocks. Returns what is left for the treasury."""
        fees, blocks, best = now["fees"], now["ends"] - now["from"] + 1, {}
        for op, n in sorted(self.state.blocks_signed.items()):
            if 2 * n >= blocks:
                best.setdefault(owner_of(self.state, op), []).append((-n, op))
        self.state.blocks_signed = {}
        each = fees // 2 // len(best) if best else 0
        to = sorted(min(ops)[1] for ops in best.values()) if each else []
        for op in to:
            add_to(self.state.accounts, op, each)
        if fees:
            self.treasury_events.append((SHARES, None, {"fees": fees, "each": each, "to": to}))
        return fees - each * len(to)

    # -- for check_indexes ---------------------------------------------------------------------------------------------
    def check_payments(self) -> None:
        s = self.state
        for wid, lock in s.coins_locked.items():
            wf = s.workflows.get(wid)
            if wf is None or wf.ended_at is not None:
                raise RuntimeError(f"coins are locked for workflow {wid}, which has ended")
            if len(set(lock["settled"])) != len(lock["settled"]) or not set(lock["settled"]) <= set(wf.contributed) or locked(lock) < 0:
                raise RuntimeError(f"a role of workflow {wid} was paid twice, or not done")
            if (wid in s.work_undrawn) != (wf.assignment is None):
                raise RuntimeError(f"work_undrawn is wrong about workflow {wid}")
        if set(s.work_undrawn) - set(s.coins_locked):
            raise RuntimeError("work_undrawn names work that nobody pays for")
        if any(n > s.treasury[NOW]["ends"] - s.treasury[NOW]["from"] + 1 for n in s.blocks_signed.values()):
            raise RuntimeError("an operator signed more blocks than the period has")

"""Passing coins on (ADR 0019 §3.4 item 15), where the rule ``coin_transfers`` allows it."""

from __future__ import annotations

from typing import Any

from .consensus import ConsensusParams
from .keys import KeyPair
from .state import RegistryState
from .treasury import add_to
from .validators import _error, _int, _signed

TRANSFER = "transferCoins"
TRANSFERRED = "transferred"  # for the report, among ``treasury_events``


def build_transfer(network_id: str, *, operator_id: str, operator_key: KeyPair, to: str, amount: int, number: int) -> dict[str, Any]:
    """``transferCoins``. ``amount``: in millionths of a coin. ``number``: the next of the operator's transfers, 1 for the first."""
    return _signed(network_id, TRANSFER, {"network_id": network_id, "operator_id": operator_id, "to": to, "amount": amount,
                                          "number": number}, operator_key)


class TransferRules:
    """The operation (mixed into the state machine)."""

    state: RegistryState
    params: ConsensusParams
    treasury_events: list[tuple[str, str | None, Any]]

    def _validate_transfer(self, payload: Any):
        body = self._coin_body(payload, {"to", "amount", "number"}, "transfer of coins")  # type: ignore[attr-defined]
        if not self.params.coin_transfers:
            raise _error("coins can't be passed on here: coin_transfers is off (ADR 0019 §3.4 item 15)")
        op, to, amount = self._operator_signed(body, payload, TRANSFER), body["to"], body["amount"]  # type: ignore[attr-defined]
        self._next(body["number"], self.state.coins_sent.get(op, 0), f"operator {op}'s transfers")  # type: ignore[attr-defined]
        if not isinstance(to, str) or to not in self.state.operators:
            raise _error(f"operator {to} is not registered: nobody could use what is sent there")
        if to == op:
            raise _error("an operator sends coins to another one")
        self._not_left(to)  # type: ignore[attr-defined]
        if not _int(amount) or amount < 1:
            raise _error("an amount is a positive integer, in millionths of a coin")
        if amount > (has := self.state.accounts.get(op, 0)):
            raise _error(f"operator {op} has {has}, not {amount}")

        def commit() -> None:
            add_to(self.state.accounts, op, -amount)
            add_to(self.state.accounts, to, amount)
            self.state.coins_sent[op] = body["number"]
            self.treasury_events.append((TRANSFERRED, None, {"from": op, "to": to, "amount": amount, "number": body["number"]}))
        return commit

    def _transfer_handlers(self) -> dict[str, Any]:
        return {TRANSFER: self._validate_transfer}

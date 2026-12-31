"""A coin in the federations of the other test files (ADR 0019 §3.3), so that work driven there can be watched as it is paid."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from functools import partial
from typing import Any

import test_commit_reveal
import test_gateway
import test_settlement
from branches import key

from dgi import config as config_module
from dgi.canonical import hash_value
from dgi.consensus import (
    MAX_COINS,
    ConsensusParams,
    Genesis,
    Governance,
    Validator,
    private_key,
    public_bytes,
)
from dgi.registry import StateMachine
from dgi.treasury import coins_of
from dgi.treasury_report import _Treasury

SUPPLY, PRICE, FEE, FUNDS = 10_000_000, 100, 60, 1_000_000
COIN = {"coin": True, "coin_supply": SUPPLY, "coin_period": 100_000, "coin_role_price": PRICE, "coin_fee": FEE}


@dataclass
class Setup:
    """How the federations built from now on are."""

    on: bool = True
    funds: int = FUNDS  # what the operator of the federation's own requester is given, once it has registered that
    params: dict[str, Any] = field(default_factory=dict)


class Book(_Treasury):
    """The report's own count, made block by block, against the accounts."""

    def __init__(self) -> None:
        super().__init__()
        self.funds: dict[str, int] = {}

    def block(self, machine: Any, height: int) -> None:
        super().block(machine, height)
        s = machine.state
        for op in {*s.accounts, *self.moved}:
            assert self.funds.get(op, 0) + sum(self.moved.get(op, {}).values()) == s.accounts.get(op, 0), op
        for row in self.work.values():
            left = row["roles"] - len(row["paid"])
            assert len({p["role"] for p in row["paid"]}) == len(row["paid"]) and row["returned"] in (0, left * row["price"])
            assert row["ended_at"] is None or row["returned"] == left * row["price"]
            assert (row["ended_at"] is None) == (row["workflow_id"] in s.coins_locked), row


def with_a_coin(mp: Any) -> Setup:
    """Every federation built from now on has one, by its genesis. Each machine that runs its blocks keeps a book."""
    setup = Setup()

    def genesis(chain_id: str, validators: tuple = (), **kw: Any) -> Genesis:
        if not setup.on:
            return Genesis(chain_id, validators, **kw)
        kw["params"] = replace(kw.get("params") or ConsensusParams(), **{**COIN, **setup.params})
        if not validators:
            validators = tuple(Validator(public_bytes(private_key(f"paying {i}".encode())), 10) for i in range(4))
            kw["validator_operators"] = tuple((v.public_key.hex(), f"val-op-{i}", key(f"val-op-{i}").public) for i, v in enumerate(validators))
        text = hash_value("a text")
        return Genesis(chain_id, validators, governance=Governance(tuple((f"m-{i}", key(f"m-{i}").public) for i in range(5)), text, text), **kw)

    register, end = StateMachine._validate_requester, StateMachine.end_block

    def register_and_give(self: Any, payload: Any) -> Any:
        commit, body = register(self, payload), payload["body"]

        def both() -> None:
            commit()
            if self.params.coin and setup.funds and body["requester_id"] == config_module.REQUESTER_ID:
                self.gift = body["operator_id"]  # at the end of the block: no operation gives coins
        return both

    def end_block(self: Any) -> None:
        height = self._block.height
        end(self)
        if (op := self.__dict__.pop("gift", None)) is not None:
            self.state.accounts[op] = self.book.funds[op] = setup.funds
            self.state.treasury["now"]["balance"] -= setup.funds
        if self.params.coin:
            self.book.block(self, height)
            self.check_payments()
            assert coins_of(self.state) == self.params.coin_supply + self.state.treasury["now"]["new"]

    mp.setattr(config_module, "Genesis", genesis)
    mp.setattr(test_gateway, "Genesis", genesis)
    mp.setattr(StateMachine, "_validate_requester", register_and_give)
    begin = StateMachine._init_treasury

    def begins(self: Any) -> None:
        begin(self)
        self.book = Book()
        if self.params.coin:
            self.book.block(self, self.start)

    mp.setattr(StateMachine, "end_block", end_block)
    mp.setattr(StateMachine, "_init_treasury", begins)
    for module in (test_commit_reveal, test_settlement):
        mp.setattr(module, "build_workflow_registration", partial(module.build_workflow_registration, pay_at_most=MAX_COINS))
    return setup


def payer(fed: Any) -> str:
    return fed.registry.state.requester_operators[fed.requester.requester_id]


def paid(fed: Any, wid: str) -> dict[str, str | None]:
    """role -> which operator got its price, or None for the treasury."""
    return {p["role"]: p["to"] for p in fed.registry.machine.book.work[wid]["paid"]}

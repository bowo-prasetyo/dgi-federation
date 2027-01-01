"""Replacing an operator's key (ADR 0019 §3.4 item 16).

Every rule asks :meth:`OperatorKeyRules.signing_key` for the key that signs for an operator, so one change in the state is enough:
from then on the new key signs for everything that the operator has, and the old one for nothing. Another operator that had the
same key can only replace it too (§16). The old one is kept in the state, so that it can never be used again, for
anything.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from .affiliations import owner, owner_of
from .keys import KeyPair, decode_public_key, verify
from .state import RegistryState
from .validators import _error, _signed

ROTATE = "rotateOperatorKey"


def build_operator_key_rotation(network_id: str, *, operator_id: str, operator_key: KeyPair, new_key: KeyPair) -> dict[str, Any]:
    """``rotateOperatorKey``, signed by the key that the operator has and by the new one."""
    return _signed(network_id, ROTATE, {"network_id": network_id, "operator_id": operator_id, "new_key": new_key.public},
                   operator_key, new_key_signature=new_key)


class OperatorKeyRules:
    """The operation, and what the other rules ask about keys that were replaced (mixed into the state machine)."""

    state: RegistryState
    network_id: str
    checker_operators: dict[str, str]
    _declaring: dict[str, str | None]
    _shared_keys: tuple[Any, ...] | None

    def not_a_former_key(self, *keys: str) -> None:
        for key in keys:
            if not isinstance(key, str):  # it comes from the payload, and stopped every node that looked it up (ADR 0019 §19)
                raise _error("a key is text")
            if key in self.state.former_operator_keys:
                raise _error("this key was an operator's, and has been replaced: it is used for nothing any more (ADR 0019 §3.4 item 16)")

    def signing_key(self, op: str, new_key: str | None = None, *, replacing: bool = False) -> str | None:
        """The key that signs for an operator; ``new_key`` for one that isn't registered. Two operators can have had one key. Once
        one of them has replaced it, it signs for the other only what is ``replacing`` it."""
        key = self.state.operators.get(op, new_key)
        if key is not None and not isinstance(key, str):
            raise _error("a key is text")
        if key in self.state.former_operator_keys and not replacing:
            raise _error(f"the key of operator {op} was another operator's too, which has replaced it: it signs nothing any more but "
                         f"its own replacement, {ROTATE} (ADR 0019 §16)")
        return key

    def key_of_operator(self, op: str) -> str | None:
        """The key that an operator has, or that the list of checker operators gives one that isn't registered yet."""
        return self.state.operators.get(op, self.checker_operators.get(op))

    def had_key(self, op: str, key: str) -> bool:
        """Is it this operator's key, or was it?"""
        return self.state.operators.get(op) == key or op in self.state.former_operator_keys.get(key, ())

    def keys_held(self, op: str) -> list[str]:
        """The key that it has, and those that it had."""
        return [k for k in (self.state.operators.get(op),) if k is not None] + \
            [k for k, held in self.state.former_operator_keys.items() if op in held]

    def _with_one_key(self) -> list[set[str]]:
        """The operators that have or had a key in common, for each such key. Kept until an operator or a former key changes."""
        operators, former = self.state.operators, self.state.former_operator_keys
        # A deep copy of a state has plain dicts, which don't say when they change: nothing is kept for one.
        now = (getattr(operators, "noted", None), getattr(former, "noted", None))
        kept = self._shared_keys
        # The dicts themselves are kept too: those of another state are never taken for these.
        if kept is None or None in now or kept[0] is not operators or kept[1] is not former or kept[2] != now:
            holders: dict[str, set[str]] = {key: set(held) for key, held in former.items()}
            for op, key in operators.items():
                holders.setdefault(key, set()).add(op)
            kept = self._shared_keys = (operators, former, now, [held for held in holders.values() if len(held) > 1])
        return kept[3]

    def _declared_owner(self, op: str) -> str:
        if op in self._declaring:  # what it says in the application being checked (ADR 0015)
            return owner(op, self._declaring[op])
        return owner_of(self.state, op)

    def group_of(self, operator_id: str) -> str:
        """The owner that an operator counts for in every rule on votes, members, validators and offices: its group, or itself
        where it stands alone (ADR 0014 §3.1 item 1), and all whose operators have or had a key in common with one of
        those (ADR 0019 §17). Work and gateways go by the group alone (``affiliations.owner_of``): there, whoever has a stolen
        key could shut its owner out with an operator that nobody voted for."""
        own = self._declared_owner(operator_id)
        shared = self._with_one_key()
        if not shared or own == operator_id and not any(operator_id in held for held in shared):
            return own
        links, found, more = [{self._declared_owner(op) for op in held} for held in shared], set(), {own}
        while more:
            found |= more
            more = {o for link in links if link & more for o in link} - found
        return min(found)

    def of_owner(self, who: str, operators: Iterable[str]) -> list[str]:
        """Those of ``operators`` that count for this owner."""
        return sorted(op for op in operators if self.group_of(op) == who)

    def _validate_operator_key_rotation(self, payload: Any):
        body = self._body(payload, {"network_id", "operator_id", "new_key"},  # type: ignore[attr-defined]
                          {"operator_signature", "new_key_signature"}, "replacement of an operator's key", needs_validators=False)
        op, key = self._operator_signed(body, payload, ROTATE, replacing=True), body["new_key"]  # type: ignore[attr-defined]
        try:
            decode_public_key(key)
        except (ValueError, TypeError, AttributeError):
            raise _error("new_key is an Ed25519 public key") from None
        self.not_a_former_key(key)
        self._not_a_validator_key(key)  # type: ignore[attr-defined]
        if key in self._other_keys() or key in self.checker_operators.values():  # type: ignore[attr-defined]
            raise _error("new_key is in use already, or was a node's or a gateway's: an operator's new key is used for nothing else")
        if not verify(key, self.network_id, f"{ROTATE}/proof-of-possession", body, payload["new_key_signature"]):
            raise _error("invalid proof of possession of the new key")

        def commit() -> None:
            old = self.state.operators[op]
            self.state.former_operator_keys[old] = {**self.state.former_operator_keys.get(old, {}), op: self._exec_height()}  # type: ignore[attr-defined]
            self.state.operators[op] = key
            self.state.authorization_epoch += 1
        return commit

    def check_operator_keys(self) -> None:
        """For check_indexes."""
        s = self.state
        for key, held in s.former_operator_keys.items():
            if not held or any(s.operators.get(op, key) == key or not 0 < h <= s.height for op, h in held.items()):
                raise RuntimeError(f"the former key {key} is wrong")
            if key in s.node_keys or key in s.gateway_keys or key in s.validators:
                raise RuntimeError(f"the former key {key} is used for something else")

    def _operator_key_handlers(self) -> dict[str, Any]:
        return {ROTATE: self._validate_operator_key_rotation}

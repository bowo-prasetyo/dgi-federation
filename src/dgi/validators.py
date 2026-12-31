"""The validator set in the state (ADR 0007 Amendment 17, §34).

Validators are recorded in the registry's state, each tied to an operator. The set changes only by
operations: a power change or a removal is proposed by an operator and applied once validators with more
than two thirds of the power approve it; a key rotation and an exit need only the validator's own operator.
How a validator gets in is :mod:`dgi.admission`'s (ADR 0015). Every change takes effect two heights after the
block that applies it, as CometBFT applies the validator updates a block returns (§34.3 item 7), and forcing and recovery
read the set at the height the votes were cast.

:class:`ValidatorRules` is mixed into :class:`dgi.registry.StateMachine`: its methods read and
write ``self.state`` and follow the state machine's rules (a handler validates and returns the
change; nothing is changed by a refusal).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from . import affiliations
from .affiliations import members, owner, owner_of
from .canonical import hash_value
from .consensus import (
    ConsensusParams,
    GenesisError,
    Validator,
    ValidatorSet,
    check_params,
    consensus_key_bytes,
    consensus_key_text,
)
from .gateways import GATEWAY_POLICY
from .incidents import INCIDENT_PROPOSALS
from .keys import KeyPair, decode_public_key, verify
from .nodes import NODE_PROPOSALS

if TYPE_CHECKING:  # pragma: no cover
    from .registry import RegistryState

# Updates take effect this many heights after the block that returns them (CometBFT).
UPDATE_DELAY = 2
STATUSES = ("active", "suspended", "exited")
# \Z, not $: in Python, $ also matches before a final newline (ADR 0007 §42).
_GROUP = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
_HASH = re.compile(r"^sha256:[0-9a-f]{64}\Z")
_SHORT_TEXT = 200  # characters of a declared p2p id
NOTHING_SAID: dict[str, Any] = {"group": None, "version": 0, "dependencies": {}, "p2p_id": "", "findings": 0,
                                "found": None, "evidence_hash": None}

MEMBER_PURPOSE = "declareAffiliation/member"  # what a member signs to let an operator into its group

# Proposal kinds: what an approved proposal does (§34.3 items 3 and 6).
POWER, REMOVE, REINSTATE, AFFILIATION = "power", "remove", "reinstate", "affiliation"
# Why a validator is removed, or brought back (ADR 0015 §3.1 item 7).
REMOVAL_CODES = {REMOVE: ("compromise", "false_statement", "misbehaviour", "not_independent", "not_signing", "other"),
                 REINSTATE: ("other", "resolved", "unfounded")}


def _error(message: str) -> Exception:
    from .registry import RegistryError

    return RegistryError(message)


def _int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def address_of(key: str) -> str:
    """CometBFT's address of a consensus key in the registry's encoding."""
    return Validator(consensus_key_bytes(key), 1).address


def power_at(record: dict[str, Any], height: int) -> int:
    """A validator's power at ``height``: its last change in effect by then."""
    power = 0
    for since, p in record["powers"]:
        if since <= height:
            power = p
    return power


def latest_power(record: dict[str, Any]) -> int:
    """The power a validator will have once every change applied so far is in effect."""
    return record["powers"][-1][1]


# -- operations: builders ------------------------------------------------------------------

def _signed(network_id: str, purpose: str, body: dict[str, Any], operator_key: KeyPair,
            **extra: KeyPair) -> dict[str, Any]:
    out: dict[str, Any] = {"body": body, "operator_signature": operator_key.sign(network_id, purpose, body)}
    for name, key in extra.items():
        out[name] = key.sign(network_id, f"{purpose}/proof-of-possession", body)
    return out


def build_power_proposal(network_id: str, *, operator_id: str, operator_key: KeyPair, validator_key: str,
                         power: int, last_change: int, valid_until: int) -> dict[str, Any]:
    """``proposeValidatorPower``: an active validator's operator proposes a new power for a validator."""
    body = {"network_id": network_id, "operator_id": operator_id, "validator_key": validator_key, "power": power,
            "last_change": last_change, "valid_until": valid_until}
    return _signed(network_id, "proposeValidatorPower", body, operator_key)


def build_removal_proposal(network_id: str, *, operator_id: str, operator_key: KeyPair, validator_key: str,
                           action: str, last_change: int, valid_until: int, reason_code: str,
                           evidence_hash: str) -> dict[str, Any]:
    """``proposeValidatorRemoval``: remove a validator (``remove``), or bring a suspended one back
    (``reinstate``), for a reason (``REMOVAL_CODES``) and on evidence kept off the ledger."""
    body = {"network_id": network_id, "operator_id": operator_id, "validator_key": validator_key, "action": action,
            "last_change": last_change, "valid_until": valid_until, "reason_code": reason_code,
            "evidence_hash": evidence_hash}
    return _signed(network_id, "proposeValidatorRemoval", body, operator_key)


def build_affiliation_proposal(network_id: str, *, operator_id: str, operator_key: KeyPair, subject: str,
                               version: int, evidence_hash: str, valid_until: int, group: str | None = None,
                               dependencies: dict[str, list[str]] | None = None) -> dict[str, Any]:
    """``proposeAffiliation``: the validators' finding that operator ``subject`` belongs to ``group``, or stands alone
    (None), once approved (ADR 0014 §3.1 item 2). ``version``: the next of the findings about it. ``evidence_hash``:
    of the evidence, which stays off the ledger. With ``dependencies``, the finding is about those instead: they stand
    before what the operator says of the same kinds, until the next finding about dependencies (§3.2 item 7)."""
    if dependencies is not None and group is not None:
        raise ValueError("a finding is about the owner or about dependencies")
    found = {"group": group} if dependencies is None else {"dependencies": dependencies}
    body = {"network_id": network_id, "operator_id": operator_id, "subject": subject, **found,
            "version": version, "evidence_hash": evidence_hash, "valid_until": valid_until}
    return _signed(network_id, "proposeAffiliation", body, operator_key)


def build_approval(network_id: str, *, proposal_id: str, validator_key: KeyPair) -> dict[str, Any]:
    """``approveValidatorChange``: signed by an active validator's consensus key."""
    body = {"network_id": network_id, "proposal_id": proposal_id, "validator_key": validator_key.public}
    return {"body": body, "signature": validator_key.sign(network_id, "approveValidatorChange", body)}


def build_rotation(network_id: str, *, operator_id: str, operator_key: KeyPair, validator_key: str,
                   new_key: KeyPair, last_change: int) -> dict[str, Any]:
    """``rotateValidatorKey``: the validator's operator moves its power to a new key."""
    body = {"network_id": network_id, "operator_id": operator_id, "validator_key": validator_key,
            "new_key": new_key.public, "last_change": last_change}
    return _signed(network_id, "rotateValidatorKey", body, operator_key, new_key_signature=new_key)


def build_exit(network_id: str, *, operator_id: str, operator_key: KeyPair, validator_key: str,
               last_change: int) -> dict[str, Any]:
    """``exitValidator``: the validator's operator takes it out of the set."""
    body = {"network_id": network_id, "operator_id": operator_id, "validator_key": validator_key,
            "last_change": last_change}
    return _signed(network_id, "exitValidator", body, operator_key)


def build_affiliation(network_id: str, *, operator_id: str, operator_key: KeyPair, group: str | None,
                      version: int, dependencies: dict[str, list[str]] | None = None, p2p_id: str = "",
                      member: tuple[str, KeyPair] | None = None) -> dict[str, Any]:
    """``declareAffiliation``: an operator declares who has common control of it, its group (None: it stands alone)
    and, optionally, what it depends on, by kind (ADR 0014 §3.2 item 7), and its CometBFT node id, for the reports
    (§34.3 item 9).
    ``member``: an operator of the group and its key, which signs too when another joins (ADR 0014 §3.1 item 2)."""
    body = {"network_id": network_id, "operator_id": operator_id, "group": group, "version": version,
            "dependencies": dependencies or {}, "p2p_id": p2p_id}
    if member is None:
        return _signed(network_id, "declareAffiliation", body, operator_key)
    body["member"] = member[0]
    return {**_signed(network_id, "declareAffiliation", body, operator_key),
            "member_signature": member[1].sign(network_id, MEMBER_PURPOSE, body)}


def proposal_id(operation: str, body: dict[str, Any]) -> str:
    return "vp-" + hash_value({"operation": operation, "body": body}).split(":", 1)[1][:32]


class ValidatorRules:
    """The validator-set operations and the end-of-block changes (mixed into the state machine)."""

    state: RegistryState
    params: ConsensusParams
    network_id: str
    start: int
    validator_updates: list[tuple[bytes, int]]
    _power_before: dict[str, int]  # the block's changed validators -> what each had when it began
    _declaring: dict[str, str | None]  # operator -> the group it declares in the application being checked
    _block_power_changed: dict[str, int]  # operator -> net power change in the open block

    # -- the genesis ----------------------------------------------------------------
    def _init_validators(self, validators: tuple[tuple[bytes, int, str, str], ...]) -> None:
        """The genesis's validators, each with its operator (§34.3 item 1). They are in effect from
        the first block on, and their operators' keys are bound, as a node registration binds one."""
        for raw, power, operator_id, operator_key in validators:
            key = consensus_key_text(raw)
            if self.state.operators.get(operator_id, operator_key) != operator_key:
                raise GenesisError(f"operator {operator_id} is given two keys")
            self.state.operators[operator_id] = operator_key
            self.state.validators[key] = {"operator_id": operator_id, "status": "active", "powers": [[self.start + 1, power]],
                                          "last_change": self.start, "address": address_of(key), "missed": 0}
        if self.has_terms:  # type: ignore[attr-defined]
            self._init_seats([consensus_key_text(raw) for raw, *_ in validators], validators[0][1])  # type: ignore[attr-defined]

    # -- reading the set ------------------------------------------------------------
    def validator_set(self, height: int) -> ValidatorSet:
        """The validators at ``height`` with their power, as CometBFT has them then."""
        vals = []
        for key, rec in sorted(self.state.validators.items()):
            p = power_at(rec, height)
            if p > 0:
                vals.append(Validator(consensus_key_bytes(key), p))
        return ValidatorSet(tuple(vals))

    def operator_of_validators(self) -> dict[str, int]:
        """Each operator's power once every applied change is in effect."""
        out: dict[str, int] = {}
        for rec in self.state.validators.values():
            p = latest_power(rec)
            if p > 0:
                out[rec["operator_id"]] = out.get(rec["operator_id"], 0) + p
        return out

    def group_of(self, operator_id: str) -> str:
        """What an operator counts as: its group, or itself where it stands alone (ADR 0014 §3.1 item 1)."""
        if operator_id in self._declaring:  # what it says in the application being checked (ADR 0015)
            return owner(operator_id, self._declaring[operator_id])
        return owner_of(self.state, operator_id)

    def set_rules_broken(self, changes: dict[str, int]) -> str | None:
        """Why the set, with ``changes`` (key -> new power) on top of every change applied so far,
        breaks a rule of §34.3 item 5, or None. A share already above the cap, or a number of operators
        already below the minimum (an exit, or a declaration, brought it about), refuses only a change
        that makes it worse: one that raises that share, or lowers that number."""
        params = self.params
        before = {k: latest_power(r) for k, r in self.state.validators.items()}
        operators = {k: r["operator_id"] for k, r in self.state.validators.items()}
        after = {**before, **changes}
        total, total_before = sum(after.values()), sum(before.values())
        if total <= 0:
            return "the change would leave no validator"

        def tally(powers: dict[str, int]) -> tuple[dict[str, int], dict[str, int], int]:
            by_operator: dict[str, int] = {}
            by_group: dict[str, int] = {}
            proved: set[str] = set()
            for k, p in powers.items():
                if p > 0:
                    op = operators.get(k) or self._pending_operator(k)
                    by_operator[op] = by_operator.get(op, 0) + p
                    by_group[self.group_of(op)] = by_group.get(self.group_of(op), 0) + p
                    if k != self.state.validator_on_trial:
                        proved.add(self.group_of(op))
            return by_operator, by_group, len(proved)

        # One still on trial may be out again soon: it doesn't make up the number of operators (ADR 0015 §3.1 item 6).
        ops_after, groups_after, proved_after = tally(after)
        ops_before, groups_before, proved_before = tally(before)
        if proved_after < params.min_validator_operators and proved_after < proved_before:
            return (f"only {proved_after} operators would hold power, those of one group counting as one, fewer "
                    f"than min_validator_operators ({params.min_validator_operators}) (ADR 0007 §34.3 item 5, "
                    "ADR 0014 §3.1 item 3)")
        cap = params.max_operator_power_permille
        for name, shares, earlier in (("operator", ops_after, ops_before), ("group", groups_after, groups_before)):
            for who, p in sorted(shares.items()):
                if 1000 * p <= cap * total:
                    continue
                was = earlier.get(who, 0)
                if total_before and p * total_before <= was * total:
                    continue  # above the cap already, and not raised by this change
                return (f"{name} {who.removeprefix(affiliations.GROUP_PREFIX)} would hold {p} of {total} power, above "
                        f"max_operator_power_permille ({cap}) (ADR 0007 §34.3 item 5)")
        # Power changed is counted by operator, net: a rotation moves power within one operator and
        # changes nothing (§34.3 items 3 and 5).
        moved = dict(self._block_power_changed)
        for k, p in changes.items():
            op = operators.get(k) or self._pending_operator(k)
            before = latest_power(self.state.validators[k]) if k in self.state.validators else 0
            moved[op] = moved.get(op, 0) + p - before
        changed = sum(abs(d) for d in moved.values())
        if 3 * changed > self._block_start_total:
            return (f"the block would change {changed} of {self._block_start_total} power, more than a third "
                    "(ADR 0007 §34.3 item 5)")
        try:
            check_params(params, sum(1 for p in after.values() if p > 0))
        except GenesisError as e:
            return f"{e} (ADR 0007 §34.3 item 5)"
        return None

    def _pending_operator(self, key: str) -> str:
        return self._admitting.get(key, "")

    # -- checks shared by the operations ----------------------------------------------
    def _body(self, payload: Any, keys: set[str], sigs: set[str], what: str,
              needs_validators: bool = True) -> dict[str, Any]:
        body = payload.get("body") if isinstance(payload, dict) else None
        if not isinstance(body, dict) or set(payload) != {"body"} | sigs or set(body) != keys:
            raise _error(f"malformed {what}")
        if body["network_id"] != self.network_id:
            raise _error(f"{what} for a different network")
        if needs_validators and not self.state.validators:
            raise _error("the genesis names no validator operators: its validator set is fixed "
                         "(ADR 0007 §34.3 item 1)")
        return body

    def _operator_signed(self, body: dict[str, Any], payload: dict[str, Any], purpose: str,
                         new_key: str | None = None, replacing: bool = False) -> str:
        """``new_key``: of an operator that this very operation registers. ``replacing``: this operation replaces its key."""
        op = body["operator_id"]
        key = self.signing_key(op, new_key, replacing=replacing) if isinstance(op, str) else None  # type: ignore[attr-defined]
        if key is None:
            raise _error(f"operator {op} is not registered")
        if not verify(key, self.network_id, purpose, body, payload["operator_signature"]):
            raise _error("invalid operator signature")
        return op

    def _new_key(self, key: Any, body: dict[str, Any], signature: Any, purpose: str) -> None:
        """A consensus key never used before, and no other kind of key, held by its signer (§34.3 item 2)."""
        raw = None
        if isinstance(key, str):  # a key that is not text is refused before it is decoded (ADR 0007 §41)
            try:
                raw = consensus_key_bytes(key)
                decode_public_key(key)
            except ValueError:
                raw = None
        if raw is None or len(raw) != 32:
            raise _error("a validator key is an Ed25519 public key")
        if key in self.state.validators or key in self.state.validator_applying:
            raise _error("this validator key has been used before: a consensus key is never used again "
                         "(ADR 0007 §34.3 item 2)")
        if key in self.state.ancestor_validator_keys:
            raise _error("this validator key was used in the network that this one is a branch of: a node that signs for two "
                         "networks with one key stands still in one of them (ADR 0017 §3.2 item 13)")
        if key in self._other_keys():
            raise _error("a validator key must not be a node, operator, checker, requester, supplier or gateway key "
                         "(ADR 0007 §34.3 item 2)")
        if not verify(key, self.network_id, f"{purpose}/proof-of-possession", body, signature):
            raise _error("invalid proof of possession of the validator key")

    def _other_keys(self) -> set[str]:
        s = self.state
        keys = set(s.operators.values()) | set(s.requesters.values()) | set(s.suppliers.values())
        keys |= set(s.node_keys)  # every key a node has held (Amendment 19)
        keys |= set(s.gateway_keys)  # and every key of a gateway (ADR 0011)
        keys |= set(s.former_operator_keys)  # and every one that an operator has replaced (ADR 0019 §3.4)
        keys |= {c["public_key"] for c in s.checkers.values()}
        return keys

    def _valid_until(self, value: Any) -> int:
        h = self._exec_height()  # type: ignore[attr-defined]
        if not _int(value) or not h < value <= h + self.params.validator_proposal_window:
            raise _error(f"valid_until must be above the height {h} and at most validator_proposal_window "
                         f"({self.params.validator_proposal_window}) ahead (ADR 0007 §34.3 item 4)")
        return value

    def _validator(self, key: Any, last_change: Any) -> dict[str, Any]:
        rec = self.state.validators.get(key) if isinstance(key, str) else None
        if rec is None:
            raise _error(f"no validator {key}")
        if not _int(last_change) or last_change != rec["last_change"]:
            raise _error(f"validator {key} changed at height {rec['last_change']}, not {last_change}: the operation "
                         "is for its state then")
        return rec

    def _has_active_validator(self, operator_id: str) -> bool:
        return any(r["operator_id"] == operator_id and r["status"] == "active" and latest_power(r) > 0
                   for r in self.state.validators.values())

    def _one_open(self, operator_id: str) -> None:
        """One open proposal for each proposer, and any number for a subject: a single one would let a hostile
        validator hold the place and keep the others from theirs. What a proposal is based on is checked again
        when it passes, so the first to pass takes effect and the rest are dropped (ADR 0012 §3.1 item 1)."""
        for pid, p in self.state.validator_proposals.items():
            if p["proposer"] == operator_id:
                raise _error(f"operator {operator_id} has proposal {pid} open: one at a time")

    def _open_proposal(self, operation: str, body: dict[str, Any], record: dict[str, Any]) -> Any:
        pid = proposal_id(operation, body)
        if pid in self.state.validator_proposals:
            raise _error(f"proposal {pid} is already open")

        def commit() -> None:
            self.state.validator_proposals[pid] = {**record, "proposer": body["operator_id"],
                                                   "proposed_at": self._exec_height(),  # type: ignore[attr-defined]
                                                   "valid_until": body["valid_until"], "approvals": []}
            self._schedule(body["valid_until"], "validatorProposal", pid)  # type: ignore[attr-defined]
        return commit

    # -- the operations ---------------------------------------------------------------
    def _validate_power_proposal(self, payload: Any):
        body = self._body(payload, {"network_id", "operator_id", "validator_key", "power", "last_change",
                                    "valid_until"}, {"operator_signature"}, "power proposal")
        if self.has_terms:  # type: ignore[attr-defined]
            raise _error("where validators have terms, all seats have the same power (ADR 0015 §3.2 item 10)")
        op = self._operator_signed(body, payload, "proposeValidatorPower")
        if not self._has_active_validator(op):
            raise _error(f"operator {op} has no active validator: only one that has may propose a change")
        rec = self._validator(body["validator_key"], body["last_change"])
        if rec["status"] != "active":
            raise _error(f"validator {body['validator_key']} is {rec['status']}")
        self._past_trial(body["validator_key"])
        if not _int(body["power"]) or body["power"] < 1 or body["power"] == latest_power(rec):
            raise _error("power must be a positive integer, other than the validator's")
        self._valid_until(body["valid_until"])
        self._one_open(op)
        broken = self.set_rules_broken({body["validator_key"]: body["power"]})
        if broken:
            raise _error(broken)
        return self._open_proposal("proposeValidatorPower", body, {
            "kind": POWER, "subject": body["validator_key"], "operator_id": rec["operator_id"], "power": body["power"],
            "last_change": body["last_change"]})

    def _validate_removal_proposal(self, payload: Any):
        body = self._body(payload, {"network_id", "operator_id", "validator_key", "action", "last_change",
                                    "valid_until", "reason_code", "evidence_hash"}, {"operator_signature"},
                          "removal proposal")
        op = self._operator_signed(body, payload, "proposeValidatorRemoval")
        if not self._has_active_validator(op):
            raise _error(f"operator {op} has no active validator: only one that has may propose a change")
        rec = self._validator(body["validator_key"], body["last_change"])
        action = body["action"]
        if action == REMOVE:
            if rec["status"] == "exited":
                raise _error(f"validator {body['validator_key']} has exited")
            changes = {body["validator_key"]: 0}
        elif action == REINSTATE:
            if rec["status"] != "suspended":
                raise _error(f"validator {body['validator_key']} is not suspended")
            changes = {body["validator_key"]: rec["suspended_power"]}
        else:
            raise _error("action is remove or reinstate")
        if not isinstance(body["reason_code"], str) or body["reason_code"] not in REMOVAL_CODES[action]:
            raise _error(f"reason_code is one of {REMOVAL_CODES[action]} (ADR 0015 §3.1 item 7)")
        if not isinstance(body["evidence_hash"], str) or not _HASH.match(body["evidence_hash"]):
            raise _error("evidence_hash is the hash of the evidence, kept off the ledger")
        self._valid_until(body["valid_until"])
        self._one_open(op)
        if action == REINSTATE and self.has_terms:  # type: ignore[attr-defined]
            _, broken = self._seat_to_return_to(body["validator_key"], self._exec_height())  # type: ignore[attr-defined]
            if broken:
                raise _error(broken)
        elif action == REINSTATE or latest_power(rec) > 0:
            broken = self.set_rules_broken(changes)
            if broken:
                raise _error(broken)
        return self._open_proposal("proposeValidatorRemoval", body, {
            "kind": action, "subject": body["validator_key"], "operator_id": rec["operator_id"],
            "power": changes[body["validator_key"]], "last_change": body["last_change"],
            "reason_code": body["reason_code"], "evidence_hash": body["evidence_hash"]})

    def _validate_affiliation_proposal(self, payload: Any):
        asked = payload.get("body") if isinstance(payload, dict) else None
        about = "dependencies" if isinstance(asked, dict) and "dependencies" in asked else "group"
        body = self._body(payload, {"network_id", "operator_id", "subject", about, "version", "evidence_hash",
                                    "valid_until"},
                          {"operator_signature"}, "affiliation proposal")
        op = self._operator_signed(body, payload, "proposeAffiliation")
        if not self._has_active_validator(op):
            raise _error(f"operator {op} has no active validator: only one that has may propose a change")
        subject = body["subject"]
        if not isinstance(subject, str) or subject not in self.state.operators:
            raise _error(f"operator {subject} is not registered")
        if about == "group":
            self._check_group(body["group"])
        else:
            self._check_dependencies(body["dependencies"])
        if not isinstance(body["evidence_hash"], str) or not _HASH.match(body["evidence_hash"]):
            raise _error("evidence_hash is the hash of the finding's evidence (ADR 0014 §3.1 item 5)")
        # Counted apart from the operator's own versions: it could else outrun every finding by declaring again.
        current = self.state.validator_affiliations.get(subject, {}).get("findings", 0)
        if not _int(body["version"]) or body["version"] != current + 1:
            raise _error(f"the validators have made {current} findings about operator {subject}: the next is version "
                         f"{current + 1}")
        self._valid_until(body["valid_until"])
        self._one_open(op)
        return self._open_proposal("proposeAffiliation", body, {
            "kind": AFFILIATION, "subject": f"operator:{subject}", "operator_id": subject, about: body[about],
            "version": body["version"], "evidence_hash": body["evidence_hash"], "last_change": None})

    def _validate_approval(self, payload: Any):
        body = self._body(payload, {"network_id", "proposal_id", "validator_key"}, {"signature"}, "approval")
        key = body["validator_key"]
        prop = self.state.validator_proposals.get(body["proposal_id"]) if isinstance(body["proposal_id"], str) else None
        if prop is None:
            raise _error(f"no open proposal {body['proposal_id']}")
        rec = self.state.validators.get(key) if isinstance(key, str) else None
        if rec is None or rec["status"] != "active" or power_at(rec, self._exec_height()) <= 0:  # type: ignore[attr-defined]
            raise _error("only an active validator in the set approves a change")
        if key in prop["approvals"]:
            raise _error(f"validator {key} has already approved {body['proposal_id']}")
        if not verify(key, self.network_id, "approveValidatorChange", body, payload["signature"]):
            raise _error("invalid approval signature: it is signed by the validator's consensus key")

        def commit() -> None:
            self.state.validator_proposals[body["proposal_id"]]["approvals"].append(key)
        return commit

    def _validate_rotation(self, payload: Any):
        body = self._body(payload, {"network_id", "operator_id", "validator_key", "new_key", "last_change"},
                          {"operator_signature", "new_key_signature"}, "key rotation")
        op = self._operator_signed(body, payload, "rotateValidatorKey")
        rec = self._validator(body["validator_key"], body["last_change"])
        if rec["operator_id"] != op:
            raise _error(f"validator {body['validator_key']} is operator {rec['operator_id']}'s")
        if rec["status"] != "active":
            raise _error(f"validator {body['validator_key']} is {rec['status']}")
        self._past_trial(body["validator_key"])
        self._new_key(body["new_key"], body, payload["new_key_signature"], "rotateValidatorKey")
        power = latest_power(rec)
        self._admitting[body["new_key"]] = op
        try:
            broken = self.set_rules_broken({body["validator_key"]: 0, body["new_key"]: power})
        finally:
            del self._admitting[body["new_key"]]
        if broken:
            raise _error(broken)

        def commit() -> None:
            h = self._exec_height()  # type: ignore[attr-defined]
            old = self.state.validators[body["validator_key"]]
            old["status"], old["rotated_to"] = "exited", body["new_key"]
            self._set_power(body["validator_key"], 0, h)
            self.state.validators[body["new_key"]] = {"operator_id": op, "status": "active", "powers": [[0, 0]],
                                                      "last_change": h, "address": address_of(body["new_key"]),
                                                      "missed": old["missed"]}  # they stay (ADR 0015 §3.1 item 8)
            self._set_power(body["new_key"], power, h)
            self._seat_rotated(body["validator_key"], body["new_key"])  # type: ignore[attr-defined]
        return commit

    def _validate_exit(self, payload: Any):
        body = self._body(payload, {"network_id", "operator_id", "validator_key", "last_change"},
                          {"operator_signature"}, "validator exit")
        op = self._operator_signed(body, payload, "exitValidator")
        rec = self._validator(body["validator_key"], body["last_change"])
        if rec["operator_id"] != op:
            raise _error(f"validator {body['validator_key']} is operator {rec['operator_id']}'s")
        if rec["status"] == "exited":
            raise _error(f"validator {body['validator_key']} has exited")
        if sum(latest_power(r) for k, r in self.state.validators.items() if k != body["validator_key"]) <= 0:
            raise _error("the last validator cannot exit: the chain would stop")

        def commit() -> None:  # always accepted, whatever the rules (§34.3 item 5)
            self._exit_validator(body["validator_key"], self._exec_height())  # type: ignore[attr-defined]
        return commit

    def _exit_validator(self, key: str, height: int) -> None:
        self._trial_cut_short(key, "left", height)
        self.state.validators[key]["status"] = "exited"
        self._set_power(key, 0, height)
        self._seat_vacated(key, height)  # type: ignore[attr-defined]

    def _past_trial(self, key: str) -> None:
        if key == self.state.validator_on_trial:
            raise _error(f"validator {key} is on trial: its power and its key don't change until that is over "
                         "(ADR 0015 §3.1 item 6)")

    def _trial_cut_short(self, key: str, how: str, height: int) -> None:
        if key == self.state.validator_on_trial:
            self._close_trial(key, how, height)  # type: ignore[attr-defined]

    def _check_group(self, group: Any) -> None:
        if group is not None and not (isinstance(group, str) and _GROUP.match(group)):
            raise _error("group is an identifier, or null for an operator's own group")

    def _check_dependencies(self, said: Any) -> None:
        if wrong := affiliations.dependencies_error(said):
            raise _error(f"{wrong} (ADR 0014 §3.2 item 7)")

    def _validate_affiliation(self, payload: Any, new_key: str | None = None):
        joins = isinstance(payload, dict) and "member_signature" in payload
        body = self._body(payload, {"network_id", "operator_id", "group", "version", "dependencies", "p2p_id"}
                          | ({"member"} if joins else set()),
                          {"operator_signature"} | ({"member_signature"} if joins else set()), "affiliation",
                          needs_validators=False)  # any operator may say it, on any network (ADR 0014 §3.1 item 6)
        op = self._operator_signed(body, payload, "declareAffiliation", new_key)
        self._check_group(body["group"])
        self._check_dependencies(body["dependencies"])
        if not isinstance(body["p2p_id"], str) or len(body["p2p_id"]) > _SHORT_TEXT:
            raise _error(f"p2p_id is text of at most {_SHORT_TEXT} characters")
        now = self.state.validator_affiliations.get(op, NOTHING_SAID)
        if not _int(body["version"]) or body["version"] != now["version"] + 1:
            raise _error(f"operator {op}'s affiliation is at version {now['version']}: a declaration is version "
                         f"{now['version'] + 1}")
        moves = body["group"] != now["group"]
        if moves:
            self._check_admission(op, now["group"], body, payload)
        elif joins:
            raise _error("a member signs only when an operator joins its group")

        def commit() -> None:  # accepted even if it puts a group above the cap (§34.3 item 5)
            self.state.validator_affiliations[op] = {
                **{k: body[k] for k in ("group", "version", "dependencies", "p2p_id")},
                "findings": now["findings"], "found": now["found"], "evidence_hash": None if moves else now["evidence_hash"]}
        return commit

    def _check_admission(self, op: str, held: str | None, body: dict[str, Any], payload: dict[str, Any]) -> None:
        """An operator gets into a group by its own word, and never out (ADR 0014 §3.1 item 2)."""
        group = body["group"]
        if held is not None:
            raise _error(f"operator {op} is in group {held}: only a finding of the validators takes it out "
                         "(ADR 0014 §3.1 item 2)")
        inside = members(self.state, group)
        if "member" not in body:
            # A name that an open finding gives is taken too, so that nobody gets in ahead of whom it is about.
            if inside or any(p["kind"] == AFFILIATION and p.get("group") == group
                             for p in self.state.validator_proposals.values()):
                raise _error(f"group {group} is in use: an operator of it signs too when another joins "
                             "(ADR 0014 §3.1 item 2)")
            return
        if not isinstance(body["member"], str) or body["member"] not in inside:
            raise _error(f"operator {body['member']} is not in group {group}: it can't let another in "
                         "(ADR 0014 §3.1 item 2)")
        if not verify(self.signing_key(body["member"]), self.network_id, MEMBER_PURPOSE, body,  # type: ignore[attr-defined]
                      payload["member_signature"]):
            raise _error("invalid member signature")

    # -- at the end of a block ----------------------------------------------------------
    def _bring_changes_forward(self, height: int) -> bool:
        """``height`` is the first after a recovery. CometBFT started again with every change made up to the block
        before in force from here on, so the last of them, due at the next height, are due now (ADR 0007 §45.2).
        Whether there were any."""
        found = {k: r for k, r in self.state.validators.items() if any(since == height + 1 for since, _ in r["powers"])}
        for key, rec in found.items():
            self.state.validators[key] = {**rec, "powers": [[height if since == height + 1 else since, p]
                                                            for since, p in rec["powers"]]}
        return bool(found)

    def _set_power(self, key: str, power: int, height: int) -> None:
        """A change applied at ``height`` takes effect at ``height + 2``. Entries no height still read
        are dropped: the last in effect at ``height``, and later ones, are kept."""
        rec = self.state.validators[key]
        before = latest_power(rec)
        op = rec["operator_id"]
        self._block_power_changed[op] = self._block_power_changed.get(op, 0) + power - before
        powers = rec["powers"]
        keep = max((i for i, (since, _) in enumerate(powers) if since <= height), default=0)
        rec["powers"] = powers[keep:] + [[height + UPDATE_DELAY, power]]
        rec["last_change"] = height
        self._power_before.setdefault(key, before)

    def _end_validators(self, height: int, misbehaviour: tuple[str, ...], signers: tuple[str, ...] | None) -> None:
        """Suspensions on evidence (§34.3 item 8), missed blocks, then the proposals that passed."""
        state = self.state
        if signers is not None and height > 1:
            signed = set(signers)
            for key in sorted(state.validators):
                rec = state.validators[key]  # read through the map: the app hash sees the change
                if power_at(rec, height - 1) > 0 and rec["address"] not in signed:
                    while "rotated_to" in rec:  # an old key still signs for two heights: the misses are its successor's
                        rec = state.validators[rec["rotated_to"]]
                    rec["missed"] += 1
        self._count_trial(None if signers is None else set(signers), height)  # type: ignore[attr-defined]
        by_address = {rec["address"]: key for key, rec in state.validators.items()}
        for address in sorted(set(misbehaviour)):
            key = by_address.get(address)
            rec = state.validators.get(key) if key else None
            if rec is not None and key == state.validator_on_trial:  # it hasn't earned a place to come back to
                self._trial_cut_short(key, "double_sign", height)
                rec["status"] = "exited"
                self._set_power(key, 0, height)
            elif rec is not None and rec["status"] == "active":
                rec["status"], rec["suspended_power"] = "suspended", latest_power(rec)
                self._set_power(key, 0, height)
                self._seat_vacated(key, height)  # type: ignore[attr-defined]
        active = {k: power_at(r, height) for k, r in state.validators.items()
                  if r["status"] == "active" and power_at(r, height) > 0}
        total = sum(active.values())
        passed = sorted(pid for pid, p in state.validator_proposals.items()
                        if 3 * sum(active.get(k, 0) for k in self._counted(p)) > 2 * total)
        for pid in passed:
            prop = state.validator_proposals.pop(pid)
            self._apply_proposal(prop, height)
        self._judge_trial(height)  # type: ignore[attr-defined]
        if self.has_terms:  # type: ignore[attr-defined]
            self._run_seats(height)  # type: ignore[attr-defined]
        else:
            self._start_trial(height)  # type: ignore[attr-defined]
        # One update for each key, whatever the block did to it, and none for one that consensus doesn't have and
        # won't: CometBFT fails on either, on every node, and so stops the chain (ADR 0007 §46).
        self.validator_updates = [(consensus_key_bytes(k), now) for k, before in self._power_before.items()
                                  if (now := latest_power(state.validators[k])) or before]

    def _counted(self, prop: dict[str, Any]) -> list[str]:
        """The approvals that count: nobody approves its own power or return (ADR 0015 §3.1 item 7)."""
        if prop["kind"] not in (POWER, REINSTATE):
            return prop["approvals"]
        own = self.group_of(prop["operator_id"])
        return [k for k in prop["approvals"] if self.group_of(self.state.validators[k]["operator_id"]) != own]

    def _apply_proposal(self, prop: dict[str, Any], height: int) -> None:
        """Apply an approved proposal if it still meets the rules; otherwise it is dropped."""
        state, kind, key = self.state, prop["kind"], prop["subject"]
        if kind in NODE_PROPOSALS:  # Amendment 19
            self._apply_node_proposal(prop, height)  # type: ignore[attr-defined]
            return
        if kind in INCIDENT_PROPOSALS:  # ADR 0012
            self._apply_incident_proposal(prop, height)  # type: ignore[attr-defined]
            return
        if kind == GATEWAY_POLICY:  # ADR 0011
            self._apply_gateway_policy(prop, height)  # type: ignore[attr-defined]
            return
        if kind == AFFILIATION:
            op = prop["operator_id"]
            aff = state.validator_affiliations.get(op, NOTHING_SAID)
            if aff["findings"] + 1 != prop["version"]:
                return
            found = {k: prop[k] for k in ("group", "evidence_hash")} if "group" in prop else \
                {"found": {k: prop[k] for k in ("dependencies", "evidence_hash")}}
            state.validator_affiliations[op] = {**aff, "findings": prop["version"], **found}
            return
        rec = state.validators.get(key)
        if rec is None or rec["last_change"] != prop["last_change"]:
            return
        if kind == REMOVE:
            if rec["status"] == "exited" or (latest_power(rec) > 0 and self.set_rules_broken({key: 0})):
                return
            self._trial_cut_short(key, "removed", height)
            rec["status"] = "exited"
            rec.pop("suspended_power", None)
            self._set_power(key, 0, height)
            self._seat_vacated(key, height)  # type: ignore[attr-defined]
            return
        if kind == REINSTATE and rec["status"] != "suspended":
            return
        if kind == POWER and rec["status"] != "active":
            return
        if self.has_terms:  # type: ignore[attr-defined]
            seat, _ = self._seat_to_return_to(key, height)  # type: ignore[attr-defined]
            if seat is not None:
                self._return_to_seat(key, seat, height)  # type: ignore[attr-defined]
            return
        if self.set_rules_broken({key: prop["power"]}):
            return
        rec["status"] = "active"
        rec.pop("suspended_power", None)
        self._set_power(key, prop["power"], height)

    def _expire_proposal(self, pid: str, height: int) -> None:
        prop = self.state.validator_proposals.get(pid)
        if prop is not None and prop["valid_until"] == height:
            del self.state.validator_proposals[pid]

    def check_validators(self) -> None:
        """For ``check_indexes``: every record is consistent, and every open proposal is scheduled."""
        state = self.state
        h = state.height
        for key, rec in state.validators.items():
            powers = rec["powers"]
            if not powers or [s for s, _ in powers] != sorted(s for s, _ in powers):
                raise RuntimeError(f"validator {key}'s powers are not in height order")
            if rec["status"] not in STATUSES or (rec["status"] != "active") != (latest_power(rec) == 0):
                raise RuntimeError(f"validator {key} is {rec['status']} with power {latest_power(rec)}")
            if rec["operator_id"] not in state.operators or rec["address"] != address_of(key):
                raise RuntimeError(f"validator {key}'s operator or address is wrong")
        for op, aff in state.validator_affiliations.items():
            if op not in state.operators or (aff["evidence_hash"] is not None and not aff["findings"]) \
                    or not aff["version"] + aff["findings"]:
                raise RuntimeError(f"the affiliation of operator {op} is wrong")
        scheduled = {wid for entries in state.schedule.values() for kind, wid, *_ in entries
                     if kind == "validatorProposal"}
        for pid, p in state.validator_proposals.items():
            if pid not in scheduled or not h < p["valid_until"]:
                raise RuntimeError(f"open proposal {pid} is not scheduled to expire")

    # -- wiring ---------------------------------------------------------------------------
    def _validator_handlers(self) -> dict[str, Any]:
        return {
            "proposeValidatorPower": self._validate_power_proposal,
            "proposeValidatorRemoval": self._validate_removal_proposal,
            "proposeAffiliation": self._validate_affiliation_proposal,
            "approveValidatorChange": self._validate_approval,
            "rotateValidatorKey": self._validate_rotation,
            "exitValidator": self._validate_exit,
            "declareAffiliation": self._validate_affiliation,
        }

    def _latest_total(self) -> int:
        return sum(latest_power(r) for r in self.state.validators.values())

    def _not_a_validator_key(self, *keys: str) -> None:
        """A key registered for any other purpose is not a validator key (§34.3 item 2)."""
        for key in keys:
            if key in self.state.validators or key in self.state.validator_applying \
                    or key in self.state.ancestor_validator_keys:
                raise _error("this key is a validator key: a consensus key is used for nothing else "
                             "(ADR 0007 §34.3 item 2)")


# -- the diversity report (§34.3 item 9): off the ledger, from the state and what a node observes ------

def network_prefix(ip: str) -> str:
    """The /24 of an IPv4 address, or the /48 of an IPv6 one: validators behind one are likely on one
    provider's network."""
    if ":" in ip:
        return ":".join(ip.split(":")[:3]) + "::/48"
    parts = ip.split(".")
    return ".".join(parts[:3]) + ".0/24" if len(parts) == 4 else ip


def validator_report(state: RegistryState, params: ConsensusParams, height: int,
                     peers: dict[str, str] | None = None) -> dict[str, Any]:
    """The set at ``height + 1`` (the next block's), each operator's and group's share against the cap,
    the declarations, and, with ``peers`` (CometBFT node id -> remote IP, as ``net_info`` shows them),
    the share behind each network prefix. ``flags`` lists every share above the cap, and fewer operators
    than the minimum: what an exit, a declaration or the network has brought about, which the rules
    do not refuse (§34.3 item 5)."""
    cap = params.max_operator_power_permille
    at = height + 1
    rows = []
    for key, rec in sorted(state.validators.items()):
        p = power_at(rec, at)
        aff = state.validator_affiliations.get(rec["operator_id"], {})
        rows.append({"validator_key": key, "address": rec["address"], "operator_id": rec["operator_id"],
                     "status": rec["status"], "power": p, "missed": rec["missed"], "last_change": rec["last_change"],
                     "trial": rec.get("trial"),
                     "group": aff.get("group"), "evidence": affiliations.evidence_level(state, [rec["operator_id"]]),
                     "evidence_hash": aff.get("evidence_hash"),
                     "dependencies": affiliations.dependencies_of(state, rec["operator_id"]), "p2p_id": aff.get("p2p_id", "")})
    total = sum(r["power"] for r in rows)

    def shares(names) -> dict[str, int]:
        out: dict[str, int] = {}
        for r in rows:
            for name in names(r) if r["power"] > 0 else ():
                out[name] = out.get(name, 0) + r["power"]
        return out

    def share(p: int) -> dict[str, int]:
        return {"power": p, "permille": 1000 * p // total if total else 0}

    tables = {
        "operator": shares(lambda r: [r["operator_id"]]),
        "group": shares(lambda r: [r["group"] or f"(operator {r['operator_id']})"]),
        **{kind: shares(lambda r, kind=kind: r["dependencies"].get(kind, ())) for kind in affiliations.KINDS},
    }
    undisclosed = {kind: sum(r["power"] for r in rows if kind not in r["dependencies"]) for kind in affiliations.KINDS}
    if peers is not None:
        tables["network_prefix"] = shares(lambda r: [network_prefix(peers[r["p2p_id"]])] if r["p2p_id"] in peers else [])
    flags = []
    for kind, table in tables.items():
        if kind == "region":
            continue  # a region is shown, not held to the cap
        for name, p in sorted(table.items()):
            if total and 1000 * p > cap * total:
                flags.append(f"{kind} {name} holds {p} of {total} power, above the cap of {cap} per thousand")
    if len(tables["group"]) < params.min_validator_operators:
        flags.append(f"{len(tables['group'])} operators hold power, those of one group counting as one, fewer than "
                     f"{params.min_validator_operators}")
    return {"height": height, "total_power": total, "cap_permille": cap, "validators": rows,
            "shares": {k: {n: share(p) for n, p in sorted(t.items())} for k, t in tables.items()},
            "undisclosed": {k: share(p) for k, p in undisclosed.items()},
            "proposals": {pid: {k: v for k, v in p.items()} for pid, p in sorted(state.validator_proposals.items())},
            "flags": flags}

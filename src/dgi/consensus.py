"""Forced inclusion through vote extensions (ADR 0007 §10.6, Amendment 3).

This module holds the parts of §10.6 that read no registry state: the consensus
parameters and their invariant, the validator set, the vote extension's format,
CometBFT's sign bytes for it, and the check of the inclusion reports (§10.6.6).
Which roles are open, and which operation is for which role, come from the state
machine (:class:`dgi.registry.StateMachine`); the application (:mod:`dgi.orderer`)
puts the two together.

**The extension** (§10.6.3 item 2, Amendment 3 item 1) is bytes: the 32-byte hash
of the block being precommitted, then one 64-byte entry per role with a deadline,
the role key (the SHA-256 of the grant id) and the operation id, ordered by the
role's deadline and then the role key. It is at most ``32 + 64 × G_max`` bytes:
there are never more roles with a deadline than ``G_max`` (§10.6.3 item 11), so a
longer extension is malformed. That bound is at most ``E_max`` (Amendment 3 item 2).

**The inclusion reports** travel as the operation ``inclusionReports``, first in
its block, with payload ``{"height": h, "round": r, "votes": [...]}``; each vote is
``{"validator": address, "extension": base64, "signature": base64}``. ABCI passes
no precommit signature or block id to the application, so a vote is bound to the
committed block by its extension's first 32 bytes and its extension signature
(§10.6.6 item 4, as Amendment 3 item 1 amends it).

**Recovery** (§16, Amendment 5). If no validator holds the extended commit of the last
height H, the chain stops, and resumes only with a **recovery certificate**: recovery
votes from validators with more than two thirds of the power, each signed with the
validator's consensus key over sign bytes of its own (:func:`recovery_sign_bytes`),
naming the recovery's number, the block H and its app hash, the restart configuration
(the genesis with its :class:`Recovery`, by :func:`genesis_hash`), and carrying a fresh
extension. The first block after the restart starts with it, as ``inclusionReports``
with payload ``{"recovery": n, "height": H, "block_hash", "app_hash", "config_hash",
"votes": [...]}``, and forces as the reports would (:func:`verify_certificate`).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import struct
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from .beacon import DrandChain, quicknet

if TYPE_CHECKING:
    from .snapshot import Snapshot

# Defaults for the genesis file's consensus parameters.
MAX_BLOCK_BYTES = 21 * 1024 * 1024  # the block size limit (§13.2 item 4)
# The largest deadline-sensitive operation, as it travels (its canonical encoding). Checkpoints
# in the mock runs are about 1.5 KB; a checkpoint carries hashes, not answers.
MAX_DEADLINE_OPERATION_BYTES = 16 * 1024
G_MAX = 1000  # the cap on roles with a deadline (§10.6.3 item 11)
E_MAX = 1_000_000  # the most an extension may hold (Amendment 3 item 2)
E_MAX_LIMIT = 1_000_000  # above it, a precommit no longer fits CometBFT's write-ahead log (§12.2 item 2)
HASH_BYTES = 32
ENTRY_BYTES = 64  # a role key and an operation id
# A vote's encoding besides its extension: the field names, the address, the base64 signature.
VOTE_OVERHEAD_BYTES = 512
REPORTS_OVERHEAD_BYTES = 1024  # the operation's own fields, height and round


class GenesisError(ValueError):
    """A genesis file, or a change of parameters, that the state machine refuses."""


class ReportsError(ValueError):
    """Inclusion reports that fail a check of §10.6.6: the proposal holding them is rejected."""


# ---------------------------------------------------------------------------
# Parameters and validators
# ---------------------------------------------------------------------------

# Terms (ADR 0015 §3.2): the fewest seats, the least power of one, and the blocks that a change of a seat takes beyond
# its beacon round and its trial.
MIN_SEATS, MIN_SEAT_POWER, CHANGE_BLOCKS = 4, 10, 12
# The Presidium (ADR 0018), in the order in which terms end and in which a tie is decided.
MAX_COINS = 9 * 10**15  # in millionths of a coin: a number that every JSON reader takes (ADR 0019 §3.2)
OFFICES = ("research", "operations", "coordination", "security", "knowledge", "innovation", "ethics")


@dataclass(frozen=True)
class ConsensusParams:
    max_block_bytes: int = MAX_BLOCK_BYTES
    max_deadline_operation_bytes: int = MAX_DEADLINE_OPERATION_BYTES
    g_max: int = G_MAX
    e_max: int = E_MAX
    vote_extensions: bool = False  # on from the first height, or never (§10.6.3 item 10)
    # The pause after each block, in milliseconds: CometBFT's ``timeout_commit``, which every
    # validator must be configured with (Amendment 6). A deadline of N blocks lasts at least
    # about N times this; failed rounds and faulty proposers make it longer.
    block_interval_ms: int = 1000
    # The most bounded comparisons the state machine runs at the end of one block (Amendment 9):
    # revealed workflows wait in the settlement queue, in reveal order, for blocks with room. A
    # workflow with no answer to compare counts as one (Revision 1).
    max_comparisons_per_block: int = 256
    # Finished workflows leave the state (Amendment 14, §31.3 item 8). A registration is valid up to
    # its ``register_by``, at most this many heights ahead of the block that applies it:
    registration_window: int = 1000
    # A finished workflow retires no earlier than this many heights after it ended, ...
    workflow_retention: int = 10000
    # ... at most this many at the end of one block:
    max_retirements_per_block: int = 256
    # A calibration set is revealed within this many heights of its commitment, or recorded missed,
    # and its workflows can be scored within this many heights of its reveal:
    calibration_reveal_window: int = 100000
    calibration_score_window: int = 10000
    # A workflow is assigned before its registration height + its seed_delay + this many heights, or it ends
    # as unassigned; beacon rounds this far (and MAX_SEED_DELAY) behind are pruned (Amendment 15, §32.3):
    assignment_window: int = 1000
    # Checkpoints with no grant are accepted only when re-reading a ledger written before ADR 0001
    # (Amendment 15, §32.3 item 4); no network sets it:
    checkpoints_without_grant: bool = False
    # An operator has at most this many calibration sets committed and neither revealed nor missed
    # (Amendment 16, §33.3 item 4):
    max_open_calibration_sets: int = 1
    # The validator set (Amendment 17, §34.3 items 4, 5 and 10): no operator, nor declared group, holds
    # more than this many thousandths of the power after a change; at least this many operators hold
    # power; a proposal to change the set expires this many heights after it is made, at most.
    max_operator_power_permille: int = 250
    min_validator_operators: int = 4
    validator_proposal_window: int = 10000
    # An application to become a validator is open to view this many heights before the validators vote on it, and ends
    # at most this many after it is made; an accepted validator has power 1 for this many blocks (ADR 0015 §3.3):
    application_notice: int = 100000
    application_life: int = 5000000
    validator_trial: int = 1000
    # Where validators have terms: the number of seats, of equal power, each up once in this many heights, and how many
    # terms an owner serves in a row (ADR 0015 §3.2). 0 and 0: no terms.
    validator_seats: int = 0
    validator_term: int = 0
    validator_terms_in_a_row: int = 2
    # Members (ADR 0016 §3.1): with fewer than this many that count, the validators decide on applications to become one;
    # and a membership ends this many heights after it began or was last renewed:
    min_members: int = 5
    member_term: int = 15000000
    # A change of a setting, and of a rule, is open to view this many heights, then voted on, and once accepted it waits
    # (ADR 0016 §3.2 item 7):
    setting_notice: int = 86400
    setting_voting: int = 604800
    setting_wait: int = 259200
    rule_notice: int = 604800
    rule_voting: int = 1209600
    rule_wait: int = 2592000
    # The Presidium (ADR 0018 §3.3): whether there is one; how long a term is, and how many an owner serves in a row; and how
    # often an office reports, which is also the longest absence:
    presidium: bool = False
    office_term: int = 30000000
    office_terms_in_a_row: int = 2
    office_report_period: int = 2600000
    # The coin (ADR 0019 §3.2), in millionths of one: whether there is one; how many there were when it began, all in the
    # treasury; and how many new ones the treasury gets with each period of so many heights:
    coin: bool = False
    coin_supply: int = 0
    coin_new: int = 0
    # What a requester pays for each role, and for a workflow (ADR 0019 §3.3), named where the coin is:
    coin_role_price: int = 0
    coin_fee: int = 0
    # Whether operators can pass coins on (ADR 0019 §3.4):
    coin_transfers: bool = False
    coin_period: int = 2600000
    # A node suspension by the validators ends by itself at most this many heights after it is proposed
    # (Amendment 19, §36.3 items 4 and 9):
    node_suspension_max: int = 100000
    # Checkpoints saying finality_status "local_mock" are accepted only when re-reading a ledger written
    # before Amendment 19 (§36.3 item 8); no network sets it:
    local_mock_finality: bool = False
    # On a drand network, a use names the first round due at or after its block's time + beacon_margin_ms,
    # and the naming stands if the next block's time + beacon_skew_ms is not after that round's due time
    # (ADR 0009 §3 items 3 and 10). Unused on a stand-in network:
    beacon_margin_ms: int = 15000
    beacon_skew_ms: int = 5000
    # On a drand network, a block records at most this many beacon rounds; one past it is refused before
    # its signature is verified, and forcing takes at most this many (ADR 0009 §11.4 items 1 and 2):
    max_beacon_rounds_per_block: int = 64
    # Two answers are established as independent only if both solvers' operators have said something about their
    # owner, or the validators have found it (ADR 0014 §8 item 3):
    declared_operators: bool = False
    # Operators that nobody has vouched for are guests, and count as one owner together; and the time in which an owner
    # vouches for a few at most, and after which a guest's node that does nothing can lose its place (ADR 0020 §3.2):
    guests: bool = False
    guest_period: int = 2600000

    @property
    def max_extension_bytes(self) -> int:
        """The longest well-formed extension: one entry per role with a deadline."""
        return HASH_BYTES + ENTRY_BYTES * self.g_max


@dataclass(frozen=True)
class Validator:
    public_key: bytes  # raw Ed25519, 32 bytes
    power: int

    @property
    def address(self) -> str:
        """CometBFT's address for an Ed25519 key: the first 20 bytes of its SHA-256."""
        return hashlib.sha256(self.public_key).digest()[:20].hex().upper()


def consensus_key_text(public_key: bytes) -> str:
    """A raw Ed25519 consensus key in the registry's key encoding (``ed25519:`` and base64url), so a
    consensus key verifies registry signatures as any other key does (Amendment 17)."""
    from .keys import encode_public_key

    return encode_public_key(Ed25519PublicKey.from_public_bytes(public_key))


def consensus_key_bytes(text: str) -> bytes:
    """The raw Ed25519 key of a registry key string."""
    from .keys import decode_public_key

    return public_bytes_of(decode_public_key(text))


def public_bytes_of(key: Ed25519PublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def reports_bound(params: ConsensusParams, validators: int) -> int:
    """The most an ``inclusionReports`` operation can take in a block."""
    vote = 4 * -(-params.max_extension_bytes // 3) + VOTE_OVERHEAD_BYTES  # base64
    return REPORTS_OVERHEAD_BYTES + validators * vote


def _draw_blocks(params: ConsensusParams) -> int:
    """The blocks that a draw takes, from the list of candidates on: its beacon round, and some to spare."""
    beacon = -(-(params.beacon_margin_ms + params.beacon_skew_ms) // params.block_interval_ms) if params.block_interval_ms else 0
    return beacon + CHANGE_BLOCKS


def office_lead(params: ConsensusParams) -> int:
    """How long before the end of a term the next holder of an office is drawn (ADR 0018 §3.1 item 6)."""
    return _draw_blocks(params)


def check_offices(params: ConsensusParams) -> None:
    if type(params.presidium) is not bool:
        raise GenesisError("presidium must be true or false (ADR 0018 §3)")
    if not params.presidium:
        return
    n = len(OFFICES)
    if params.office_term < n * params.office_report_period:
        raise GenesisError(f"office_term is shorter than {n} times office_report_period: a chair would have no time for a joint "
                           "report (ADR 0018 §3.3)")
    if params.office_term <= n * office_lead(params):
        raise GenesisError(f"office_term is too short to draw the holders of {n} offices one after the other (ADR 0018 §3.1 item 6)")


def check_terms(params: ConsensusParams) -> int:
    """The most validators that a network with terms can have at once, one on trial included; 0 without terms
    (ADR 0015 §3.2 and §3.3)."""
    seats, term = params.validator_seats, params.validator_term
    if any(not isinstance(v, int) or isinstance(v, bool) or v < 0 for v in (seats, term)):
        raise GenesisError("validator_seats and validator_term are integers, 0 for none")
    if not seats and not term:
        return 0
    if not term or seats < max(MIN_SEATS, params.min_validator_operators):
        raise GenesisError(f"a network with terms sets validator_term, and at least {MIN_SEATS} validator_seats and "
                           "min_validator_operators of them (ADR 0015 §3.2 item 10)")
    if seats * params.max_operator_power_permille < 1000:
        raise GenesisError("one seat would have more than max_operator_power_permille (ADR 0015 §3.2 item 10)")
    if seats * (params.validator_trial + _draw_blocks(params)) > term:
        raise GenesisError(f"validator_term is too short for a draw and a trial for each of {seats} seats (ADR 0015 §3.3)")
    return seats + 1


def check_seats(genesis: Genesis) -> None:
    """The validators of a genesis with terms: each on an operator of its own, all with the same power."""
    if not genesis.params.validator_term:
        return
    n = len(genesis.validators)
    if not genesis.validator_operators or not 1 <= n <= genesis.params.validator_seats:
        raise GenesisError("with terms, a genesis names its validators' operators, and has no more validators than seats "
                           "(ADR 0015 §3.2 item 10)")
    if len({o for _, o, _ in genesis.validator_operators}) != n:
        raise GenesisError("with terms, an operator has one seat at most (ADR 0015 §3.2 item 10)")
    if len({v.power for v in genesis.validators}) != 1 or genesis.validators[0].power < MIN_SEAT_POWER:
        raise GenesisError(f"with terms, all validators have the same power, at least {MIN_SEAT_POWER}: one on trial has 1 "
                           "(ADR 0015 §3.2 item 10)")
    if genesis.validator_criteria is None:
        raise GenesisError("with terms, a genesis names its validator_criteria: without them nobody can apply for a seat "
                           "(ADR 0015 §12)")


def check_coin(params: ConsensusParams) -> None:
    if type(params.coin) is not bool:
        raise GenesisError("coin must be true or false (ADR 0019 §3)")
    if type(params.coin_transfers) is not bool:
        raise GenesisError("coin_transfers must be true or false (ADR 0019 §3.4)")
    prices = params.coin_role_price, params.coin_fee
    if any(type(v) is not int or v < 0 for v in (params.coin_supply, params.coin_new, *prices)):
        raise GenesisError("coin_supply, coin_new, coin_role_price and coin_fee are whole numbers of millionths of a coin, and not "
                           "negative")
    if not params.coin:
        if params.coin_supply or params.coin_new or any(prices):
            raise GenesisError("coin_supply, coin_new, coin_role_price and coin_fee are 0 where there is no coin")
        if params.coin_transfers:
            raise GenesisError("there is no coin to pass on: coin_transfers is false (ADR 0019 §3.4)")
        return
    if not 0 < params.coin_supply <= MAX_COINS:
        raise GenesisError(f"coin_supply says how many coins there are at the start, at most {MAX_COINS} millionths "
                           "(ADR 0019 §3.2 item 5)")
    if not all(0 < v <= params.coin_supply for v in prices):
        raise GenesisError("coin_role_price and coin_fee say what a role and a workflow cost, from one millionth of a coin to all "
                           "there are (ADR 0019 §3.3 item 11)")
    if 12 * params.coin_new * 50 > params.coin_supply:
        raise GenesisError(f"coin_new is at most {params.coin_supply // 600}: in twelve periods 2% of coin_supply "
                           "(ADR 0019 §3.2 item 6)")


def check_governance(genesis: Genesis) -> None:
    """The members of a genesis (ADR 0016 §3.4): enough of them, and none with a validator."""
    if genesis.governance is None:
        if genesis.params.presidium:
            raise GenesisError("a genesis with a Presidium names members: they vote on its candidates (ADR 0018 §3.1 item 4)")
        if genesis.params.coin:
            raise GenesisError("a genesis with a coin names members: they vote on what the treasury pays (ADR 0019 §3.2 item 8)")
        return
    named = genesis.governance.members
    if any(not (isinstance(o, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", o) and _is_key(k)) for o, k in named):
        raise GenesisError("a member is (operator_id, public key), an identifier and a key written canonically")
    if not is_hash(genesis.governance.member_criteria):
        raise GenesisError("member_criteria is the hash of a document (ADR 0016 §3.1 item 3)")
    if not is_hash(genesis.governance.constitution):
        raise GenesisError("constitution is the hash of its text (ADR 0016 §3.4)")
    if not genesis.validator_operators:
        raise GenesisError("a genesis with members names its validators' operators (ADR 0016 §3.1 item 2)")
    if len(named) < genesis.params.min_members:
        raise GenesisError(f"a genesis names at least min_members ({genesis.params.min_members}) members")
    ops, keys = {o for o, _ in named}, {k for _, k in named}
    if len(ops) != len(named) or len(keys) != len(named):
        raise GenesisError("a member is named once, with a key of its own")
    if any(o in ops or ok in keys for _, o, ok in genesis.validator_operators):
        raise GenesisError("an operator has a validator or is a member, not both (ADR 0016 §3.1 item 2)")
    if keys & {consensus_key_text(v.public_key) for v in genesis.validators}:
        raise GenesisError("a member's key must not be a validator key")
    if any(dict(named).get(o, k) != k for o, k in genesis.checker_operators):
        raise GenesisError("an operator is given two keys, as a member and as a checker operator")


def check_params(params: ConsensusParams, validators: int) -> None:
    """The rules of §10.6.3 item 6 and Amendment 3 item 2. A genesis file, or a later change of
    parameters (ADR 0016 §3.2), that breaks one is refused."""
    for name in ("max_block_bytes", "max_deadline_operation_bytes", "g_max", "e_max", "max_comparisons_per_block",
                 "registration_window", "workflow_retention", "max_retirements_per_block",
                 "calibration_reveal_window", "calibration_score_window", "assignment_window",
                 "max_open_calibration_sets", "max_operator_power_permille", "min_validator_operators",
                 "validator_proposal_window", "node_suspension_max", "beacon_margin_ms", "beacon_skew_ms",
                 "max_beacon_rounds_per_block", "application_notice", "application_life", "validator_trial",
                 "validator_terms_in_a_row", "min_members", "member_term", "setting_notice", "setting_voting",
                 "setting_wait", "rule_notice", "rule_voting", "rule_wait", "office_term", "office_terms_in_a_row",
                 "office_report_period", "coin_period", "guest_period"):
        value = getattr(params, name)
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise GenesisError(f"{name} must be a positive integer")
    if params.application_notice >= params.application_life:
        raise GenesisError("application_notice must be below application_life: nobody could vote (ADR 0015 §3.3)")
    for period in ("notice", "voting", "wait"):
        if getattr(params, f"rule_{period}") < getattr(params, f"setting_{period}"):
            raise GenesisError(f"rule_{period} must not be below setting_{period} (ADR 0016 §3.4)")
    validators = max(validators, check_terms(params))
    check_offices(params)
    check_coin(params)
    if params.beacon_skew_ms >= params.beacon_margin_ms:
        raise GenesisError("beacon_skew_ms must be below beacon_margin_ms (ADR 0009 §3 item 10)")
    if params.max_beacon_rounds_per_block > params.g_max:
        raise GenesisError("max_beacon_rounds_per_block must not be above G_max (ADR 0009 §11.4 item 1)")
    if type(params.local_mock_finality) is not bool:
        raise GenesisError("local_mock_finality must be true or false (ADR 0007 §36.3 item 8)")
    if type(params.declared_operators) is not bool:
        raise GenesisError("declared_operators must be true or false (ADR 0014 §8 item 3)")
    if type(params.guests) is not bool:
        raise GenesisError("guests must be true or false (ADR 0020 §3.2 item 7)")
    if params.guests and params.g_max < 16:  # a quarter of it must hold one workflow with a third solver
        raise GenesisError("with guests, G_max is at least 16: they have a quarter of it (ADR 0020 §3.2 item 11)")
    if type(params.checkpoints_without_grant) is not bool:
        raise GenesisError("checkpoints_without_grant must be true or false (ADR 0007 §32.3 item 4)")
    if type(params.block_interval_ms) is not int or params.block_interval_ms < 0:
        raise GenesisError("block_interval_ms must be a non-negative integer (ADR 0007 §18)")
    # With no pause between blocks (0) the window's span is not fixed by the interval, and is not checked.
    if params.block_interval_ms and params.beacon_margin_ms >= params.assignment_window * params.block_interval_ms:
        raise GenesisError("beacon_margin_ms must be below the assignment window's span at the block interval "
                           "(ADR 0009 §3 item 10)")
    if 3 * params.max_operator_power_permille >= 1000:
        raise GenesisError("max_operator_power_permille must be below a third (ADR 0007 §34.3 item 10)")
    if params.e_max > E_MAX_LIMIT:
        raise GenesisError(f"E_max {params.e_max} is above {E_MAX_LIMIT} bytes, which a precommit cannot carry "
                           "(ADR 0007 §12.2 item 2)")
    if params.g_max > (params.e_max - HASH_BYTES) // ENTRY_BYTES:
        raise GenesisError(f"G_max {params.g_max} is above (E_max - 32) / 64 = "
                           f"{(params.e_max - HASH_BYTES) // ENTRY_BYTES} (ADR 0007 §12.2 item 2)")
    reports = reports_bound(params, validators) if params.vote_extensions else 0
    need = params.g_max * params.max_deadline_operation_bytes + reports
    if need > params.max_block_bytes:
        raise GenesisError(f"G_max x the largest deadline-sensitive operation + the inclusion reports is {need} "
                           f"bytes, above the block size limit of {params.max_block_bytes} "
                           "(ADR 0007 §10.6.3 item 6)")


@dataclass(frozen=True)
class Recovery:
    """What a restart configuration adds to the genesis (Amendment 5, §16.2 item 2): the
    recovery's number, counting from 1, and the last committed block H, by its hash and its
    app hash. The chain resumes at H + 1. A restart configuration is the chain's genesis with
    every recovery so far, in order, and changes nothing else."""

    number: int
    height: int
    block_hash: str
    app_hash: str

    def __post_init__(self) -> None:
        for name in ("number", "height"):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise GenesisError(f"a recovery's {name} is a positive integer")
        for name in ("block_hash", "app_hash"):
            try:
                hash_bytes(getattr(self, name))
            except ValueError as e:
                raise GenesisError(f"a recovery's {name} is a sha256 hash") from e


def _is_key(text: Any) -> bool:
    """A public key, in its one canonical spelling (ADR 0007 §39)."""
    from .keys import decode_public_key

    try:
        decode_public_key(text)
    except ValueError:
        return False
    return True


def check_checker_operators(listed: tuple[tuple[str, str], ...]) -> None:
    """Amendment 10 item 4: a list of checker operators names each once, with a key, and names at
    least two, as two operators' attestations are the least that settles an outcome (§7.4 item 2)."""
    if not listed:
        return
    if any(not (isinstance(o, str) and o and _is_key(k)) for o, k in listed):
        raise GenesisError("a checker operator is an operator id and a public key, written canonically "
                           "(ADR 0007 §39)")
    ids = [o for o, _ in listed]
    if len(set(ids)) != len(ids):
        raise GenesisError("a checker operator appears twice")
    if len(ids) < 2:
        raise GenesisError("a list of checker operators names at least two (ADR 0007 §7.4 item 2)")


def check_validator_operators(validators: tuple[Validator, ...],
                              listed: tuple[tuple[str, str, str], ...]) -> None:
    """Amendment 17, §34.3 item 1: every validator of the genesis is named once with its operator,
    and an operator has one key."""
    if not listed:
        return  # no operators named: the genesis's set is fixed (Amendment 17, §34.9)
    if any(not (isinstance(k, str) and isinstance(o, str) and o and _is_key(ok)) for k, o, ok in listed):
        raise GenesisError("a validator's operator is (validator key as hex, operator_id, operator public key), "
                           "the operator key written canonically (ADR 0007 §39)")
    named = [k for k, _, _ in listed]
    if len(set(named)) != len(named):
        raise GenesisError("a validator is named twice in validator_operators")
    if sorted(named) != sorted(v.public_key.hex() for v in validators):
        raise GenesisError("validator_operators must name every validator of the genesis, and no other "
                           "(ADR 0007 §34.3 item 1)")
    keys: dict[str, str] = {}
    for _, o, ok in listed:
        if keys.setdefault(o, ok) != ok:
            raise GenesisError(f"operator {o} is given two keys in validator_operators")


def genesis_validators(genesis: Genesis) -> tuple[tuple[bytes, int, str, str], ...]:
    """The genesis's validators with their operators, for the state (Amendment 17): (key, power,
    operator_id, operator key). Empty when the genesis names no operators."""
    ops = {k: (o, ok) for k, o, ok in genesis.validator_operators}
    if not ops:
        return ()
    return tuple((v.public_key, v.power, *ops[v.public_key.hex()]) for v in genesis.validators)


@dataclass(frozen=True)
class ValidatorSet:
    """The validators that signed at one height, as the votes of that height are checked against
    (Amendment 17, §34.3 item 7). By default, a genesis's."""

    validators: tuple[Validator, ...]

    @property
    def total_power(self) -> int:
        return sum(v.power for v in self.validators)

    def validator(self, address: str) -> Validator | None:
        return next((v for v in self.validators if v.address == address), None)


def is_hash(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", value) is not None


@dataclass(frozen=True)
class Governance:
    """The first members, each (operator_id, public key), the hash of what is asked of one (ADR 0016 §3.1), and that of
    the constitution's text (§3.4)."""

    members: tuple[tuple[str, str], ...]
    member_criteria: str
    constitution: str

    def to_dict(self) -> dict[str, Any]:
        return {"members": [{"operator_id": o, "public_key": k} for o, k in self.members],
                "member_criteria": self.member_criteria, "constitution": self.constitution}

    @staticmethod
    def from_dict(said: Any) -> Governance:
        if not isinstance(said, dict) or set(said) != {"members", "member_criteria", "constitution"} \
                or not isinstance(said["members"], list) \
                or any(not isinstance(m, dict) or set(m) != {"operator_id", "public_key"} for m in said["members"]):
            raise GenesisError("governance is {members: a list of {operator_id, public_key}, member_criteria, constitution} "
                               "(ADR 0016)")
        return Governance(tuple((m["operator_id"], m["public_key"]) for m in said["members"]), said["member_criteria"],
                          said["constitution"])


@dataclass(frozen=True)
class Ancestor:
    """The network that a branch starts from, and where (ADR 0017 §3.2 items 7 and 8): the hash of its genesis, block H,
    and the hashes of that block and of the state after it."""

    chain_id: str
    genesis_hash: str
    height: int
    block_hash: str
    app_hash: str

    def __post_init__(self) -> None:
        if not isinstance(self.chain_id, str) or not self.chain_id:
            raise GenesisError("an ancestor is named")
        if type(self.height) is not int or self.height < 1:
            raise GenesisError("a branch starts from a block of its ancestor: its height is a positive integer")
        if not all(is_hash(h) for h in (self.genesis_hash, self.block_hash, self.app_hash)):
            raise GenesisError("an ancestor's genesis_hash, block_hash and app_hash are sha256 hashes")


@dataclass(frozen=True)
class Branch:
    """What the genesis of a branch has beside every genesis's (ADR 0017 §3.2 item 8). ``document_hash``: of the document that
    says who starts it, and why. ``version``: the version of the rules it starts under, with its release and environment.
    ``lifted``: the nodes whose suspension by the ancestor's validators it lifts. ``first_state``: the app hash of its own
    first state. ``signatures``: of the operators of its validators and members, (operator_id, signature)."""

    ancestor: Ancestor
    document_hash: str
    version: dict[str, Any]
    lifted: tuple[str, ...]
    first_state: str
    signatures: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        from .versions import is_version

        if not is_hash(self.document_hash) or not is_hash(self.first_state):
            raise GenesisError("a branch's document_hash and first_state are sha256 hashes")
        if not is_version(self.version, 1):
            raise GenesisError("a branch names its version: {number, source_hash, environment} (ADR 0017 §3.2 item 8)")
        if any(not isinstance(n, str) for n in self.lifted) or list(self.lifted) != sorted(set(self.lifted)):
            raise GenesisError("lifted lists nodes in order, each once")
        _check_signatures(self.signatures)

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "lifted": list(self.lifted),
                "signatures": [{"operator_id": o, "signature": s} for o, s in self.signatures]}

    @staticmethod
    def from_dict(said: Any) -> Branch:
        """As :meth:`to_dict` gives it, and nothing else."""
        try:
            out = Branch(Ancestor(**said["ancestor"]), said["document_hash"], said["version"], tuple(said["lifted"]),
                         said["first_state"], tuple((s["operator_id"], s["signature"]) for s in said["signatures"]))
        except (KeyError, TypeError) as e:
            raise GenesisError(f"branch is malformed: {e!r} (ADR 0017 §3.2 item 8)") from None
        if out.to_dict() != said:
            raise GenesisError("branch has a field that it doesn't have (ADR 0017 §3.2 item 8)")
        return out


START_TIME = "%Y-%m-%dT%H:%M:%SZ"


@dataclass(frozen=True)
class Founding:
    """What makes a first genesis the word of everybody it names (ADR 0020 §3.3 item 13), as a branch's record does for a
    branch. ``document_hash``: of the document that says who starts the network, and why. ``genesis_time``: when its first
    block may come. ``version``: the version of the rules it starts under, with its release and environment. ``signatures``: of
    the operators of its validators, its members and its checker operators, (operator_id, signature)."""

    document_hash: str
    genesis_time: str
    version: dict[str, Any]
    signatures: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        from .versions import is_version

        if not is_hash(self.document_hash):
            raise GenesisError("founding's document_hash is the hash of a document (ADR 0020 §3.3)")
        try:
            at = datetime.strptime(self.genesis_time, START_TIME).replace(tzinfo=UTC).strftime(START_TIME)
        except (TypeError, ValueError):
            at = None
        if at != self.genesis_time:
            raise GenesisError(f"genesis_time is a time in UTC, as 2027-06-01T12:00:00Z, and not {self.genesis_time!r}")
        if not is_version(self.version, 1):
            raise GenesisError("founding names its version: {number, source_hash, environment} (ADR 0020 §3.3)")
        _check_signatures(self.signatures)

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "signatures": [{"operator_id": o, "signature": s} for o, s in self.signatures]}

    @staticmethod
    def from_dict(said: Any) -> Founding:
        """As :meth:`to_dict` gives it, and nothing else."""
        try:
            out = Founding(said["document_hash"], said["genesis_time"], said["version"],
                           tuple((s["operator_id"], s["signature"]) for s in said["signatures"]))
        except (KeyError, TypeError) as e:
            raise GenesisError(f"founding is malformed: {e!r} (ADR 0020 §3.3)") from None
        if out.to_dict() != said:
            raise GenesisError("founding has a field that it doesn't have (ADR 0020 §3.3)")
        return out


def _check_signatures(signatures: tuple[tuple[str, str], ...]) -> None:
    ops = [o for o, _ in signatures]
    if any(not isinstance(v, str) for s in signatures for v in s) or ops != sorted(set(ops)):
        raise GenesisError("signatures are by operator_id, in order, one of each")


def check_founding(genesis: Genesis) -> None:
    if genesis.founding is None:
        return
    if genesis.branch is not None:
        raise GenesisError("a genesis is a network's first or a branch's, not both")
    if not genesis.validator_operators:
        raise GenesisError("a genesis that is signed names its validators' operators: they sign it (ADR 0020 §3.3)")
    if any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", o) for o in signers(genesis)):
        raise GenesisError("an operator_id is 1 to 128 letters, digits, '.', '_', ':' or '-', and begins with a letter or a digit")
    keys: dict[str, str] = {}
    for op, key in [*((o, k) for _, o, k in genesis.validator_operators), *genesis.checker_operators]:
        if keys.setdefault(op, key) != key:
            raise GenesisError(f"operator {op} is given two keys, for its validator and as a checker operator")
    used = [v.public_key for v in genesis.validators] + [consensus_key_bytes(k) for k in signers(genesis).values()]
    if len(set(used)) != len(used):
        raise GenesisError("a key is used twice: each operator has one of its own, and so has each validator (ADR 0020 §3.3)")


PUBLIC_VALIDATORS = 4  # operators of validators, so that one of them can fail
# What a public network starts with at least (ADR 0020 §12.1): enough members to be a group, and time in which people can look,
# object and leave. In blocks, each at its usual value; a vote can change them later, under the rules that they set.
PUBLIC_LEAST = {
    "min_members": 5, "member_term": 15_000_000, "application_notice": 100_000, "guest_period": 2_600_000,
    "setting_notice": 86_400, "setting_voting": 604_800, "setting_wait": 259_200,
    "rule_notice": 604_800, "rule_voting": 1_209_600, "rule_wait": 2_592_000}


def public_gaps(genesis: Genesis) -> list[str]:
    """What this genesis lacks for a network that calls itself public (ADR 0020 §2.4 and §3.3 item 14). Nothing here can show
    that the people it names are independent of each other: those who sign it say so."""
    p, out = genesis.params, []
    if genesis.founding is None and genesis.branch is None:
        out.append("nobody that it names has signed it")
    if genesis.beacon != quicknet():
        out.append("its beacon isn't drand's quicknet, so somebody could know in advance who is drawn")
    if genesis.governance is None:
        out.append("it names no members, so its rules could never be changed")
    if genesis.validator_criteria is None:
        out.append("it has no validator_criteria, so nobody could apply as a validator")
    if not genesis.checker_operators:
        out.append("it names no checker_operators, so anybody could register a checker")
    if not p.guests:
        out.append("guests is off, so one person with many names could confirm its own answers")
    if p.min_validator_operators < PUBLIC_VALIDATORS:
        out.append(f"min_validator_operators is {p.min_validator_operators}, and has to be {PUBLIC_VALIDATORS} at least")
    power: dict[str, int] = {}
    held = {v.public_key.hex(): v.power for v in genesis.validators}
    for k, op, key in genesis.validator_operators:
        power[key] = power.get(key, 0) + held[k]  # one key, one owner
    if len(power) < p.min_validator_operators:
        out.append(f"its validators have {len(power)} operators, fewer than min_validator_operators ({p.min_validator_operators})")
    if power and 1000 * max(power.values()) > p.max_operator_power_permille * genesis.total_power:
        out.append(f"one operator has more of the voting power than max_operator_power_permille ({p.max_operator_power_permille}) allows")
    out += [f"{name} is {getattr(p, name)}, and has to be {least} at least" for name, least in PUBLIC_LEAST.items() if getattr(p, name) < least]
    if not p.vote_extensions:
        out.append("vote_extensions is off, so a proposer could leave out somebody's work until it is too late")
    if not p.block_interval_ms:
        out.append("block_interval_ms is 0, so no period in blocks means any length of time")
    for name in ("checkpoints_without_grant", "local_mock_finality"):
        if getattr(p, name):
            out.append(f"{name} is on, which only reads old ledgers")
    return out


def check_public(genesis: Genesis) -> None:
    if type(genesis.public) is not bool:
        raise GenesisError("public is true, or isn't there (ADR 0020 §3.3 item 14)")
    if genesis.public and (gaps := public_gaps(genesis)):
        raise GenesisError("this genesis says that its network is public, and it isn't fit for that: " + "; ".join(gaps) + " (ADR 0020 §3.3 item 14)")


SIGN_BRANCH = "signBranch"  # what the operators of a branch's validators and members sign
SIGN_GENESIS = "signGenesis"  # and those that a network's first genesis names
CHOSEN_CHARS = 17  # of a name, before "-" and 32 hex digits: CometBFT takes 50 characters
_OWN_NAME = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]{0,16})-([0-9a-f]{32})")


def check_branch(genesis: Genesis) -> None:
    """What a branch asks of its genesis, beside what every genesis has to be (ADR 0017 §3.2 items 8 and 11)."""
    if genesis.branch is None:
        return
    if genesis.governance is None:
        raise GenesisError("a branch names its constitution and its members (ADR 0017 §3.2 item 8)")
    if (n := len({o for _, o, _ in genesis.validator_operators})) < genesis.params.min_validator_operators:
        raise GenesisError(f"a branch starts with the validators of at least min_validator_operators "
                           f"({genesis.params.min_validator_operators}) operators, not {n} (ADR 0017 §4)")
    if genesis.recoveries and genesis.recoveries[0].height <= genesis.start:
        raise GenesisError("a branch's recoveries are at heights of its own")


def record_hash(genesis: Genesis) -> str:
    """The hash of a genesis as a record: without its name, its signatures and its recoveries (ADR 0017 §3.2 item 9)."""
    record = genesis.to_dict()
    del record["chain_id"], record["recoveries"]
    for signed in ("branch", "founding"):
        if signed in record:
            del record[signed]["signatures"]
    return _hash_of(record)


def own_name(chosen: str, genesis: Genesis) -> str:
    """The name that only this genesis can have, beginning with ``chosen``."""
    name = f"{chosen}-{record_hash(genesis).removeprefix('sha256:')[:32]}"
    if not _OWN_NAME.fullmatch(name):
        raise GenesisError(f"the chosen part of a name is 1 to {CHOSEN_CHARS} letters, digits, '.', '_' or '-', and begins with "
                           "a letter or a digit (ADR 0017 §3.2 item 9)")
    return name


def signed_record(genesis: Genesis, operator_id: str) -> dict[str, Any]:
    """The body that an operator signs, for the network of that name, with its operator key."""
    return {"network_id": genesis.chain_id, "operator_id": operator_id, "record_hash": record_hash(genesis)}


def signers(genesis: Genesis) -> dict[str, str]:
    """Whose signatures a genesis needs: the operators of its validators and its members, with their keys; and for a
    network's first, those of its checkers."""
    out = {o: k for _, o, k in genesis.validator_operators} | (dict(genesis.checker_operators) if genesis.founding is not None else {})
    return dict(sorted({**out, **dict(genesis.governance.members if genesis.governance is not None else ())}.items()))


def add_signatures(genesis: Genesis, signatures: dict[str, str]) -> Genesis:
    """The genesis with these too, each checked."""
    from .keys import verify

    what = "branch" if genesis.branch is not None else "founding"
    record, want = genesis.branch or genesis.founding, signers(genesis)
    if record is None:
        raise GenesisError(f"{genesis.chain_id} is no genesis that anybody signs")
    for op, s in signatures.items():
        if op not in want or not verify(want[op], genesis.chain_id, signing_purpose(genesis), signed_record(genesis, op), s):
            raise GenesisError(f"the signature of operator {op} isn't one of this {'branch' if what == 'branch' else 'genesis'}")
    given = tuple(sorted({**dict(record.signatures), **signatures}.items()))
    return replace(genesis, **{what: replace(record, signatures=given)})


def signing_purpose(genesis: Genesis) -> str:
    return SIGN_BRANCH if genesis.branch is not None else SIGN_GENESIS


def check_identity(genesis: Genesis) -> None:
    """Whether this genesis may use its name, and whether everybody it names has signed it: asked of every network before
    a node starts (ADR 0017 §3.2 items 9 and 11)."""
    from .keys import verify

    found = _OWN_NAME.fullmatch(genesis.chain_id)
    if found is None and re.fullmatch(_OWN_NAME, genesis.chain_id.lower()):
        raise GenesisError(f"{genesis.chain_id!r} looks like a name with a record's hash: that is written in small letters")
    if found is not None and genesis.chain_id != own_name(found[1], genesis):
        raise GenesisError(f"the name {genesis.chain_id!r} isn't this genesis's: with its record it would be "
                           f"{own_name(found[1], genesis)!r} (ADR 0017 §3.2 item 9)")
    record = genesis.branch or genesis.founding
    if record is None:
        return
    what, rule = ("branch", "ADR 0017 §3.2 item") if genesis.branch is not None else ("genesis", "ADR 0020 §3.3 item")
    if found is None:
        raise GenesisError(f"a {'branch' if what == 'branch' else 'signed genesis'}'s name ends in the hash of its record, and "
                           f"{genesis.chain_id!r} doesn't ({rule} {9 if what == 'branch' else 13})")
    by = f"{rule} {11 if what == 'branch' else 13}"
    want, given = signers(genesis), dict(record.signatures)
    if missing := sorted(set(want) - set(given)):
        raise GenesisError(f"operator {missing[0]} hasn't signed the {what} ({len(missing)} of {len(want)} missing; {by})")
    if extra := sorted(set(given) - set(want)):
        raise GenesisError(f"operator {extra[0]} signed the {what}, and has neither a validator nor a membership in it")
    for op, key in want.items():
        if not verify(key, genesis.chain_id, signing_purpose(genesis), signed_record(genesis, op), given[op]):
            raise GenesisError(f"operator {op}'s signature of the {what} is wrong ({by})")


@dataclass(frozen=True)
class Genesis:
    chain_id: str
    validators: tuple[Validator, ...] = ()
    params: ConsensusParams = field(default_factory=ConsensusParams)
    recoveries: tuple[Recovery, ...] = ()  # in a restart configuration, every recovery so far (Amendment 5)
    # The operators whose checkers may attest, each (operator_id, public key) (Amendment 10). Empty:
    # any operator may register checkers (Amendment 8, the open mode).
    checker_operators: tuple[tuple[str, str], ...] = ()
    # Each validator's operator (Amendment 17, §34.3 item 1): (the validator's public key as hex, the
    # operator_id, the operator's public key). Every validator is named once, when there are any.
    validator_operators: tuple[tuple[str, str, str], ...] = ()
    # The beacon (ADR 0009 §3 item 1): a drand network's chain information, or None for the stand-in.
    beacon: DrandChain | None = None
    # The hash of the document that says what is asked of a validator (ADR 0015 §3.1 item 2), or None:
    # then nobody can apply. A network with terms needs it (§12).
    validator_criteria: str | None = None
    # Who takes part in changing the rules besides the validators, or None: then they are fixed (ADR 0016 §3).
    governance: Governance | None = None
    # The network it is a branch of, and what follows from that; or None (ADR 0017 §3.2).
    branch: Branch | None = None
    # For a network's first genesis that those it names have signed; or None (ADR 0020 §3.3 item 13).
    founding: Founding | None = None
    # Whether it says that its network is public: then it is refused with any gap that would make that untrue (item 14).
    public: bool = False
    # A branch's ancestor's snapshot at H, if this node has it. No part of the genesis: it is checked against ``branch``, and only a
    # node that starts from the first block needs it.
    origin: Snapshot | None = field(default=None, compare=False, repr=False)

    def __post_init__(self) -> None:
        if self.validator_criteria is not None and not is_hash(self.validator_criteria):
            raise GenesisError("validator_criteria is the hash of a document (ADR 0015 §3.1 item 2)")
        if self.params.vote_extensions and not self.validators:
            raise GenesisError("vote extensions need a validator set")
        if self.recoveries and not self.params.vote_extensions:
            raise GenesisError("a recovery restores the extended commit, which exists only with vote extensions")
        if [r.number for r in self.recoveries] != list(range(1, len(self.recoveries) + 1)):
            raise GenesisError("recoveries are numbered 1, 2, ... in order")
        if any(a.height >= b.height for a, b in zip(self.recoveries, self.recoveries[1:])):
            raise GenesisError("each recovery is at a later height than the one before")
        addresses = [v.address for v in self.validators]
        if len(set(addresses)) != len(addresses):
            raise GenesisError("a validator appears twice")
        if any(not isinstance(v.power, int) or isinstance(v.power, bool) or v.power < 1 for v in self.validators):
            raise GenesisError("voting power must be a positive integer")
        check_params(self.params, len(self.validators))
        if self.beacon is not None and 2 * self.params.block_interval_ms + self.params.beacon_skew_ms >= \
                self.params.beacon_margin_ms:
            # Honest operation then names each round with one candidate (ADR 0009 Amendment 1, §10.4 item 5).
            raise GenesisError("on a drand network, 2 * block_interval_ms + beacon_skew_ms must be below "
                               "beacon_margin_ms (ADR 0009 Amendment 1)")
        check_checker_operators(self.checker_operators)
        check_validator_operators(self.validators, self.validator_operators)
        check_seats(self)
        check_governance(self)
        if self.params.guests and not self.validator_operators:
            raise GenesisError("a genesis with guests names its validators' operators: who else could vouch? (ADR 0020 §3.2 item 9)")
        check_branch(self)
        check_founding(self)
        check_public(self)

    @property
    def start(self) -> int:
        """The height before this network's first block: 0, or H for a branch (ADR 0017 §3.2 item 7)."""
        return self.branch.ancestor.height if self.branch is not None else 0

    @property
    def total_power(self) -> int:
        return sum(v.power for v in self.validators)

    def validator(self, address: str) -> Validator | None:
        return next((v for v in self.validators if v.address == address), None)

    @property
    def recovery(self) -> Recovery | None:
        """The latest recovery, or None."""
        return self.recoveries[-1] if self.recoveries else None

    def restart(self, number: int) -> Genesis:
        """The restart configuration of recovery ``number``: this genesis with the recoveries up to
        it. Its certificate was signed for that configuration, and is checked against it."""
        return replace(self, recoveries=self.recoveries[:number])

    def to_dict(self) -> dict[str, Any]:
        return {"chain_id": self.chain_id,
                "validators": [{"public_key": v.public_key.hex(), "power": v.power} for v in self.validators],
                "params": asdict(self.params),
                "recoveries": [asdict(r) for r in self.recoveries],
                # Named only when listed, so a genesis in the open mode keeps its hash (Amendment 10).
                **({"checker_operators": [{"operator_id": o, "public_key": k} for o, k in self.checker_operators]}
                   if self.checker_operators else {}),
                # Named only when listed, as checker operators are.
                **({"validator_operators": [{"public_key": k, "operator_id": o, "operator_public_key": ok}
                                            for k, o, ok in self.validator_operators]}
                   if self.validator_operators else {}),
                # Named only on a drand network, so a stand-in genesis keeps its form (ADR 0009 §3 item 9).
                **({"beacon": {"source": "drand", **self.beacon.to_dict()}} if self.beacon is not None else {}),
                **({"validator_criteria": self.validator_criteria} if self.validator_criteria is not None else {}),
                **({"governance": self.governance.to_dict()} if self.governance is not None else {}),
                **({"branch": self.branch.to_dict()} if self.branch is not None else {}),
                **({"founding": self.founding.to_dict()} if self.founding is not None else {}),
                **({"public": True} if self.public else {})}


def genesis_hash(genesis: Genesis) -> str:
    """The hash of a genesis or restart configuration: canonical JSON (sorted keys, no
    whitespace). A recovery vote signs it, so every signer agrees on one restart. Signatures of the genesis
    are left out: a signer can make another one that is right too, and it is still the same genesis."""
    said = genesis.to_dict()
    for signed in ("branch", "founding"):
        if signed in said:
            del said[signed]["signatures"]
    return _hash_of(said)


def _hash_of(value: dict[str, Any]) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(data.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Keys and sign bytes
# ---------------------------------------------------------------------------

def private_key(seed: bytes) -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(hashlib.sha256(seed).digest())


def public_bytes(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def _uvarint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def vote_extension_sign_bytes(extension: bytes, height: int, round_: int, chain_id: str) -> bytes:
    """CometBFT's ``VoteExtensionSignBytes``: a ``CanonicalVoteExtension`` (extension = 1, bytes;
    height = 2, sfixed64; round = 3, sfixed64; chain_id = 4, string), protobuf-encoded with its
    zero fields left out, behind its length as a uvarint. It has no block id (§12.2 item 1).
    Test vectors from a real node of the pinned version are the CometBFT step's (§10.8 item 6.9);
    the tests compare it with the spike's generated protobuf classes."""
    body = b""
    if extension:
        body += b"\x0a" + _uvarint(len(extension)) + extension
    if height:
        body += b"\x11" + struct.pack("<q", height)
    if round_:
        body += b"\x19" + struct.pack("<q", round_)
    if chain_id:
        cid = chain_id.encode("utf-8")
        body += b"\x22" + _uvarint(len(cid)) + cid
    return _uvarint(len(body)) + body


# ---------------------------------------------------------------------------
# Extensions
# ---------------------------------------------------------------------------

def role_key(grant_id: str) -> bytes:
    """A role's key in the reports: the hash of its grant id (§10.6.3 item 2)."""
    return hashlib.sha256(grant_id.encode("utf-8")).digest()


def beacon_round_key(round_: int) -> bytes:
    """A named drand round's key in the reports (ADR 0009 §3 item 5): forced like a role's operation."""
    return hashlib.sha256(f"beacon-round:{round_}".encode()).digest()


def answer_role_key(grant_id: str) -> bytes:
    """An answer-pending role's key (§11.5 Revision 5): distinct from the key the role had while it
    was open. Reports made while it was open name its checkpoints; under one key they would force
    a checkpoint of the closed role once the role turned answer-pending."""
    return hashlib.sha256(f"answer:{grant_id}".encode()).digest()


def hash_bytes(value: str) -> bytes:
    """A ``sha256:<hex>`` hash (an op_id, a block hash) as its 32 bytes."""
    if not isinstance(value, str) or not value.startswith("sha256:") or len(value) != 7 + 2 * HASH_BYTES:
        raise ValueError(f"not a sha256 hash: {value!r}")
    return bytes.fromhex(value[7:])


def hash_text(raw: bytes) -> str:
    return "sha256:" + raw.hex()


def encode_extension(block_hash: str, entries: list[tuple[bytes, str]]) -> bytes:
    """The extension for a precommit on ``block_hash``: ``entries`` are (role key, op_id), already
    one per role and in the order of §10.6.3 item 2."""
    return hash_bytes(block_hash) + b"".join(key + hash_bytes(op_id) for key, op_id in entries)


def decode_extension(extension: bytes, params: ConsensusParams) -> tuple[str, list[tuple[bytes, str]]]:
    """The block hash an extension names and its entries. Raises ``ReportsError`` if it is not well
    formed: too short or too long, a partial entry, or a role named twice."""
    if not isinstance(extension, bytes) or len(extension) < HASH_BYTES:
        raise ReportsError("an extension starts with the 32-byte hash of its block")
    if len(extension) > params.max_extension_bytes:
        raise ReportsError(f"an extension holds at most G_max = {params.g_max} entries")
    if (len(extension) - HASH_BYTES) % ENTRY_BYTES:
        raise ReportsError("an extension's entries are 64 bytes each")
    entries, seen = [], set()
    for i in range(HASH_BYTES, len(extension), ENTRY_BYTES):
        key, op = extension[i:i + HASH_BYTES], extension[i + HASH_BYTES:i + ENTRY_BYTES]
        if key in seen:
            raise ReportsError("an extension names a role twice")
        seen.add(key)
        entries.append((key, hash_text(op)))
    return hash_text(extension[:HASH_BYTES]), entries


def sign_extension(key: Ed25519PrivateKey, extension: bytes, height: int, round_: int, chain_id: str) -> bytes:
    return key.sign(vote_extension_sign_bytes(extension, height, round_, chain_id))


def make_vote(key: Ed25519PrivateKey, extension: bytes, height: int, round_: int, chain_id: str) -> dict[str, str]:
    """A vote as the proposer carries it in ``inclusionReports``."""
    return {"validator": Validator(public_bytes(key), 1).address,
            "extension": base64.b64encode(extension).decode("ascii"),
            "signature": base64.b64encode(sign_extension(key, extension, height, round_, chain_id)).decode("ascii")}


def _b64(value: Any, what: str) -> bytes:
    if not isinstance(value, str):
        raise ReportsError(f"a vote's {what} is base64 text")
    try:
        raw = base64.b64decode(value.encode("ascii"), validate=True)
    except (binascii.Error, UnicodeEncodeError) as e:
        raise ReportsError(f"a vote's {what} is not base64") from e
    if base64.b64encode(raw).decode("ascii") != value:  # one spelling of the bytes (ADR 0007 §39)
        raise ReportsError(f"a vote's {what} is not canonical base64")
    return raw


@dataclass(frozen=True)
class VerifiedVote:
    validator: Validator
    entries: tuple[tuple[bytes, str], ...]


def verify_reports(genesis: Genesis, payload: Any, *, height: int, commit_round: int,
                   block_hash: str, validators: ValidatorSet | None = None) -> list[VerifiedVote]:
    """§10.6.6 items 4 and 5 on an ``inclusionReports`` payload made at block ``height + 1``.

    ``height`` is h, ``commit_round`` the round of h's commit as the engine gives it, and
    ``block_hash`` the hash of block h. Every vote must pass, or the reports are refused: its
    round is the commit round (4.1); its extension names block h (4.2, Amendment 3); its
    validator is in the set, once (4.3); its extension signature verifies over the sign bytes
    for h, the commit round and the chain id (4.5); its extension is well formed (4.6). The votes
    must then carry more than two thirds of the voting power (5). ``validators``: the set at
    ``height``, which signed its votes (Amendment 17); by default, the genesis's."""
    vset = validators or ValidatorSet(genesis.validators)
    if not isinstance(payload, dict) or set(payload) != {"height", "round", "votes"}:
        raise ReportsError("inclusion reports have exactly the fields height, round and votes")
    # Exactly int: a bool is an int in Python, and 1.0 == 1 (canonical JSON refuses floats in a
    # block, but this function is also given the proposer's own payload).
    if type(payload["height"]) is not int or payload["height"] != height:
        raise ReportsError(f"inclusion reports for height {payload['height']!r}, not {height}")
    if type(payload["round"]) is not int or payload["round"] != commit_round:
        raise ReportsError(f"inclusion reports from round {payload['round']!r}, not the commit round {commit_round}")
    votes = payload["votes"]
    if not isinstance(votes, list):
        raise ReportsError("the votes are a list")
    verified, seen = [], set()
    for vote in votes:
        if not isinstance(vote, dict) or set(vote) != {"validator", "extension", "signature"}:
            raise ReportsError("a vote has exactly the fields validator, extension and signature")
        validator = vset.validator(vote["validator"]) if isinstance(vote["validator"], str) else None
        if validator is None:
            raise ReportsError(f"vote from {vote['validator']!r}, not in the validator set at {height}")
        if validator.address in seen:
            raise ReportsError(f"two votes from {validator.address}")
        seen.add(validator.address)
        extension, signature = _b64(vote["extension"], "extension"), _b64(vote["signature"], "signature")
        named, entries = decode_extension(extension, genesis.params)
        if named != block_hash:
            raise ReportsError(f"the extension of {validator.address} names block {named}, not {block_hash}")
        try:
            Ed25519PublicKey.from_public_bytes(validator.public_key).verify(
                signature, vote_extension_sign_bytes(extension, height, commit_round, genesis.chain_id))
        except (InvalidSignature, ValueError) as e:
            raise ReportsError(f"the extension signature of {validator.address} does not verify") from e
        verified.append(VerifiedVote(validator, tuple(entries)))
    power = sum(v.validator.power for v in verified)
    if 3 * power <= 2 * vset.total_power:
        raise ReportsError(f"the votes carry {power} of {vset.total_power} voting power: not more than two thirds")
    return verified


def candidates(votes: list[VerifiedVote], total_power: int) -> dict[bytes, str]:
    """For each role, the lowest operation id that votes with more than a third of the voting
    power report under its key (§10.6.3 item 3, Revision 4)."""
    power: dict[tuple[bytes, str], int] = {}
    for vote in votes:
        for entry in vote.entries:
            power[entry] = power.get(entry, 0) + vote.validator.power
    chosen: dict[bytes, str] = {}
    for (key, op_id), p in power.items():
        if 3 * p > total_power and (key not in chosen or op_id < chosen[key]):
            chosen[key] = op_id
    return chosen


# ---------------------------------------------------------------------------
# Recovery (Amendment 5)
# ---------------------------------------------------------------------------

# CometBFT signs ``uvarint(len(body)) || body`` (votes, proposals, vote extensions). A first byte
# 0 says the body is empty, so the whole of those sign bytes is the single byte 0; these are
# longer, and so never equal sign bytes CometBFT makes or accepts (§16.2 item 3).
RECOVERY_DOMAIN = b"\x00DGI recovery vote v1\x00"
CERTIFICATE_FIELDS = {"recovery", "height", "block_hash", "app_hash", "config_hash", "votes"}


def recovery_sign_bytes(*, chain_id: str, recovery: int, height: int, block_hash: str, app_hash: str,
                        config_hash: str, extension: bytes) -> bytes:
    """What a recovery vote signs (§16.2 item 3): the domain, the chain id, the recovery's number,
    the height H, the hashes of block H, its app hash and the restart configuration, and the
    extension."""
    cid = chain_id.encode("utf-8")
    return (RECOVERY_DOMAIN + _uvarint(len(cid)) + cid + struct.pack(">QQ", recovery, height)
            + hash_bytes(block_hash) + hash_bytes(app_hash) + hash_bytes(config_hash)
            + _uvarint(len(extension)) + extension)


def make_recovery_vote(key: Ed25519PrivateKey, genesis: Genesis, extension: bytes) -> dict[str, str]:
    """A validator's recovery vote for the restart configuration ``genesis``."""
    rec = genesis.recovery
    if rec is None:
        raise GenesisError("a recovery vote is for a restart configuration")
    sign = recovery_sign_bytes(chain_id=genesis.chain_id, recovery=rec.number, height=rec.height,
                               block_hash=rec.block_hash, app_hash=rec.app_hash, config_hash=genesis_hash(genesis),
                               extension=extension)
    return {"validator": Validator(public_bytes(key), 1).address,
            "extension": base64.b64encode(extension).decode("ascii"),
            "signature": base64.b64encode(key.sign(sign)).decode("ascii")}


def certificate(genesis: Genesis, votes: list[dict[str, str]]) -> dict[str, Any]:
    """The certificate payload for ``genesis`` (a restart configuration) and its votes."""
    rec = genesis.recovery
    if rec is None:
        raise GenesisError("a certificate is for a restart configuration")
    return {"recovery": rec.number, "height": rec.height, "block_hash": rec.block_hash, "app_hash": rec.app_hash,
            "config_hash": genesis_hash(genesis), "votes": votes}


def is_certificate(payload: Any) -> bool:
    return isinstance(payload, dict) and "recovery" in payload


def verify_certificate(genesis: Genesis, payload: Any, *, block_hash: str | None = None,
                       app_hash: str | None = None, validators: ValidatorSet | None = None) -> list[VerifiedVote]:
    """§16.2 items 2 to 5 on a recovery certificate, under the restart configuration ``genesis``.

    The certificate must name the configuration's recovery number, height H, block H and app
    hash, and the configuration itself by its hash; a validator also passes its own committed
    ``block_hash`` and ``app_hash`` at H, which must be the same. Every vote must pass, as in
    §10.6.6: its validator is in the set, once; its extension is well formed and names block H;
    its signature verifies over :func:`recovery_sign_bytes`. The votes must carry more than two
    thirds of the voting power. ``validators``: the set at the stop point H (Amendment 17, §34.3
    item 7); by default, the genesis's."""
    vset = validators or ValidatorSet(genesis.validators)
    rec = genesis.recovery
    if rec is None:
        raise ReportsError("a recovery certificate is valid only under a restart configuration")
    if not isinstance(payload, dict) or set(payload) != CERTIFICATE_FIELDS:
        raise ReportsError("a recovery certificate has exactly the fields " + ", ".join(sorted(CERTIFICATE_FIELDS)))
    config = genesis_hash(genesis)
    for name, want in (("recovery", rec.number), ("height", rec.height)):
        if type(payload[name]) is not int or payload[name] != want:
            raise ReportsError(f"a certificate for {name} {payload[name]!r}, not {want}")
    for name, want in (("block_hash", rec.block_hash), ("app_hash", rec.app_hash), ("config_hash", config)):
        if payload[name] != want:
            raise ReportsError(f"a certificate naming {name} {payload[name]!r}, not {want}")
    for name, have, want in (("block", block_hash, rec.block_hash), ("app hash", app_hash, rec.app_hash)):
        if have is not None and have != want:
            raise ReportsError(f"the restart names {name} {want} at height {rec.height}, but this validator "
                               f"committed {have}")
    votes = payload["votes"]
    if not isinstance(votes, list):
        raise ReportsError("the votes are a list")
    verified, seen = [], set()
    for vote in votes:
        if not isinstance(vote, dict) or set(vote) != {"validator", "extension", "signature"}:
            raise ReportsError("a vote has exactly the fields validator, extension and signature")
        validator = vset.validator(vote["validator"]) if isinstance(vote["validator"], str) else None
        if validator is None:
            raise ReportsError(f"recovery vote from {vote['validator']!r}, not in the validator set")
        if validator.address in seen:
            raise ReportsError(f"two recovery votes from {validator.address}")
        seen.add(validator.address)
        extension, signature = _b64(vote["extension"], "extension"), _b64(vote["signature"], "signature")
        named, entries = decode_extension(extension, genesis.params)
        if named != rec.block_hash:
            raise ReportsError(f"the extension of {validator.address} names block {named}, not {rec.block_hash}")
        sign = recovery_sign_bytes(chain_id=genesis.chain_id, recovery=rec.number, height=rec.height,
                                   block_hash=rec.block_hash, app_hash=rec.app_hash, config_hash=config,
                                   extension=extension)
        try:
            Ed25519PublicKey.from_public_bytes(validator.public_key).verify(signature, sign)
        except (InvalidSignature, ValueError) as e:
            raise ReportsError(f"the recovery vote of {validator.address} does not verify") from e
        verified.append(VerifiedVote(validator, tuple(entries)))
    power = sum(v.validator.power for v in verified)
    if 3 * power <= 2 * vset.total_power:
        raise ReportsError(f"the recovery votes carry {power} of {vset.total_power} voting power: not more than "
                           "two thirds")
    return verified


def verify_extended_commit(genesis: Genesis, commit: Any, *, height: int, block_hash: str,
                           validators: ValidatorSet | None = None) -> list[VerifiedVote]:
    """An extended commit of block ``height`` that someone produces when a recovery is called for
    (§16.2 item 7, step 0, Revision 1). It is checked as §10.6.6 checks reports, in the round it
    names: every vote names block ``height``, is from a validator in the set, once, and verifies,
    and the votes carry more than two thirds of the power. Only a commit that passes stops a
    recovery: one said to exist does not."""
    if not isinstance(commit, dict):
        raise ReportsError("an extended commit has exactly the fields height, round and votes")
    return verify_reports(genesis, commit, height=height, commit_round=commit.get("round"), block_hash=block_hash,
                          validators=validators)


def recovery_equivocations(first: tuple[Genesis, dict[str, Any]], second: tuple[Genesis, dict[str, Any]]) -> list[str]:
    """The validators that signed two different recovery votes for the same chain and recovery
    number: public evidence (§16.2 item 4). Each argument is a restart configuration and a
    certificate that passes :func:`verify_certificate` under it."""
    (g1, c1), (g2, c2) = first, second
    verify_certificate(g1, c1)
    verify_certificate(g2, c2)
    if g1.chain_id != g2.chain_id or c1["recovery"] != c2["recovery"]:
        return []
    signed = {v["validator"]: (c1["config_hash"], v["extension"]) for v in c1["votes"]}
    return sorted(v["validator"] for v in c2["votes"]
                  if v["validator"] in signed and signed[v["validator"]] != (c2["config_hash"], v["extension"]))


__all__ = [
    "E_MAX",
    "G_MAX",
    "MAX_BLOCK_BYTES",
    "MAX_DEADLINE_OPERATION_BYTES",
    "Ancestor",
    "Branch",
    "ConsensusParams",
    "Genesis",
    "GenesisError",
    "Recovery",
    "ReportsError",
    "Validator",
    "ValidatorSet",
    "VerifiedVote",
    "candidates",
    "certificate",
    "check_params",
    "check_validator_operators",
    "consensus_key_text",
    "decode_extension",
    "encode_extension",
    "genesis_hash",
    "genesis_validators",
    "hash_bytes",
    "is_certificate",
    "make_recovery_vote",
    "make_vote",
    "private_key",
    "public_bytes",
    "recovery_equivocations",
    "recovery_sign_bytes",
    "reports_bound",
    "role_key",
    "sign_extension",
    "verify_certificate",
    "verify_extended_commit",
    "verify_reports",
    "vote_extension_sign_bytes",
]

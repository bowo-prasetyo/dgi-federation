"""Starting a branch: its record, the signatures, and the check of both (ADR 0017 §3.3).

Each of these works from the reader's own copy of the ancestor's ledger, a node's ``application.sqlite``. :func:`read_copy`
replays it, so nothing here takes anybody's word for what the ancestor's state was. What a node of the branch then does when it
starts is in :mod:`dgi.branch` and :class:`dgi.orderer.Application`.
"""

from __future__ import annotations

import base64
import json
import time
from collections import Counter
from dataclasses import asdict, dataclass, fields, replace
from typing import Any

from . import environment, versions
from .beacon import DrandChain
from .branch import first_machine
from .consensus import (
    SIGN_BRANCH,
    Ancestor,
    Branch,
    ConsensusParams,
    Genesis,
    GenesisError,
    Governance,
    Validator,
    check_identity,
    hash_bytes,
    own_name,
    signed_record,
    signers,
)
from .keys import KeyPair, verify
from .nodes import BY_VALIDATORS, in_force
from .orderer import Application, BlockStore, StateHasher, ancestor_state
from .snapshot import Snapshot, encode_metadata
from .state import GENESIS_HASH, RegistryState
from .treasury import coins_of


class BranchError(ValueError):
    """This branch can't be planned or signed."""


@dataclass(frozen=True)
class Copy:
    """What one's own copy of a ledger says about it at a height, and at its end."""

    genesis: Genesis
    ancestor: Ancestor
    snapshot: Snapshot
    params: ConsensusParams  # in force at that height
    version: int
    top: RegistryState  # the state at the copy's end

    @property
    def state(self) -> RegistryState:
        return ancestor_state(self.snapshot, self.ancestor)


def read_copy(genesis: Genesis, store: BlockStore, height: int) -> Copy:
    """Replay a copy of a ledger, every block of it checked, and take its state after ``height``: a block that the next one
    in the copy confirms, since only that one's header holds the hash of the state (ADR 0017 §3.2 item 7)."""
    if height <= genesis.start:
        raise BranchError(f"{genesis.chain_id} has no block {height}: its first is {genesis.start + 1}")
    app = Application(genesis.chain_id, store, None, genesis=genesis)
    found: dict[str, Any] = {}

    def after(h: int) -> None:
        if h != height:
            return
        taken = app.take_snapshot()
        if taken is None:
            raise BranchError(f"the state after block {height} doesn't fit into a snapshot (ADR 0007 §35)")
        found.update(snapshot=Snapshot(encode_metadata(taken[0]), tuple(taken[1])), app_hash=app.info()[1],
                     block_hash=app.last_block_hash, params=app.machine.params, version=app.machine.version)

    app.load(after)
    top = app.info()[0]
    if not found:
        raise BranchError(f"this copy of {genesis.chain_id} holds the states from height {store.base_height or genesis.start} to "
                          f"{top}, not the one after block {height}")
    if top == height:
        raise BranchError(f"block {height} is the last in this copy, so no block confirms the state after it yet: the latest "
                          f"to branch from is {height - 1} (ADR 0017 §3.2 item 7)")
    ancestor = Ancestor(genesis.chain_id, app.chain_genesis_hash, height, found["block_hash"], found["app_hash"])
    return Copy(genesis, ancestor, found["snapshot"], found["params"], found["version"], app.machine.state)


def first_state(genesis: Genesis, copy: Copy) -> str:
    """The app hash of the branch's first state, computed from one's own copy."""
    return StateHasher().app_hash(first_machine(genesis, copy.state), copy.ancestor.block_hash)


# -- the plan -----------------------------------------------------------------------------------------------------------

NEEDED = {"name", "document_hash", "validators", "governance"}
OPTIONAL = {"params", "validator_criteria", "checker_operators", "beacon", "lifted", "genesis_time"}


def plan(copy: Copy, choices: dict[str, Any]) -> Genesis:
    """The genesis of a branch, not signed yet, with what the group has chosen. A parameter that ``choices`` doesn't name, and
    the beacon, are as in the ancestor at that height. The version of the rules is too, with this release and environment."""
    if missing := sorted(NEEDED - set(choices)):
        raise BranchError(f"the choices don't say {', '.join(missing)}")
    if unknown := sorted(set(choices) - NEEDED - OPTIONAL):
        raise BranchError(f"unknown choices: {', '.join(unknown)}")
    params = choices.get("params", {})
    if unknown := sorted(set(params) - {f.name for f in fields(ConsensusParams)}):
        raise BranchError(f"unknown parameters: {', '.join(unknown)}")
    beacon = copy.genesis.beacon
    if "beacon" in choices:
        beacon = None if choices["beacon"] is None else \
            DrandChain.from_dict({k: v for k, v in choices["beacon"].items() if k != "source"})
    named = choices["validators"]
    try:
        validators = tuple(Validator(bytes.fromhex(v["public_key"]), v["power"]) for v in named)
        operators = tuple((v["public_key"], v["operator_id"], v["operator_public_key"]) for v in named)
        checkers = tuple((c["operator_id"], c["public_key"]) for c in choices.get("checker_operators", ()))
    except (KeyError, TypeError, ValueError) as e:
        raise BranchError(f"a validator is {{public_key (hex), power, operator_id, operator_public_key}}, and a checker operator "
                          f"{{operator_id, public_key}}: {e!r}") from None
    new = replace(copy.params, **params)
    if copy.params.coin:  # all coins go along, or none (ADR 0019 §3.5): the genesis says how many
        new = replace(new, **{**({"coin_supply": coins_of(copy.state)} if new.coin else dict.fromkeys(("coin_supply", "coin_new", "coin_role_price", "coin_fee"), 0) | {"coin_transfers": False}), **params})
    draft = Genesis(
        choices["name"], validators, new, checker_operators=checkers, validator_operators=operators,
        beacon=beacon, validator_criteria=choices.get("validator_criteria"), governance=Governance.from_dict(choices["governance"]),
        branch=Branch(copy.ancestor, choices["document_hash"],
                      {"number": copy.version, "source_hash": versions.RUNNING, "environment": environment.pinned()},
                      tuple(sorted(choices.get("lifted", ()))), GENESIS_HASH), origin=copy.snapshot)
    assert draft.branch is not None
    done = replace(draft, branch=replace(draft.branch, first_state=first_state(draft, copy)))
    return replace(done, chain_id=own_name(choices["name"], done))


def goes_along(genesis: Genesis, copy: Copy) -> dict[str, Any]:
    """How much goes along, and how much ends (ADR 0017 §3.3)."""
    old, new = copy.state, first_machine(genesis, copy.state).state
    first = old.height + 1
    held = Counter(f"{kind} by {'the validators' if who == BY_VALIDATORS else 'its operator'}" for rec in new.nodes.values()
                   for kind, book in (("suspended", rec.suspensions), ("contained", rec.containments))
                   for who, s in book.items() if in_force(s, first))
    return {"goes_along": {
                "operators": len(old.operators), "nodes": len(new.nodes), "requesters": len(new.requesters),
                "suppliers": len(new.suppliers), "checkers": len(new.checkers), "tasks_seen": len(new.task_first_registered),
                "nodes_with_records": len({n for table in new.records.values() for n in table}),
                "coins": coins_of(new), "accounts": len(new.accounts),
                "calibration_sets": len(new.calibration_sets), "nodes_held_back": dict(sorted(held.items()))},
            "takes_part_from_the_start": sorted(signers(genesis)),
            "ends": {"workflows_under_way": sum(wf.ended_at is None for wf in old.workflows.values()),
                     "treasury_grants": len(old.treasury_grants), "open_grants": len(old.open_grants), "calibration_sets_not_revealed": len(old.calibration_sets) - len(new.calibration_sets),
                     "validators": sum(v["status"] != "exited" for v in old.validators.values()), "members": len(old.governance_members),
                     "gateways": sum(g["stopped_at"] is None for g in old.gateways.values())}}


# -- signatures ------------------------------------------------------------------------------------------------------------

def differences(genesis: Genesis, copy: Copy) -> list[str]:
    """What this genesis says of its ancestor, and of its first state, that one's own copy doesn't."""
    branch = genesis.branch
    assert branch is not None
    said, seen = asdict(branch.ancestor), asdict(copy.ancestor)
    out = [f"the ancestor's {k} is {seen[k]} in this copy, not {said[k]}" for k in said if said[k] != seen[k]]
    if out:
        return out
    try:
        got = first_state(genesis, copy)
    except GenesisError as e:
        return [str(e)]
    return [] if got == branch.first_state else [f"the conversion gives the first state {got}, not {branch.first_state}"]


def sign(genesis: Genesis, copy: Copy, operator_id: str, key: KeyPair) -> Genesis:
    """The genesis with this operator's signature, once the operator's own copy has shown the same."""
    want = signers(genesis)
    if operator_id not in want:
        raise BranchError(f"the branch gives operator {operator_id} neither a validator nor a membership: it joins later, with "
                          "joinNetwork")
    if want[operator_id] != key.public:
        raise BranchError(f"this isn't the key of operator {operator_id} that the branch names")
    if found := differences(genesis, copy):
        raise BranchError("; ".join(found))
    return collect(genesis, {operator_id: key.sign(genesis.chain_id, SIGN_BRANCH, signed_record(genesis, operator_id))})


def collect(genesis: Genesis, signatures: dict[str, str]) -> Genesis:
    """The genesis with these signatures too, each checked."""
    branch, want = genesis.branch, signers(genesis)
    assert branch is not None
    for op, s in signatures.items():
        if op not in want or not verify(want[op], genesis.chain_id, SIGN_BRANCH, signed_record(genesis, op), s):
            raise BranchError(f"the signature of operator {op} isn't one of this branch")
    return replace(genesis, branch=replace(branch, signatures=tuple(sorted({**dict(branch.signatures), **signatures}.items()))))


# -- the check -------------------------------------------------------------------------------------------------------------

def since(copy: Copy) -> list[dict[str, Any]]:
    """What the ancestor did after H, as far as the copy goes, about somebody who goes along. The branch doesn't have it
    (ADR 0017 §3.2 item 14): each has to be said there again, or not."""
    then, now = copy.state, copy.top
    out: list[dict[str, Any]] = []

    def row(**what: Any) -> None:
        out.append(what)

    for node_id, before in then.nodes.items():
        rec = now.nodes[node_id]
        if rec.public_key != before.public_key:
            row(node_id=node_id, what="its key was changed", height=rec.key_history[-1][0])
        if rec.exited_at is not None and before.exited_at is None:
            row(node_id=node_id, what="it exited", height=rec.exited_at)
        for kind, old, new in (("suspension", before.suspensions, rec.suspensions), ("containment", before.containments, rec.containments)):
            for who in sorted({*old, *new}):
                by = "the validators" if who == BY_VALIDATORS else "its operator"
                was, is_ = old.get(who), new.get(who)
                if is_ is not None and (was is None or (was["from"], was["until"]) != (is_["from"], is_["until"])):
                    row(node_id=node_id, what=f"a {kind} by {by} was made or changed", height=is_["from"], until=is_["until"])
                elif is_ is None:
                    row(node_id=node_id, what=f"the {kind} by {by} was lifted")
    for op in then.operators:
        if now.operators[op] != then.operators[op]:
            row(operator_id=op, what="its key was replaced", height=max(h for held in now.former_operator_keys.values() for o, h in held.items() if o == op))
        was, is_ = (s.operator_presence.get(op, {"number": 0, "away_since": None}) for s in (then, now))
        if is_["number"] != was["number"]:
            left = is_["away_since"] is not None
            row(operator_id=op, what="it left the network" if left else "it came back", **({"height": is_["away_since"]} if left else {}))
        a, b = (s.validator_affiliations.get(op, {"findings": 0, "version": 0}) for s in (then, now))
        if a["findings"] != b["findings"]:
            row(operator_id=op, what="the validators found something about who it belongs to, or depends on")
        elif a["version"] != b["version"]:
            row(operator_id=op, what="it declared who it belongs to, or depends on")
    return out


def check(genesis: Genesis, copy: Copy) -> dict[str, Any]:
    """A genesis of a branch against one's own copy of its ancestor. Its problems: what keeps a node from starting, or what
    the copy says otherwise."""
    branch = genesis.branch
    if branch is None:
        raise BranchError(f"{genesis.chain_id} is no branch")
    problems = differences(genesis, copy)
    alike = not problems
    try:
        check_identity(genesis)
    except GenesisError as e:
        problems.append(str(e))
    given = dict(branch.signatures)
    return {
        "network_id": genesis.chain_id, "branch_of": asdict(branch.ancestor), "document_hash": branch.document_hash,
        "constitution": genesis.governance.constitution if genesis.governance is not None else None,
        "version": branch.version, "runs_this_release": branch.version["source_hash"] == versions.RUNNING,
        "suspensions_lifted": list(branch.lifted), "problems": problems,
        "signed": [o for o in signers(genesis) if o in given], "not_signed": [o for o in signers(genesis) if o not in given],
        **(goes_along(genesis, copy) if alike else {}),
        "the_copy_ends_at": copy.top.height, "since_then_in_the_ancestor": since(copy) if alike else []}


# -- as CometBFT's genesis.json ------------------------------------------------------------------------------------------------

def cometbft_genesis(genesis: Genesis, ancestor: dict[str, Any], genesis_time: str | None = None) -> dict[str, Any]:
    """CometBFT's ``genesis.json`` of a branch. What concerns CometBFT alone is as in ``ancestor``, its ancestor's."""
    from .cometbft.net import CMT_BLOCK_OVERHEAD

    branch = genesis.branch
    assert branch is not None
    said = genesis.to_dict()
    consensus = json.loads(json.dumps(ancestor["consensus_params"]))
    consensus["block"]["max_bytes"] = str(genesis.params.max_block_bytes + CMT_BLOCK_OVERHEAD)
    consensus.setdefault("abci", {})["vote_extensions_enable_height"] = "1" if genesis.params.vote_extensions else "0"
    return {
        "genesis_time": genesis_time or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "chain_id": genesis.chain_id,
        "initial_height": str(genesis.start + 1), "consensus_params": consensus,
        "validators": [{"address": v.address, "pub_key": {"type": "tendermint/PubKeyEd25519", "value": base64.b64encode(v.public_key).decode()},
                        "power": str(v.power), "name": ""} for v in genesis.validators],
        "app_hash": hash_bytes(branch.first_state).hex().upper(),
        "app_state": {"dgi": {k: v for k, v in said.items() if k not in ("chain_id", "validators", "recoveries")}}}


def with_signatures(doc: dict[str, Any], genesis: Genesis) -> dict[str, Any]:
    assert genesis.branch is not None
    doc = json.loads(json.dumps(doc))
    doc["app_state"]["dgi"]["branch"]["signatures"] = genesis.branch.to_dict()["signatures"]
    return doc

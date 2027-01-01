"""What a branch takes along from its ancestor (ADR 0017 §3.2 items 10 to 13).

A branch goes on from the state of another network after block H, through one fixed conversion: names, keys and records go
along, whoever they belong to is away until it joins, and everything that was under way ends without blame.
:data:`STATE` and :data:`NODE` say it for every field of the state. A field that isn't there stops the conversion, and a test
fails first, so nothing new goes along, or is lost, without somebody deciding it.

Each node of the branch makes the conversion itself, and compares the result with the genesis. So what it does to a state
must stay as it is, like every other rule: a later release that changed it could not replay a branch from its start.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import fields
from typing import Any

from .consensus import Genesis, GenesisError, consensus_key_text, genesis_validators
from .nodes import BY_VALIDATORS, in_force
from .registry import StateMachine
from .rules.settlement import SettlementRules
from .snapshot import restore_state
from .state import NodeRecord, RegistryState, WorkflowState
from .statetree import canonical
from .treasury import add_to, coins_go_along, locked

GOES, ENDS = "goes along", "ends"


def _only(value: dict[str, Any], *known: str) -> dict[str, Any]:
    """``value``, if it has no other key: what isn't known here isn't taken along unseen."""
    if set(value) - set(known):
        raise GenesisError(f"the conversion doesn't know {sorted(set(value) - set(known))} (ADR 0017 §3.2 item 10)")
    return value


# -- work that is under way ends, and counts neither as done nor as missed (item 12) -----------------------------------

def _under_way(old: RegistryState) -> list[WorkflowState]:
    return [wf for wf in old.workflows.values() if wf.ended_at is None]


def _records(old: RegistryState) -> dict[str, Any]:
    """A role was counted when it was given out. One whose holder still owed something is taken back."""
    out = {kind: dict(table) for kind, table in old.records.items()}
    for wf in _under_way(old):
        owing = [g["subject"]["node_id"] for gid, g in wf.grants.items() if wf.grant_status[gid] == "active"]
        owing += [wf.holder(role)["node_id"] for role in SettlementRules._pending_answers(wf)]
        for node_id in owing:
            out["liveness"][node_id] = {**out["liveness"][node_id], "assigned": out["liveness"][node_id]["assigned"] - 1}
    return out


def _reveal_records(old: RegistryState) -> dict[str, Any]:
    """A reveal counts from its deadline on: one still owed then is taken back, and one made before it counts now. The gate's
    probation waits for one workflow, which ends here, so it ends too (ADR 0007 §44)."""
    out = {op: {k: v for k, v in _only(rec, "due", "missed", "probation").items() if k != "probation"}
           for op, rec in old.reveal_records.items()}
    for wf in _under_way(old):
        cr = wf.checks
        if cr is not None and cr["reveal_deadline"] is not None and cr["reveal_deadline"] <= old.height \
                and cr["revealed"] is None and not cr["missed_reveal"]:
            out[old.requester_operators[wf.body["requester_id"]]]["due"] -= 1
    for entries in old.schedule.values():
        for kind, wid, *extra in entries:
            wf = old.workflows.get(wid) if kind == "reveal" else None
            if kind == "reveal" and (wf is None or wf.checks["revealed"] is not None):  # one that has retired was revealed
                out.setdefault(extra[0], {"due": 0, "missed": 0})["due"] += 1
    return out


def _claim_records(old: RegistryState) -> dict[str, Any]:
    """A claim was counted when it was made. One not settled yet is taken back; the probation ends, as above."""
    out = {op: {k: v for k, v in _only(rec, "made", "bad", "probation").items() if k != "probation"}
           for op, rec in old.claim_records.items()}
    for wf in _under_way(old):
        if wf.claim is not None and wf.claim["outcome"] is None:
            out[wf.claim["operator_id"]]["made"] -= 1
    return out


# -- the rest that isn't simply taken along --------------------------------------------------------------------------------

def _suspensions(held: dict[str, dict[str, Any]], first: int) -> dict[str, dict[str, Any]]:
    """Those that hold in the first block. ``earlier`` ones excuse a node in work that is under way: there is none."""
    return {who: {k: v for k, v in _only(s, "reason_hash", "from", "until", "earlier").items() if k != "earlier"}
            for who, s in held.items() if in_force(s, first)}


def _containments(held: dict[str, dict[str, Any]], first: int) -> dict[str, dict[str, Any]]:
    """As suspensions. ``stopped`` says when they stopped work under way."""
    known = ("from", "until", "roles", "open_work", "incident_id", "reason_code", "reason_hash", "stopped", "earlier")
    return {who: {**{k: v for k, v in _only(c, *known).items() if k != "earlier"}, **({"stopped": {}} if "stopped" in c else {})}
            for who, c in held.items() if in_force(c, first)}


# Every field of a node's record: it goes along, or what becomes of it, given it and the branch's first height.
NODE: dict[str, str | Callable[[Any, int], Any]] = {
    **{name: GOES for name in (
        "node_id", "operator_id", "public_key", "status", "model", "model_provenance_id", "runtime", "runtime_provenance_id",
        "infrastructure", "provenance_version", "provenance_history", "capabilities", "key_history", "operator_version",
        "validators_version", "exited_at")},
    "suspensions": _suspensions, "containments": _containments}


def _nodes(old: RegistryState) -> dict[str, NodeRecord]:
    out = {}
    for node_id, rec in old.nodes.items():
        kept = {}
        for f in fields(NodeRecord):
            how, value = NODE[f.name], getattr(rec, f.name)
            kept[f.name] = value if how == GOES else how(value, old.height + 1)  # type: ignore[operator]
        out[node_id] = NodeRecord(**kept)
    return out


def _calibration_sets(old: RegistryState) -> dict[str, dict[str, Any]]:
    """Those revealed, or missed: that they were, not the workflows they were about, nor the answers to score those on."""
    known = ("supplier_id", "commitment", "count", "commit_height", "revealed", "reveal_deadline", "missed", "sealed_tasks")
    out = {}
    for sid, c in old.calibration_sets.items():
        revealed = _only(c, *known)["revealed"]
        if revealed is None and not c["missed"]:
            continue
        out[sid] = {**{k: v for k, v in c.items() if k != "sealed_tasks"}, "revealed":
                    None if revealed is None else {"height": _only(revealed, "height", "workflows")["height"], "workflows": []}}
    return out


def _affiliations(old: RegistryState) -> dict[str, dict[str, Any]]:
    """``p2p_id`` names a node of the ancestor, and not of the branch."""
    known = ("group", "version", "dependencies", "p2p_id", "findings", "evidence_hash", "found")
    return {op: {**_only(a, *known), "p2p_id": ""} for op, a in old.validator_affiliations.items()}


def _presence(old: RegistryState) -> dict[str, dict[str, Any]]:
    """Everybody is away. Whoever was away already has been for as long as before (item 11)."""
    out = {}
    for op in old.operators:
        p = old.operator_presence.get(op, {"number": 0, "away_since": None})
        out[op] = p if _only(p, "number", "away_since")["away_since"] is not None \
            else {"number": p["number"] + 1, "away_since": old.height}
    return out


def _accounts(old: RegistryState) -> dict[str, int]:
    """What was locked for work goes back to who paid: the work ends here (ADR 0019 §3.5)."""
    out = dict(old.accounts.items())
    for x in old.coins_locked.values():
        add_to(out, x["operator_id"], locked(_only(x, "operator_id", "price", "roles", "settled")))
    return out


def _treasury(old: RegistryState) -> dict[str, dict[str, int]]:
    """What is in it, and the fees that nobody has a share in yet. The branch counts its periods, and what is new, from its own start (ADR 0019 §3.5)."""
    known = ("balance", "new", "period", "from", "ends", "start", "granted", "fees")
    return {k: {"balance": _only(t, *known)["balance"], "new": 0, "period": 0, "ends": old.height, "fees": t["fees"]} for k, t in old.treasury.items()}


def _validator_keys(old: RegistryState) -> dict[str, None]:
    """A key that is a validator's, or was to become one, in any network before this one (item 13)."""
    return dict.fromkeys([*old.ancestor_validator_keys, *old.validators, *old.validator_applying])


# Every field of the state: it goes along, it ends (and starts empty), or what becomes of it.
STATE: dict[str, str | Callable[[RegistryState], Any]] = {
    **{name: GOES for name in (
        # Heights, the chain of entries and the counters go on, so nothing that names one means something else.
        "height", "head_hash", "authorization_epoch", "issuer_sequence", "signer_sequences",
        "operators", "former_operator_keys", "node_keys", "requesters", "requester_operators", "suppliers", "supplier_operators", "checkers",
        "withdrawals_by_operator", "missed_syntheses", "task_first_registered",
        # Those of whoever holds no place in the branch end as it begins (ADR 0020 §3.2).
        "vouches", "vouchers")},
    "nodes": _nodes, "records": _records, "reveal_records": _reveal_records, "claim_records": _claim_records,
    "calibration_sets": _calibration_sets, "validator_affiliations": _affiliations, "operator_presence": _presence,
    "ancestor_validator_keys": _validator_keys, "treasury": _treasury, "accounts": _accounts,
    **{name: ENDS for name in (
        # Work, and what was to happen to it.
        "workflows", "checkpoints", "checkpoints_by_workflow", "workflows_by_task", "open_grants", "unclosed", "answer_pending",
        "schedule", "settlement_queue", "settlement_head", "settlement_tail", "retire_queue", "retire_head", "retire_tail",
        "calibration_open",
        # Beacon rounds: a branch has its own.
        "beacons", "beacon_head", "beacon_next", "beacon_pruned_height", "beacon_seed", "beacon_uses", "beacon_unchecked",
        "beacon_wanted", "beacon_relayable", "drand_rounds",
        # Who runs the network, and by which rules: its genesis says it.
        "validators", "validator_proposals", "validator_applications", "validator_applying", "validator_supported",
        "validator_applicants", "validator_challenges", "validator_on_trial", "validator_seats", "validator_served",
        "validator_seat_power", "validator_draws", "validator_draw",
        "governance_members", "member_applications", "member_supported", "member_applicants", "member_removals",
        "rules_in_force", "rule_changes", "rule_proposers", "rule_changes_objected",
        "offices", "office_candidacies", "office_supported", "office_candidates", "office_served", "office_draw", "office_statements",
        "office_period", "treasury_grants", "treasury_proposers", "treasury_grants_objected", "coins_locked", "work_undrawn",
        "blocks_signed", "coins_sent", "operators_served", "operators_seen", "guest_work",
        "gateways", "gateway_keys", "gateway_policies", "gateway_policy_grants")}}


def copied(state: RegistryState) -> RegistryState:
    """A state with the same content, which shares nothing with the first."""
    return restore_state([(p, k, json.loads(canonical(v))) for p, k, v in state.leaves()], json.loads(canonical(state.scalars())))


def convert(state: RegistryState, lifted: tuple[str, ...] = ()) -> RegistryState:
    """What goes along of an ancestor's state, before anything that the branch's own genesis adds. ``lifted``: the nodes
    whose suspension by the validators ends here. ``state`` stays as it is."""
    old, new = copied(state), RegistryState()
    for node_id in lifted:
        held = old.nodes[node_id].suspensions.get(BY_VALIDATORS) if node_id in old.nodes else None
        if held is None or not in_force(held, old.height + 1):
            raise GenesisError(f"node {node_id} isn't suspended by the validators after height {old.height}: there is nothing "
                               "to lift (ADR 0017 §3.2 item 12)")
        del old.nodes[node_id].suspensions[BY_VALIDATORS]
    for f in fields(RegistryState):
        how = STATE[f.name]
        if how == GOES:
            setattr(new, f.name, getattr(old, f.name))
        elif how != ENDS:
            setattr(new, f.name, how(old))  # type: ignore[operator]
    return new


def _check_people(genesis: Genesis, state: RegistryState) -> None:
    """Those whom the genesis names, against who goes along: a name keeps its key, and a key its use."""
    named = [(o, k) for _, _, o, k in genesis_validators(genesis)]
    named += genesis.governance.members if genesis.governance is not None else ()
    named += genesis.checker_operators
    for op, key in named:
        if state.operators.get(op, key) != key:
            raise GenesisError(f"operator {op} has another key in the network that this is a branch of (ADR 0017 §3.2 item 11)")
        if key in state.node_keys or key in state.ancestor_validator_keys or key in state.former_operator_keys:
            raise GenesisError(f"operator {op}'s key has been a node's or a validator's, or was replaced")
    taken = {*state.operators.values(), *state.requesters.values(), *state.suppliers.values(), *state.node_keys, *state.former_operator_keys,
             *(c["public_key"] for c in state.checkers.values()), *(k for _, k in named)}
    for raw, *_ in genesis_validators(genesis):
        key = consensus_key_text(raw)
        if key in state.ancestor_validator_keys:
            raise GenesisError(f"{key} was a validator's key before: a validator of a branch needs a new one "
                               "(ADR 0017 §3.2 item 13)")
        if key in taken:
            raise GenesisError(f"{key} is used for something else: a validator's key is used for nothing else")
    if len({k for _, k in genesis.checker_operators}) != len(genesis.checker_operators):
        raise GenesisError("two checker operators have one key: they are one owner")
    checkers = dict(genesis.checker_operators)
    for rec in state.nodes.values():
        if rec.operator_id in checkers and rec.status != "Exited":
            raise GenesisError(f"operator {rec.operator_id} runs node {rec.node_id}: a checker operator runs none "
                               "(ADR 0007 Amendment 10 item 4)")


def machine_of(genesis: Genesis, state: RegistryState | None = None) -> StateMachine:
    """The state machine before the network's first block. ``state``: what goes along, for a branch."""
    return StateMachine(genesis.chain_id, genesis.params, genesis.checker_operators, genesis_validators(genesis),
                        genesis.beacon, genesis.validator_criteria, genesis.governance, genesis.branch, state, genesis.founding)


def first_machine(genesis: Genesis, ancestor: RegistryState) -> StateMachine:
    """A branch's state machine before its first block, from its ancestor's state after H."""
    assert genesis.branch is not None
    state = convert(ancestor, genesis.branch.lifted)
    _check_people(genesis, state)
    coins_go_along(genesis.params, state)
    machine = machine_of(genesis, state)
    machine.check_indexes()
    return machine

"""The validator set in the state (ADR 0007 Amendment 17, §34.5 checks 1 to 6 and 9).

The state machine is driven block by block, with four genesis validators of power 10, each on an
operator of its own. Every change takes effect two heights after the block that applies it.
"""

from __future__ import annotations

import hashlib
from dataclasses import replace

import pytest

from dgi.canonical import hash_value
from dgi.consensus import (
    ConsensusParams,
    Genesis,
    GenesisError,
    ReportsError,
    Validator,
    check_params,
    genesis_validators,
    verify_reports,
)
from dgi.keys import KeyPair
from dgi.provenance import ModelProvenance, NodeSpec, RuntimeProvenance
from dgi.registry import (
    CODE_APPLIED,
    BlockContext,
    Context,
    StateMachine,
    build_activation,
    build_registration,
)
from dgi.validators import (
    address_of,
    build_affiliation,
    build_affiliation_proposal,
    build_approval,
    build_exit,
    build_power_proposal,
    build_removal_proposal,
    build_rotation,
    build_validator_proposal,
    proposal_id,
    validator_report,
)

NET = "validators-test"


def key(name: str) -> KeyPair:
    return KeyPair.from_seed(hashlib.sha256(f"{NET}/{name}".encode()).digest())


def raw(k: KeyPair) -> bytes:
    from dgi.consensus import consensus_key_bytes

    return consensus_key_bytes(k.public)


class Chain:
    """A state machine with ``n`` genesis validators, validator i on operator ``op-i``."""

    def __init__(self, n: int = 4, power: int = 10, params: ConsensusParams | None = None) -> None:
        self.params = params or ConsensusParams()
        self.vkeys = [key(f"validator-{i}") for i in range(n)]
        self.okeys = [key(f"operator-{i}") for i in range(n)]
        self.genesis = Genesis(NET, tuple(Validator(raw(k), power) for k in self.vkeys), self.params,
                               validator_operators=tuple((raw(k).hex(), f"op-{i}", self.okeys[i].public)
                                                         for i, k in enumerate(self.vkeys)))
        self.m = StateMachine(NET, self.params, (), genesis_validators(self.genesis))
        self.nodes = 0

    @property
    def height(self) -> int:
        return self.m.state.height

    def block(self, *ops: tuple[str, dict], misbehaviour: tuple[str, ...] = (), signers=None) -> list:
        h = self.height + 1
        ctx = BlockContext(height=h, network_id=NET, block_hash=f"b{h}", last_commit_round=0,
                           misbehaviour=misbehaviour, signers=signers)
        self.m.begin_block(ctx)
        results = [self.m.apply(op, payload, Context(ctx, i)) for i, (op, payload) in enumerate(ops)]
        self.m.end_block()
        self.m.check_indexes()
        return results

    def ok(self, *ops: tuple[str, dict]) -> None:
        results = self.block(*ops)
        assert all(r.code == CODE_APPLIED for r in results), [r.log for r in results]

    def refused(self, op: str, payload: dict, match: str) -> None:
        r = self.m.check(op, payload, keep=False)
        assert not r.applied and match in r.log, r.log

    def power(self, k: KeyPair, height: int) -> int:
        found = self.m.validator_set(height).validator(address_of(k.public))
        return 0 if found is None else found.power

    def new_operator(self, name: str) -> KeyPair:
        """Register operator ``name`` by registering a node of it, as operators are registered."""
        op = key(f"operator-{name}")
        self.nodes += 1
        spec = NodeSpec(node_id=f"node-{self.nodes}", operator_id=name, role="hypothesis",
                        model=ModelProvenance("m", "fam", "mock"), runtime=RuntimeProvenance("rt", "1"))
        payload = build_registration(NET, spec, op, key(f"node-{self.nodes}"))
        self.ok(("registerNode", payload))
        return op

    def until(self) -> int:
        return self.height + 50

    def propose_admission(self, operator: str, okey: KeyPair, vkey: KeyPair, power: int = 10) -> str:
        payload = build_validator_proposal(NET, operator_id=operator, operator_key=okey, validator_key=vkey,
                                           power=power, valid_until=self.until())
        self.ok(("proposeValidator", payload))
        return proposal_id("proposeValidator", payload["body"])

    def approve(self, pid: str, *who: int) -> None:
        self.ok(*[("approveValidatorChange", build_approval(NET, proposal_id=pid, validator_key=self.vkeys[i]))
                  for i in who])


# -- check 1: the genesis ---------------------------------------------------------------------

def test_the_genesis_names_every_validator_once_and_each_operator_with_one_key():
    c = Chain()
    named = c.genesis.validator_operators
    with pytest.raises(GenesisError, match="every validator"):
        replace(c.genesis, validator_operators=named[:3])
    with pytest.raises(GenesisError, match="twice"):
        replace(c.genesis, validator_operators=named + named[:1])
    with pytest.raises(GenesisError, match="two keys"):
        replace(c.genesis, validator_operators=named[:3] + ((named[3][0], "op-0", key("other").public),))
    # Not naming any keeps the genesis's set fixed, as before (the in-process tests' genesis).
    assert replace(c.genesis, validator_operators=()).validator_operators == ()


def test_a_node_registration_with_another_key_for_a_validators_operator_is_refused():
    c = Chain()
    spec = NodeSpec(node_id="node-x", operator_id="op-0", role="hypothesis",
                    model=ModelProvenance("m", "fam", "mock"), runtime=RuntimeProvenance("rt", "1"))
    payload = build_registration(NET, spec, key("not-op-0"), key("node-x"))
    c.refused("registerNode", payload, "bound to a different key")
    good = build_registration(NET, spec, c.okeys[0], key("node-x"))
    c.ok(("registerNode", good))


# -- check 2: admission ---------------------------------------------------------------------------

def test_an_admission_needs_a_proof_of_possession_and_a_key_never_used_for_anything():
    c = Chain()
    op4 = c.new_operator("op-4")
    fresh = key("validator-4")
    forged = build_validator_proposal(NET, operator_id="op-4", operator_key=op4, validator_key=fresh, power=10,
                                      valid_until=c.until())
    forged["validator_signature"] = key("someone-else").sign(NET, "proposeValidator/proof-of-possession",
                                                             forged["body"])
    c.refused("proposeValidator", forged, "proof of possession")
    used = build_validator_proposal(NET, operator_id="op-4", operator_key=op4, validator_key=c.vkeys[0], power=10,
                                    valid_until=c.until())
    c.refused("proposeValidator", used, "used before")
    node_key = key(f"node-{c.nodes}")  # op-4's node
    as_node = build_validator_proposal(NET, operator_id="op-4", operator_key=op4, validator_key=node_key, power=10,
                                       valid_until=c.until())
    c.refused("proposeValidator", as_node, "must not be a node, operator")
    as_operator = build_validator_proposal(NET, operator_id="op-4", operator_key=op4, validator_key=op4, power=10,
                                           valid_until=c.until())
    c.refused("proposeValidator", as_operator, "must not be a node, operator")


def respelled(public: str) -> str:
    """Another text for the same key: the last character with an unused bit set. Python's decoder
    takes it for the same 32 bytes (ADR 0007 §39)."""
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    return public[:-1] + alphabet[alphabet.index(public[-1]) | 1]


def test_a_key_already_used_is_refused_under_another_spelling():
    """Each key check compares texts: before §39 a validator key, or a node's or an operator's key,
    respelled passed as never used, with a valid proof of possession by its holder."""
    c = Chain()
    op4 = c.new_operator("op-4")
    node_key = key(f"node-{c.nodes}")
    for holder in (c.vkeys[0], node_key, op4):
        payload = build_validator_proposal(NET, operator_id="op-4", operator_key=op4, validator_key=holder,
                                           power=10, valid_until=c.until())
        body = dict(payload["body"], validator_key=respelled(holder.public))
        assert body["validator_key"] != holder.public and raw(holder) == raw(holder)
        payload = {"body": body, "operator_signature": op4.sign(NET, "proposeValidator", body),
                   "validator_signature": holder.sign(NET, "proposeValidator/proof-of-possession", body)}
        c.refused("proposeValidator", payload, "a validator key is an Ed25519 public key")


def test_an_admission_approved_by_two_thirds_or_less_is_not_applied_and_expires():
    c = Chain()
    op4 = c.new_operator("op-4")
    payload = build_validator_proposal(NET, operator_id="op-4", operator_key=op4, validator_key=key("validator-4"),
                                       power=10, valid_until=c.height + 6)
    c.ok(("proposeValidator", payload))
    pid = proposal_id("proposeValidator", payload["body"])
    c.approve(pid, 0, 1)  # 20 of 40: not more than two thirds
    assert pid in c.m.state.validator_proposals and len(c.m.state.validators) == 4
    while c.height < payload["body"]["valid_until"]:
        c.ok()
    assert pid not in c.m.state.validator_proposals  # expired at valid_until
    c.refused("approveValidatorChange", build_approval(NET, proposal_id=pid, validator_key=c.vkeys[2]),
              "no open proposal")
    c.refused("proposeValidator", payload, "valid_until")  # and it cannot be made again


def test_an_admission_approved_by_more_than_two_thirds_takes_effect_two_heights_later():
    c = Chain()
    op4 = c.new_operator("op-4")
    v4 = key("validator-4")
    pid = c.propose_admission("op-4", op4, v4)
    c.approve(pid, 0, 1)
    c.refused("approveValidatorChange", build_approval(NET, proposal_id=pid, validator_key=c.vkeys[0]),
              "already approved")
    c.refused("approveValidatorChange", build_approval(NET, proposal_id=pid, validator_key=v4),
              "only an active validator")
    c.ok(("approveValidatorChange", build_approval(NET, proposal_id=pid, validator_key=c.vkeys[2])))
    h = c.height  # applied at the end of this block
    assert c.m.validator_updates == [(raw(v4), 10)]
    assert c.power(v4, h + 1) == 0 and c.power(v4, h + 2) == 10
    assert c.m.state.validators[v4.public]["operator_id"] == "op-4"


def test_an_affiliation_proposed_and_approved_by_more_than_two_thirds_puts_an_operator_in_a_group():
    c = Chain()
    body = {"operator_id": "op-0", "operator_key": c.okeys[0], "subject": "op-1", "group": "g", "version": 1,
            "evidence_hash": hash_value("report")}
    c.refused("proposeAffiliation", build_affiliation_proposal(NET, **{**body, "subject": "op-9"}, valid_until=c.until()),
              "not registered")
    payload = build_affiliation_proposal(NET, **body, valid_until=c.until())
    c.ok(("proposeAffiliation", payload))
    c.approve(proposal_id("proposeAffiliation", payload["body"]), 0, 1)
    assert "op-1" not in c.m.state.validator_affiliations
    c.approve(proposal_id("proposeAffiliation", payload["body"]), 2)
    assert c.m.state.validator_affiliations["op-1"]["group"] == "g"


def test_a_node_registered_and_activated_is_not_a_validator():
    c = Chain()
    op = c.new_operator("op-ai")
    c.ok(("activateNode", build_activation(NET, f"node-{c.nodes}", op)))
    assert len(c.m.state.validators) == 4 and not c.m.validator_updates


def test_a_key_proposed_as_a_validator_is_never_registered_as_another_kind_of_key():
    c = Chain()
    spec = NodeSpec(node_id="node-v", operator_id="op-0", role="hypothesis",
                    model=ModelProvenance("m", "fam", "mock"), runtime=RuntimeProvenance("rt", "1"))
    payload = build_registration(NET, spec, c.okeys[0], c.vkeys[1])
    c.refused("registerNode", payload, "is a validator key")


# -- check 3: the rules of §34.3 item 5 ----------------------------------------------------------------

def test_a_power_change_above_the_cap_is_refused():
    c = Chain()
    v0 = c.m.state.validators[c.vkeys[0].public]
    up = build_power_proposal(NET, operator_id="op-1", operator_key=c.okeys[1], validator_key=c.vkeys[0].public,
                              power=12, last_change=v0["last_change"], valid_until=c.until())
    c.refused("proposeValidatorPower", up, "max_operator_power_permille")  # 12 of 42 is above 250


def test_an_admission_putting_a_declared_group_above_the_cap_is_refused():
    c = Chain()
    op4 = c.new_operator("op-4")
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id="op-0", operator_key=c.okeys[0], group="g",
                                                  version=1)),
         ("declareAffiliation", build_affiliation(NET, operator_id="op-1", operator_key=c.okeys[1], group="g",
                                                  version=1, member=("op-0", c.okeys[0]))))
    # A declaration is a claim: it is accepted though it puts group g at 20 of 40 (§34.3 item 5). Then
    # a change that raises g's share is refused: here, admitting a validator of a third operator of g.
    c.ok(("declareAffiliation", build_affiliation(NET, operator_id="op-4", operator_key=op4, group="g", version=1,
                                                  member=("op-1", c.okeys[1]))))
    admit = build_validator_proposal(NET, operator_id="op-4", operator_key=op4, validator_key=key("validator-4"),
                                     power=10, valid_until=c.until())
    c.refused("proposeValidator", admit, "group g would hold 30 of 50")
    assert any("group g" in f for f in validator_report(c.m.state, c.params, c.height)["flags"])


def test_a_removal_leaving_fewer_than_the_minimum_of_operators_is_refused():
    c = Chain()
    v3 = c.m.state.validators[c.vkeys[3].public]
    remove = build_removal_proposal(NET, operator_id="op-0", operator_key=c.okeys[0], validator_key=c.vkeys[3].public,
                                    action="remove", last_change=v3["last_change"], valid_until=c.until())
    c.refused("proposeValidatorRemoval", remove, "fewer than min_validator_operators")


def test_a_change_of_more_than_a_third_of_the_power_in_a_block_is_refused():
    c = Chain(params=ConsensusParams(max_operator_power_permille=330))
    op4 = c.new_operator("op-4")
    big = build_validator_proposal(NET, operator_id="op-4", operator_key=op4, validator_key=key("validator-4"),
                                   power=15, valid_until=c.until())
    c.refused("proposeValidator", big, "more than a third")  # 15 of 40; 15 of 55 is under the cap


def test_an_admission_that_breaks_the_block_size_rule_is_refused():
    base = ConsensusParams(vote_extensions=True)
    lo, hi = 1, base.max_block_bytes  # the smallest block size that four validators' reports fit
    while lo < hi:
        mid = (lo + hi) // 2
        try:
            check_params(replace(base, max_block_bytes=mid), 4)
            hi = mid
        except GenesisError:
            lo = mid + 1
    c = Chain(params=replace(base, max_block_bytes=lo))
    op4 = c.new_operator("op-4")
    admit = build_validator_proposal(NET, operator_id="op-4", operator_key=op4, validator_key=key("validator-4"),
                                     power=10, valid_until=c.until())
    c.refused("proposeValidator", admit, "§34.3 item 5")


def test_an_exit_is_accepted_though_it_breaks_the_rules_and_the_report_flags_it():
    c = Chain()
    v3 = c.m.state.validators[c.vkeys[3].public]
    c.ok(("exitValidator", build_exit(NET, operator_id="op-3", operator_key=c.okeys[3],
                                      validator_key=c.vkeys[3].public, last_change=v3["last_change"])))
    h = c.height
    assert c.power(c.vkeys[3], h + 1) == 10 and c.power(c.vkeys[3], h + 2) == 0
    c.ok()
    flags = validator_report(c.m.state, c.params, c.height)["flags"]
    assert any("operator op-0 holds 10 of 30" in f for f in flags)
    assert any("3 operators hold power" in f for f in flags)
    c.refused("exitValidator", build_exit(NET, operator_id="op-3", operator_key=c.okeys[3],
                                          validator_key=c.vkeys[3].public, last_change=h), "has exited")


# -- check 4: power and removal ------------------------------------------------------------------------

def test_power_changes_and_removals_take_effect_two_heights_after_approval():
    c = Chain(n=5)  # five operators, so one can be removed and four remain
    v0 = c.m.state.validators[c.vkeys[0].public]
    down = build_power_proposal(NET, operator_id="op-1", operator_key=c.okeys[1], validator_key=c.vkeys[0].public,
                                power=5, last_change=v0["last_change"], valid_until=c.until())
    c.ok(("proposeValidatorPower", down))
    pid = proposal_id("proposeValidatorPower", down["body"])
    c.approve(pid, 0, 1, 2)  # 30 of 50: not more than two thirds
    assert c.power(c.vkeys[0], c.height + 2) == 10
    c.approve(pid, 3)  # 40 of 50
    h = c.height
    assert c.power(c.vkeys[0], h + 1) == 10 and c.power(c.vkeys[0], h + 2) == 5
    c.refused("proposeValidatorPower", down, "changed at height")  # the change cannot be replayed
    c = Chain(n=5)
    v4 = c.m.state.validators[c.vkeys[4].public]
    remove = build_removal_proposal(NET, operator_id="op-0", operator_key=c.okeys[0], validator_key=c.vkeys[4].public,
                                    action="remove", last_change=v4["last_change"], valid_until=c.until())
    c.ok(("proposeValidatorRemoval", remove))
    c.approve(proposal_id("proposeValidatorRemoval", remove["body"]), 1, 2, 3, 4)  # 40 of 50
    h = c.height
    assert c.power(c.vkeys[4], h + 1) == 10 and c.power(c.vkeys[4], h + 2) == 0
    assert c.m.state.validators[c.vkeys[4].public]["status"] == "exited"


# -- check 5: rotation ------------------------------------------------------------------------------

def test_a_rotated_key_validates_from_two_heights_later_and_the_old_one_never_again():
    c = Chain()
    new = key("validator-0b")
    v0 = c.m.state.validators[c.vkeys[0].public]
    rotate = build_rotation(NET, operator_id="op-0", operator_key=c.okeys[0], validator_key=c.vkeys[0].public,
                            new_key=new, last_change=v0["last_change"])
    c.refused("rotateValidatorKey", build_rotation(NET, operator_id="op-1", operator_key=c.okeys[1],
                                                   validator_key=c.vkeys[0].public, new_key=new, last_change=0),
              "operator op-0's")
    c.ok(("rotateValidatorKey", rotate))
    h = c.height
    assert sorted(c.m.validator_updates) == sorted([(raw(c.vkeys[0]), 0), (raw(new), 10)])
    assert c.power(c.vkeys[0], h + 1) == 10 and c.power(new, h + 1) == 0
    assert c.power(c.vkeys[0], h + 2) == 0 and c.power(new, h + 2) == 10
    c.refused("rotateValidatorKey", rotate, "changed at height")
    op4 = c.new_operator("op-4")
    c.refused("proposeValidator", build_validator_proposal(NET, operator_id="op-4", operator_key=op4,
                                                           validator_key=c.vkeys[0], power=10, valid_until=c.until()),
              "used before")
    # Precommits of the old key are refused from h + 2: it is not in the set that signs then.
    with pytest.raises(ReportsError, match="not in the validator set"):
        verify_reports(c.genesis, {"height": h + 2, "round": 0,
                                   "votes": [{"validator": address_of(c.vkeys[0].public), "extension": "",
                                              "signature": ""}]},
                       height=h + 2, commit_round=0, block_hash="x", validators=c.m.validator_set(h + 2))


# -- check 7 in the state machine: misbehaviour, and missed blocks -----------------------------------

def test_double_sign_evidence_suspends_the_validator_and_missed_blocks_are_counted():
    c = Chain()
    bad = address_of(c.vkeys[2].public)
    c.ok()
    c.block(misbehaviour=(bad,), signers=tuple(address_of(k.public) for k in c.vkeys[:3]))
    h = c.height
    rec = c.m.state.validators[c.vkeys[2].public]
    assert rec["status"] == "suspended" and rec["suspended_power"] == 10
    assert c.m.validator_updates == [(raw(c.vkeys[2]), 0)]
    assert c.power(c.vkeys[2], h + 2) == 0
    assert c.m.state.validators[c.vkeys[3].public]["missed"] == 1  # not among the signers
    c.refused("approveValidatorChange", build_approval(NET, proposal_id="vp-x", validator_key=c.vkeys[2]),
              "no open proposal")
    reinstate = build_removal_proposal(NET, operator_id="op-0", operator_key=c.okeys[0],
                                       validator_key=c.vkeys[2].public, action="reinstate", last_change=h,
                                       valid_until=c.until())
    c.ok(("proposeValidatorRemoval", reinstate))
    c.ok(), c.ok()
    c.approve(proposal_id("proposeValidatorRemoval", reinstate["body"]), 0, 1, 3)  # 30 of 30 active
    assert c.m.state.validators[c.vkeys[2].public]["status"] == "active"
    assert c.power(c.vkeys[2], c.height + 2) == 10


# -- check 1 of §34.3 item 1, and the fixed set -------------------------------------------------------------

def test_with_no_operators_named_the_set_is_the_genesiss_and_does_not_change():
    m = StateMachine(NET, ConsensusParams())
    payload = build_exit(NET, operator_id="op-0", operator_key=key("operator-0"), validator_key=key("v").public,
                         last_change=0)
    r = m.check("exitValidator", payload, keep=False)
    assert not r.applied and "fixed" in r.log


def test_the_report_flags_a_host_and_a_network_prefix_above_the_cap():
    c = Chain()
    c.ok(*[("declareAffiliation", build_affiliation(NET, operator_id=f"op-{i}", operator_key=c.okeys[i], group=None,
                                                    version=1, dependencies={"hosting": ["cloud-a" if i < 2 else f"cloud-{i}"]},
                                                    p2p_id=f"peer{i}")) for i in range(4)])
    peers = {"peer0": "10.0.0.1", "peer1": "10.0.1.1", "peer2": "10.0.0.2", "peer3": "192.168.4.4"}
    report = validator_report(c.m.state, c.params, c.height, peers)
    flags = report["flags"]
    assert any(f.startswith("hosting cloud-a holds 20 of 40") for f in flags)
    assert any(f.startswith("network_prefix 10.0.0.0/24 holds 20 of 40") for f in flags)
    assert not any(f.startswith("operator") for f in flags)


def test_a_genesis_file_missing_a_validators_operator_does_not_start(tmp_path):
    pytest.importorskip("google.protobuf")
    import json

    from dgi.cometbft.app import load_genesis

    c = Chain()
    doc = {"chain_id": NET, "initial_height": "1", "app_hash": "",
           "validators": [{"pub_key": {"type": "tendermint/PubKeyEd25519",
                                       "value": __import__("base64").b64encode(raw(k)).decode()}, "power": "10"}
                          for k in c.vkeys],
           "consensus_params": {"abci": {"vote_extensions_enable_height": "0"}},
           "app_state": {"dgi": {"validator_operators": [
               {"public_key": k, "operator_id": o, "operator_public_key": ok}
               for k, o, ok in c.genesis.validator_operators]}}}
    path = tmp_path / "genesis.json"
    path.write_text(json.dumps(doc))
    assert len(load_genesis(path).validator_operators) == 4
    doc["app_state"]["dgi"]["validator_operators"].pop()
    path.write_text(json.dumps(doc))
    with pytest.raises(GenesisError, match="every validator"):
        load_genesis(path)


def test_after_an_exit_leaves_shares_above_the_cap_only_changes_that_raise_them_are_refused():
    c = Chain()
    v3 = c.m.state.validators[c.vkeys[3].public]
    c.ok(("exitValidator", build_exit(NET, operator_id="op-3", operator_key=c.okeys[3],
                                      validator_key=c.vkeys[3].public, last_change=v3["last_change"])))
    c.ok()  # three operators, each at 10 of 30
    v0 = c.m.state.validators[c.vkeys[0].public]
    up = build_power_proposal(NET, operator_id="op-1", operator_key=c.okeys[1], validator_key=c.vkeys[0].public,
                              power=11, last_change=v0["last_change"], valid_until=c.until())
    c.refused("proposeValidatorPower", up, "operator op-0 would hold 11 of 31")
    down = build_power_proposal(NET, operator_id="op-1", operator_key=c.okeys[1], validator_key=c.vkeys[0].public,
                                power=9, last_change=v0["last_change"], valid_until=c.until())
    c.refused("proposeValidatorPower", down, "operator op-1 would hold 10 of 29")  # raises the others' shares
    op4 = c.new_operator("op-4")
    # A fourth operator at 5 lowers every share, though they stay above the cap (10 of 35): accepted.
    pid = c.propose_admission("op-4", op4, key("validator-4"), power=5)
    c.approve(pid, 0, 1, 2)
    assert c.power(key("validator-4"), c.height + 2) == 5

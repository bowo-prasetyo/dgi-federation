"""The validator set in the state (ADR 0007 Amendment 17, §34.5 checks 1 to 6 and 9).

The state machine is driven block by block, with four genesis validators of power 10, each on an
operator of its own. Every change takes effect two heights after the block that applies it.
"""

from __future__ import annotations

import hashlib
from dataclasses import replace

import pytest

from dgi.admission import application_id, build_application, build_vote
from dgi.affiliations import silent
from dgi.canonical import hash_value
from dgi.consensus import (
    ConsensusParams,
    Genesis,
    GenesisError,
    ReportsError,
    Validator,
    check_params,
    consensus_key_bytes,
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
    latest_power,
    proposal_id,
    validator_report,
)

NET = "validators-test"
NOTICE, LIFE, TRIAL = 2, 60, 4
WHY = {"reason_code": "not_signing", "evidence_hash": hash_value("why")}  # what a removal has to give


def key(name: str) -> KeyPair:
    return KeyPair.from_seed(hashlib.sha256(f"{NET}/{name}".encode()).digest())


def raw(k: KeyPair) -> bytes:
    return consensus_key_bytes(k.public)

CRITERIA = hash_value("what is asked of a validator")


class Chain:
    """A state machine with ``n`` genesis validators, validator i on operator ``op-i``."""

    def __init__(self, n: int = 4, power: int = 10, params: ConsensusParams | None = None) -> None:
        self.params = replace(params or ConsensusParams(), application_notice=NOTICE, application_life=LIFE,
                              validator_trial=TRIAL)
        self.vkeys = [key(f"validator-{i}") for i in range(n)]
        self.okeys = [key(f"operator-{i}") for i in range(n)]
        self.genesis = Genesis(NET, tuple(Validator(raw(k), power) for k in self.vkeys), self.params,
                               validator_operators=tuple((raw(k).hex(), f"op-{i}", self.okeys[i].public)
                                                         for i, k in enumerate(self.vkeys)),
                               validator_criteria=CRITERIA)
        self.m = StateMachine(NET, self.params, (), genesis_validators(self.genesis), validator_criteria=CRITERIA)
        self.nodes = 0

    @property
    def height(self) -> int:
        return self.m.state.height

    def block(self, *ops: tuple[str, dict], misbehaviour: tuple[str, ...] = (), signers=None) -> list:
        h = self.height + 1
        ctx = BlockContext(height=h, network_id=NET, block_hash=f"b{h}", last_commit_round=0,
                           misbehaviour=misbehaviour, signers=signers)
        before = self.powers()
        self.m.begin_block(ctx)
        results = [self.m.apply(op, payload, Context(ctx, i)) for i, (op, payload) in enumerate(ops)]
        self.m.end_block()
        self.m.check_indexes()
        self.consensus_takes(before)
        return results

    def consensus_takes(self, before: dict[bytes, int]) -> None:
        """The block's updates, as CometBFT applies them (ADR 0007 §46): it stops on two for one key, and on the
        removal of one it doesn't have. What it then has is what the state says."""
        now = dict(before)
        updates = self.m.validator_updates
        assert len({k for k, _ in updates}) == len(updates), updates
        for k, p in updates:
            assert p or k in before, "the removal of a validator that consensus doesn't have"
            now[k] = p
        assert {k: p for k, p in now.items() if p} == self.powers()

    def powers(self) -> dict[bytes, int]:
        return {consensus_key_bytes(k): p for k, r in self.m.state.validators.items() if (p := latest_power(r))}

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

    def application(self, operator: str, okey: KeyPair, vkey: KeyPair, power: int = 10, **kw) -> dict:
        """An operator that hasn't said who controls it says in its application that it stands alone."""
        kw = {"number": self.m.state.validator_applicants.get(operator, {"number": 0})["number"] + 1,
              "valid_until": self.until(), "disclosure_hash": hash_value("disclosure"), "criteria_hash": CRITERIA, **kw}
        if "affiliation" not in kw and silent(self.m.state, operator):
            kw["affiliation"] = build_affiliation(NET, operator_id=operator, operator_key=okey, group=None, version=1)
        return build_application(NET, operator_id=operator, operator_key=okey, validator_key=vkey, power=power, **kw)

    def apply(self, operator: str, okey: KeyPair, vkey: KeyPair, power: int = 10, **kw) -> str:
        payload = self.application(operator, okey, vkey, power, **kw)
        self.ok(("applyValidator", payload))
        return application_id(payload["body"])

    def ballot(self, aid: str, who: KeyPair, reason_code: str | None = None) -> tuple[str, dict]:
        last = self.m.state.validator_applications[aid]["votes"].get(who.public, {"number": 0})["number"]
        return "voteOnApplication", build_vote(NET, application_id=aid, validator_key=who, number=last + 1,
                                               reason_code=reason_code,
                                               evidence_hash=reason_code and hash_value("evidence"))

    def vote(self, aid: str, *who: int, reason_code: str | None = None) -> None:
        self.ok(*[self.ballot(aid, self.vkeys[i], reason_code) for i in who])

    def pass_until(self, height: int) -> None:
        while self.height < height:
            self.ok()

    def admit(self, operator: str, okey: KeyPair, vkey: KeyPair, power: int = 10, voters: tuple[int, ...] = (0, 1, 2)
              ) -> None:
        """Apply, wait, vote, and sign through the trial: the power is in force when this returns."""
        aid = self.apply(operator, okey, vkey, power)
        self.pass_until(self.height + NOTICE)
        self.vote(aid, *voters)
        assert self.m.state.validator_on_trial == vkey.public
        while self.m.state.validator_on_trial is not None:
            self.ok()
        self.ok()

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
    forged = c.application("op-4", op4, fresh, 10)
    forged["validator_signature"] = key("someone-else").sign(NET, "applyValidator/proof-of-possession",
                                                             forged["body"])
    c.refused("applyValidator", forged, "proof of possession")
    used = c.application("op-4", op4, c.vkeys[0], 10)
    c.refused("applyValidator", used, "used before")
    node_key = key(f"node-{c.nodes}")  # op-4's node
    as_node = c.application("op-4", op4, node_key, 10)
    c.refused("applyValidator", as_node, "must not be a node, operator")
    as_operator = c.application("op-4", op4, op4, 10)
    c.refused("applyValidator", as_operator, "must not be its operator's key")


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
        payload = c.application("op-4", op4, holder, 10)
        body = dict(payload["body"], validator_key=respelled(holder.public))
        assert body["validator_key"] != holder.public and raw(holder) == raw(holder)
        payload = {"body": body, "operator_signature": op4.sign(NET, "applyValidator", body),
                   "validator_signature": holder.sign(NET, "applyValidator/proof-of-possession", body)}
        c.refused("applyValidator", payload, "a validator key is an Ed25519 public key")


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
    admit = c.application("op-4", op4, key("validator-4"), 10)
    c.refused("applyValidator", admit, "group g would hold 30 of 50")
    assert any("group g" in f for f in validator_report(c.m.state, c.params, c.height)["flags"])


def test_a_removal_leaving_fewer_than_the_minimum_of_operators_is_refused():
    c = Chain()
    v3 = c.m.state.validators[c.vkeys[3].public]
    remove = build_removal_proposal(NET, operator_id="op-0", operator_key=c.okeys[0], validator_key=c.vkeys[3].public,
                                    action="remove", last_change=v3["last_change"], valid_until=c.until(), **WHY)
    c.refused("proposeValidatorRemoval", remove, "fewer than min_validator_operators")


def test_a_change_of_more_than_a_third_of_the_power_in_a_block_is_refused():
    c = Chain(params=ConsensusParams(max_operator_power_permille=330))
    op4 = c.new_operator("op-4")
    big = c.application("op-4", op4, key("validator-4"), 15)
    c.refused("applyValidator", big, "more than a third")  # 15 of 40; 15 of 55 is under the cap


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
    admit = c.application("op-4", op4, key("validator-4"), 10)
    c.refused("applyValidator", admit, "§34.3 item 5")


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
    c.approve(pid, 0, 1, 2, 3)  # 30 of 50, since the owner's own approval counts for nothing (ADR 0015)
    assert c.power(c.vkeys[0], c.height + 2) == 10
    c.approve(pid, 4)  # 40 of 50
    h = c.height
    assert c.power(c.vkeys[0], h + 1) == 10 and c.power(c.vkeys[0], h + 2) == 5
    c.refused("proposeValidatorPower", down, "changed at height")  # the change cannot be replayed
    c = Chain(n=5)
    v4 = c.m.state.validators[c.vkeys[4].public]
    remove = build_removal_proposal(NET, operator_id="op-0", operator_key=c.okeys[0], validator_key=c.vkeys[4].public,
                                    action="remove", last_change=v4["last_change"], valid_until=c.until(), **WHY)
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
    c.refused("applyValidator", c.application("op-4", op4, c.vkeys[0]), "used before")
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
                                       valid_until=c.until(), reason_code="resolved", evidence_hash=hash_value("report"))
    c.ok(("proposeValidatorRemoval", reinstate))
    c.ok(), c.ok()
    c.approve(proposal_id("proposeValidatorRemoval", reinstate["body"]), 0, 1, 3)  # 30 of 30 active
    assert c.m.state.validators[c.vkeys[2].public]["status"] == "active"
    assert c.power(c.vkeys[2], c.height + 2) == 10


# -- what CometBFT is told of a block (ADR 0007 §46): ``consensus_takes`` checks every block of these tests --------------

def exits(c: Chain, op: int, k: KeyPair, last_change: int) -> tuple[str, dict]:
    return "exitValidator", build_exit(NET, operator_id=f"op-{op}", operator_key=c.okeys[op], validator_key=k.public,
                                       last_change=last_change)


def rotates(c: Chain, op: int, old: KeyPair, new: KeyPair, last_change: int) -> tuple[str, dict]:
    return "rotateValidatorKey", build_rotation(NET, operator_id=f"op-{op}", operator_key=c.okeys[op], validator_key=old.public,
                                                new_key=new, last_change=last_change)


def test_a_suspended_validator_that_exits_is_not_removed_a_second_time():
    """Before §46 it was, and every node stopped: CometBFT had removed it when it was suspended."""
    for how in ("exit", "removal"):
        c = Chain()
        c.block(misbehaviour=(address_of(c.vkeys[2].public),))
        h = c.height
        if how == "exit":
            c.ok(exits(c, 2, c.vkeys[2], h))
        else:
            p = build_removal_proposal(NET, operator_id="op-0", operator_key=c.okeys[0], validator_key=c.vkeys[2].public,
                                       action="remove", last_change=h, valid_until=c.until(), **WHY)
            c.ok(("proposeValidatorRemoval", p))
            c.approve(proposal_id("proposeValidatorRemoval", p["body"]), 0, 1, 3)
        assert c.m.state.validators[c.vkeys[2].public]["status"] == "exited" and c.m.validator_updates == []


def test_a_new_key_that_exits_or_changes_again_in_its_block_is_one_change():
    """Before §46 the block named that key twice, which CometBFT refuses as well."""
    c = Chain()
    old, new, newer = c.vkeys[2], key("validator-2b"), key("validator-2c")
    c.ok(rotates(c, 2, old, new, 0), exits(c, 2, new, 1))
    assert c.m.validator_updates == [(raw(old), 0)]
    c = Chain()
    c.ok(rotates(c, 2, old, new, 0), rotates(c, 2, new, newer, 1))
    assert c.m.validator_updates == [(raw(old), 0), (raw(newer), 10)]
    assert [c.power(k, 3) for k in (old, new, newer)] == [0, 0, 10]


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
    assert len(load_genesis(path).validator_operators) == 4 and load_genesis(path).validator_criteria is None
    doc["app_state"]["dgi"]["validator_criteria"] = hash_value("criteria")  # ADR 0015 §3.1 item 2
    path.write_text(json.dumps(doc))
    assert load_genesis(path).validator_criteria == hash_value("criteria")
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
    c.admit("op-4", op4, key("validator-4"), power=5)
    assert c.power(key("validator-4"), c.height + 1) == 5

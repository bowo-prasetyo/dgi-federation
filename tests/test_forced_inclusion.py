"""Forced inclusion on a simulated network of four validators (ADR 0007 §10.6, §10.8 item 6,
§11.7 items 3 and 4, §12.3 items 1 and 2).

Each scenario runs a federation on the single-validator orderer to produce real operations
(node registrations, workflows, role assignments), then feeds the same operations, one per
block, to the simulated network, so both reach the same state at the same heights. The nodes
of the federation then sign the deadline-sensitive operations that the tests submit to the
network: checkpoints for their roles, and ``no_answer`` events.
"""

from __future__ import annotations

import base64
import copy
import json
from dataclasses import replace
from pathlib import Path

import pytest

from dgi import records
from dgi.config import build_federation, load_config
from dgi.consensus import (
    ConsensusParams,
    Genesis,
    GenesisError,
    Validator,
    encode_extension,
    make_vote,
    private_key,
    public_bytes,
    role_key,
    vote_extension_sign_bytes,
)
from dgi.orderer import CODE_MEMPOOL_FULL, Block, encode_operation
from dgi.registry import (
    CODE_APPLIED,
    CODE_REJECTED,
    INCLUSION_REPORTS,
    build_withdrawal_request,
)
from dgi.simnet import SimulatedNetwork
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent
ROLE_SEQUENCE = {"hypothesis": 1, "derivation": 2, "review": 3}
ARTIFACT = {"hypothesis": "hypothesis", "derivation": "independent_derivation", "review": "adversarial_review"}
BYZ = 0  # the Byzantine validator, where a test has one


@pytest.fixture(scope="module")
def cfg():
    c = load_config(ROOT / "configs" / "pool-mock.toml")
    return replace(c, selection=replace(c.selection, mode="paired_contributors", deadline=8))


@pytest.fixture(scope="module")
def tasks():
    return load_tasks(ROOT / "benchmarks" / "math-120.jsonl")


class Scenario:
    """``k`` workflows with their roles assigned and open, on a federation and on the network."""

    def __init__(self, cfg, tasks, k=1, *, params=None, **network):
        self.fed = build_federation(cfg, tasks[:k])
        self.wids = []
        for t in tasks[:k]:
            wid = self.fed.workflow._workflow_id(t)
            self.fed.workflow._assign(t, wid)
            self.wids.append(wid)
        self.net_id = self.fed.registry.network_id
        self.net = SimulatedNetwork(self.net_id, params=params or ConsensusParams(vote_extensions=True), **network)
        for record in self.fed.registry.orderer.engine.records():
            assert all(r.applied for r in self.net.submit(record["txs"][0]))
            self.net.step()
        assert self.net.height == self.fed.registry.height
        assert self.machine().state.head_hash == self.fed.registry.machine.state.head_hash
        self._variant = 0

    def machine(self, i=1):
        return self.net.validators[i].app.machine

    def holder(self, wid, role):
        return self.fed.registry.workflow(wid).holder(role)["node_id"]

    def grant(self, wid, role):
        wf = self.fed.registry.workflow(wid)
        return self.fed.registry.active_grant(wf, role, wf.holder(role)["node_id"])

    def checkpoint(self, wid, role, variant=None):
        """A checkpoint for the role, signed by its holder. A new ``variant`` gives another
        operation for the same role (different content, so a different op_id)."""
        if variant is None:
            self._variant += 1
            variant = self._variant
        node = self.fed.nodes[self.holder(wid, role)]
        produced = node.produce(workflow_id=wid, artifact_type=ARTIFACT[role], content={"answer": f"{role}-{variant}"},
                                sequence=ROLE_SEQUENCE[role], parents=[], role=role, grant_id=self.grant(wid, role))
        return encode_operation(self.net_id, "recordCheckpoint", produced.checkpoint)

    def no_answer(self, wid, role):
        node = self.fed.nodes[self.holder(wid, role)]
        request = build_withdrawal_request(self.net_id, workflow_id=wid, role=role, node_id=node.node_id,
                                           reason="no_answer", signer_kind="node", signer_id=node.node_id, key=node.key)
        return encode_operation(self.net_id, "recordWithdrawal", request)

    def deadline(self, wid, role):
        m = self.machine()
        wf = m.state.workflows[wid]
        return m.role_deadline(wf, role, wf.holder(role)["node_id"])


def op_id(tx):
    return json.loads(tx)["op_id"]


def operations(block):
    return [json.loads(tx)["operation"] for tx in block.txs]


def applied_at(net, tx):
    """The height and code with which ``tx`` was committed, or None."""
    store = net.validators[1].store
    for h in range(1, net.height + 1):
        record = store.get(h)
        if tx in record["txs"]:
            return h, record["results"][record["txs"].index(tx)][0]
    return None


def without(*txs):
    """A proposer that leaves ``txs`` out of its proposals."""
    def propose(v, height, round_, chosen):
        return [tx for tx in chosen if tx not in txs]
    return propose


def reports_of(block):
    assert operations(block)[0] == INCLUSION_REPORTS
    return json.loads(block.txs[0])["payload"]


def rebuild(net, height, round_, proposer, txs):
    """A block at the next height with exactly ``txs``, made as ``proposer`` would (parents from
    its committed state, the commit round from the network)."""
    app = net.validators[proposer].app
    h, app_hash = app.info()
    assert h + 1 == height
    return Block(chain_id=net.chain_id, height=height, last_block_hash=app.last_block_hash, last_app_hash=app_hash,
                 last_commit_round=net.commit_round, txs=tuple(txs))


def accepted_by(net, block):
    return [v.index for v in net.validators if v.app.process_proposal(block)]


def honest(net):
    return [i for i in range(net.n) if i != BYZ]


# -- §10.8 item 6.1: a censoring proposer --------------------------------------------------

def test_a_censoring_proposer_is_rejected_and_the_checkpoint_is_applied_before_its_deadline(cfg, tasks):
    s = Scenario(cfg, tasks)
    wid = s.wids[0]
    cp = s.checkpoint(wid, "hypothesis")
    deadline = s.deadline(wid, "hypothesis")
    assert all(r.applied for r in s.net.submit(cp))
    s.net.validators[BYZ].propose = without(cp)
    s.net.proposer_for = lambda height, round_: (BYZ + round_) % s.net.n  # the Byzantine validator goes first
    s.net.step()  # reported in this block's extensions; the Byzantine proposer leaves it out, unforced
    assert applied_at(s.net, cp) is None
    block = s.net.step()  # forced: its proposal is rejected, and the next round's includes it
    rounds = [r for r in s.net.rounds if r.height == block.height]
    assert [(r.proposer, r.committed) for r in rounds] == [(BYZ, False), ((BYZ + 1) % 4, True)]
    assert rounds[0].accepted_power == 0  # no honest validator accepts it (nor does its own application code)
    assert operations(block)[:2] == [INCLUSION_REPORTS, "recordCheckpoint"] and block.txs[1] == cp
    height, code = applied_at(s.net, cp)
    assert code == CODE_APPLIED and height <= deadline
    assert len({v.app.info()[1] for v in s.net.validators}) == 1


# -- §10.8 item 6.2, 6.3 and 6.8: verifying the reports -----------------------------------

@pytest.fixture(scope="module")
def reported(cfg, tasks):
    """A network where the last commit reports one checkpoint, ready to propose the next block."""
    s = Scenario(cfg, tasks)
    cp = s.checkpoint(s.wids[0], "hypothesis")
    s.net.submit(cp)
    s.net.validators[BYZ].propose = without(cp)
    s.net.proposer_for = lambda height, round_: BYZ
    s.net.step()
    s.net.proposer_for = lambda height, round_: (height + round_) % s.net.n
    s.net.validators[BYZ].propose = None
    honest_block = s.net.validators[1].proposal(s.net.height + 1, 0, s.net.commit_round)
    return s, cp, honest_block


def _with_reports(s, block, payload):
    txs = (encode_operation(s.net_id, INCLUSION_REPORTS, payload),) + block.txs[1:]
    return replace(block, txs=txs)


def test_the_honest_proposal_with_the_commit_rounds_votes_is_accepted(reported):
    s, cp, block = reported
    assert block.txs[1] == cp
    assert accepted_by(s.net, block) == [0, 1, 2, 3]


def test_dropped_extensions_carrying_two_thirds_or_less_are_rejected(reported):
    s, _, block = reported
    payload = reports_of(block)
    assert len(payload["votes"]) == 4
    assert accepted_by(s.net, _with_reports(s, block, {**payload, "votes": payload["votes"][:3]})) == [0, 1, 2, 3]
    assert accepted_by(s.net, _with_reports(s, block, {**payload, "votes": payload["votes"][:2]})) == []


def _vote(s, key, extension, *, height=None, round_=None, chain_id=None):
    return make_vote(key, extension, s.net.height if height is None else height,
                     s.net.commit_round if round_ is None else round_, chain_id or s.net_id)


def _ext(s, block_hash=None, entries=()):
    return encode_extension(block_hash or s.net.validators[1].app.last_block_hash, list(entries))


def test_forged_misattributed_and_duplicate_votes_are_rejected(reported):
    s, _, block = reported
    payload = reports_of(block)
    votes = payload["votes"]
    forged = {**votes[1], "signature": votes[2]["signature"]}
    outsider = _vote(s, private_key(b"not a validator"), _ext(s))
    for bad in ([votes[0], forged, votes[2], votes[3]],          # a bad signature
                votes + [outsider],                              # a validator outside the set
                [votes[0], votes[1], votes[2], votes[2]],        # the same validator twice
                ):
        assert accepted_by(s.net, _with_reports(s, block, {**payload, "votes": bad})) == []


def test_votes_from_another_height_chain_or_round_are_rejected(reported):
    s, _, block = reported
    payload = reports_of(block)
    keys = [v.key for v in s.net.validators]
    ext = base64.b64decode(payload["votes"][1]["extension"])
    for kw in ({"height": s.net.height - 1}, {"chain_id": "another-chain"}, {"round_": s.net.commit_round + 1}):
        votes = [_vote(s, k, ext, **kw) for k in keys]
        assert accepted_by(s.net, _with_reports(s, block, {**payload, "votes": votes})) == []
    assert accepted_by(s.net, _with_reports(s, block, {**payload, "height": s.net.height - 1})) == []
    assert accepted_by(s.net, _with_reports(s, block, {**payload, "round": 1})) == []


def test_an_extension_that_names_another_block_is_rejected(reported):
    """§12.3 item 1: a correctly signed extension for another block does not count."""
    s, _, block = reported
    payload = reports_of(block)
    other = "sha256:" + "ab" * 32
    ext = base64.b64decode(payload["votes"][1]["extension"])
    misdirected = _vote(s, s.net.validators[1].key, _ext(s, other) + ext[32:])
    votes = [payload["votes"][0], misdirected, payload["votes"][2], payload["votes"][3]]
    assert accepted_by(s.net, _with_reports(s, block, {**payload, "votes": votes})) == []
    assert not s.net.validators[2].app.verify_vote_extension(_ext(s, other), s.net.validators[1].app.last_block_hash)
    assert s.net.validators[2].app.verify_vote_extension(ext, s.net.validators[1].app.last_block_hash)


def test_the_round_attack_is_rejected(reported):
    """Round 0 failed and round 1 committed. The proposer presents the honest validators' round 0
    extensions, which leave the checkpoint out: every signature verifies, and it is rejected."""
    s, cp, block = reported
    keys = [v.key for v in s.net.validators]
    stale = [_vote(s, k, _ext(s), round_=0) for k in keys]
    attack = _with_reports(s, block, {"height": s.net.height, "round": 0, "votes": stale})
    attack = replace(attack, txs=(attack.txs[0],) + tuple(tx for tx in attack.txs[1:] if tx != cp),
                     last_commit_round=1)
    assert accepted_by(s.net, attack) == []
    # The same block with the commit round's own votes is accepted, as above.


def test_report_height_and_round_must_be_integers(reported):
    from dgi.canonical import CanonicalizationError
    from dgi.consensus import ReportsError, verify_reports
    s, _, block = reported
    payload = reports_of(block)
    app = s.net.validators[1].app
    kw = {"height": s.net.height, "commit_round": s.net.commit_round, "block_hash": app.last_block_hash}
    assert len(verify_reports(s.net.genesis, payload, **kw)) == 4
    for bad in ({"height": float(payload["height"])}, {"round": float(payload["round"])}, {"round": False}):
        with pytest.raises(ReportsError):
            verify_reports(s.net.genesis, {**payload, **bad}, **kw)
    with pytest.raises(CanonicalizationError):  # and no block can carry one
        encode_operation(s.net_id, INCLUSION_REPORTS, {**payload, "height": float(payload["height"])})


def test_a_minority_cannot_force(cfg, tasks):
    """§10.8 item 6.4: reported by a third of the power or less, nothing is forced."""
    s = Scenario(cfg, tasks)
    cp = s.checkpoint(s.wids[0], "hypothesis")
    s.net.submit(cp, to=[BYZ])
    s.net.step()
    block = s.net.validators[1].proposal(s.net.height + 1, 0, s.net.commit_round)
    entries = [base64.b64decode(v["extension"])[32:] for v in reports_of(block)["votes"]]
    assert sum(1 for e in entries if e) == 1  # only the Byzantine validator reports it
    without_it = replace(block, txs=tuple(tx for tx in block.txs if tx != cp))
    assert accepted_by(s.net, without_it) == [0, 1, 2, 3]


# -- §10.8 item 6.6 and 6.7 ---------------------------------------------------------------

def test_a_deadline_below_three_blocks_is_refused_at_registration(cfg, tasks):
    from dgi.registry import RegistryError
    from dgi.registry import build_workflow_registration as build
    with pytest.raises(ValueError, match="at least 3"):
        replace(cfg.selection, deadline=2)
    fed = build_federation(cfg, tasks[:1])
    t = tasks[0]
    for deadline, ok in ((2, False), (3, True)):
        req = {**fed.workflow.selection.requirements(t.kind), "deadline": deadline}
        payload = build(fed.registry.network_id, workflow_id=f"wf-min-{deadline}.r1000", workflow_type="x",
                        task_id=t.task_id, task_hash="sha256:" + "0" * 64, requirements=req, comparison=None,
                        seed_delay=1, requester_id=fed.requester.requester_id, requester_key=fed.requester.key)
        if ok:
            fed.registry.register_workflow(payload)
        else:
            with pytest.raises(RegistryError, match="from 3 to"):
                fed.registry.register_workflow(payload)


def test_one_validator_carries_no_inclusion_reports(cfg, tasks):
    """§10.8 item 6.7: the single-validator orderer runs with vote extensions off."""
    fed = build_federation(cfg, tasks[:2])
    for t in tasks[:2]:
        fed.workflow.run(t)
    ops = [json.loads(tx)["operation"] for rec in fed.registry.orderer.engine.records() for tx in rec["txs"]]
    assert "recordCheckpoint" in ops and INCLUSION_REPORTS not in ops
    assert not fed.registry.orderer.app.genesis.params.vote_extensions
    fed.registry.verify_log()


# -- §12.3 item 2 and §10.8 item 6.10: the parameters ---------------------------------------

def test_the_genesis_invariant_and_the_extension_bound():
    keys = [private_key(bytes([i])) for i in range(4)]
    validators = tuple(Validator(public_bytes(k), 1) for k in keys)
    Genesis("c", validators, ConsensusParams(vote_extensions=True))
    with pytest.raises(GenesisError, match="E_max - 32"):
        Genesis("c", validators, ConsensusParams(vote_extensions=True, g_max=15_625))
    Genesis("c", validators, ConsensusParams(vote_extensions=True, g_max=15_624,
                                             max_deadline_operation_bytes=1024, max_block_bytes=200_000_000))
    with pytest.raises(GenesisError, match="block size limit"):
        Genesis("c", validators, ConsensusParams(vote_extensions=True, max_deadline_operation_bytes=22 * 1024))
    with pytest.raises(GenesisError, match="block size limit"):
        Genesis("c", validators, ConsensusParams(vote_extensions=True, max_block_bytes=16 * 1024 * 1000))
    with pytest.raises(GenesisError, match="1000000"):
        Genesis("c", validators, ConsensusParams(vote_extensions=True, e_max=1_048_576))
    with pytest.raises(GenesisError, match="validator set"):
        Genesis("c", (), ConsensusParams(vote_extensions=True))


def test_extend_vote_never_returns_more_than_e_max_at_g_max_roles(cfg, tasks):
    """§12.3 item 2: with every role a deadline can have holding a pending operation, the
    extension is 32 + 64 x G_max bytes, within E_max."""
    params = ConsensusParams(vote_extensions=True, g_max=6, max_beacon_rounds_per_block=6)
    s = Scenario(cfg, tasks, 2, params=params)
    for wid in s.wids:
        for role in ("hypothesis", "derivation", "review"):
            s.net.submit(s.checkpoint(wid, role))
    assert s.machine().open_role_count() == 6
    ext = s.net.validators[1].app.extend_vote(s.net.validators[1].app.last_block_hash, s.net.validators[1].pool.txs())
    assert len(ext) == 32 + 64 * 6 <= params.e_max


def test_sign_bytes_match_cometbfts_protobuf_encoding():
    """The hand-written encoding against the spike's generated classes for CometBFT v0.40.1.
    (Test vectors from a real node are the CometBFT step's, §10.8 item 6.9.)"""
    import sys
    sys.path.insert(0, str(ROOT / "spikes" / "cometbft" / "gen"))
    canonical_pb2 = pytest.importorskip("tendermint.types.canonical_pb2")
    for ext, height, round_, chain in ((b"\x01" * 32 + b"\x02" * 64, 7, 1, "dgi-test"), (b"", 1, 0, "c"),
                                       (b"x" * 300, 2 ** 40, 5, "chain-with-a-longer-name")):
        msg = canonical_pb2.CanonicalVoteExtension(extension=ext, height=height, round=round_, chain_id=chain)
        body = msg.SerializeToString()
        from dgi.consensus import _uvarint
        assert vote_extension_sign_bytes(ext, height, round_, chain) == _uvarint(len(body)) + body


def test_role_keys_name_grants():
    assert role_key("wf-1.grant.hypothesis") != role_key("wf-1.grant.derivation")
    assert len(role_key("x")) == 32
    assert CODE_REJECTED != CODE_MEMPOOL_FULL


# -- §10.8 items 6.5 and 6.13: every forced operation, first and in a fixed order ------------

def _forced_pair(cfg, tasks):
    """Two checkpoints, both reported by everyone at the last commit and so both forced, for two
    open roles held by one node where the pool allows it."""
    for k in (2, 3, 4):
        s = Scenario(cfg, tasks, k)
        roles = [(wid, a["role"], a["node_id"]) for wid in s.wids
                 for a in s.fed.registry.workflow(wid).current if a["role"] != "review"]
        for i, (w1, r1, n1) in enumerate(roles):
            for w2, r2, n2 in roles[i + 1:]:
                if n1 == n2 and w1 != w2:
                    break
            else:
                continue
            break
        else:
            continue
        a, b = s.checkpoint(w1, r1), s.checkpoint(w2, r2)
        s.net.submit(a)
        s.net.submit(b)
        s.net.validators[BYZ].propose = without(a, b)
        s.net.proposer_for = lambda height, round_: BYZ
        s.net.step()
        s.net.validators[BYZ].propose = None
        s.net.proposer_for = lambda height, round_, n=s.net.n: (height + round_) % n
        return s, a, b
    raise AssertionError("no node holds two roles in the first workflows")


def test_every_forced_operation_is_included_first_and_in_order(cfg, tasks):
    s, a, b = _forced_pair(cfg, tasks)
    honest_block = s.net.validators[1].proposal(s.net.height + 1, 0, s.net.commit_round)
    reports, first, second = honest_block.txs[:3]
    assert {first, second} == {a, b}
    rest = honest_block.txs[3:]
    h = s.net.height + 1
    for txs in ([reports, first] + list(rest),          # one forced operation left out
                [reports, second] + list(rest),         # the other
                [reports] + list(rest),                 # both
                [reports, second, first] + list(rest),  # both, in the other order
                ):
        assert accepted_by(s.net, rebuild(s.net, h, 0, 1, txs)) == [], "rule broken but accepted"
    assert accepted_by(s.net, honest_block) == [0, 1, 2, 3]
    block = s.net.step()
    assert block.txs[1:3] == (first, second)
    assert s.net.results(block)[1][:3] == [CODE_APPLIED] * 3


def test_a_forced_operation_placed_late_is_rejected_and_others_may_follow_it(cfg, tasks):
    s = Scenario(cfg, tasks)
    wid = s.wids[0]
    cp = s.checkpoint(wid, "hypothesis")
    s.net.submit(cp)
    s.net.validators[BYZ].propose = without(cp)
    s.net.proposer_for = lambda height, round_: BYZ
    s.net.step()
    s.net.validators[BYZ].propose = None
    later = s.checkpoint(wid, "derivation")  # not reported at the last commit: not forced
    s.net.submit(later)
    honest_block = s.net.validators[1].proposal(s.net.height + 1, 0, s.net.commit_round)
    assert honest_block.txs[1:] == (cp, later)
    late = rebuild(s.net, s.net.height + 1, 0, 1, [honest_block.txs[0], later, cp])
    assert accepted_by(s.net, late) == []
    s.net.proposer_for = lambda height, round_: 1
    block = s.net.step()
    assert block == honest_block
    assert s.net.results(block)[2] == [CODE_APPLIED] * 3  # the checkpoint, then another on its workflow


def test_pre_emption_by_a_later_signed_operation_does_not_make_a_forced_checkpoint_stale(cfg, tasks):
    """§10.8 item 6.13. A node signs a checkpoint for its role (sequence n) and then another
    signed operation (n + 1). The Byzantine proposer includes the second and leaves out the
    checkpoint; at the next height it is forced and applied. Under the rule before Revision 5
    the checkpoint would be rejected as stale. The later operation is a checkpoint with no grant,
    which only the path for ledgers written before ADR 0001 accepts (Amendment 15, §32.3 item 4)."""
    s = Scenario(cfg, tasks, params=ConsensusParams(vote_extensions=True, checkpoints_without_grant=True))
    wid = s.wids[0]
    cp = s.checkpoint(wid, "hypothesis")
    node = s.fed.nodes[s.holder(wid, "hypothesis")]
    loose = node.produce(workflow_id="wf-unregistered", artifact_type="note", content={"n": 1}, sequence=1,
                         parents=[], role="hypothesis").checkpoint
    seq = json.loads(cp)["payload"]["signer_sequences"][node.node_id]
    assert loose["signer_sequences"][node.node_id] == seq + 1
    other = encode_operation(s.net_id, "recordCheckpoint", loose)
    s.net.submit(cp)
    s.net.submit(other)
    s.net.validators[BYZ].propose = without(cp)
    s.net.proposer_for = lambda height, round_: BYZ if round_ == 0 else (height + round_) % s.net.n
    first = s.net.step()
    assert other in first.txs and cp not in first.txs
    second = s.net.step()  # the Byzantine validator proposes first again: rejected
    assert [r.committed for r in s.net.rounds if r.height == second.height] == [False, True]
    assert second.txs[1] == cp
    assert applied_at(s.net, cp) == (second.height, CODE_APPLIED)
    assert s.machine().state.signer_sequences[node.node_id] == seq + 1


# -- §10.8 item 6.10: capacity --------------------------------------------------------------

def test_a_flood_within_one_role_does_not_crowd_out_another_role(cfg, tasks):
    s = Scenario(cfg, tasks)
    wid = s.wids[0]
    flood = [s.checkpoint(wid, "hypothesis") for _ in range(1000)]
    for tx in flood:
        s.net.submit(tx)
    honest_cp = s.checkpoint(wid, "derivation")
    assert all(r.applied for r in s.net.submit(honest_cp))
    s.net.validators[BYZ].propose = without(honest_cp, *flood)
    s.net.proposer_for = lambda height, round_: BYZ if round_ == 0 else (height + round_) % s.net.n
    s.net.step()
    block = s.net.step()
    forced = block.txs[1:3]
    assert honest_cp in forced and min(flood, key=op_id) in forced  # one per role: the lowest op_id
    assert applied_at(s.net, honest_cp)[1] == CODE_APPLIED


def test_a_full_mempool_keeps_room_for_a_checkpoint_per_open_role(cfg, tasks):
    params = ConsensusParams(vote_extensions=True, g_max=3, max_beacon_rounds_per_block=3)
    s = Scenario(cfg, tasks, params=params, max_mempool_txs=2)
    wid = s.wids[0]
    assert s.machine().open_role_count() == 3
    first = [s.checkpoint(wid, "hypothesis"), s.checkpoint(wid, "derivation")]
    extra = [s.checkpoint(wid, "hypothesis") for _ in range(3)]
    for tx in first + extra[:2]:
        assert all(r.applied for r in s.net.submit(tx))
    assert {r.code for r in s.net.submit(extra[2])} == {CODE_MEMPOOL_FULL}  # the bounds are reached
    newest = s.checkpoint(wid, "review")
    assert all(r.applied for r in s.net.submit(newest))  # room kept for its role
    s.net.validators[BYZ].propose = lambda v, h, r, txs: txs[:1]  # its reports, and nothing else
    s.net.proposer_for = lambda height, round_: BYZ if round_ == 0 else (height + round_) % s.net.n
    s.net.step()
    block = s.net.step()
    assert newest in block.txs[1:4]
    assert applied_at(s.net, newest)[1] == CODE_APPLIED


def test_honest_validators_holding_the_same_operations_report_the_same(cfg, tasks):
    s = Scenario(cfg, tasks, 2)
    txs = [s.checkpoint(wid, role) for wid in s.wids for role in ("hypothesis", "derivation", "review")]
    txs += [s.checkpoint(s.wids[0], "hypothesis") for _ in range(3)]
    s.net.submit(txs[0], to=[1])  # just so the orders differ from the start
    for tx in txs:
        s.net.submit(tx, to=[1])
    for tx in reversed(txs):
        s.net.submit(tx, to=[2])
    v1, v2 = s.net.validators[1], s.net.validators[2]
    assert v1.pool.txs() != v2.pool.txs()
    block_hash = v1.app.last_block_hash
    assert v1.app.extend_vote(block_hash, v1.pool.txs()) == v2.app.extend_vote(block_hash, v2.pool.txs())
    assert len(v1.app.extend_vote(block_hash, v1.pool.txs())) == 32 + 64 * 6


def test_an_oversized_deadline_sensitive_operation_is_refused_and_its_proposal_rejected(cfg, tasks):
    params = ConsensusParams(vote_extensions=True, max_deadline_operation_bytes=1200)
    s = Scenario(cfg, tasks, params=params)
    cp = s.checkpoint(s.wids[0], "hypothesis")
    assert len(cp) > 1200
    assert {r.code for r in s.net.submit(cp)} == {CODE_REJECTED}
    honest_block = s.net.validators[1].proposal(s.net.height + 1, 0, s.net.commit_round)
    stuffed = rebuild(s.net, s.net.height + 1, 0, 1, list(honest_block.txs) + [cp])
    assert accepted_by(s.net, stuffed) == []
    assert accepted_by(s.net, honest_block) == [0, 1, 2, 3]


# -- §10.8 item 6.11: one forced operation per role --------------------------------------

def _split(s, wid, role):
    """The role's holder submitted two operations; the Byzantine validator and validator 1 hold
    A, validators 2 and 3 hold B."""
    a, b = s.checkpoint(wid, role), s.checkpoint(wid, role)
    s.net.submit(a, to=[BYZ, 1])
    s.net.submit(b, to=[2, 3])
    return a, b


def test_split_support_forces_only_the_lower_operation_id(cfg, tasks):
    s = Scenario(cfg, tasks)
    a, b = _split(s, s.wids[0], "hypothesis")
    s.net.validators[BYZ].propose = without(a, b)
    s.net.proposer_for = lambda height, round_: BYZ
    s.net.step()
    low, high = sorted((a, b), key=op_id)
    holder = 1 if low == a else 2  # a validator that holds the lower one
    s.net.proposer_for = lambda height, round_: holder
    honest_block = s.net.validators[holder].proposal(s.net.height + 1, 0, s.net.commit_round)
    assert honest_block.txs[1] == low and high not in honest_block.txs
    assert accepted_by(s.net, honest_block) == [0, 1, 2, 3]
    neither = rebuild(s.net, s.net.height + 1, 0, holder, [honest_block.txs[0]] + list(honest_block.txs[2:]))
    assert accepted_by(s.net, neither) == []
    block = s.net.step()
    assert applied_at(s.net, low) == (block.height, CODE_APPLIED)


def test_capacity_under_splits(cfg, tasks):
    params = ConsensusParams(vote_extensions=True, g_max=3, max_beacon_rounds_per_block=3)
    s = Scenario(cfg, tasks, params=params)
    wid = s.wids[0]
    pairs = [_split(s, wid, role) for role in ("hypothesis", "derivation", "review")]
    everything = [tx for pair in pairs for tx in pair]
    s.net.validators[BYZ].propose = without(*everything)
    s.net.proposer_for = lambda height, round_: BYZ if round_ == 0 else (height + round_) % s.net.n
    s.net.step()
    s.net.validators[BYZ].propose = None
    s.net.gossip()  # the contents reach the proposer; the reports of the last commit stay split
    block = s.net.step()
    forced = block.txs[1:4]
    assert sorted(forced, key=op_id) == sorted((min(p, key=op_id) for p in pairs), key=op_id)
    assert sum(len(tx) for tx in block.txs) <= params.max_block_bytes
    assert s.net.results(block)[1][:4] == [CODE_APPLIED] * 4
    s.net.run(2)  # and the chain goes on


def test_a_byzantine_report_does_not_split_an_honest_role(cfg, tasks):
    s = Scenario(cfg, tasks)
    cp = s.checkpoint(s.wids[0], "hypothesis")
    s.net.submit(cp)
    fake = "sha256:" + "00" * 32  # lower than any real op_id

    def extend(v, block_hash, ext):
        return ext.replace(bytes.fromhex(op_id(cp)[7:]), bytes.fromhex(fake[7:]))

    s.net.validators[BYZ].extend = extend
    s.net.validators[BYZ].propose = without(cp)
    s.net.proposer_for = lambda height, round_: BYZ
    s.net.step()
    s.net.proposer_for = lambda height, round_: 1
    block = s.net.step()
    entries = [base64.b64decode(v["extension"])[32:] for v in reports_of(block)["votes"]]
    assert sum(1 for e in entries if bytes.fromhex(fake[7:]) in e) == 1
    assert block.txs[1] == cp and applied_at(s.net, cp)[1] == CODE_APPLIED


def test_a_forced_operation_for_another_role_key_is_rejected(cfg, tasks):
    """Under §5.2's assumptions this cannot happen; the check is there if it does."""
    s = Scenario(cfg, tasks)
    wid = s.wids[0]
    cp = s.checkpoint(wid, "hypothesis")
    s.net.submit(cp)
    s.net.step()
    s.net.step()  # committed: now a role key whose operation is not its own can be named
    cp2 = s.checkpoint(wid, "derivation")
    s.net.submit(cp2)
    wrong = role_key(s.grant(wid, "review"))
    keys = [v.key for v in s.net.validators]
    h = s.net.height
    votes = [_vote(s, k, _ext(s, entries=[(wrong, op_id(cp2))] if i < 2 else [])) for i, k in enumerate(keys)]
    txs = [encode_operation(s.net_id, INCLUSION_REPORTS, {"height": h, "round": s.net.commit_round, "votes": votes}), cp2]
    assert accepted_by(s.net, rebuild(s.net, h + 1, 0, 1, txs)) == []
    right = role_key(s.grant(wid, "derivation"))
    votes = [_vote(s, k, _ext(s, entries=[(right, op_id(cp2))] if i < 2 else [])) for i, k in enumerate(keys)]
    txs[0] = encode_operation(s.net_id, INCLUSION_REPORTS, {"height": h, "round": s.net.commit_round, "votes": votes})
    assert accepted_by(s.net, rebuild(s.net, h + 1, 0, 1, txs)) == [0, 1, 2, 3]


# -- §10.8 item 6.14: recovering the last extended commit -------------------------------

def _censor_once(s, cp):
    """Submit ``cp`` to everyone; the Byzantine validator proposes this height and leaves it out,
    so the extended commit of this height reports it."""
    s.net.submit(cp)
    s.net.validators[BYZ].propose = without(cp)
    s.net.proposer_for = lambda height, round_: BYZ if round_ == 0 else (height + round_) % s.net.n
    s.net.step()
    assert applied_at(s.net, cp) is None
    assert all(len(v.last_commit["votes"]) == 4 for v in s.net.validators)


def test_every_validator_is_rebuilt_from_disk_between_two_heights_and_the_next_block_still_forces(
        cfg, tasks, tmp_path):
    s = Scenario(cfg, tasks, directory=tmp_path)
    cp = s.checkpoint(s.wids[0], "hypothesis")
    _censor_once(s, cp)
    before = [(v.app.info(), v.last_commit) for v in s.net.validators]
    old = list(s.net.validators)
    for i in range(s.net.n):
        s.net.restart(i)  # a new validator, from its directory alone
    assert all(new is not o for new, o in zip(s.net.validators, old))
    assert [(v.app.info(), v.last_commit) for v in s.net.validators] == before
    assert all(not v.pool.txs() for v in s.net.validators)  # mempools are not kept
    s.net.validators[BYZ].propose = without(cp)  # the restarted Byzantine validator censors again
    s.net.submit(cp)  # the client sends it again
    block = s.net.step()
    assert block.txs[1] == cp and applied_at(s.net, cp)[1] == CODE_APPLIED
    assert [r.committed for r in s.net.rounds if r.height == block.height] == [False, True]


@pytest.mark.parametrize("point", ["decided", "finalized"])
def test_a_validator_stopped_while_committing_recovers_the_block_and_its_extended_commit(
        cfg, tasks, tmp_path, point):
    from dgi.simnet import Crash
    s = Scenario(cfg, tasks, directory=tmp_path)
    cp = s.checkpoint(s.wids[0], "hypothesis")
    stopped = []

    def fault(i, where):
        if i == 2 and where == point and not stopped:
            stopped.append(i)
            raise Crash

    s.net.fault = fault
    s.net.submit(cp)
    s.net.validators[BYZ].propose = without(cp)
    s.net.proposer_for = lambda height, round_: BYZ
    s.net.step()
    v2 = s.net.validators[2]
    assert v2.down and v2.engine.last_height() == v2.app.info()[0] + 1
    others = s.net.validators[1]
    v2 = s.net.restart(2)
    assert not v2.down
    assert v2.app.info() == others.app.info() and v2.app.last_block_hash == others.app.last_block_hash
    assert v2.last_commit == others.last_commit  # read back from its engine store
    assert len(v2.last_commit["votes"]) == 4  # it precommitted before it stopped
    v2.submit(cp)
    s.net.proposer_for = lambda height, round_: 2  # the restarted validator proposes, and forces
    block = s.net.step()
    assert block.txs[1] == cp and applied_at(s.net, cp)[1] == CODE_APPLIED


def test_only_one_validator_holds_the_extended_commit(cfg, tasks, tmp_path):
    from dgi.simnet import drop_extended_commit
    s = Scenario(cfg, tasks, directory=tmp_path)
    wid = s.wids[0]
    cp = s.checkpoint(wid, "hypothesis")
    _censor_once(s, cp)
    for i in range(3):  # lost from disk, as after a restore by state sync done offline
        drop_extended_commit(tmp_path / f"validator-{i}")
        s.net.restart(i)
        assert s.net.validators[i].last_commit is None
    s.net.submit(cp, to=[0, 1, 2])  # their mempools were lost; the client sends it again
    s.net.proposer_for = lambda height, round_: round_ % s.net.n
    block = s.net.step()
    rounds = [r for r in s.net.rounds if r.height == block.height]
    assert [(r.proposer, r.proposed, r.committed) for r in rounds] == \
        [(0, False, False), (1, False, False), (2, False, False), (3, True, True)]
    assert len(reports_of(block)["votes"]) == 4
    assert len(s.net.validators[0].last_commit["votes"]) == 4  # the validators without it still voted
    height, code = applied_at(s.net, cp)
    assert code == CODE_APPLIED and height <= s.deadline(wid, "derivation")


# -- The simulator's commit rule: a precommit counts only with a valid extension ------------

def _broken(times):
    """An extension hook that sends a malformed extension the first ``times`` rounds."""
    left = [times]

    def extend(v, block_hash, ext):
        if left[0]:
            left[0] -= 1
            return ext[:31]
        return ext
    return extend


def test_a_block_without_a_quorum_of_valid_extensions_is_not_committed(cfg, tasks):
    s = Scenario(cfg, tasks)
    h = s.net.height
    for i in (2, 3):
        s.net.validators[i].extend = _broken(1)
    s.net.proposer_for = lambda height, round_: 1
    block = s.net.step()
    rounds = [(r.accepted_power, r.valid_power, r.committed) for r in s.net.rounds if r.height == h + 1]
    assert rounds == [(4, 2, False), (4, 4, True)]  # round 0: every validator accepted, two extensions failed
    assert block.height == h + 1 and len(s.net.validators[1].last_commit["votes"]) == 4
    assert s.net.commit_round == 1


def test_a_precommit_with_an_invalid_extension_is_left_out_of_the_extended_commit(cfg, tasks):
    s = Scenario(cfg, tasks)
    s.net.validators[3].extend = _broken(10)
    block = s.net.step()
    assert [(r.valid_power, r.committed) for r in s.net.rounds if r.height == block.height] == [(3, True)]
    votes = s.net.validators[1].last_commit["votes"]
    assert sorted(v["validator"] for v in votes) == sorted(s.net.validators[i].address for i in (0, 1, 2))
    nxt = s.net.step()
    assert len(reports_of(nxt)["votes"]) == 3


# -- Unequal voting power (§14.6) ------------------------------------------------------------
#
# Powers 2, 2, 1, 1: a total of 6, so two thirds (4) and a third (2) are exact. Every case below
# comes out differently under a rule that counts validators instead of summing their power.

POWERS = [2, 2, 1, 1]


@pytest.mark.parametrize("broken, rounds", [
    ((0,), [(6, 4, False), (6, 6, True)]),     # 1, 2, 3 valid: three of four, but 4 of 6: no block
    ((2, 3), [(6, 4, False), (6, 6, True)]),   # 0, 1 valid: two of four, 4 of 6: no block
    ((3,), [(6, 5, True)]),                    # 0, 1, 2 valid: 5 of 6: committed
])
def test_a_block_commits_on_more_than_two_thirds_of_the_power_not_of_the_validators(cfg, tasks, broken, rounds):
    s = Scenario(cfg, tasks, powers=POWERS)
    h = s.net.height
    for i in broken:
        s.net.validators[i].extend = _broken(1)
    s.net.proposer_for = lambda height, round_: 1
    block = s.net.step()
    assert block.height == h + 1
    assert [(r.accepted_power, r.valid_power, r.committed) for r in s.net.rounds if r.height == h + 1] == rounds
    voters = sorted(v["validator"] for v in s.net.validators[1].last_commit["votes"])
    expected = [i for i in range(4) if i not in broken] if len(rounds) == 1 else range(4)
    assert voters == sorted(s.net.validators[i].address for i in expected)


def test_inclusion_reports_need_more_than_two_thirds_of_the_power(cfg, tasks):
    s = Scenario(cfg, tasks, powers=POWERS)
    block = s.net.validators[1].proposal(s.net.height + 1, 0, s.net.commit_round)
    payload = reports_of(block)
    by_address = {v["validator"]: v for v in payload["votes"]}
    assert len(by_address) == 4

    def votes(*indices):
        return [by_address[s.net.validators[i].address] for i in indices]

    assert accepted_by(s.net, _with_reports(s, block, {**payload, "votes": votes(1, 2, 3)})) == []  # 4 of 6
    assert accepted_by(s.net, _with_reports(s, block, {**payload, "votes": votes(0, 1)})) == []  # 4 of 6
    assert accepted_by(s.net, _with_reports(s, block, {**payload, "votes": votes(0, 1, 2)})) == [0, 1, 2, 3]  # 5


@pytest.mark.parametrize("holders, forced", [
    ([2, 3], False),  # two of four validators, but 2 of 6: exactly a third
    ([0], False),     # one validator with 2 of 6: exactly a third
    ([0, 2], True),   # 3 of 6: just above a third
])
def test_forcing_needs_more_than_a_third_of_the_power(cfg, tasks, holders, forced):
    s = Scenario(cfg, tasks, powers=POWERS)
    cp = s.checkpoint(s.wids[0], "hypothesis")
    s.net.submit(cp, to=holders)
    s.net.validators[3].propose = without(cp)
    s.net.proposer_for = lambda height, round_: 3
    s.net.step()
    h = s.net.height + 1
    reports = s.net.validators[1].proposal(h, 0, s.net.commit_round).txs[0]
    reporting = [base64.b64decode(v["extension"])[32:] != b"" for v in json.loads(reports)["payload"]["votes"]]
    assert sum(reporting) == len(holders)
    without_it = rebuild(s.net, h, 0, 1, [reports])
    with_it = rebuild(s.net, h, 0, 1, [reports, cp])
    assert accepted_by(s.net, without_it) == ([] if forced else [0, 1, 2, 3])
    assert accepted_by(s.net, with_it) == [0, 1, 2, 3]


def test_a_split_with_unequal_power_forces_only_the_operation_with_more_than_a_third(cfg, tasks):
    """The holder submits A and B for its role. A has the lower op_id and is held by validators 2
    and 3: half of the validators, but 2 of 6 power, exactly a third. Validators 0 and 1 (4 of 6)
    hold B. Counting validators would force A; summing power forces B."""
    s = Scenario(cfg, tasks, powers=POWERS)
    wid = s.wids[0]
    a, b = sorted((s.checkpoint(wid, "hypothesis"), s.checkpoint(wid, "hypothesis")), key=op_id)
    s.net.submit(a, to=[2, 3])
    s.net.submit(b, to=[0, 1])
    s.net.validators[3].propose = without(a, b)
    s.net.proposer_for = lambda height, round_: 3
    s.net.step()
    h = s.net.height + 1
    honest = s.net.validators[1].proposal(h, 0, s.net.commit_round)
    reports = honest.txs[0]
    assert honest.txs[1] == b
    assert accepted_by(s.net, rebuild(s.net, h, 0, 1, [reports, b])) == [0, 1, 2, 3]
    assert accepted_by(s.net, rebuild(s.net, h, 0, 1, [reports, a])) == []
    assert accepted_by(s.net, rebuild(s.net, h, 0, 1, [reports])) == []


def test_candidates_sum_voting_power():
    from dgi.consensus import VerifiedVote, candidates
    vals = [Validator(public_bytes(private_key(bytes([i]))), p) for i, p in enumerate(POWERS)]
    key, other = b"\x01" * 32, b"\x02" * 32
    low, high = "sha256:" + "11" * 32, "sha256:" + "22" * 32

    def votes(reports):
        return [VerifiedVote(vals[i], tuple(entries)) for i, entries in reports.items()]

    assert candidates(votes({2: [(key, low)], 3: [(key, low)]}), 6) == {}  # 2 of 6
    assert candidates(votes({0: [(key, low)]}), 6) == {}  # 2 of 6
    assert candidates(votes({0: [(key, low)], 2: [(key, low)]}), 6) == {key: low}  # 3 of 6
    # Both above a third: the lower op_id. Only one above: that one, whatever its id.
    assert candidates(votes({0: [(key, high)], 1: [(key, low)], 2: [(key, high)], 3: [(key, low)]}), 6) == \
        {key: low}
    assert candidates(votes({0: [(key, low)], 1: [(key, high)], 2: [(key, high)], 3: [(key, high)]}), 6) == \
        {key: high}
    assert candidates(votes({0: [(key, low), (other, high)], 1: [(other, high)]}), 6) == {other: high}


# -- The end of a workflow (Amendment 4, §15) ---------------------------------------------------


def _withdraw(s, wid, role):
    """The role's holder answers ``no_answer``, on the federation and on the network; the
    withdrawal is applied in the next block. Returns that block."""
    tx = s.no_answer(wid, role)
    s.fed.registry.record_withdrawal(s.fed.registry.prepare_withdrawal(json.loads(tx)["payload"]))
    s.net.submit(tx)
    block = s.net.step()
    assert applied_at(s.net, tx)[1] == CODE_APPLIED
    return block


def _grants(s, wid):
    wf = s.machine().state.workflows[wid]
    return {wf.grants[g]["capability"]["scope"]["role"]: status for g, status in wf.grant_status.items()
            if status != "revoked"}


def _no_replacement_left(s, wid, role):
    """Withdraw ``role`` until one more withdrawal would find no replacement."""
    for _ in range(10):
        request = json.loads(s.no_answer(wid, role))["payload"]
        if s.fed.registry.prepare_withdrawal(request)["result"]["outcome"] == "insufficient":
            return
        _withdraw(s, wid, role)
    raise AssertionError("the pool did not run out")


def test_a_workflow_that_ends_insufficient_closes_its_other_roles(cfg, tasks):
    """§15.2 items 1 to 3: at the end of the block, the grants still active are closed, leave the
    open grants and free room under the cap, and nothing is recorded about their nodes."""
    s = Scenario(cfg, tasks)
    wid = s.wids[0]
    _no_replacement_left(s, wid, "hypothesis")
    m = s.machine()
    others = {r: s.holder(wid, r) for r in ("derivation", "review")}
    operators = {r: m.state.workflows[wid].holder(r)["operator_id"] for r in others}
    before = {"open": m.open_role_count(), "records": copy.deepcopy(m.state.records),
              "withdrawals": dict(m.state.withdrawals_by_operator)}
    last = s.holder(wid, "hypothesis")
    cp = s.checkpoint(wid, "derivation")
    _withdraw(s, wid, "hypothesis")
    m = s.machine()
    wf = m.state.workflows[wid]
    assert wf.outcome == "insufficient" and wf.withdrawals[-1]["outcome"] == "insufficient"
    assert _grants(s, wid) == {"derivation": "closed", "review": "closed"}  # the hypothesis's are revoked
    assert not [g for g, w in m.state.open_grants.items() if w == wid]
    assert m.open_role_count() == before["open"] - 3
    records.apply_liveness(before["records"], node_id=last, reason="no_answer", height=s.net.height)
    assert m.state.records == before["records"]  # only the withdrawn node's liveness event
    last_operator = next(e["operator_id"] for e in wf.pool if e["node_id"] == last)
    assert all(m.state.withdrawals_by_operator.get(o, 0) == before["withdrawals"].get(o, 0)
               for o in operators.values() if o != last_operator)  # the withdrawn node's operator counts it
    result = s.net.validators[1].app.check_tx(cp)
    assert result.code == CODE_REJECTED and "closed" in result.log
    assert all(v.app.machine.state.workflows[wid].outcome == "insufficient" for v in s.net.validators)


def test_a_closed_role_is_not_forced(cfg, tasks):
    """§15.2 item 2: a role closed in block h is not forced in h + 1, though it was reported."""
    s = Scenario(cfg, tasks)
    wid = s.wids[0]
    _no_replacement_left(s, wid, "hypothesis")
    cp = s.checkpoint(wid, "derivation")
    end = s.no_answer(wid, "hypothesis")
    s.net.submit(cp)
    s.net.submit(end)
    s.net.validators[BYZ].propose = without(cp)
    s.net.proposer_for = lambda height, round_: BYZ
    s.net.step()
    assert applied_at(s.net, end)[1] == CODE_APPLIED and applied_at(s.net, cp) is None
    assert s.machine().state.workflows[wid].outcome == "insufficient"
    h = s.net.height + 1
    honest = s.net.validators[1].proposal(h, 0, s.net.commit_round)
    reported = [base64.b64decode(v["extension"])[32:] for v in reports_of(honest)["votes"]]
    assert sum(bytes.fromhex(op_id(cp).split(":")[1]) in e for e in reported) == 4  # reported by every validator
    assert honest.txs == (honest.txs[0],)  # the reports alone: nothing forced, and the pools let it go
    assert all(cp not in v.pool for v in s.net.validators)
    assert accepted_by(s.net, rebuild(s.net, h, 0, 1, [honest.txs[0]])) == [0, 1, 2, 3]


def _outcome(s, wid, role):
    """What a withdrawal of ``role`` would give now, without applying it."""
    request = json.loads(s.no_answer(wid, role))["payload"]
    return s.fed.registry.prepare_withdrawal(request)["result"]["outcome"]


def _derivation_takes_the_last_replacement(cfg, tasks):
    """A workflow whose derivation was just replaced by the last replacement its pool had, so that a
    withdrawal of the hypothesis now ends it, and whose hypothesis's deadline comes first. The two
    roles draw on the same spare operators, so how many hypothesis withdrawals that takes depends on
    the draw, which the workflow id seeds."""
    for task in tasks[:5]:
        for k in range(6):
            s = Scenario(cfg, [task])
            wid = s.wids[0]
            for _ in range(k):
                if _outcome(s, wid, "hypothesis") == "insufficient":
                    break
                _withdraw(s, wid, "hypothesis")
            else:
                for _ in range(3):  # so that the derivation's deadline comes after the hypothesis's
                    s.net.step()
                if _outcome(s, wid, "derivation") != "insufficient":
                    _withdraw(s, wid, "derivation")
                    if _outcome(s, wid, "hypothesis") == "insufficient":
                        return s, wid
                continue
            break
    raise AssertionError("no draw left the derivation the last replacement")


def test_two_forced_withdrawals_are_both_applied_when_the_first_ends_the_workflow(cfg, tasks):
    """§15.2 item 4 (§10.6.3 item 14): the end of a workflow takes effect at the end of the
    block, so it cannot invalidate a forced operation after it. Before Amendment 4 the second
    withdrawal was refused: its workflow had already ended."""
    s, wid = _derivation_takes_the_last_replacement(cfg, tasks)
    assert s.deadline(wid, "hypothesis") < s.deadline(wid, "derivation")
    a, b = s.no_answer(wid, "hypothesis"), s.no_answer(wid, "derivation")
    s.net.submit(a)
    s.net.submit(b)
    s.net.validators[BYZ].propose = without(a, b)
    s.net.proposer_for = lambda height, round_: BYZ if round_ == 0 else (height + round_) % s.net.n
    s.net.step()
    block = s.net.step()
    assert block.txs[1:3] == (a, b)  # forced, the one that ends the workflow first
    assert s.net.results(block)[1][:3] == [CODE_APPLIED] * 3
    wf = s.machine().state.workflows[wid]
    assert [w["outcome"] for w in wf.withdrawals[-2:]] == ["insufficient", wf.withdrawals[-1]["outcome"]]
    assert wf.outcome == "insufficient"
    assert "active" not in wf.grant_status.values()
    assert not [g for g, w in s.machine().state.open_grants.items() if w == wid]


# -- §11.7 items 3 and 4 --------------------------------------------------------------------

def test_two_forced_withdrawals_in_one_block_are_both_applied(cfg, tasks):
    s = Scenario(cfg, tasks)
    wid = s.wids[0]
    a, b = s.no_answer(wid, "hypothesis"), s.no_answer(wid, "derivation")
    assert set(json.loads(a)["payload"]) == {"body", "signature"}  # the request alone (§11.2)
    s.net.submit(a)
    s.net.submit(b)
    s.net.validators[BYZ].propose = without(a, b)
    s.net.proposer_for = lambda height, round_: BYZ if round_ == 0 else (height + round_) % s.net.n
    s.net.step()
    block = s.net.step()
    assert set(block.txs[1:3]) == {a, b}
    assert s.net.results(block)[1][:3] == [CODE_APPLIED] * 3
    wf = s.machine().state.workflows[wid]
    assert [w["reason"] for w in wf.withdrawals] == ["no_answer", "no_answer"]
    entries = [e for e in s.machine().entries if e["entry"]["operation"] == "recordWithdrawal"]
    assert all({"result", "grants"} <= set(e["entry"]["payload"]) for e in entries[-2:])  # full in the log


def test_a_proposer_without_a_forced_operation_is_rejected_and_a_later_round_includes_it(cfg, tasks):
    s = Scenario(cfg, tasks)
    wid = s.wids[0]
    cp = s.checkpoint(wid, "hypothesis")
    s.net.submit(cp, to=[0, 1, 2])  # validator 3 never received it
    s.net.validators[BYZ].propose = without(cp)
    order = iter([BYZ, 3, 1])
    s.net.proposer_for = lambda height, round_: next(order)
    s.net.step()
    block = s.net.step()
    rounds = [r for r in s.net.rounds if r.height == block.height]
    assert [(r.proposer, r.committed) for r in rounds] == [(3, False), (1, True)]
    height, code = applied_at(s.net, cp)
    assert code == CODE_APPLIED and height <= s.deadline(wid, "derivation")



# -- §10.8 item 6.12 (§11.5 Revision 6): a forced publishAnswer ----------------------------

def test_a_censoring_proposer_cannot_make_a_node_miss_its_answer_deadline(cfg, tasks):
    """Every honest validator holds a ``publishAnswer`` before its first precommit; the Byzantine
    proposer leaves it out. Its block is rejected, and the answer is applied below its answer
    deadline, so it is not recorded as missed."""
    from dgi.registry import build_publish_answer

    s = Scenario(cfg, tasks)
    wid = s.wids[0]
    cps = [s.checkpoint(wid, role) for role in ("hypothesis", "derivation", "review")]
    for cp in cps:
        s.net.submit(cp)
    while not all(applied_at(s.net, cp) for cp in cps):
        s.net.step()
    cr = s.machine().state.workflows[wid].checks
    assert cr["closed_at"] == s.net.height  # the review closed the last role: answers are now owed
    role = cr["answer_roles"]["hypothesis"]
    text = s.fed.store.get(role["content_hash"]).decode("utf-8")
    tx = encode_operation(s.net_id, "publishAnswer",
                          build_publish_answer(s.net_id, workflow_id=wid, role="hypothesis", text=text))
    assert all(r.applied for r in s.net.submit(tx))
    s.net.validators[BYZ].propose = without(tx)
    s.net.proposer_for = lambda height, round_: (BYZ + round_) % s.net.n
    s.net.step()  # reported in this block's extensions; the Byzantine proposer leaves it out, unforced
    assert applied_at(s.net, tx) is None
    block = s.net.step()  # forced: the Byzantine proposal is rejected, the next round's includes it
    rounds = [r for r in s.net.rounds if r.height == block.height]
    assert [(r.proposer, r.committed) for r in rounds] == [(BYZ, False), ((BYZ + 1) % 4, True)]
    assert operations(block)[:2] == [INCLUSION_REPORTS, "publishAnswer"]
    height, code = applied_at(s.net, tx)
    assert code == CODE_APPLIED and height < cr["answer_deadline"]
    for v in s.net.validators:
        answers = v.app.machine.state.workflows[wid].checks
        assert "hypothesis" in answers["answers"] and "hypothesis" not in answers["missed"]
    assert len({v.app.info()[1] for v in s.net.validators}) == 1


# -- Amendment 17, §34.5 check 6: forcing and recovery across a change of the set ---------------------

def test_reports_are_checked_against_the_set_that_signed_them_across_an_exit(cfg, tasks):
    from dgi.consensus import ReportsError, verify_reports
    from dgi.registry import CODE_APPLIED
    from dgi.validators import build_exit

    s = Scenario(cfg, tasks, operators=True)
    net = s.net
    leaving = 3
    key = net.validators[leaving].app.machine.state.validators
    vkey = net.consensus_key(leaving).public
    exit_tx = encode_operation(s.net_id, "exitValidator", build_exit(
        s.net_id, operator_id=net.validator_operator(leaving), operator_key=net.operator_key(leaving),
        validator_key=vkey, last_change=key[vkey]["last_change"]))
    assert all(r.applied for r in net.submit(exit_tx))
    exited = net.step()
    h = exited.height
    assert applied_at(net, exit_tx) == (h, CODE_APPLIED)
    assert net.power_at(net.validators[leaving], h + 1) == 1 and net.power_at(net.validators[leaving], h + 2) == 0
    cp = s.checkpoint(s.wids[0], "hypothesis")
    assert all(r.applied for r in net.submit(cp))
    net.validators[BYZ].propose = without(cp)
    net.proposer_for = lambda height, round_: (BYZ + round_) % net.n
    signed = net.step()  # h + 1: signed by the set with the leaving validator; its proposer leaves cp out
    assert signed.height == h + 1 and applied_at(net, cp) is None
    forced = net.step()  # h + 2: the leaving validator has no power, and its report still counts
    assert forced.height == h + 2
    assert operations(forced)[:2] == [INCLUSION_REPORTS, "recordCheckpoint"] and forced.txs[1] == cp
    assert net.results(forced)[0][0] == CODE_APPLIED
    reports = reports_of(forced)
    leaving_address = net.validators[leaving].address
    assert leaving_address in {v["validator"] for v in reports["votes"]}
    app = net.validators[1].app
    with pytest.raises(ReportsError, match="not in the validator set"):  # the set at h + 2 did not sign them
        verify_reports(app.genesis, reports, height=h + 1, commit_round=reports["round"],
                       block_hash=signed.hash, validators=app.validator_set(h + 2))
    net.validators[BYZ].propose = None
    net.proposer_for = lambda height, round_: (height + round_) % 3  # the three left take turns
    net.run(3)
    assert len({v.app.info()[1] for v in net.validators}) == 1


def test_a_recovery_certificate_is_checked_against_the_set_at_its_stop_point():
    from dgi.consensus import (
        Recovery,
        ReportsError,
        ValidatorSet,
        certificate,
        make_recovery_vote,
        verify_certificate,
    )

    keys = [private_key(f"stop-point/{i}".encode()) for i in range(4)]
    g = Genesis("c", tuple(Validator(public_bytes(k), p) for k, p in zip(keys, [3, 1, 1, 1])),
                ConsensusParams(vote_extensions=True))
    stop = {"number": 1, "height": 9, "block_hash": "sha256:" + "11" * 32, "app_hash": "sha256:" + "22" * 32}
    restart = replace(g, recoveries=(Recovery(**stop),))
    cert = certificate(restart, [make_recovery_vote(keys[i], restart, encode_extension(stop["block_hash"], []))
                                 for i in (1, 2, 3)])
    with pytest.raises(ReportsError, match="not more than two thirds"):  # 3 of 6 under the genesis's set
        verify_certificate(restart, cert)
    # At the stop point validator 0 had exited: 3 of 3.
    at_stop = ValidatorSet(tuple(Validator(public_bytes(k), 1) for k in keys[1:]))
    assert len(verify_certificate(restart, cert, validators=at_stop)) == 3
    with_exited = certificate(restart, [make_recovery_vote(keys[i], restart, encode_extension(stop["block_hash"], []))
                                        for i in (0, 1, 2, 3)])
    with pytest.raises(ReportsError, match="not in the validator set"):
        verify_certificate(restart, with_exited, validators=at_stop)

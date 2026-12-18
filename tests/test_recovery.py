"""Recovery when no validator holds the last extended commit (ADR 0007 §16, Amendment 5), on the
simulated network.

The chain stops. It resumes only with a recovery certificate: recovery votes from validators with
more than two thirds of the power, each for the same stop point (block H and its app hash) and
restart configuration, each with a fresh extension. The first block after the restart must start
with the certificate, and forces as inclusion reports do; no block is ever made without forcing.
"""
# The fixtures cfg and tasks come from test_forced_inclusion, and tests name them as parameters.
# ruff: noqa: F811

from __future__ import annotations

import base64
import itertools
import json
import sqlite3
from dataclasses import replace

import pytest
from test_forced_inclusion import (  # noqa: F401  (cfg and tasks are fixtures)
    BYZ,
    Scenario,
    _censor_once,
    _vote,
    _with_reports,
    accepted_by,
    applied_at,
    cfg,
    operations,
    rebuild,
    reports_of,
    tasks,
    without,
)

from dgi.consensus import (
    ConsensusParams,
    Genesis,
    Recovery,
    ReportsError,
    Validator,
    certificate,
    encode_extension,
    genesis_hash,
    make_recovery_vote,
    make_vote,
    private_key,
    public_bytes,
    recovery_equivocations,
    recovery_sign_bytes,
    verify_certificate,
    verify_reports,
)
from dgi.orderer import RecoveryError
from dgi.registry import CODE_APPLIED, INCLUSION_REPORTS
from dgi.simnet import PACKAGE, SIGNED, RecoveryRefused, drop_extended_commit


def _stop(s, directory):
    """Every validator loses the extended commit of the last height (§10.6.7 item 4): none can
    propose, and no block is made."""
    for i in range(s.net.n):
        drop_extended_commit(directory / f"validator-{i}")
        s.net.restart(i)
        assert s.net.validators[i].last_commit is None
    with pytest.raises(RuntimeError, match="no block committed"):
        s.net.step()


def _restart_config(s, **recovery):
    """The restart configuration the procedure would make now, with ``recovery`` changed."""
    app = s.net.validators[1].app
    height, app_hash = app.info()
    fields = {"number": 1, "height": height, "block_hash": app.last_block_hash, "app_hash": app_hash, **recovery}
    return replace(s.net.genesis, recoveries=(Recovery(**fields),))


@pytest.fixture
def stopped(cfg, tasks, tmp_path):
    """A stopped chain whose roles are open; the client has sent a checkpoint again to every
    validator, as mempools were lost."""
    s = Scenario(cfg, tasks, directory=tmp_path)
    wid = s.wids[0]
    cp = s.checkpoint(wid, "hypothesis")
    deadline = s.deadline(wid, "hypothesis")
    _stop(s, tmp_path)
    assert all(r.applied for r in s.net.submit(cp))
    return s, cp, deadline, tmp_path


# -- The chain resumes only with a certificate, and the first block forces -------------------


def test_a_certificate_resumes_the_chain_and_its_first_block_forces(stopped):
    s, cp, deadline, _ = stopped
    h = s.net.height
    assert s.deadline(s.wids[0], "hypothesis") == deadline  # no height passed while it was stopped
    cert = s.net.recover()
    assert all(r.applied for r in s.net.submit(cp))  # mempools are lost again at the restart: sent again
    assert (cert["recovery"], cert["height"], len(cert["votes"])) == (1, h, 4)
    assert all(v.genesis.recovery.number == 1 and v.certificate == cert for v in s.net.validators)
    s.net.validators[BYZ].propose = without(cp)  # the restart cleared the hooks
    s.net.proposer_for = lambda height, round_: BYZ if round_ == 0 else 1
    start = len(s.net.rounds)
    block = s.net.step()
    assert block.height == h + 1
    rounds = s.net.rounds[start:]
    assert [(r.proposer, r.committed) for r in rounds] == [(BYZ, False), (1, True)]
    assert operations(block)[:2] == [INCLUSION_REPORTS, "recordCheckpoint"]
    assert reports_of(block) == cert and block.txs[1] == cp
    height, code = applied_at(s.net, cp)
    assert code == CODE_APPLIED and height <= deadline
    s.net.proposer_for = lambda height, round_: (height + round_) % s.net.n
    after = s.net.step()  # and the chain goes on with ordinary reports
    assert set(reports_of(after)) == {"height", "round", "votes"}
    assert len({v.app.info()[1] for v in s.net.validators}) == 1


def test_the_first_block_after_a_recovery_must_carry_the_certificate(stopped):
    """No exception for the first block after a restart (§16.2 item 5): without the certificate,
    or with ordinary reports in its place, freshly and validly signed, it is rejected."""
    s, cp, _, _ = stopped
    cert = s.net.recover()
    s.net.submit(cp)
    h = s.net.height
    honest = s.net.validators[1].proposal(h + 1, 0, s.net.commit_round)
    assert reports_of(honest) == cert and honest.txs[1] == cp
    assert accepted_by(s.net, honest) == [0, 1, 2, 3]
    assert accepted_by(s.net, rebuild(s.net, h + 1, 0, 1, [])) == []
    assert accepted_by(s.net, rebuild(s.net, h + 1, 0, 1, [cp])) == []
    assert accepted_by(s.net, rebuild(s.net, h + 1, 0, 1, [honest.txs[0]])) == []  # forcing still applies
    ext = encode_extension(s.net.validators[1].app.last_block_hash, [])
    ordinary = {"height": h, "round": s.net.commit_round,
                "votes": [_vote(s, v.key, ext, height=h) for v in s.net.validators]}
    assert accepted_by(s.net, _with_reports(s, honest, ordinary)) == []


def test_a_certificate_is_refused_at_any_other_height(stopped):
    s, cp, _, _ = stopped
    cert = s.net.recover()
    s.net.submit(cp)
    s.net.step()
    block = s.net.validators[2].proposal(s.net.height + 1, 0, s.net.commit_round)
    assert accepted_by(s.net, block) == [0, 1, 2, 3]
    assert accepted_by(s.net, _with_reports(s, block, cert)) == []


# -- What a certificate must show ---------------------------------------------------------------


def test_a_certificate_needs_more_than_two_thirds_of_the_power(cfg, tasks, tmp_path):
    s = Scenario(cfg, tasks, directory=tmp_path, powers=[2, 2, 1, 1])
    _stop(s, tmp_path)
    by_address = {v.address: v.index for v in s.net.validators}

    def only(*indices):
        return lambda votes: [v for v in votes if by_address[v["validator"]] in indices]

    for indices in ((1, 2, 3), (0, 1)):  # three of four validators, then two: 4 of 6 power either way
        with pytest.raises(RecoveryError, match="not more than two thirds"):
            s.net.recover(assemble=only(*indices))
        assert s.net.genesis.recovery is None
        with pytest.raises(RuntimeError, match="no block committed"):
            s.net.step()  # still stopped
    cert = s.net.recover(assemble=only(0, 1, 2))  # 5 of 6
    assert len(cert["votes"]) == 3
    block = s.net.step()
    assert reports_of(block) == cert
    four = {**cert, "votes": [v for v in cert["votes"] if by_address[v["validator"]] != 0]}
    with pytest.raises(ReportsError, match="not more than two thirds"):
        verify_certificate(s.net.genesis, four)


def test_a_certificate_must_name_this_restart_and_the_block_each_validator_committed(stopped):
    s, cp, _, _ = stopped
    cert = s.net.recover()
    s.net.submit(cp)
    h = s.net.height
    honest = s.net.validators[1].proposal(h + 1, 0, s.net.commit_round)
    other = "sha256:" + "ab" * 32
    for bad in ({"block_hash": other}, {"app_hash": other}, {"config_hash": other}, {"recovery": 2},
                {"height": h - 1}, {"recovery": True}):
        assert accepted_by(s.net, _with_reports(s, honest, {**cert, **bad})) == [], bad
    votes = cert["votes"]
    outsider = make_recovery_vote(private_key(b"not a validator"), s.net.genesis,
                                  base64.b64decode(votes[0]["extension"]))
    misdirected = make_recovery_vote(s.net.validators[1].key, s.net.genesis, encode_extension(other, []))
    for bad in ([votes[0], {**votes[1], "signature": votes[2]["signature"]}, votes[2], votes[3]],
                votes + [outsider], [votes[0], votes[1], votes[2], votes[2]],
                [votes[0], misdirected, votes[2], votes[3]]):
        assert accepted_by(s.net, _with_reports(s, honest, {**cert, "votes": bad})) == []
    # A validator checks the stop point against its own committed block, not only the certificate's.
    with pytest.raises(ReportsError, match="this validator committed"):
        verify_certificate(s.net.genesis, cert, block_hash=other)
    with pytest.raises(ReportsError, match="height"):  # exactly an int (no block can carry a float anyway)
        verify_certificate(s.net.genesis, {**cert, "height": float(h)})


def test_recovery_votes_and_extension_signatures_cannot_stand_for_each_other(stopped):
    """§16.2 item 3: a recovery vote's sign bytes are its own."""
    s, _, _, _ = stopped
    cert = s.net.recover()
    g = s.net.genesis
    h, block_hash = cert["height"], cert["block_hash"]
    sign = recovery_sign_bytes(chain_id=g.chain_id, recovery=1, height=h, block_hash=block_hash,
                               app_hash=cert["app_hash"], config_hash=cert["config_hash"], extension=b"")
    assert sign[0] == 0 and len(sign) > 1  # CometBFT's sign bytes that start with 0 are that byte alone
    with pytest.raises(ReportsError, match="does not verify"):  # recovery votes as ordinary reports
        verify_reports(g, {"height": h, "round": 0, "votes": cert["votes"]}, height=h, commit_round=0,
                       block_hash=block_hash)
    ext = base64.b64decode(cert["votes"][0]["extension"])
    precommits = [make_vote(v.key, ext, h, 0, g.chain_id) for v in s.net.validators]
    with pytest.raises(ReportsError, match="does not verify"):  # extension signatures as recovery votes
        verify_certificate(g, {**cert, "votes": precommits})


def test_byzantine_recovery_votes_or_assembler_cannot_drop_a_forced_operation(stopped):
    """Whoever assembles the certificate chooses which votes go in, as a proposer chooses the
    votes of its reports; any choice with more than two thirds of the power holds honest votes
    with more than a third, so the operation is still forced."""
    s, cp, _, _ = stopped
    s.net.validators[BYZ].recover = lambda v, ext: ext[:32]  # its recovery vote reports nothing
    by_address = {v.address: v.index for v in s.net.validators}
    cert = s.net.recover(assemble=lambda votes: [v for v in votes if by_address[v["validator"]] in (BYZ, 1, 2)])
    s.net.submit(cp)
    reporting = [by_address[v["validator"]] for v in cert["votes"] if len(base64.b64decode(v["extension"])) > 32]
    assert sorted(reporting) == [1, 2]
    block = s.net.validators[3].proposal(s.net.height + 1, 0, s.net.commit_round)
    assert block.txs[1] == cp
    assert accepted_by(s.net, replace(block, txs=block.txs[:1])) == []


# -- The stop point, one vote per recovery number, and the package ---------------------------


def test_without_agreement_on_the_stop_point_the_chain_stays_stopped(stopped):
    s, _, _, _ = stopped
    s.net.validators[2].down = s.net.validators[3].down = True  # half the power is not there
    with pytest.raises(RecoveryError, match="stays stopped"):
        s.net.recover()
    assert s.net.genesis.recovery is None
    s.net.restart(2)
    s.net.restart(3)
    assert s.net.recover()["recovery"] == 1


def test_a_validator_signs_only_for_the_block_it_committed(stopped):
    s, _, _, _ = stopped
    v = s.net.validators[1]
    h = v.app.info()[0]
    for bad in ({"height": h - 1}, {"block_hash": "sha256:" + "ab" * 32}, {"app_hash": "sha256:" + "cd" * 32}):
        with pytest.raises(RecoveryRefused, match="not the restart's"):
            v.recovery_vote(_restart_config(s, **bad))


def test_a_validator_signs_one_recovery_vote_per_recovery_number(stopped):
    s, _, _, _ = stopped
    a = _restart_config(s)
    b = _restart_config(s, block_hash="sha256:" + "ab" * 32)  # recovery 1 again, at another stop point
    assert genesis_hash(a) != genesis_hash(b)
    with pytest.raises(RecoveryRefused, match="not the restart's"):
        s.net.validators[2].recovery_vote(b)  # one that has not signed checks the stop point
    v = s.net.validators[1]
    vote = v.recovery_vote(a)
    assert v.recovery_vote(a) == vote  # asked again for the same restart: the same vote
    with pytest.raises(RecoveryRefused, match="already signed recovery 1"):
        v.recovery_vote(b)
    v = s.net.restart(1)  # kept on disk
    with pytest.raises(RecoveryRefused, match="already signed recovery 1"):
        v.recovery_vote(b)


def test_two_certificates_for_one_recovery_number_need_a_validator_to_sign_twice():
    """§16.2 item 4: any two sets with more than two thirds of the power share more than a third,
    so with fewer than a third Byzantine there is one certificate per recovery number; and two
    certificates show who signed both."""
    powers = [2, 2, 1, 1]
    keys = [private_key(bytes([i])) for i in range(4)]
    total = sum(powers)
    quorums = [set(c) for n in range(1, 5) for c in itertools.combinations(range(4), n)
               if 3 * sum(powers[i] for i in c) > 2 * total]
    for q1, q2 in itertools.product(quorums, repeat=2):
        assert 3 * sum(powers[i] for i in q1 & q2) > total
    g = Genesis("c", tuple(Validator(public_bytes(k), p) for k, p in zip(keys, powers)),
                ConsensusParams(vote_extensions=True))
    stop = {"number": 1, "height": 9, "block_hash": "sha256:" + "11" * 32, "app_hash": "sha256:" + "22" * 32}
    a = replace(g, recoveries=(Recovery(**stop),))
    b = replace(g, recoveries=(Recovery(**{**stop, "block_hash": "sha256:" + "33" * 32}),))
    cert_a = certificate(a, [make_recovery_vote(keys[i], a, encode_extension(a.recovery.block_hash, []))
                             for i in (0, 1, 2)])
    cert_b = certificate(b, [make_recovery_vote(keys[i], b, encode_extension(b.recovery.block_hash, []))
                             for i in (0, 1, 3)])
    assert recovery_equivocations((a, cert_a), (b, cert_b)) == sorted(Validator(public_bytes(keys[i]), 1).address
                                                                      for i in (0, 1))
    assert recovery_equivocations((a, cert_a), (a, cert_a)) == []


def test_a_validator_restarted_after_the_recovery_still_proposes_its_first_block(stopped):
    s, cp, _, directory = stopped
    cert = s.net.recover()
    v = s.net.restart(2)
    assert v.certificate == cert
    v.submit(cp)
    s.net.proposer_for = lambda height, round_: 2
    block = s.net.step()
    assert reports_of(block) == cert and block.txs[1] == cp
    package = json.loads((directory / "validator-3" / PACKAGE).read_text())
    (directory / "validator-3" / PACKAGE).write_text(json.dumps({**package, "config_hash": "sha256:" + "0" * 64}))
    with pytest.raises(RecoveryError, match="another restart configuration"):
        s.net.restart(3)


def test_a_second_recovery_takes_the_next_number(stopped):
    s, cp, _, directory = stopped
    first = s.net.recover()
    s.net.submit(cp)
    s.net.run(2)
    _stop(s, directory)
    second = s.net.recover()
    assert (second["recovery"], second["height"]) == (2, first["height"] + 2)
    block = s.net.step()
    assert reports_of(block) == second
    with pytest.raises(ReportsError, match="recovery"):
        verify_certificate(s.net.genesis, first)  # recovery 1's certificate is not recovery 2's
    verify_certificate(s.net.genesis.restart(1), first)  # it stays valid for its own configuration
    s.net.restart(0)  # and every block replays, the first after each recovery included


# -- No recovery while the extended commit can be produced (§16.2, Revision 1) ----------------


def _lose(s, directory, indices):
    for i in indices:
        drop_extended_commit(directory / f"validator-{i}")
        s.net.restart(i)
        assert s.net.validators[i].last_commit is None


def _signed_nothing(directory, n):
    return not any((directory / f"validator-{i}" / SIGNED).exists() for i in range(n))


def test_a_validator_that_holds_the_extended_commit_does_not_sign_a_recovery_vote(cfg, tasks, tmp_path):
    s = Scenario(cfg, tasks, directory=tmp_path)
    _censor_once(s, s.checkpoint(s.wids[0], "hypothesis"))
    restart = _restart_config(s)
    v = s.net.validators[2]
    assert v.extended_commit_of(s.net.height) == v.last_commit
    with pytest.raises(RecoveryRefused, match="holds the extended commit"):
        v.recovery_vote(restart)  # at the stop point, with its app hash, and nothing signed before
    assert _signed_nothing(tmp_path, s.net.n)  # a refusal is not a vote: nothing is kept
    _lose(s, tmp_path, [2])
    vote = s.net.validators[2].recovery_vote(restart)  # without it, the same validator signs
    assert vote["validator"] == v.address


def test_a_stored_extended_commit_that_does_not_verify_is_as_good_as_lost(cfg, tasks, tmp_path):
    s = Scenario(cfg, tasks, directory=tmp_path)
    _censor_once(s, s.checkpoint(s.wids[0], "hypothesis"))
    db = sqlite3.connect(tmp_path / "validator-2" / "engine.sqlite")
    with db:
        height, record = db.execute("SELECT height, record FROM blocks ORDER BY height DESC LIMIT 1").fetchone()
        data = json.loads(record)
        data["extended_commit"]["votes"] = data["extended_commit"]["votes"][:2]  # corrupt: under the quorum
        db.execute("UPDATE blocks SET record = ? WHERE height = ?", (json.dumps(data, sort_keys=True), height))
    db.close()
    v = s.net.restart(2)
    assert v.last_commit is not None and v.extended_commit_of(s.net.height) is None
    assert v.recovery_vote(_restart_config(s))["validator"] == v.address


def test_no_recovery_while_one_validator_holds_the_extended_commit(cfg, tasks, tmp_path):
    """§10.6.7 item 3: one holder is enough, so the procedure stops at step 0, nobody signs, and
    the holder's block forces the operation the extended commit reports."""
    s = Scenario(cfg, tasks, directory=tmp_path)
    wid = s.wids[0]
    cp = s.checkpoint(wid, "hypothesis")
    deadline = s.deadline(wid, "hypothesis")
    _censor_once(s, cp)
    _lose(s, tmp_path, [0, 1, 2])
    with pytest.raises(RecoveryError, match=r"held \(validator 3\)"):
        s.net.recover()
    assert s.net.genesis.recovery is None and _signed_nothing(tmp_path, s.net.n)
    s.net.submit(cp, to=[0, 1, 2])  # their mempools were lost; the client sends it again
    s.net.proposer_for = lambda height, round_: round_ % s.net.n
    block = s.net.step()
    assert [r.proposer for r in s.net.rounds if r.height == block.height and r.committed] == [3]
    assert set(reports_of(block)) == {"height", "round", "votes"} and len(reports_of(block)["votes"]) == 4
    assert block.txs[1] == cp
    height, code = applied_at(s.net, cp)
    assert code == CODE_APPLIED and height <= deadline


def test_a_holder_that_is_down_does_not_stop_the_recovery(cfg, tasks, tmp_path):
    """A holder that cannot answer cannot object. Once the recovery is made its extended commit
    no longer counts: restarted under the configuration, it makes the first block from the
    certificate, and its old commit is not accepted in place of it."""
    s = Scenario(cfg, tasks, directory=tmp_path)
    cp = s.checkpoint(s.wids[0], "hypothesis")
    _censor_once(s, cp)
    old = s.net.validators[3].last_commit
    _lose(s, tmp_path, [0, 1, 2])
    s.net.validators[3].down = True
    cert = s.net.recover()
    assert len(cert["votes"]) == 3
    v3 = s.net.validators[3]
    assert not v3.down and v3.last_commit == old and v3.certificate == cert
    s.net.submit(cp)
    block = v3.proposal(s.net.height + 1, 0, s.net.commit_round)
    assert reports_of(block) == cert and block.txs[1] == cp
    assert accepted_by(s.net, block) == [0, 1, 2, 3]
    assert accepted_by(s.net, _with_reports(s, block, old)) == []


def test_only_an_extended_commit_that_verifies_stops_a_recovery(cfg, tasks, tmp_path):
    """§16.2 item 7, step 0: a commit someone brings stops the recovery only if it verifies for
    block H; one said to exist, forged, from another round or under the quorum does not."""
    s = Scenario(cfg, tasks, directory=tmp_path)
    _censor_once(s, s.checkpoint(s.wids[0], "hypothesis"))
    kept = json.loads(json.dumps(s.net.validators[0].last_commit))  # a copy someone kept elsewhere
    _stop(s, tmp_path)
    with pytest.raises(RecoveryError, match=r"held \(someone else\)"):
        s.net.recover(presented=[kept])
    assert s.net.genesis.recovery is None and _signed_nothing(tmp_path, s.net.n)
    votes = kept["votes"]
    swapped = [{**votes[0], "signature": votes[1]["signature"]}, *votes[1:]]
    forged = [
        "I hold it",
        {**kept, "votes": swapped},
        {**kept, "votes": votes[:2]},
        {**kept, "round": kept["round"] + 1},
        {**kept, "height": kept["height"] - 1},
        {**kept, "round": float(kept["round"])},
    ]
    cert = s.net.recover(presented=forged)
    assert cert["recovery"] == 1 and len(cert["votes"]) == 4

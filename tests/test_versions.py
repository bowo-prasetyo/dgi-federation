"""New versions of the software (ADR 0016 §3.3, checks 17 to 19 of §6): how one is proposed and when it starts, and what a
node does that doesn't know it. ``tests/test_cometbft_versions.py`` has the same with a second release on CometBFT nodes."""

from __future__ import annotations

import random

import pytest
from test_rule_changes import (
    ALL_M,
    ALL_V,
    NEW_TEXT,
    TIMES,
    Voting,
    alike,
    copy_of,
    go_on,
)
from test_validators import NET

from dgi import environment, versions
from dgi.canonical import hash_value
from dgi.gateway.source import OrdererSource
from dgi.orderer import (
    Application,
    Block,
    BlockStore,
    Mempool,
    NodeStopped,
    RecoveryError,
    SingleValidatorOrderer,
    encode_operation,
    recheck,
)
from dgi.rule_changes import PROPOSE, READY, VERSION, build_ready, change_id
from dgi.snapshot import encode_metadata
from dgi.validators import _signed
from dgi.versions import FIRST, UnknownVersion

SOURCE, OTHER, ENV = hash_value("the source of a release"), hash_value("the source of another"), environment.pinned()


@pytest.fixture(autouse=True)
def as_a_validator():
    """These tests are validators, which need protobuf; CI's Python jobs don't have it (``tests/test_environment.py`` covers that)."""
    has = {"protobuf": environment.LIBRARIES["protobuf"], **environment.installed()}
    with pytest.MonkeyPatch.context() as m:  # its own: a test may undo its patches
        m.setattr(environment, "installed", lambda: has)
        yield


TWO = {"number": 2, "source_hash": SOURCE, "environment": ENV}
WAIT = TIMES["rule_wait"]


@pytest.fixture
def knows(monkeypatch):
    """Make this process a release that knows these versions: the one that ``TWO`` names, unless ``running`` says another."""
    def set_to(*numbers: int, running: str = SOURCE, stands_for: tuple[str, ...] = ()) -> None:
        monkeypatch.setattr(versions, "RUNNING", running)
        monkeypatch.setattr(versions, "KNOWN", {n: stands_for if n > 1 else () for n in numbers})
    set_to(1, 2)
    return set_to


class Versions(Voting):
    def names(self, by: str = "m-0", **kw) -> dict:
        return self.proposal(by, [{"name": VERSION, "from": self.m.rule(VERSION), "to": {**TWO, **kw}}])

    def accepted(self, **kw) -> str:
        """Version 2, accepted: it waits."""
        payload = self.names(**kw)
        self.ok((PROPOSE, payload))
        cid = change_id(payload["body"])
        self.accept(cid)
        return cid

    def says_ready(self, cid: str, op: str, ready: bool = True, number: int | None = None,
                   version: dict = TWO) -> tuple[str, dict]:
        number = self.open[cid]["ready"].get(op, {"number": 0})["number"] + 1 if number is None else number
        return READY, build_ready(NET, operator_id=op, operator_key=self.okey(op), change_id=cid, number=number, version=version,
                                  ready=ready)

    def ready(self, cid: str, *ops: str, ready: bool = True, version: dict = TWO) -> None:
        self.ok(*[self.says_ready(cid, op, ready, version=version) for op in ops])


# -- how it is proposed --------------------------------------------------------------------------------------------------------

def test_a_version_is_the_next_one_and_alone_in_its_proposal(knows):
    c = Versions()
    assert c.m.version == 1 and c.m.rule(VERSION) == FIRST
    c.refused(PROPOSE, c.names(number=3), "the next version is 2")
    for number in (1, 0, True, "2", None):
        c.refused(PROPOSE, c.names(number=number), "a version is")
    for bad in ({"source_hash": None}, {"source_hash": "sha256:x"}, {"environment": None}, {"environment": {}}, {"more": 1},
                {"environment": {**ENV, "python": 3}}, {"environment": {**ENV, "libraries": {}}},
                {"environment": {**ENV, "libraries": {"sympy": 1}}}, {"environment": {**ENV, "pythonhashseed": "1"}},
                {"environment": {**ENV, "numpy": "1"}}):
        c.refused(PROPOSE, c.names(**bad), "a version is")
    for to in (2, NEW_TEXT, [TWO], None):
        c.refused(PROPOSE, c.proposal(changes=[{"name": VERSION, "from": FIRST, "to": to}]), "a version is")
    c.refused(PROPOSE, c.proposal(changes=[{"name": VERSION, "from": {**FIRST, "number": 2}, "to": TWO}]), "isn't")
    c.refused(PROPOSE, c.proposal(changes=[*c.change(constitution=NEW_TEXT), *c.names()["body"]["changes"]]), "alone in its proposal")
    good = c.names(environment={**ENV, "libraries": {**ENV["libraries"], "numpy": "2.0"}})  # a later release may need more
    assert good["body"]["kind"] == "rule"
    c.ok((PROPOSE, good))


def test_it_starts_after_the_wait_when_enough_are_ready(knows):
    c = Versions()
    cid = c.accepted()
    at = c.open[cid]["effective_at"]
    assert c.open[cid]["ready_by"] == at + WAIT
    c.ready(cid, *ALL_V[:5])
    c.pass_until(at - 1)
    assert c.m.version == 1 and c.m.version_next(at) == TWO
    c.m._rules_broken = lambda *_: "it no longer fits"
    assert c.m.version_next(at) == FIRST  # as it would end then
    del c.m._rules_broken
    c.ok()
    assert c.m.version == 2 and c.m.version_now() == TWO and c.m.state.rules_in_force[VERSION] == [[0, FIRST], [at, TWO]]
    assert c.event() == ("in_force", cid, None) and cid not in c.open and c.m.params == c.params
    c.refused(PROPOSE, c.names(), "the next version is 3")
    knows(1, 2, 3)
    c.ok((PROPOSE, c.names(number=3)))


# -- check 18: enough of them, and in time ------------------------------------------------------------------------------------------

def test_exactly_two_thirds_are_not_enough_and_one_more_is(knows):
    c = Versions()
    cid = c.accepted()
    at = c.open[cid]["effective_at"]
    c.ready(cid, *ALL_V[:4])  # 40 of 60
    c.pass_until(at + 2)
    assert c.m.version == 1 and c.m.ready_tally(c.open[cid], c.height) == {
        "ready": 40, "of": 60, "enough": False, "not_ready": ["op-4", "op-5"]}
    assert c.m.version_next(c.height + 1) == FIRST
    c.ready(cid, "op-4")
    assert c.m.version == 1 and c.m.version_next(c.height + 1) == TWO  # from the next block on
    c.ok()
    assert c.m.version == 2 and c.m.state.rules_in_force[VERSION][-1] == [at + 4, TWO]


@pytest.mark.parametrize("last", [True, False])
def test_after_its_time_it_ends_and_can_be_proposed_again(knows, last):
    c = Versions()
    cid = c.accepted()
    by = c.open[cid]["ready_by"]
    c.ready(cid, *ALL_V[:4])
    c.refused(PROPOSE, c.names("m-1"), "has been accepted, and waits")
    c.pass_until(by - 2)
    c.ok(*[c.says_ready(cid, "op-4")] * last)  # in the last block in which it helps
    assert c.m.version == 1 and cid in c.open
    c.ok()
    assert c.height == by and cid not in c.open
    if last:
        assert c.m.version == 2
        return
    assert c.m.version == 1 and c.event()[:2] == ("not_ready", cid) and c.event()[2]["ready"] == 40
    assert not any("ruleEffect" in e for entries in c.m.state.schedule.values() for e in entries)
    again = c.accepted()
    c.ready(again, *ALL_V)
    c.pass_until(c.open[again]["effective_at"])
    assert c.m.version == 2


def test_readiness_is_that_of_the_validators_as_they_are_then(knows):
    c = Versions()
    cid = c.accepted()
    at = c.open[cid]["effective_at"]
    c.ready(cid, *ALL_V[:5])
    c.ready(cid, "op-0", ready=False)  # it has gone back to the old release
    c.pass_until(at)
    assert c.m.version == 1
    c.ok(c.exits(5))  # 40 of 50, once its power is gone
    while c.m.version == 1:
        tally = c.m.ready_tally(c.open[cid], c.height + 1)
        assert tally["enough"] == (tally["of"] == 50)
        c.ok()
    assert c.height > at + 1


def test_who_says_that_it_is_ready_and_when(knows):
    c = Versions()
    payload = c.names()
    c.ok((PROPOSE, payload))
    cid = next(iter(c.open))
    c.refused(*c.says_ready(cid, "op-0"), "once it is accepted")
    c.accept(cid)
    setting = c.moves("m-3", workflow_retention=5000)
    c.refused(READY, build_ready(NET, operator_id="op-0", operator_key=c.okey("op-0"), change_id=setting, number=1, version=TWO),
              "for a new version")
    c.to_vote(setting)
    c.votes(setting, *ALL_V, *ALL_M)
    c.count(setting)
    assert c.open[setting]["accepted"]
    c.refused(READY, build_ready(NET, operator_id="op-0", operator_key=c.okey("op-0"), change_id=setting, number=1, version=TWO),
              "for a new version")
    c.refused(*c.says_ready(cid, "m-0"), "a validator that has power")
    for number in (1, True):
        c.refused(*c.says_ready(cid, "op-0", version={**TWO, "number": number}), "is about version 2")
    for bad in (1, None, "yes"):
        c.refused(*c.says_ready(cid, "op-0", ready=bad), "true or false")
    c.refused(*c.says_ready(cid, "op-0", number=2), "number is 1")
    c.ready(cid, "op-0")
    c.refused(*c.says_ready(cid, "op-0", number=1), "number is 2")
    c.refused(READY, build_ready(NET, operator_id="op-0", operator_key=c.okey("op-1"), change_id=cid, number=2, version=TWO), "")
    knows(1)
    with pytest.raises(ValueError, match="isn't ready for it"):
        c.says_ready(cid, "op-1")
    c.ok(c.says_ready(cid, "op-0", ready=False))  # which an old release may say


# -- the source hash (§13) ------------------------------------------------------------------------------------------------------------

def test_another_build_with_the_same_number_is_not_ready(knows):
    c = Versions()
    cid = c.accepted()
    knows(1, 2, running=OTHER)
    with pytest.raises(ValueError, match=f"source hash {SOURCE}. This one has {OTHER} .*isn't ready"):
        c.says_ready(cid, "op-0")
    # It says what it runs: the ledger doesn't count that either, nor something that is no hash.
    for named in (OTHER, None, SOURCE.upper()):
        body = {"network_id": NET, "operator_id": "op-0", "change_id": cid, "number": 1, "version": 2, "source_hash": named,
                "ready": True}
        c.refused(READY, _signed(NET, READY, body, c.okey("op-0")), f"about version 2 with source hash {SOURCE}")
    # Nor is a later release ready that stands in for it: this was not what the vote was about.
    knows(1, 2, running=OTHER, stands_for=(SOURCE,))
    with pytest.raises(ValueError, match="isn't ready"):
        c.says_ready(cid, "op-0")
    assert c.m.ready_tally(c.open[cid], c.height)["ready"] == 0


def test_a_release_in_another_environment_is_not_ready(knows):
    c = Versions()
    env = {**ENV, "libraries": {**ENV["libraries"], "sympy": "9.9"}}
    cid = c.accepted(environment=env)
    with pytest.raises(ValueError, match="another environment: this release is made for sympy .*not '9.9'"):
        c.says_ready(cid, "op-0", version={**TWO, "environment": env})


def test_another_build_with_the_same_number_stops_and_a_later_release_goes_on(changed, knows, tmp_path):
    c, at = changed
    full = application(c)
    feed(full, c.blocks, at + 1)
    (meta, chunks), app_hash = full.take_snapshot(), full.info()[1]
    want = feed(full, c.blocks)

    def restore() -> Application:
        app = application(c)
        assert app.offer_snapshot(encode_metadata(meta), at + 1, app_hash, len(chunks)) is None
        assert {app.apply_snapshot_chunk(i, chunk)[0] for i, chunk in enumerate(chunks)} == {"accept"}
        return app

    knows(1, 2, running=OTHER)
    node = application(c, tmp_path / "n.sqlite")
    feed(node, c.blocks, at - 1)
    says = f"block {at} .*calls itself version 2 too, but its source hash is {OTHER}.*with source hash {SOURCE}"
    with pytest.raises(UnknownVersion, match=says):
        node.check_tx("")
    with pytest.raises(UnknownVersion, match=says):
        go_on(c.machine(), c.blocks)
    with pytest.raises(UnknownVersion, match="calls itself version 2 too"):
        restore()
    knows(1, 2, running=OTHER, stands_for=(hash_value("a third"),))
    assert application(c, tmp_path / "n.sqlite").needs is not None
    # A correction of the release, or the next version, names the one that was voted on.
    knows(1, 2, 3, running=OTHER, stands_for=(hash_value("a third"), SOURCE))
    later = application(c, tmp_path / "n.sqlite")
    assert feed(later, c.blocks) == want == feed(restore(), c.blocks)


def test_a_node_that_will_not_run_it_says_so_as_soon_as_it_is_accepted(knows, monkeypatch, caplog, tmp_path):
    c = Versions()
    cid = c.accepted()
    accepted, at = c.height, c.open[cid]["effective_at"]
    c.pass_until(accepted + 3)

    def warned(app: Application, until: int) -> list[str]:
        caplog.clear()
        feed(app, c.blocks, until)
        return [r.getMessage() for r in caplog.records if r.name == "dgi.versions"]

    knows(1, 2, running=OTHER)
    node = application(c, tmp_path / "n.sqlite")
    assert warned(node, accepted - 1) == []
    said = warned(node, accepted)
    assert len(said) == 1 and cid in said[0] and f"block {at} is the first" in said[0] and SOURCE in said[0]
    assert warned(node, accepted + 1) == [] and node.needs is None  # once, and it goes on
    caplog.clear()
    again = application(c, tmp_path / "n.sqlite")  # and once more when it is started again
    assert [cid in r.getMessage() for r in caplog.records] == [True]
    assert warned(again, accepted + 3) == []
    knows(1, 2)
    assert warned(application(c), accepted + 3) == []
    elsewhere = application(c)
    elsewhere.environment = {**ENV, "python": "9.9"}  # the genesis's; this process isn't in the version's either
    monkeypatch.setattr(environment, "current", lambda: elsewhere.environment)
    assert ["another environment" in x for x in warned(elsewhere, accepted + 3)] == [True]
    monkeypatch.undo()

    # While it waits for validators after its time, the next block is the first that may be under it.
    knows(1, 2, running=OTHER)
    c.pass_until(at + 2)
    feed(again, c.blocks)
    caplog.clear()
    application(c, tmp_path / "n.sqlite")
    assert [f"block {at + 3} is the first" in r.getMessage() for r in caplog.records] == [True]
    # A change that has ended isn't warned of, though the blocks in which it was open are read again; nor is a setting.
    c.votes(cid, *ALL_M[:4], vote="stop")
    setting = c.moves("m-3", workflow_retention=5000)
    c.to_vote(setting)
    c.votes(setting, *ALL_V, *ALL_M)
    c.count(setting)
    assert c.open[setting]["accepted"]
    assert warned(again, c.height) == []
    application(c, tmp_path / "n.sqlite")
    assert not caplog.records


def test_a_node_that_has_stopped_says_only_that(changed, knows, caplog, tmp_path):
    c, at = changed
    knows(1, 2, running=OTHER)
    feed(application(c, tmp_path / "n.sqlite"), c.blocks, at - 1)
    caplog.clear()
    assert application(c, tmp_path / "n.sqlite").needs is not None and not caplog.records


def test_it_can_be_stopped_as_long_as_it_waits_for_validators(knows):
    c = Versions()
    cid = c.accepted()
    c.pass_until(c.open[cid]["effective_at"] + 3)
    c.votes(cid, *ALL_M[:4], vote="stop")
    assert cid not in c.open and c.event()[0] == "stopped"
    c.pass_until(c.height + 2 * WAIT)
    assert c.m.version == 1


def test_a_random_run_starts_it_in_the_first_block_that_may(knows):
    """Validators say that they are ready, and take it back, at random; each block is worked out again from what they said."""
    for seed in range(6):
        rng, c = random.Random(seed), Versions()
        cid = c.accepted()
        at, by, said, start = c.open[cid]["effective_at"], c.open[cid]["ready_by"], {}, None
        while start is None and cid in c.open:
            enough = 3 * 10 * sum(said.values()) > 2 * 60
            due = c.height + 1 >= at and enough
            assert (c.m.version_next(c.height + 1) == TWO) == due
            ops = [op for op in ALL_V if rng.random() < 0.15]
            new = {op: rng.random() < (0.55 if seed % 2 else 0.9) for op in ops}
            if due or c.height + 1 == by:
                c.ok()
            else:
                c.ok(*[c.says_ready(cid, op, new[op]) for op in ops])
                said |= new
            assert (c.m.version == 2) == due
            start = c.height if due else None
        assert c.event()[0] == ("in_force" if start else "not_ready")


# -- checks 17 and 19: the nodes -------------------------------------------------------------------------------------------------------

def feed(app: Application, blocks: list, until: int | None = None) -> str:
    """Decided blocks, given to an application as consensus does."""
    for ctx, ops in blocks[app.info()[0]:until]:
        txs = tuple(encode_operation(NET, op, payload) for op, payload in ops)
        results, _ = app.finalize_block(next_block(app, txs, ctx.signers))
        assert all(r.applied for r in results), [r.log for r in results]
        app.commit()
    return app.info()[1]


def next_block(app: Application, txs: tuple = (), signers=None) -> Block:
    return Block(NET, app.info()[0] + 1, app.last_block_hash, app.info()[1], 0, txs, signers=signers)


def application(c: Versions, path=None, env=None) -> Application:
    app = Application(NET, BlockStore(path, NET, "application"), None, genesis=c.genesis)
    app.environment = env
    app.load()
    return app


@pytest.fixture
def changed(knows):
    """A chain on which version 2 has started, and the height at which it did."""
    c = Versions()
    cid = c.accepted()
    c.ready(cid, *ALL_V[:5])
    at = c.open[cid]["effective_at"]
    c.pass_until(at)
    c.ok(c.renewal("m-1"))
    c.pass_until(at + 3)
    return c, at


def test_a_node_that_does_not_know_the_version_stops_before_its_first_block(changed, knows, tmp_path):
    c, at = changed
    new = application(c)
    want = feed(new, c.blocks)
    assert new.next_version == 2
    knows(1)
    old = application(c, tmp_path / "old.sqlite")
    feed(old, c.blocks, at - 1)
    assert old.info() == (at - 1, new.store.get(at - 1)["app_hash"]) and old.next_version == 2
    tx = encode_operation(NET, *c.renewal("m-2"))
    for act in (lambda: old.check_tx(tx), lambda: old.prepare_proposal([tx], at), lambda: old.process_proposal(next_block(old)),
                lambda: old.finalize_block(next_block(old)), lambda: old.extend_vote("b", [tx]), lambda: old.role_key(tx),
                lambda: old.query(lambda m: m.state.height), lambda: OrdererSource(old_orderer(old)).read(lambda *a: a)):
        with pytest.raises(UnknownVersion, match=f"block {at} is the first .* version 2 .* knows 1 .*{SOURCE}.*python"):
            act()
    assert old.info()[0] == at - 1 and not old.stopped
    pool = Mempool(10, 10_000)
    pool.add(tx, len(tx), None)
    recheck(old, pool, next_block(new))  # what it holds is left as it is: the block's commit doesn't fail
    assert pool.txs() == [tx]
    # Started again with the same release, it has the same to say; with one that knows the version, it goes on.
    assert application(c, tmp_path / "old.sqlite").needs is not None
    knows(1, 2)
    updated = application(c, tmp_path / "old.sqlite")
    assert updated.needs is None and updated.info()[0] == at - 1
    assert feed(updated, c.blocks) == want


def old_orderer(app: Application):
    class Orderer:
        network_id = NET

        def follow(self):
            return []
    o = Orderer()
    o.app = app
    return o


def test_the_state_machine_itself_never_runs_an_unknown_version(changed, knows):
    c, at = changed
    knows(1)
    with pytest.raises(UnknownVersion, match=f"block {at} "):
        go_on(c.machine(), c.blocks)


def test_a_snapshot_after_the_change_needs_a_release_that_knows_it(changed, knows):
    c, at = changed
    knows(1, 2)
    shots = {}
    app = application(c)
    for h in (at - 2, at - 1, at, at + 2):
        feed(app, c.blocks, h)
        shots[h] = (app.take_snapshot(), app.info()[1])
    want = feed(app, c.blocks)

    def restore(h: int) -> Application:
        (meta, chunks), app_hash = shots[h]
        fresh = application(c)
        assert fresh.offer_snapshot(encode_metadata(meta), h, app_hash, len(chunks)) is None
        assert [fresh.apply_snapshot_chunk(i, chunk)[0] for i, chunk in enumerate(chunks)] == ["accept"] * len(chunks)
        return fresh

    for h in shots:
        got = restore(h)
        assert got.machine.version == (2 if h >= at else 1) and got.next_version == (2 if h >= at - 1 else 1)
        assert feed(got, c.blocks) == want
    knows(1)
    assert restore(at - 2).needs is None
    assert restore(at - 1).needs is not None  # it has the state, and can't go on
    for h in (at, at + 2):
        with pytest.raises(UnknownVersion, match="version 2"):
            restore(h)


def test_a_restored_copy_and_a_replay_go_on_alike_during_the_wait(knows):
    c, copies = Versions(), []
    cid = c.accepted()
    copies.append((copy_of(c), len(c.blocks)))
    c.ready(cid, *ALL_V[:4])
    c.pass_until(c.open[cid]["effective_at"] + 1)
    copies.append((copy_of(c), len(c.blocks)))
    c.ready(cid, "op-5")
    copies.append((copy_of(c), len(c.blocks)))
    c.ok()
    copies.append((copy_of(c), len(c.blocks)))
    c.pass_until(c.height + 2)
    assert c.m.version == 2
    for m, since in [*copies, (c.machine(), 0)]:
        assert alike(go_on(m, c.blocks[since:]), c.m) and m.version == 2


def test_a_version_can_need_another_environment(knows, monkeypatch, tmp_path):
    c = Versions()
    other = {**ENV, "python": "9.9"}
    cid = c.accepted(environment=other)
    monkeypatch.setattr(environment, "current", lambda: other)
    c.ready(cid, *ALL_V, version={**TWO, "environment": other})
    at = c.open[cid]["effective_at"]
    c.pass_until(at + 2)
    monkeypatch.setattr(environment, "current", lambda: ENV)
    node = application(c, tmp_path / "n.sqlite", env=ENV)
    feed(node, c.blocks, at - 1)
    with pytest.raises(UnknownVersion, match=f"block {at} .*needs another environment.*python: .*not '9.9'"):
        node.check_tx("")
    assert application(c, tmp_path / "n.sqlite", env=ENV).needs is not None
    follower = application(c)  # a process that never had to keep to the environment: its app hashes are compared
    want = feed(follower, c.blocks)
    monkeypatch.setattr(environment, "current", lambda: other)
    node = application(c, tmp_path / "n.sqlite", env=ENV)  # the old blocks replay, and it goes on
    assert node.needs is None and feed(node, c.blocks) == want
    follower = application(c)
    feed(follower, c.blocks, at + 1)
    (meta, chunks), app_hash = follower.take_snapshot(), follower.info()[1]
    late = application(c, env=ENV)  # and one starts from a snapshot of after the change
    assert late.offer_snapshot(encode_metadata(meta), at + 1, app_hash, len(chunks)) is None
    assert {late.apply_snapshot_chunk(i, chunk)[0] for i, chunk in enumerate(chunks)} == {"accept"}
    assert late.needs is None and feed(late, c.blocks) == want
    # And one that starts from the genesis in the new environment isn't in the one of the first version.
    assert "not the one the genesis names" in application(c, env=ENV).needs


def test_an_error_still_stops_a_node_for_good(changed):
    c, _ = changed
    app = application(c)
    with pytest.raises(RuntimeError, match="does not follow|does not extend|has height"):
        app.finalize_block(Block(NET, 5, app.last_block_hash, app.info()[1], 0, ()))
    with pytest.raises(NodeStopped):
        app.check_tx("")
    with pytest.raises(NodeStopped):
        app.offer_snapshot(b"", 1, "")
    assert issubclass(RecoveryError, Exception)


def test_one_validator_in_process_stops_too(changed, knows):
    c, at = changed
    knows(1)
    o = SingleValidatorOrderer(NET, genesis=c.genesis, clock=True)
    for _, ops in c.blocks[:at - 1]:
        if ops:
            for op, payload in ops:
                assert o.submit(encode_operation(NET, op, payload)).applied
        _, results = o.make_block()  # the last one gives its results all the same
        assert all(r.applied for r in results)
    assert o.app.info()[0] == at - 1
    with pytest.raises(UnknownVersion):
        o.make_block()


# -- the release and the report -----------------------------------------------------------------------------------------------------------

def test_the_hash_of_the_source_is_of_every_file(tmp_path, monkeypatch, capsys):
    import json
    import shutil
    from pathlib import Path

    from dgi.cli import main

    root = Path(versions.__file__).parent
    shutil.copytree(root, tmp_path / "dgi", ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setattr(versions, "__file__", str(tmp_path / "dgi" / "versions.py"))
    same = versions.source_hash()
    monkeypatch.undo()
    assert same == versions.source_hash()
    assert main(["version"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "release": "0.1.0.dev0", "knows": {"1": []}, "source_hash": same, "environment": ENV, "installed_otherwise": [],
        "checkers": {"packages": environment.CHECKERS, "installed_otherwise": []}}
    monkeypatch.setattr(versions, "__file__", str(tmp_path / "dgi" / "versions.py"))
    for name in ("libraries.json", "rules/roles.py", "schemas/operations/declareReady.schema.json"):
        path = tmp_path / "dgi" / name
        path.write_text(path.read_text() + "\n")
        assert versions.source_hash() != same
        same = versions.source_hash()
    (tmp_path / "dgi" / "new.py").write_text("")
    assert versions.source_hash() != same


def test_without_members_the_version_stays_the_first(knows):
    c = Versions()
    from dataclasses import replace

    from dgi.consensus import genesis_validators
    from dgi.registry import StateMachine
    m = StateMachine(NET, c.params, (), genesis_validators(replace(c.genesis, governance=None)))
    assert m.version == 1 and m.version_next(1) == m.version_now() == FIRST


def test_the_report_says_who_is_ready(knows):
    c = Versions()
    cid = c.accepted()
    at, by = c.open[cid]["effective_at"], c.open[cid]["ready_by"]
    c.ready(cid, *ALL_V[:4])
    c.ready(cid, "op-3", ready=False)
    r = c.report()
    row = r["changes"][0]
    assert row["status"] == "waiting" and row["ready_by"] == by and row["ready"][-1] == {
        "operator_id": "op-3", "height": c.height, "ready": False}
    assert row["ready_count"] == {"ready": 30, "of": 60, "enough": False, "not_ready": ["op-3", "op-4", "op-5"]}
    flag = (f"change {cid}: version 2 of the rules starts from height {at} on, once more than two thirds of the validators' "
            f"power is ready (30 of 60 now), and not after height {by}. A node that can't run it stops there")
    assert r["flags"] == [flag]
    c.pass_until(at)
    r = c.report()
    assert r["changes"][0]["status"] == "awaits_validators" and r["flags"] == [flag]
    c.pass_until(by)
    r = c.report()
    assert (r["changes"][0]["status"], r["changes"][0]["ended_at"], r["changes"][0]["ready_count"]["ready"], r["flags"]) == (
        "not_ready", by, 30, [])
    assert r["rules"][VERSION] == {"value": FIRST, "since": 0, "before": []}

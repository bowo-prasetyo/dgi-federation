"""State sync (ADR 0007 Amendment 18, §35.5 checks 1, 2, 3, 5, 6 and 8), in process.

A snapshot of the state tree, cut by level-one subtrees, is offered to an empty application,
checked against the app hash the light client would give, chunk by chunk, and restored. The
CometBFT checks (4, and a restart there) are in ``test_cometbft_state_sync``.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import fields, is_dataclass, replace
from pathlib import Path

import pytest
from test_forced_inclusion import (  # noqa: F401  (cfg and tasks are fixtures)
    Scenario,
    cfg,
    operations,
    reports_of,
    tasks,
)
from test_state_tree import populated

from dgi import snapshot as snapshot_module
from dgi.config import build_federation, load_config
from dgi.orderer import Application, Block, BlockStore, RecoveryError, StateHasher
from dgi.registry import COLLECTIONS, GENESIS_HASH, INCLUSION_REPORTS
from dgi.simnet import drop_extended_commit
from dgi.snapshot import (
    FORMAT,
    MAX_CHUNK_BYTES,
    MAX_METADATA_BYTES,
    Restorer,
    SnapshotError,
    SnapshotStore,
    encode_metadata,
    make_snapshot,
    restore_state,
)
from dgi.statetree import canonical, leaf_id
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent


class Crash(BaseException):
    """The process stops here: nothing after this point runs."""


# -- helpers -----------------------------------------------------------------------------------

def typed(x):
    """A value with the type of every part spelled out: two states are the same state only if
    these are equal (a set restored as a list would hash the same, and behave otherwise)."""
    if is_dataclass(x):
        return (type(x).__name__, tuple((f.name, typed(getattr(x, f.name))) for f in fields(x)))
    if isinstance(x, dict):
        return ("dict", tuple(sorted((((type(k).__name__, k), typed(dict.__getitem__(x, k))) for k in x), key=repr)))
    if isinstance(x, list):
        return ("list", tuple(typed(v) for v in list.__iter__(x)))
    if isinstance(x, tuple):
        return ("tuple", tuple(typed(v) for v in x))
    if isinstance(x, (set, frozenset)):
        return ("set" if isinstance(x, set) else "frozenset", tuple(sorted((typed(v) for v in x), key=repr)))
    return (type(x).__name__, x)


def assert_same_state(a, b):
    for f in fields(a):
        assert typed(getattr(a, f.name)) == typed(getattr(b, f.name)), f.name


@pytest.fixture(scope="module")
def run():
    """A short federation run (the workflow runner's order), and its blocks."""
    c = load_config(ROOT / "configs" / "pool-mock.toml")
    c = replace(c, selection=replace(c.selection, mode="paired_contributors", deadline=6))
    three = load_tasks(ROOT / "benchmarks" / "math-120.jsonl")[:3]
    fed = build_federation(c, three)
    for t in three:
        fed.workflow.run(t)
    return fed.registry.network_id, list(fed.registry.orderer.app.store.records())


def _app(net, path=None, fault=None, snapshots=None):
    return Application(net, BlockStore(path, net, "application"), None, fault=fault, snapshots=snapshots)


def _apply(app, record):
    results, app_hash = app.finalize_block(Block.from_dict(record))
    app.commit()
    return [[r.code, r.log] for r in results], app_hash


def _offer(app, meta, chunks, trusted, sender="peer-1"):
    assert app.offer_snapshot(encode_metadata(meta), meta["height"], trusted) is None
    for i, c in enumerate(chunks):
        status, again, bad = app.apply_snapshot_chunk(i, c, sender)
        assert (status, again, bad) == ("accept", [], []), i


def _copy(state):
    """A copy of a state, through its leaves as a snapshot carries them."""
    return restore_state([json.loads(canonical(leaf)) for leaf in state.leaves()], state.scalars())


@pytest.fixture(scope="module")
def replayed(run):
    """An application at each height of the run: its info and a snapshot of its state."""
    net, blocks = run
    app = _app(net)
    out = {}
    for record in blocks:
        assert _apply(app, record) == (record["results"], record["app_hash"])
        out[record["height"]] = (app.info(), app.last_block_hash, app.take_snapshot(), app.machine.state)
        app.machine.state = _copy(app.machine.state)
        app.hasher = StateHasher()  # a copy of the state from here on: the one kept above stays as it was
        app.hasher.app_hash(app.machine, app.last_block_hash)
    return out


# -- §35.5 item 1: round trip --------------------------------------------------------------------

def test_a_snapshot_restores_the_same_state_with_the_same_types_at_every_height(run, replayed):
    net, _ = run
    for height, (info, block_hash, (meta, chunks), state) in replayed.items():
        app = _app(net)
        _offer(app, meta, chunks, info[1])
        assert app.info() == info and app.last_block_hash == block_hash, height
        assert app.store.base_height == height and app.store.last_height() == height
        assert_same_state(app.machine.state, state)
        assert app.machine.entries == [] and app.machine.archive == {}  # not state (§35.3 item 8)


def test_a_restored_node_and_a_replaying_node_agree_on_every_later_block(run, replayed):
    net, blocks = run
    heights = sorted(replayed)
    for h in heights[::7] + [heights[-1]]:
        info, _, (meta, chunks), _ = replayed[h]
        app = _app(net)
        _offer(app, meta, chunks, info[1])
        for record in blocks[h:]:
            assert _apply(app, record) == (record["results"], record["app_hash"]), (h, record["height"])


def test_every_collection_round_trips_with_its_types():
    s = populated()
    s.workflows["wf-1"].withdrawn_operators = {"op-1", "op-2"}
    s.workflows["wf-1"].synthesis_ids = {"syn-1"}
    s.workflows["wf-1"].grants = {"g-1": {"node_id": "node-1"}}
    meta, chunks = make_snapshot(s, chain_id="c", genesis_hash="g", height=7, block_hash=GENESIS_HASH)
    assert all(getattr(s, name) for name in COLLECTIONS)  # every collection holds something
    r = Restorer(meta)
    for i, c in enumerate(chunks):
        r.apply(i, c)
    assert r.done
    assert_same_state(restore_state(r.leaves, meta["scalars"]), s)


def test_a_large_subtree_is_cut_at_bucket_boundaries(run, replayed, monkeypatch):
    net, _ = run
    info, _, _, state = replayed[max(replayed)]
    monkeypatch.setattr(snapshot_module, "CHUNK_BYTES", 2_000)
    meta, chunks = make_snapshot(state, chain_id=net, genesis_hash=_app(net).chain_genesis_hash,
                                 height=max(replayed), block_hash=replayed[max(replayed)][1])
    assert max(meta["chunks"]) > 1 and len(chunks) == sum(meta["chunks"])
    app = _app(net)
    _offer(app, meta, chunks, info[1])
    assert app.info() == info


# -- §35.5 item 2: refusals -----------------------------------------------------------------------

@pytest.fixture
def last(run, replayed):
    net, _ = run
    h = max(replayed)
    info, _, (meta, chunks), _ = replayed[h]
    return net, info, json.loads(json.dumps(meta)), list(chunks)


@pytest.mark.parametrize("change, why", [
    (lambda m: m["scalars"].update(height=m["scalars"]["height"] + 1), "seal"),
    (lambda m: m["l1"].__setitem__(5, "00" * 32), "seal"),
    (lambda m: m.update(chain_head="sha256:" + "11" * 32), "seal"),
    (lambda m: m.update(chain_id="another-chain"), "chain"),
    (lambda m: m.update(genesis_hash="sha256:" + "22" * 32), "genesis"),
    (lambda m: m.update(format=2), "format"),
    (lambda m: m.update(height=m["height"] - 1), "height"),
    (lambda m: m["chunks"].__setitem__(0, 0), "chunks"),
    (lambda m: m.update(extra=1), "fields"),
])
def test_a_snapshot_whose_metadata_is_wrong_is_refused_before_any_chunk(last, change, why):
    net, info, meta, _ = last
    height = meta["height"]
    change(meta)
    app = _app(net)
    reason = app.offer_snapshot(encode_metadata(meta), height, info[1])
    assert reason is not None and why in reason, reason
    assert app.apply_snapshot_chunk(0, b"[]", "p") == ("reject", [], [])


def test_metadata_that_is_too_large_or_not_canonical_is_refused_unparsed(last):
    net, info, meta, _ = last
    app = _app(net)
    assert "exceeds" in app.offer_snapshot(b"{" + b" " * MAX_METADATA_BYTES + b"}", meta["height"], info[1])
    assert "canonical" in app.offer_snapshot(json.dumps(meta, indent=1).encode(), meta["height"], info[1])


def test_a_node_that_holds_state_refuses_a_snapshot(run, last):
    net, blocks = run
    _, info, meta, _ = last
    app = _app(net)
    _apply(app, blocks[0])
    assert "already holds state" in app.offer_snapshot(encode_metadata(meta), meta["height"], info[1])


def _leaves(chunk):
    return json.loads(chunk)


def _subtree_with_leaves(meta, chunks, at_least=2):
    for i, c in enumerate(chunks):
        if len(_leaves(c)) >= at_least:
            return i
    raise AssertionError("no chunk with enough leaves")


def _bad_chunks(meta, chunks):
    """Chunks wrong in each way §35.5 item 2 names, by name: (index, bytes)."""
    i = _subtree_with_leaves(meta, chunks)
    leaves = _leaves(chunks[i])
    changed = [leaves[0][:2] + [{"changed": True}]] + leaves[1:]
    swapped = [leaves[1], leaves[0]] + leaves[2:]
    other = next(j for j, c in enumerate(chunks) if j != i and _leaves(c))
    wrong_subtree = sorted(leaves + _leaves(chunks[other])[:1], key=lambda leaf: leaf_id(leaf[0], leaf[1]))
    # A leaf that belongs in subtree i but is not in the state.
    n = 0
    while leaf_id("operators", f"extra-{n}")[0] != i:
        n += 1
    added = sorted(leaves + [["operators", f"extra-{n}", "k"]], key=lambda leaf: leaf_id(leaf[0], leaf[1]))
    return i, {
        "changed": canonical(changed),
        "added": canonical(added),
        "removed": canonical(leaves[1:]),
        "out of order": canonical(swapped),
        "wrong subtree": canonical(wrong_subtree),
        "repeated": canonical(sorted(leaves + leaves[:1], key=lambda leaf: leaf_id(leaf[0], leaf[1]))),
        "not canonical": json.dumps(leaves, indent=1).encode(),
        "too large": b"[" + b" " * MAX_CHUNK_BYTES + b"]",
    }


@pytest.mark.parametrize("kind", ["changed", "added", "removed", "out of order", "wrong subtree", "repeated",
                                  "not canonical", "too large"])
def test_a_wrong_chunk_is_fetched_again_and_its_sender_rejected(last, kind):
    net, info, meta, chunks = last
    i, bad = _bad_chunks(meta, chunks)
    app = _app(net)
    assert app.offer_snapshot(encode_metadata(meta), meta["height"], info[1]) is None
    for j in range(i):
        assert app.apply_snapshot_chunk(j, chunks[j], "honest")[0] == "accept"
    assert app.apply_snapshot_chunk(i, bad[kind], "liar") == ("retry", [i], ["liar"])
    for j in range(i, len(chunks)):  # the subtree again, from another peer, then the rest
        assert app.apply_snapshot_chunk(j, chunks[j], "honest")[0] == "accept"
    assert app.info() == info


def test_a_wrong_subtree_cut_into_several_chunks_is_fetched_again_whole(run, replayed, monkeypatch):
    net, _ = run
    h = max(replayed)
    info, block_hash, _, state = replayed[h]
    monkeypatch.setattr(snapshot_module, "CHUNK_BYTES", 2_000)
    meta, chunks = make_snapshot(state, chain_id=net, genesis_hash=_app(net).chain_genesis_hash, height=h,
                                 block_hash=block_hash)
    i = next(k for k, c in enumerate(meta["chunks"]) if c > 1)
    first = sum(meta["chunks"][:i])
    span = list(range(first, first + meta["chunks"][i]))
    app = _app(net)
    assert app.offer_snapshot(encode_metadata(meta), h, info[1]) is None
    for j in range(first):
        assert app.apply_snapshot_chunk(j, chunks[j], "honest")[0] == "accept"
    # Its first chunk loses its last leaf: only the subtree's digest, at its last chunk, shows it.
    leaves = _leaves(chunks[first])
    assert app.apply_snapshot_chunk(first, canonical(leaves[:-1]), "liar")[0] == "accept"
    for j in span[1:-1]:
        assert app.apply_snapshot_chunk(j, chunks[j], "other")[0] == "accept"
    assert app.apply_snapshot_chunk(span[-1], chunks[span[-1]], "other") == ("retry", span, ["liar", "other"])
    for j in range(first, len(chunks)):
        assert app.apply_snapshot_chunk(j, chunks[j], "honest")[0] == "accept"
    assert app.info() == info


def test_chunks_out_of_order_drop_the_snapshot(last):
    net, info, meta, chunks = last
    app = _app(net)
    assert app.offer_snapshot(encode_metadata(meta), meta["height"], info[1]) is None
    assert app.apply_snapshot_chunk(1, chunks[1], "p") == ("reject", [], [])


def test_a_restored_state_whose_indexes_fail_is_refused(run, replayed):
    """Leaves that hash right (the metadata made from them) but break an index: refused whole."""
    net, _ = run
    h = max(replayed)
    _, block_hash, _, state = replayed[h]
    broken = _copy(state)
    broken.workflows_by_task["sha256:" + "ab" * 32] = ["no-such-workflow"]
    meta, chunks = make_snapshot(broken, chain_id=net, genesis_hash=_app(net).chain_genesis_hash, height=h,
                                 block_hash=block_hash)
    trusted = StateHasher.seal(meta["chain_head"], snapshot_module.tree_root(meta["l1"]), meta["scalars"],
                               block_hash)
    app = _app(net)
    assert app.offer_snapshot(encode_metadata(meta), h, trusted) is None
    statuses = [app.apply_snapshot_chunk(i, c, "p")[0] for i, c in enumerate(chunks)]
    assert statuses[:-1] == ["accept"] * (len(chunks) - 1) and statuses[-1] == "reject"
    assert app.info()[0] == 0 and app.store.base() is None


# -- §35.5 item 3: the last block's hash ------------------------------------------------------------

def test_a_snapshot_right_but_for_the_block_hash_is_refused(last):
    net, info, meta, _ = last
    meta["block_hash"] = "sha256:" + "33" * 32
    assert "seal" in _app(net).offer_snapshot(encode_metadata(meta), meta["height"], info[1])


def test_a_restored_validator_checks_the_next_reports_against_the_right_block_hash(cfg, tasks, tmp_path):  # noqa: F811
    s = Scenario(cfg, tasks, directory=tmp_path)
    s.net.run(2)
    h = s.net.height
    restored = s.net.state_sync(3, source=1)
    assert restored.app.info() == s.net.validators[1].app.info() and restored.store.base_height == h
    assert restored.last_commit is None  # it cannot propose h + 1
    s.net.proposer_for = lambda height, round_: 0
    block = s.net.step()
    assert operations(block)[0] == INCLUSION_REPORTS and reports_of(block)["height"] == h
    assert restored.app.info() == s.net.validators[0].app.info()  # it accepted, and agrees
    # Had it taken a wrong block hash from its peer (§35.2 item 3), it would refuse the reports of
    # an honest proposal: the extensions name the hash of block h.
    s.net.step()
    wrong = s.net.state_sync(2, source=1)
    height, app_hash, _ = wrong.app._committed
    wrong.app._committed = (height, app_hash, "sha256:" + "44" * 32)
    honest = s.net.validators[0].proposal(height + 1, 0, s.net.commit_round)
    assert not wrong.app.process_proposal(replace(honest, last_block_hash=wrong.app.last_block_hash))
    assert s.net.validators[1].app.process_proposal(honest)


# -- §35.5 item 5: restarts ---------------------------------------------------------------------------

POINTS = ["finalize", "commit_write", "committed"]


@pytest.mark.parametrize("point", POINTS)
def test_a_restored_node_stopped_at_each_crash_point_restarts_from_its_base(run, replayed, tmp_path, point):
    net, blocks = run
    h = sorted(replayed)[len(replayed) // 3]
    info, _, (meta, chunks), _ = replayed[h]
    path = tmp_path / "application.sqlite"
    k = h + 4

    def fault(p):
        if p == point and app.store.last_height() + (p == "committed") == k:
            raise Crash(p)

    app = _app(net, path, fault)
    _offer(app, meta, chunks, info[1])
    with pytest.raises(Crash):
        for record in blocks[h:]:
            _apply(app, record)
    stored = _app(net, path).store
    assert stored.base_height == h and stored.last_height() in (k - 1, k)  # no partial block
    restarted = _app(net, path)
    restarted.load()
    assert restarted.info() == (stored.last_height(), blocks[stored.last_height() - 1]["app_hash"])
    for record in blocks[stored.last_height():]:
        assert _apply(restarted, record) == (record["results"], record["app_hash"])


def test_a_damaged_base_snapshot_stops_the_restart(run, replayed, tmp_path):
    net, _ = run
    h = max(replayed)
    info, _, (meta, chunks), _ = replayed[h]
    path = tmp_path / "application.sqlite"
    _offer(_app(net, path), meta, chunks, info[1])
    db = sqlite3.connect(path)
    with db:
        db.execute("UPDATE base SET data = ? WHERE idx = 1", (b'[["operators","x","y"]]',))
    db.close()
    with pytest.raises(RecoveryError, match="base snapshot"):
        _app(net, path).load()



def _stored_base(net, path, meta, chunks, trusted):
    _offer(_app(net, path), meta, chunks, trusted)
    return sqlite3.connect(path)


@pytest.mark.parametrize("change", ["extra chunk", "missing chunk"])
def test_a_base_with_another_number_of_chunks_stops_the_restart(run, replayed, tmp_path, change):
    net, _ = run
    h = max(replayed)
    info, _, (meta, chunks), _ = replayed[h]
    path = tmp_path / "application.sqlite"
    db = _stored_base(net, path, meta, chunks, info[1])
    with db:
        if change == "extra chunk":
            db.execute("INSERT INTO base VALUES (?, ?)", (len(chunks) + 1, b"[]"))
        else:
            db.execute("DELETE FROM base WHERE idx = ?", (len(chunks),))
    db.close()
    with pytest.raises(RecoveryError, match=f"holds {len(chunks) + (1 if change == 'extra chunk' else -1)} chunks"):
        _app(net, path).load()


def test_the_trusted_app_hash_is_kept_with_the_base_and_checked_on_restart(run, replayed, tmp_path):
    """The base keeps the app hash it was accepted against (§35.9 addendum, item 24); a restart
    refuses a base whose metadata no longer seals to it, or a store that lost it."""
    net, _ = run
    heights = sorted(replayed)
    h, other = heights[-1], heights[-2]
    info, _, (meta, chunks), _ = replayed[h]
    path = tmp_path / "application.sqlite"
    db = _stored_base(net, path, meta, chunks, info[1])
    assert db.execute("SELECT height, app_hash FROM trusted").fetchall() == [(h, info[1])]
    with db:
        db.execute("UPDATE trusted SET app_hash = ?", (replayed[other][0][1],))
    db.close()
    with pytest.raises(RecoveryError, match="does not seal to the trusted app hash"):
        _app(net, path).load()
    db = sqlite3.connect(path)
    with db:
        db.execute("DELETE FROM trusted")
    db.close()
    with pytest.raises(RecoveryError, match="no trusted app hash"):
        _app(net, path).load()


def test_a_base_swapped_for_another_valid_snapshot_stops_the_restart(run, replayed, tmp_path):
    """Another snapshot of the same chain, whole and self-consistent, put in the base's place:
    its metadata does not seal to the trusted app hash, so the restart stops."""
    net, _ = run
    heights = sorted(replayed)
    h, other = heights[-1], heights[-2]
    info, _, (meta, chunks), _ = replayed[h]
    _, _, (meta2, chunks2), _ = replayed[other]
    meta2 = dict(meta2, height=h)  # it must still parse for the base's height
    path = tmp_path / "application.sqlite"
    db = _stored_base(net, path, meta, chunks, info[1])
    with db:
        db.execute("DELETE FROM base")
        db.executemany("INSERT INTO base VALUES (?, ?)",
                       [(0, encode_metadata(meta2)), *((i + 1, c) for i, c in enumerate(chunks2))])
    db.close()
    with pytest.raises(RecoveryError, match="does not seal to the trusted app hash"):
        _app(net, path).load()



@pytest.mark.parametrize("later_blocks", [0, 2])
def test_a_trusted_app_hash_without_its_base_stops_the_restart(run, replayed, tmp_path, later_blocks):
    """The snapshot rows lost, the trusted row kept (§35.9 item 26): the store refuses to open,
    whether or not blocks followed the restore, and does not start from the genesis."""
    net, blocks = run
    h = sorted(replayed)[len(replayed) // 2]
    info, _, (meta, chunks), _ = replayed[h]
    path = tmp_path / "application.sqlite"
    app = _app(net, path)
    _offer(app, meta, chunks, info[1])
    for record in blocks[h:h + later_blocks]:
        _apply(app, record)
    db = sqlite3.connect(path)
    with db:
        db.execute("DELETE FROM base")
    db.close()
    with pytest.raises(RecoveryError, match="base snapshot is missing"):
        _app(net, path)


def test_a_trusted_app_hash_on_an_otherwise_empty_store_stops_it(run, tmp_path):
    net, _ = run
    path = tmp_path / "application.sqlite"
    _app(net, path)
    db = sqlite3.connect(path)
    with db:
        db.execute("INSERT INTO trusted VALUES (?, ?)", (5, "sha256:" + "55" * 32))
    db.close()
    with pytest.raises(RecoveryError, match="base snapshot is missing"):
        _app(net, path)


def test_an_in_memory_store_with_a_trusted_hash_and_no_base_does_not_load(run):
    net, _ = run
    app = _app(net)
    app.store._memory_trusted = (5, "sha256:" + "55" * 32)
    with pytest.raises(RecoveryError, match="base snapshot is missing"):
        app.load()

@pytest.mark.parametrize("index", [-1, "total", "after total", 2**32 - 1])
def test_a_chunk_index_outside_the_snapshot_drops_it_and_the_node_runs_on(last, index):
    net, info, meta, chunks = last
    app = _app(net)
    assert app.offer_snapshot(encode_metadata(meta), meta["height"], info[1]) is None
    i = {"total": len(chunks), "after total": len(chunks) + 7}.get(index, index)
    assert app.apply_snapshot_chunk(i, b"[]", "p") == ("reject", [], [])
    with pytest.raises(SnapshotError, match="is not one of the snapshot's"):
        Restorer(meta).apply(i, b"[]")
    _offer(app, meta, chunks, info[1])  # offered again, it restores
    assert app.info() == info


def test_a_restorer_that_is_done_refuses_another_chunk(last):
    _, _, meta, chunks = last
    r = Restorer(meta)
    for i, c in enumerate(chunks):
        r.apply(i, c)
    assert r.done
    with pytest.raises(SnapshotError, match="is not one of the snapshot's"):
        r.apply(len(chunks), b"[]")


@pytest.mark.parametrize("delta", [-1, 1])
def test_a_snapshot_offered_with_another_chunk_count_is_refused(last, delta):
    net, info, meta, chunks = last
    app = _app(net)
    reason = app.offer_snapshot(encode_metadata(meta), meta["height"], info[1], len(chunks) + delta)
    assert "offered with" in reason
    assert app.offer_snapshot(encode_metadata(meta), meta["height"], info[1], len(chunks)) is None

# -- §35.5 item 6: recovery with a restored validator --------------------------------------------------

def test_a_recovery_succeeds_on_a_network_with_a_restored_validator(cfg, tasks, tmp_path):  # noqa: F811
    s = Scenario(cfg, tasks, directory=tmp_path)
    s.net.run(1)
    s.net.state_sync(2, source=0)
    s.net.proposer_for = lambda height, round_: [0, 1, 3][(height + round_) % 3]
    s.net.run(3)
    restored = s.net.validators[2]
    assert restored.app.info() == s.net.validators[0].app.info()
    for i in range(s.net.n):  # every extended commit lost: the chain stops (§10.6.7 item 4)
        drop_extended_commit(tmp_path / f"validator-{i}")
        s.net.restart(i)
    assert s.net.validators[2].store.base_height > 0  # restarted from its base and its blocks
    with pytest.raises(RuntimeError, match="no block committed"):
        s.net.step()
    cert = s.net.recover()
    assert len(cert["votes"]) == 4  # the restored validator signs too
    s.net.proposer_for = lambda height, round_: (height + round_) % s.net.n
    s.net.run(2)
    assert len({v.app.info() for v in s.net.validators}) == 1


# -- §35.3 item 1: the snapshots a node offers --------------------------------------------------------

def test_a_node_offers_a_snapshot_every_interval_and_keeps_the_last_ones(run, tmp_path):
    net, blocks = run
    store = SnapshotStore(tmp_path / "snapshots.sqlite", interval=5, keep=2)
    app = _app(net, snapshots=store)
    for record in blocks[:23]:
        _apply(app, record)
    assert [h for h, _, _ in store.list()] == [15, 20]
    h, n, meta = store.list()[-1]
    chunks = [store.chunk(h, i) for i in range(n)]
    assert store.chunk(h, n) is None and store.chunk(10, 0) is None
    fresh = _app(net)
    _offer(fresh, json.loads(meta), chunks, blocks[h - 1]["app_hash"])
    assert fresh.info() == (h, blocks[h - 1]["app_hash"])
    assert SnapshotStore(None, interval=0).due(1000) is False


# -- §35.5 item 8: measured ---------------------------------------------------------------------------

def test_a_snapshot_of_a_pool_mock_run_is_small_and_quick_to_write(run, replayed):
    """Measured on the build machine (§35.9): the state of the run's last height."""
    net, _ = run
    h = max(replayed)
    _, block_hash, _, state = replayed[h]
    start = time.perf_counter()
    meta, chunks = make_snapshot(state, chain_id=net, genesis_hash="g", height=h, block_hash=block_hash)
    took = time.perf_counter() - start
    size = sum(map(len, chunks))
    assert meta["format"] == FORMAT and len(chunks) == 256
    assert size < 1_000_000 and len(encode_metadata(meta)) < 20_000
    assert took < 2.0  # about 0.01 s on the build machine

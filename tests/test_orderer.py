"""The single-validator orderer (ADR 0007 §5.1 step 1): §9 items 2 and 6, §10.8 items 1 to 5.

§9 item 1 is the rest of the suite, which runs on the orderer unchanged, together with the
replays of math-confirm3 and nocheck-targeted on this branch and on ``main``.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

from dgi import orderer as orderer_module
from dgi import registry as registry_module
from dgi.config import build_federation, load_config
from dgi.keys import KeyPair
from dgi.orderer import (
    CODE_MEMPOOL_FULL,
    Application,
    Block,
    BlockStore,
    NodeStopped,
    RecoveryError,
    SingleValidatorOrderer,
    StateHasher,
    encode_operation,
)
from dgi.registry import (
    CODE_APPLIED,
    CODE_DUPLICATE,
    CODE_REJECTED,
    GENESIS_HASH,
    LocalRegistry,
    RegistryError,
    build_activation,
    build_missed_deadline,
)
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parent.parent


class Crash(BaseException):
    """The process stops here (a power cut, a kill): nothing after this point runs."""


@pytest.fixture(scope="module")
def cfg():
    c = load_config(ROOT / "configs" / "pool-mock.toml")
    return replace(c, selection=replace(c.selection, mode="paired_contributors", deadline=6))


@pytest.fixture(scope="module")
def tasks():
    return load_tasks(ROOT / "benchmarks" / "math-120.jsonl")


@pytest.fixture(scope="module")
def run(cfg, tasks):
    """A short federation run in replay mode, and its blocks."""
    fed = build_federation(cfg, tasks[:3])
    for t in tasks[:3]:
        fed.workflow.run(t)
    blocks = list(fed.registry.orderer.engine.records())
    return fed, blocks


@pytest.fixture(scope="module")
def txs(run):
    _, blocks = run
    return [b["txs"][0] for b in blocks]


def _app(network_id):
    return Application(network_id, BlockStore(None, network_id, "application"), None)


def _next_block(app, txs):
    height, app_hash = app.info()
    return Block(chain_id=app.network_id, height=height + 1, last_block_hash=app.last_block_hash,
                 last_app_hash=app_hash, last_commit_round=0, txs=tuple(txs))


def _feed(node, txs):
    for tx in txs:
        assert node.submit(tx).applied
        node.make_block()


# -- §4 item 4: one operation per block reproduces Phase 1 --------------------------------

def test_one_operation_per_block_is_the_phase1_log(run):
    fed, blocks = run
    assert [len(b["txs"]) for b in blocks] == [1] * len(blocks)
    entries = fed.registry.entries
    assert [e["entry"]["height"] for e in entries] == list(range(1, len(blocks) + 1))
    assert [json.loads(b["txs"][0])["op_id"] for b in blocks] == [e["entry"]["op_id"] for e in entries]
    assert fed.registry.height == len(blocks)
    fed.registry.verify_log()


# -- §9 item 2: validators agree ------------------------------------------------------------

@pytest.mark.parametrize("per_block", [1, 3])
def test_four_copies_fed_the_same_blocks_reach_the_same_state_hash(run, txs, per_block):
    fed, _ = run
    copies = [_app(fed.registry.network_id) for _ in range(4)]
    codes = []
    for i in range(0, len(txs), per_block):
        block = _next_block(copies[0], txs[i:i + per_block])
        outcomes = []
        for app in copies:
            assert app.process_proposal(block)
            results, app_hash = app.finalize_block(block)
            app.commit()
            outcomes.append(([r.code for r in results], app_hash, StateHasher.full(app.machine, block.hash)))
        assert all(o == outcomes[0] for o in outcomes), f"copies differ at height {block.height}"
        assert outcomes[0][1] == outcomes[0][2]  # the incremental hash is the full hash
        codes += outcomes[0][0]
    if per_block == 1:  # the same blocks as the run: the same chain and state
        assert copies[0].info()[1] == fed.registry.app_hash
    else:  # operations prepared for the next block are refused later in a block, identically
        assert CODE_REJECTED in codes


def test_the_app_hash_covers_state_that_no_operation_shows(run):
    fed, _ = run
    app = _app(fed.registry.network_id)
    before = StateHasher.full(app.machine, GENESIS_HASH)
    app.machine.state.records["liveness"] = {"node-x": {"missed_deadline": 1}}
    assert StateHasher.full(app.machine, GENESIS_HASH) != before  # the chain head is unchanged; the app hash is not


# -- §9 item 6: deadlines are kept by blocks alone ----------------------------------------------

def test_a_deadline_passes_through_empty_blocks_alone(cfg, tasks):
    """The reviewer never answers. Its deadline passes in clock mode through empty blocks, with no
    beacon round submitted, and the missed deadline is then recorded and the role moves on."""
    fed = build_federation(cfg, tasks[:1], clock=True)
    reg = fed.registry
    silent: dict[str, object] = {}
    assign = fed.workflow._assign

    def assign_then_silence(task, wid):
        assign(task, wid)
        silent["node"] = reg.workflow(wid).holder("review")["node_id"]
        fed.bus._handlers.pop(silent["node"])  # the holder never answers

    fed.workflow._assign = assign_then_silence
    result = fed.workflow.run(tasks[0])
    wf = next(iter(reg.state.workflows.values()))
    missed = [w for w in wf.withdrawals if w["reason"] == "missed_deadline"]
    assert [(w["node_id"], w["role"]) for w in missed] == [(silent["node"], "review")]
    assert result.record["status"] != "insufficient_participants"
    assert wf.syntheses  # a replacement reviewed, and the workflow finished

    ops = [(e["entry"]["height"], e["entry"]["operation"]) for e in reg.entries]
    answered = max(h for h, op in ops if op == "recordCheckpoint" and h < missed[0]["height"])
    deadline = answered + cfg.selection.deadline
    assert missed[0]["height"] > deadline
    assert [op for h, op in ops if answered < h < missed[0]["height"]] == []  # nothing submitted
    blocks = {b["height"]: b["txs"] for b in reg.orderer.engine.records()}
    assert all(blocks[h] == [] for h in range(answered + 1, missed[0]["height"]))  # empty blocks alone
    reg.verify_log()


def test_replay_mode_makes_no_empty_blocks(run):
    fed, _ = run
    with pytest.raises(RuntimeError, match="replay mode"):
        fed.registry.advance()


def test_a_missed_deadline_is_refused_before_the_blocks_pass(cfg, tasks):
    fed = build_federation(cfg, tasks[:1], clock=True)
    reg = fed.registry
    fed.workflow._assign(tasks[0], "wf-1.r1000")
    wf = reg.workflow("wf-1.r1000")
    holder = wf.holder("review")["node_id"]
    missed = build_missed_deadline(reg.network_id, workflow_id="wf-1.r1000", role="review", node_id=holder)
    with pytest.raises(RegistryError, match="the deadline has not passed"):
        reg.record_withdrawal(reg.prepare_withdrawal(missed))
    beacons = reg.state.beacon_next
    reg.wait_past(reg.role_deadline(wf, "review", holder), "unused")
    assert reg.state.beacon_next == beacons
    reg.record_withdrawal(reg.prepare_withdrawal(missed))
    assert reg.state.records["liveness"][holder]["missed_deadline"] == 1


# -- §3.4: a rejected operation stays in its block ---------------------------------------------

def test_a_duplicate_in_a_block_is_rejected_not_an_error(run, txs):
    fed, _ = run
    node = SingleValidatorOrderer(fed.registry.network_id)
    _feed(node, txs[:2])
    block, results = node._make([txs[2], txs[2]])
    assert [r.code for r in results] == [CODE_APPLIED, CODE_DUPLICATE]
    assert len(node.engine.get(block.height)["txs"]) == 2
    assert node.app.store.get(block.height)["results"][1][0] == CODE_DUPLICATE
    assert len(node.app.machine.entries) == 3  # the Phase 1 log holds applied operations only


# -- §10.8 item 1: proposals change nothing ---------------------------------------------------

def _snapshot(node):
    return node.app.info(), StateHasher.full(node.app.machine, node.app.last_block_hash), len(node.app.machine.entries)


def test_proposals_change_nothing(run, txs):
    fed, _ = run
    net = fed.registry.network_id
    node = SingleValidatorOrderer(net)
    _feed(node, txs[:5])
    before = _snapshot(node)
    invalid = encode_operation(net, "activateNode", {"body": {"network_id": net, "node_id": "nobody"},
                                                     "operator_signature": ""})
    proposals = [[txs[5]], [invalid], [txs[5], invalid, txs[6]], [txs[7]], [txs[5], txs[5]]]
    for _ in range(3):
        for p in proposals:
            assert node.app.prepare_proposal(p, before[0][0] + 1) == p
            assert node.app.process_proposal(_next_block(node.app, p))  # never decided
            assert _snapshot(node) == before
    # A proposal processed before is decided later.
    _, results = node._make([txs[5]])
    assert results[0].applied and node.app.info()[0] == before[0][0] + 1


def test_a_query_during_finalize_block_sees_committed_state(run, txs):
    fed, _ = run
    seen: dict[str, object] = {}

    def fault(point):
        if point != "finalize" or "thread" in seen:
            return
        seen["info"] = node.app.info()
        t = threading.Thread(target=lambda: seen.__setitem__("query", node.app.query(lambda m: m.state.height)))
        seen["thread"] = t
        t.start()
        t.join(0.3)
        seen["waited"] = t.is_alive()  # the draft is never shown: the query waits for Commit

    node = SingleValidatorOrderer(fed.registry.network_id)
    _feed(node, txs[:3])
    committed = node.app.info()
    node.fault = node.app.fault = fault
    _feed(node, txs[3:4])
    seen["thread"].join(5)
    assert seen["info"] == committed and seen["waited"]
    assert seen["query"] == committed[0] + 1  # answered once the block was committed


# -- §10.8 item 2: ProcessProposal reads the proposal and committed state only ----------------------

def test_process_proposal_checks_structure_not_validity(run, txs, monkeypatch):
    fed, _ = run
    net = fed.registry.network_id
    node = SingleValidatorOrderer(net)
    _feed(node, txs[:2])
    good = txs[2]
    op = json.loads(good)
    invalid = encode_operation(net, "activateNode", build_activation(net, "nobody", KeyPair.generate()))
    assert node.app.check_tx(invalid).code == CODE_REJECTED
    assert node.app.process_proposal(_next_block(node.app, [good, invalid]))

    wrong_id = json.dumps({**op, "op_id": "sha256:" + "0" * 64}, sort_keys=True, separators=(",", ":"))
    other_net = encode_operation("another-network", op["operation"], op["payload"])
    loose = json.dumps(op, sort_keys=True)  # not canonical: spaces after separators
    for bad in ("{not json", wrong_id, other_net, loose, json.dumps([1, 2])):
        assert not node.app.process_proposal(_next_block(node.app, [good, bad])), bad[:40]
    monkeypatch.setattr(node.app, "params", replace(node.app.params, max_block_bytes=len(good) + len(txs[3]) - 1))
    assert node.app.process_proposal(_next_block(node.app, [good]))
    assert not node.app.process_proposal(_next_block(node.app, [good, txs[3]]))
    assert node.app.prepare_proposal([good, txs[3]], 3) == [good]
    stale = _next_block(node.app, [good])
    assert not node.app.process_proposal(replace(stale, height=stale.height + 1))
    assert not node.app.process_proposal(replace(stale, last_app_hash="sha256:" + "1" * 64))


# -- §10.8 item 3: crash recovery --------------------------------------------------------------

POINTS = ["decided", "finalize", "finalized", "commit_write", "committed", "after_commit"]


def _disk(path: Path):
    def rows(p):
        db = sqlite3.connect(p)
        try:
            return db.execute("SELECT height, record FROM blocks ORDER BY height").fetchall()
        finally:
            db.close()
    return (path.read_text(encoding="utf-8"), rows(path.with_name("registry.blocks.sqlite")),
            rows(path.with_name("registry.engine.sqlite")))


@pytest.fixture(scope="module")
def reference(run, txs, tmp_path_factory):
    path = tmp_path_factory.mktemp("ref") / "registry.jsonl"
    node = SingleValidatorOrderer(run[0].registry.network_id, path)
    _feed(node, txs)
    return node.app.info(), _disk(path)


@pytest.mark.parametrize("point", POINTS)
def test_crash_at_each_point_recovers_to_the_same_height_and_app_hash(run, txs, reference, tmp_path, point):
    net, path, k = run[0].registry.network_id, tmp_path / "registry.jsonl", 7

    def fault(p):
        if p == point and node.engine.last_height() == k:
            raise Crash(p)

    node = SingleValidatorOrderer(net, path, fault=fault)
    with pytest.raises(Crash):
        _feed(node, txs)
    app_rows = [h for h, _ in _disk(path)[1]]
    assert app_rows == list(range(1, len(app_rows) + 1)) and len(app_rows) in (k - 1, k)  # no partial block

    restarted = SingleValidatorOrderer(net, path)
    assert restarted.app.info()[0] == k  # the decided block is replayed if it was not committed
    _feed(restarted, txs[k:])
    assert restarted.app.info() == reference[0]
    assert _disk(path) == reference[1]  # the log and both stores, byte for byte
    assert LocalRegistry(net, path).app_hash == reference[0][1]


def test_a_torn_write_of_the_phase1_log_is_repaired(run, txs, reference, tmp_path):
    net, path = run[0].registry.network_id, tmp_path / "registry.jsonl"
    _feed(SingleValidatorOrderer(net, path), txs)
    text = path.read_text(encoding="utf-8")
    path.write_text(text[: len(text) - 25], encoding="utf-8")  # the last line, cut short
    assert SingleValidatorOrderer(net, path).app.info() == reference[0]
    assert _disk(path) == reference[1]


# -- §10.8 item 4: unrecoverable gaps are refused ---------------------------------------------------

def _delete_last(store: Path, n: int):
    db = sqlite3.connect(store)
    with db:
        db.execute("DELETE FROM blocks WHERE height > (SELECT MAX(height) FROM blocks) - ?", (n,))
    db.close()


def test_the_application_ahead_of_the_engine_refuses_to_start(run, txs, tmp_path):
    net, path = run[0].registry.network_id, tmp_path / "registry.jsonl"
    _feed(SingleValidatorOrderer(net, path), txs[:6])
    _delete_last(path.with_name("registry.engine.sqlite"), 1)
    with pytest.raises(RecoveryError, match="ahead of the engine"):
        SingleValidatorOrderer(net, path)


def test_the_application_two_blocks_behind_refuses_to_start(run, txs, tmp_path):
    net, path = run[0].registry.network_id, tmp_path / "registry.jsonl"
    _feed(SingleValidatorOrderer(net, path), txs[:6])
    _delete_last(path.with_name("registry.blocks.sqlite"), 2)
    with pytest.raises(RecoveryError, match="2 blocks behind"):
        SingleValidatorOrderer(net, path)
    _delete_last(path.with_name("registry.engine.sqlite"), 1)  # one behind: replayed, and the node starts
    path.write_text("".join(path.read_text(encoding="utf-8").splitlines(keepends=True)[:4]), encoding="utf-8")
    assert SingleValidatorOrderer(net, path).app.info()[0] == 5


def test_a_tampered_block_store_refuses_to_start(run, txs, tmp_path):
    net, path = run[0].registry.network_id, tmp_path / "registry.jsonl"
    _feed(SingleValidatorOrderer(net, path), txs[:4])
    db = sqlite3.connect(path.with_name("registry.blocks.sqlite"))
    with db:
        record = json.loads(db.execute("SELECT record FROM blocks WHERE height = 3").fetchone()[0])
        record["app_hash"] = "sha256:" + "2" * 64
        db.execute("UPDATE blocks SET record = ? WHERE height = 3", (json.dumps(record),))
    db.close()
    with pytest.raises(RecoveryError, match="different app hash"):
        SingleValidatorOrderer(net, path)


# -- §10.8 item 5: an unexpected exception stops the node -------------------------------------------

def test_an_unexpected_exception_in_finalize_block_stops_the_node(cfg, tasks, tmp_path, monkeypatch):
    fed = build_federation(cfg, tasks[:1], state_dir=tmp_path)
    reg = fed.registry
    path = tmp_path / "registry.jsonl"
    before = _disk(path)
    validate = reg.machine._validate_beacon

    def broken(payload):
        validate(payload)

        def commit():
            raise ZeroDivisionError("a bug, not a protocol rule")
        return commit

    monkeypatch.setattr(reg.machine, "_validate_beacon", broken)
    with pytest.raises(ZeroDivisionError):
        reg.append_beacon("b")
    assert reg.orderer.app.stopped
    with pytest.raises(NodeStopped):
        reg.append_beacon("b")
    with pytest.raises(NodeStopped):
        reg.orderer.app.query(lambda m: m.height)
    after = _disk(path)
    assert after[0] == before[0] and after[1] == before[1]  # nothing from the block is written
    assert len(after[2]) == len(before[2]) + 1  # the engine had decided it
    restarted = LocalRegistry(reg.network_id, path)  # the same block, without the bug, applies
    assert restarted.height == len(after[2]) and restarted.entries[-1]["entry"]["operation"] == "beaconRound"


# -- the Phase 1 log ------------------------------------------------------------------------

def test_a_phase1_log_without_blocks_is_read_as_one_block_per_entry(run, tmp_path):
    fed, _ = run
    path = tmp_path / "registry.jsonl"
    path.write_text("".join(json.dumps(e, sort_keys=True, ensure_ascii=False) + "\n" for e in fed.registry.entries),
                    encoding="utf-8")
    text = path.read_text(encoding="utf-8")
    reg = LocalRegistry(fed.registry.network_id, path)
    assert reg.app_hash == fed.registry.app_hash and path.read_text(encoding="utf-8") == text
    assert path.with_name("registry.blocks.sqlite").exists()


def test_a_bad_phase1_log_is_left_as_it_was(run, tmp_path):
    fed, _ = run
    path = tmp_path / "registry.jsonl"
    lines = [json.dumps(e, sort_keys=True, ensure_ascii=False) for e in fed.registry.entries[:5]]
    lines[3] = lines[3].replace('"height": 4', '"height": 2')
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(RegistryError):
        LocalRegistry(fed.registry.network_id, path)
    assert not path.with_name("registry.blocks.sqlite").exists()
    assert path.read_text(encoding="utf-8") == "\n".join(lines) + "\n"


# -- recovery checks the replayed block's parents (§10.4 items 3 and 4) -------------------------------

@pytest.mark.parametrize("field, value", [("last_block_hash", "sha256:" + "3" * 64),
                                          ("last_app_hash", "sha256:" + "4" * 64),
                                          ("chain_id", "another-network")])
def test_a_recovered_block_must_extend_the_committed_chain(run, txs, tmp_path, field, value):
    """The engine is one block ahead, and its block is consistent with its own hash but names
    another parent. Before the fix, it was applied; now the node refuses to start."""
    net, path = run[0].registry.network_id, tmp_path / "registry.jsonl"
    node = SingleValidatorOrderer(net, path)
    _feed(node, txs[:4])
    honest = _next_block(node.app, [txs[4]])
    forged = replace(honest, **{field: value})
    assert Block.from_dict(forged.to_dict()) == forged  # internally consistent
    node.engine.append([forged.to_dict()])
    with pytest.raises(RecoveryError, match="does not extend the application's chain"):
        SingleValidatorOrderer(net, path)


def test_an_honest_recovered_block_is_still_replayed(run, txs, tmp_path):
    net, path = run[0].registry.network_id, tmp_path / "registry.jsonl"
    node = SingleValidatorOrderer(net, path)
    _feed(node, txs[:4])
    node.engine.append([_next_block(node.app, [txs[4]]).to_dict()])
    assert SingleValidatorOrderer(net, path).app.info()[0] == 5


@pytest.mark.parametrize("field, value", [("last_block_hash", "sha256:" + "3" * 64),
                                          ("last_app_hash", "sha256:" + "4" * 64),
                                          ("height", 9)])
def test_finalize_block_refuses_a_block_that_does_not_extend_the_chain(run, txs, field, value):
    app = _app(run[0].registry.network_id)
    first = _next_block(app, [txs[0]])
    app.finalize_block(first)
    app.commit()
    before = (app.info(), app.store.last_height(), len(app.machine.entries))
    with pytest.raises(RuntimeError, match=f"FinalizeBlock: block .* has {field.replace('_', ' ')}"):
        app.finalize_block(replace(_next_block(app, [txs[1]]), **{field: value}))
    assert app.stopped  # corruption or a bug, not a rejection (§10.5)
    assert (app.info(), app.store.last_height(), len(app.machine.entries)) == before


# -- bounded CheckTx cache and mempool -------------------------------------------------------

def test_the_check_cache_keeps_only_the_latest_checks(run, txs, monkeypatch):
    monkeypatch.setattr(registry_module, "CHECK_CACHE_SIZE", 2)
    app = _app(run[0].registry.network_id)
    registrations = [txs[0], txs[2], txs[4]]
    for tx in registrations:
        assert app.check_tx(tx).applied
    ids = [json.loads(tx)["op_id"] for tx in registrations]
    assert list(app.machine._checked) == ids[1:]  # the oldest was dropped
    block = _next_block(app, [registrations[0]])  # validated again, and applied
    assert [r.code for r in app.finalize_block(block)[0]] == [CODE_APPLIED]


def test_a_large_operation_is_not_kept_for_reuse(run, txs, monkeypatch):
    monkeypatch.setattr(orderer_module, "CACHE_MAX_OPERATION_BYTES", len(txs[0]) - 1)
    app = _app(run[0].registry.network_id)
    assert app.check_tx(txs[0]).applied and app.machine._checked == {}
    block = _next_block(app, [txs[0]])  # validated in FinalizeBlock instead
    assert [r.code for r in app.finalize_block(block)[0]] == [CODE_APPLIED]


@pytest.mark.parametrize("limit", ["count", "bytes"])
def test_a_full_mempool_refuses_and_nothing_of_it_reaches_a_block(run, txs, limit):
    net = run[0].registry.network_id
    registrations = [txs[0], txs[2], txs[4]]
    bounds = {"max_mempool_txs": 2} if limit == "count" else \
        {"max_mempool_bytes": len(registrations[0]) + len(registrations[1])}
    node = SingleValidatorOrderer(net, **bounds)
    assert node.submit(registrations[0]).applied and node.submit(registrations[1]).applied
    full = node.submit(registrations[2])
    assert full.code == CODE_MEMPOOL_FULL and "mempool full" in full.log
    assert node.submit(registrations[1]).applied  # already held: not refused
    block, results = node.make_block()
    assert list(block.txs) == registrations[:2] and all(r.applied for r in results)
    assert all(code != CODE_MEMPOOL_FULL for code, _ in node.app.store.get(block.height)["results"])
    assert node.submit(registrations[2]).applied  # room again


# -- one lock for the mempool and blocks (§13.2 item 7) ---------------------------------------------

def _registrations(txs):
    return [tx for tx in txs if json.loads(tx)["operation"] == "registerNode"]


def _slow(monkeypatch, obj, name, seconds=0.05):
    original = getattr(obj, name)

    def slow(*args, **kwargs):
        time.sleep(seconds)
        return original(*args, **kwargs)
    monkeypatch.setattr(obj, name, slow)


def _together(fns):
    """Run the functions in threads that start at once; return their results or exceptions."""
    barrier, out = threading.Barrier(len(fns)), [None] * len(fns)

    def run(i, fn):
        barrier.wait()
        try:
            out[i] = fn()
        except BaseException as e:  # noqa: BLE001 - reported to the test
            out[i] = e
    threads = [threading.Thread(target=run, args=(i, fn)) for i, fn in enumerate(fns)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    return out


@pytest.mark.parametrize("limit", ["count", "bytes"])
def test_concurrent_submissions_never_exceed_the_mempool_limits(run, txs, monkeypatch, limit):
    regs = _registrations(txs)
    bounds = {"max_mempool_txs": 1} if limit == "count" else {"max_mempool_bytes": max(map(len, regs))}
    node = SingleValidatorOrderer(run[0].registry.network_id, **bounds)
    _slow(monkeypatch, node.app, "check_tx")  # widen the window between the room check and the append
    results = _together([lambda tx=tx: node.submit(tx) for tx in regs])
    assert len(regs) >= 4
    assert sorted(r.code for r in results) == [CODE_APPLIED] + [CODE_MEMPOOL_FULL] * (len(regs) - 1)
    assert len(node.mempool) == 1 and node.mempool_bytes() == len(node.mempool[0])


def test_an_operation_submitted_during_a_block_is_not_lost(run, txs, monkeypatch):
    regs = _registrations(txs)
    node = SingleValidatorOrderer(run[0].registry.network_id)
    assert node.submit(regs[0]).applied
    late: dict[str, object] = {}

    def fault(point):
        if point == "after_commit" and "thread" not in late:
            t = threading.Thread(target=lambda: late.__setitem__("result", node.submit(regs[1])))
            late["thread"] = t
            t.start()
            t.join(0.2)
            late["waited"] = t.is_alive()  # the submission waits for the block, mempool and all

    node.fault = fault
    _slow(monkeypatch, node.app, "check_tx", 0.1)
    block, _ = node.make_block()
    late["thread"].join(10)
    assert late["waited"] and late["result"].applied
    assert list(block.txs) == regs[:1] and node.mempool == regs[1:2]
    assert node.make_block()[0].txs == (regs[1],)


def test_two_blocks_made_at_once_are_made_one_after_the_other(run, txs, monkeypatch):
    regs = _registrations(txs)
    node = SingleValidatorOrderer(run[0].registry.network_id)
    _feed(node, regs[:1])
    for tx in regs[1:3]:
        assert node.submit(tx).applied
    _slow(monkeypatch, node.app, "process_proposal", 0.1)
    out = _together([node.make_block, node.make_block])
    assert not any(isinstance(o, BaseException) for o in out), out
    assert sorted(b.height for b, _ in out) == [2, 3] and not node.app.stopped
    assert [len(b.txs) for b, _ in sorted(out, key=lambda o: o[0].height)] == [2, 0]
    assert node.app.info()[0] == 3 == node.engine.last_height()


def test_concurrent_clients_each_get_their_own_entry(run, txs, monkeypatch):
    regs = [json.loads(tx) for tx in _registrations(txs)]
    reg = LocalRegistry(run[0].registry.network_id)
    _slow(monkeypatch, reg.orderer.app, "check_tx")
    out = _together([lambda op=op: reg.register_node(op["payload"]) for op in regs])
    assert not any(isinstance(o, BaseException) for o in out), out
    assert sorted(e["entry"]["op_id"] for e in out) == sorted(op["op_id"] for op in regs)
    assert sorted(e["entry"]["height"] for e in out) == list(range(1, len(regs) + 1))
    assert all(len(b["txs"]) == 1 for b in reg.orderer.engine.records())  # no empty block
    reg.verify_log()

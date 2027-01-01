"""ADR 0007 Amendment 11: the state commitment is one bucketed Merkle tree over every collection
of the state, kept up to date at a cost that depends on what a block changes, not on how large
the state is. Every other test checks, after every block, that the incremental app hash equals
the hash built from nothing (``DGI_CHECK_APP_HASH``, tests/conftest.py); these test the tree
itself, its cost and the settlement queue as a map."""

from __future__ import annotations

import random
import statistics
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_settlement import cap, flows, number_task, reveal_in_one_block, silent_flows

from dgi.config import load_config
from dgi.orderer import StateHasher

BH = "sha256:" + "0" * 64  # a block hash; the app hash seals it (Amendment 18)
from dgi.registry import COLLECTIONS, NodeRecord, RegistryState, WorkflowState
from dgi.statetree import (
    BUCKETS,
    RecordsDict,
    TrackedDict,
    TrackedList,
    TrackedSet,
    full_root,
)


@pytest.fixture(scope="module")
def cfg():
    return load_config(Path(__file__).resolve().parent.parent / "configs" / "pool-mock.toml")


def machine_of(state: RegistryState | None = None) -> SimpleNamespace:
    """What StateHasher reads of a state machine: its state and the keys it changed in place."""
    return SimpleNamespace(state=state or RegistryState(),
                           touched={"nodes": set(), "workflows": set(), "calibration_sets": set()})


def node(i: int) -> NodeRecord:
    return NodeRecord(node_id=f"node-{i}", operator_id=f"op-{i % 3}", public_key=f"k{i}", status="Active",
                      model={"i": i}, model_provenance_id=f"m{i}", runtime={}, runtime_provenance_id=f"r{i}",
                      infrastructure=["cloud"])


def populated() -> RegistryState:
    """A state with entries in every collection, records at the second level included."""
    s = RegistryState()
    s.operators.update({f"op-{i}": f"key-{i}" for i in range(3)})
    for i in range(4):
        s.nodes[f"node-{i}"] = node(i)
    s.checkpoints["cp-1"] = {"participants": [{"node_id": "node-1"}]}
    s.signer_sequences.update({"node-1": 3, "node-2": 1})
    s.signer_sequences.update({"node-3": 7})
    s.requesters["req-1"] = "rkey"
    s.workflows["wf-1"] = WorkflowState(workflow_id="wf-1", height=1, body={"requirements": {"task_kind": "math"}},
                                        pool=[], pool_hash="h")
    s.beacons[1] = {"round": 1, "height": 5, "value": "v1"}
    s.beacons[2] = {"round": 2, "height": 9, "value": "v2"}
    s.beacon_next = 3
    s.records.setdefault("liveness", {})["node-1"] = {"assigned": 1, "withdrawn": 0, "no_answer": 0}
    s.records.setdefault("contribution", {})["node-2"] = {"derivation": {"math": {"settled": 2, "agreed": 1}}}
    s.withdrawals_by_operator["op-1"] = 2
    s.calibration_sets["set-1"] = {"commit": "c"}
    s.suppliers["sup-1"] = "skey"
    s.open_grants["g-1"] = "wf-1"
    s.requester_operators["req-1"] = "op-1"
    s.reveal_records["op-1"] = {"due": 1, "missed": 0}
    s.claim_records["op-1"] = {"made": 1, "bad": 0}  # ADR 0005 §6
    s.unclosed["wf-1"] = None
    s.answer_pending["wf-1"] = None
    s.schedule["12"] = [["answers", "wf-1"]]
    s.checkers["chk-1"] = {"operator_id": "op-2", "public_key": "ck", "environment": {}}
    s.missed_syntheses["op-1"] = 1
    for wid in ("wf-1", "wf-2", "wf-3"):
        s.enqueue(wid)
    s.checkpoints_by_workflow["wf-1"] = {"hypothesis/node-1": "cp-1"}
    s.workflows_by_task["sha256:t1"] = ["wf-1"]
    s.task_first_registered["0123456789abcdef"] = 1  # Amendment 14
    s.enqueue_retirement("wf-1")
    s.supplier_operators["supplier-1"] = "op-1"  # Amendment 16
    s.calibration_open["op-1"] = {"set-1": 3}
    s.validators["ed25519:v1"] = {"operator_id": "op-1", "status": "active", "powers": [[1, 10]],  # Amendment 17
                                  "last_change": 0, "address": "AB", "missed": 0}
    s.validator_proposals["vp-1"] = {"kind": "power", "subject": "ed25519:v1", "approvals": []}
    s.validator_applications["va-1"] = {"operator_id": "op-2", "validator_key": "ed25519:v2", "power": 3,  # ADR 0015
                                        "applied_at": 1, "valid_until": 99, "votes": {"ed25519:v1": {"number": 1, "vote": "yes"}}}
    s.validator_applying["ed25519:v2"] = "va-1"
    s.validator_supported["va-1"] = None
    s.validator_applicants["op-2"] = {"number": 1, "open": "va-1"}
    s.validator_challenges["op-1"] = ["va-1"]
    s.validator_seats["0"] = {"holder": "ed25519:v1", "incoming": None, "ends": 90, "empty_since": None}
    s.validator_served["op-1"] = {"terms": 1, "left": None, "ends": 90}
    s.governance_members["op-2"] = {"since": 0, "until": 90}
    s.member_applications["ma-1"] = {"operator_id": "op-3", "votes": {"op-2": {"number": 1, "vote": "yes"}}, "validator_votes": {}}
    s.member_supported["ma-1"] = None
    s.member_applicants["op-3"] = {"number": 1, "open": "ma-1"}
    s.member_removals["mr-1"] = {"operator_id": "op-2", "votes": {}}
    s.rules_in_force["workflow_retention"] = [[0, 10000], [9, 5000]]
    s.rule_changes["rc-1"] = {"proposer": "op-2", "changes": [{"name": "min_members", "from": 5, "to": 6}], "votes": {}, "stops": {}}
    s.rule_proposers["op-2"] = {"number": 1, "open": "rc-1"}
    s.operator_presence["op-2"] = {"number": 1, "away_since": 9}  # ADR 0017
    s.vouches["op-3"] = {"op-1": {"key": "k", "at": 9}}  # ADR 0020
    s.vouchers["op-1"] = {"number": 1, "given": [9], "for": ["op-3"]}
    s.operators_served["op-1"], s.operators_seen["op-1"], s.guest_work["wf-1"] = 9, 9, None
    s.ancestor_validator_keys["ed25519:Vk0"] = None
    s.rule_changes_objected["rc-1"] = None
    s.offices["ethics"] = {"holder": "op-2", "since": 3, "ends": 90, "next": None, "votes": {}}  # ADR 0018
    s.office_candidacies["oc-1"] = {"operator_id": "op-2", "offices": ["ethics"], "votes": {}}
    s.office_supported["oc-1"] = None
    s.office_candidates["op-2"] = {"number": 1, "open": "oc-1"}
    s.office_served["op-2"] = {"terms": 1, "left": None}
    s.office_draw["last"] = {"number": 1, "office": "ethics", "candidates": {"op-2": "oc-1"}, "drawn_at": None}
    s.office_statements["os-1"] = {"office": "ethics", "kind": "call", "answers": {}, "offices": {"ethics": {"operator_id": "o", "answer": "agree"}}}
    s.office_period["now"] = {"number": 1, "from": 1, "ends": 9, "reported": [], "joint": False}
    s.accounts["op-1"] = 5  # ADR 0019
    s.treasury["now"] = {"balance": 95, "new": 0, "period": 1, "from": 1, "ends": 9, "start": 100, "granted": 5, "fees": 3}
    s.coins_locked["wf-1"] = {"operator_id": "op-1", "price": 2, "roles": 3, "settled": ["review"]}
    s.work_undrawn["wf-1"] = None
    s.blocks_signed["op-1"] = 4
    s.coins_sent["op-1"] = 2
    s.former_operator_keys["ed25519:old"] = {"op-1": 7}
    s.treasury_grants["tg-1"] = {"proposer": "op-1", "payments": [{"operator_id": "op-2", "amount": 1}], "votes": {}, "stops": {}}
    s.treasury_proposers["op-1"] = {"number": 1, "open": "tg-1"}
    s.treasury_grants_objected["tg-1"] = None
    s.validator_affiliations["op-1"] = {"group": "g", "version": 1, "dependencies": {}, "p2p_id": ""}
    s.node_keys.update({f"k{i}": f"node-{i}" for i in range(4)})  # Amendment 19
    s.gateways["gw-1"] = {"operator_id": "op-9", "public_key": "gk", "tls_public_key": "tk", "stopped_at": None,
                          "anchor": None}  # ADR 0011
    s.gateway_keys.update({"gk": "gw-1", "tk": "gw-1"})
    s.gateway_policies[1] = {"from": 4, "policy": {"version": 1}}
    s.gateway_policy_grants[1] = 5
    s.nodes["node-2"].suspensions = {"operator": {"reason_hash": "sha256:" + "0" * 64, "from": 3, "until": None},
                                     "validators": {"reason_hash": "sha256:" + "1" * 64, "from": 4, "until": 9}}
    s.nodes["node-2"].key_history = [[1, "k-old"], [5, "k2"]]
    s.node_keys["k-old"] = "node-2"
    # ADR 0009: a drand network's beacon uses, wanted rounds and recorded rounds.
    s.beacon_uses["draw:wf-1"] = {"kind": "draw", "workflow_id": "wf-1", "namings": [[3, 9000, 7]], "stood_at": 4}
    s.beacon_uses["points:wf-2"] = {"kind": "points", "workflow_id": "wf-2",
                                    "namings": [[5, 12000, 8], [6, 21000, 11]], "stood_at": None}
    s.beacon_unchecked["points:wf-2"] = 6
    s.beacon_wanted.update({7: 1, 11: 1})
    s.drand_rounds[7] = {"value": "ab" * 32, "height": 5}
    s.beacon_relayable[13] = 2
    s.nodes["node-3"].status, s.nodes["node-3"].exited_at = "Exited", 6
    s.workflows["wf-1"].authority_revoked = ["g-1"]
    return s


def test_every_collection_field_is_tracked_and_in_the_tree():
    s = populated()
    assert set(COLLECTIONS) == {f for f in vars(s) if f != "changes" and f not in s.scalars()}
    for name in COLLECTIONS:
        assert isinstance(getattr(s, name), (TrackedDict, TrackedSet, TrackedList)), name
        assert any(path.split("/")[0] == name for path, _, _ in s.leaves()), f"{name} has no leaf"
    assert isinstance(s.records, RecordsDict)
    assert all(isinstance(t, TrackedDict) and t.path == f"records/{k}" for k, t in dict.items(s.records))


def test_the_incremental_root_equals_the_full_root_after_random_changes():
    """A thousand random writes, removals and in-place changes in batches: after each batch the
    incremental app hash equals the hash built from nothing."""
    rng = random.Random(11)
    s = populated()
    m = machine_of(s)
    hasher = StateHasher()
    assert hasher.app_hash(m, BH) == StateHasher.full(m, BH)
    for batch in range(50):
        for _ in range(20):
            r, k = rng.randrange(12), f"k{rng.randrange(40)}"
            if r == 0:
                s.suppliers[k] = f"key-{batch}"
            elif r == 1:
                s.suppliers.pop(k, None)
            elif r == 2:
                s.reveal_records.setdefault(k, {"due": 0, "missed": 0})["due"] += 1
            elif r == 3:
                s.reveal_records.pop(k, None)
            elif r == 4:
                s.records.setdefault("review", {}).setdefault(k, {}).setdefault("math", {"n": 0})["n"] += 1
            elif r == 5:
                s.schedule.setdefault(str(rng.randrange(9)), []).append(["reveal", k])
            elif r == 6:
                s.schedule.pop(str(rng.randrange(9)), None)
            elif r == 7:
                s.enqueue(k)
            elif r == 8 and s.settlement_head < s.settlement_tail:
                del s.settlement_queue[s.settlement_head]
                s.settlement_head += 1
            elif r == 9:
                s.beacons[s.beacon_next] = {"round": s.beacon_next, "height": batch, "value": k}
                s.beacon_next += 1
            elif r == 10:
                s.workflows["wf-1"].current.append({"role": k})
                m.touched["workflows"].add("wf-1")
            else:
                s.missed_syntheses[k] = s.missed_syntheses.get(k, 0) + 1
        s.height += 1
        assert hasher.app_hash(m, BH) == StateHasher.full(m, BH), f"batch {batch}"
        assert not s.changes


def test_a_tracked_set_logs_what_it_adds_and_removes():
    log = set()
    t = TrackedSet("ids", log, ["a"])
    log.clear()
    t.add("b")
    t.discard("a")
    t |= {"c"}
    assert log == {("ids", "b"), ("ids", "a"), ("ids", "c")} and t == {"b", "c"}


def test_a_collection_replaced_whole_is_tracked():
    s = populated()
    m = machine_of(s)
    hasher = StateHasher()
    hasher.app_hash(m, BH)
    s.open_grants = {"g-9": "wf-9"}
    s.suppliers = {"sup-9": "k9"}
    assert isinstance(s.open_grants, TrackedDict) and isinstance(s.suppliers, TrackedDict)
    assert hasher.app_hash(m, BH) == StateHasher.full(m, BH)


def entry_changes():
    """One change to one entry of each kind the amendment names, and of every other field."""
    def queued(s):
        s.settlement_queue[s.settlement_head + 1] = "wf-other"

    def nested(s):
        s.records["contribution"]["node-2"]["derivation"]["math"]["agreed"] += 1

    return {
        "queued workflow": queued,
        "supplier": lambda s: s.suppliers.update({"sup-2": "k2"}),
        "beacon": lambda s: s.beacons[1].update(value="other"),
        "nested record": nested,
        "record kind": lambda s: s.records.setdefault("pairing", {}),
        "operator": lambda s: s.operators.update({"op-0": "other"}),
        "signer sequence": lambda s: s.signer_sequences.update({"node-1": 4}),
        "reveal record": lambda s: s.reveal_records["op-1"].update(missed=1),
        "schedule": lambda s: s.schedule["12"].append(["reveal", "wf-1"]),
        "unclosed": lambda s: s.unclosed.pop("wf-1"),
        "checker": lambda s: s.checkers["chk-1"].update(environment={"x": 1}),
        "queue head": lambda s: setattr(s, "settlement_head", 1),
        "height": lambda s: setattr(s, "height", 1),
    }


@pytest.mark.parametrize("kind", list(entry_changes()))
def test_changing_any_one_entry_changes_the_root(kind):
    s = populated()
    m = machine_of(s)
    hasher = StateHasher()
    before = hasher.app_hash(m, BH)
    entry_changes()[kind](s)
    after = hasher.app_hash(m, BH)
    assert after != before
    assert after == StateHasher.full(m, BH)


def test_the_tree_is_the_same_function_of_the_entries_whatever_the_order():
    a, b = RegistryState(), RegistryState()
    for i in range(50):
        a.suppliers[f"x{i}"] = "k"
        b.suppliers[f"x{49 - i}"] = "k"
    assert StateHasher.full(machine_of(a), BH) == StateHasher.full(machine_of(b), BH)
    # Paths keep collections apart: the same key in two maps is two leaves.
    c, d = RegistryState(), RegistryState()
    c.suppliers["x"] = "k"
    d.requesters["x"] = "k"
    assert StateHasher.full(machine_of(c), BH) != StateHasher.full(machine_of(d), BH)
    assert full_root([]) == full_root(iter(()))


def test_the_queue_keeps_reveal_order_across_head_and_tail(cfg):
    """Amendment 11 item 2: the queue is a map from position to workflow with a head and a tail;
    a block removes entries at the head and the reveal adds them at the tail, in reveal order."""
    a, b = flows(cfg, [number_task("num-a"), number_task("num-b")])
    cap(a, 1)
    reveal_in_one_block([b, a])
    state = a.reg.machine.state
    assert state.queued() == [b.wid, a.wid]
    assert (state.settlement_head, state.settlement_tail) == (0, 2)
    a.reg.advance(1)  # b's second comparison: b leaves
    assert state.queued() == [a.wid] and (state.settlement_head, state.settlement_tail) == (1, 2)
    assert dict(state.settlement_queue) == {1: a.wid}
    a.reg.advance(2)
    assert state.queued() == [] and state.settlement_head == state.settlement_tail == 2
    assert dict(state.settlement_queue) == {}


def test_positions_keep_counting_after_the_queue_empties(cfg):
    flows_ = silent_flows(cfg, [number_task(f"num-{i}") for i in range(3)])
    cap(flows_[0], 2)
    reveal_in_one_block(flows_)
    state = flows_[0].reg.machine.state
    assert state.queued() == [flows_[2].wid] and state.settlement_head == 2
    flows_[0].reg.advance(1)
    assert state.queued() == [] and state.settlement_head == state.settlement_tail == 3


# ---------------------------------------------------------------------------
# The cost (Amendment 11 item 1)
# ---------------------------------------------------------------------------

CHANGES = 256  # of each kind, per block: settled, revealed, new signer sequences


def sized_state(n: int) -> RegistryState:
    """A state with n signer sequences and a settlement queue n long. (Before Amendment 13 this
    measured n used operation ids, a set; the state no longer keeps one.)"""
    s = RegistryState()
    s.signer_sequences = {f"signer-{i:064x}": i for i in range(n)}
    s.settlement_queue = {i: f"wf-{i}" for i in range(n)}
    s.settlement_tail = n
    return s


def block_ms(m: SimpleNamespace, hasher: StateHasher, j: int) -> float:
    s = m.state
    for _ in range(CHANGES):
        del s.settlement_queue[s.settlement_head]
        s.settlement_head += 1
        s.enqueue(f"wf-{j}-{s.settlement_tail}")
        s.signer_sequences[f"signer-{j}-{s.settlement_tail}"] = j
    start = time.perf_counter()
    hasher.app_hash(m, BH)
    return (time.perf_counter() - start) * 1000


def test_a_block_costs_about_the_same_at_ten_thousand_and_a_million_entries():
    """Measured on the build machine, 768 changed entries a block (the hash only):
    10,000 entries in each of two maps (signer sequences, before Amendment 13 operation ids)
    and the queue: about 5 ms; 1,000,000 of each: about 11 ms. The whole state
    hashed at 1,000,000 entries, as before the amendment, took about 1 s. A block's cost grows only
    with its buckets' sizes, n / 65,536 entries each."""
    medians = {}
    for n in (10_000, 1_000_000):
        m = machine_of(sized_state(n))
        hasher = StateHasher()
        hasher.app_hash(m, BH)
        times = [block_ms(m, hasher, j) for j in range(15)]
        medians[n] = statistics.median(times)
        if n == 10_000:
            assert hasher.app_hash(m, BH) == StateHasher.full(m, BH)
    small, large = medians[10_000], medians[1_000_000]
    assert large < 4 * small + 5, f"{large:.1f} ms at 1M entries against {small:.1f} ms at 10k"
    assert large < 100, f"{large:.1f} ms at 1M entries: more than a tenth of the block interval"
    assert BUCKETS == 65_536

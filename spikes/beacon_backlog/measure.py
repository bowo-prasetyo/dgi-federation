"""Measure what a drand backlog costs a node (ADR 0009 Amendment 2): §11.2 gives the numbers before
the amendment was built, and §11.9 the numbers after.

Run from the repository root:  python spikes/beacon_backlog/measure.py

It builds a drand network in process, with the test beacon, and then fills the beacon collections with
a backlog of W waiting rounds and U waiting uses. The uses are copies of a real use, with distinct
keys, written into the state directly: enough to measure memory and the cost of each step, not a
ledger that ``check_indexes`` would accept. Times are medians on this machine; only their growth and
their order of magnitude matter.
"""

from __future__ import annotations

import copy
import json
import statistics
import sys
import time
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))

from test_beacon import DrandFlow, load_config, number_task

from dgi.beacon import RoundRelay, build_round, relayable_rounds
from dgi.consensus import MAX_BLOCK_BYTES
from dgi.orderer import encode_operation


def median_ms(fn, n: int) -> float:
    times = []
    for _ in range(n):
        t = time.perf_counter()
        fn()
        times.append((time.perf_counter() - t) * 1000)
    return statistics.median(times)


def main() -> None:
    cfg = load_config(ROOT / "configs" / "pool-mock.toml")
    f = DrandFlow(cfg, number_task(), register=False)
    f.reg.register_workflow(f.registration())
    f.tick(blocks=2)  # the draw's naming stands, then is confirmed: a waiting use, as in a backlog
    m, tb, net = f.m, f.tb, f.net
    real_use = copy.deepcopy(next(iter(m.state.beacon_uses.values())))
    out: dict[str, object] = {}

    # 1. Verifying one round, and one beaconRound operation's size.
    sig = tb.sign(1_000_000)
    out["verify_ms"] = round(median_ms(lambda: tb.chain.verify(1_000_000, sig), 50), 2)
    tx = encode_operation(net, "beaconRound", build_round(net, 1_000_000, sig))
    out["beacon_round_tx_bytes"] = len(tx.encode())
    per_block = MAX_BLOCK_BYTES // len(tx.encode())
    out["beacon_rounds_in_a_full_block"] = per_block
    out["verify_s_for_a_full_block"] = round(per_block * out["verify_ms"] / 1000, 1)
    out["g_max"] = m.params.g_max
    out["verify_s_for_g_max_forced_rounds"] = round(m.params.g_max * out["verify_ms"] / 1000, 2)
    cap = m.params.max_beacon_rounds_per_block
    out["max_beacon_rounds_per_block"] = cap
    out["verify_s_for_a_block_at_the_cap"] = round(cap * out["verify_ms"] / 1000, 3)

    # 2. Memory: one use, in memory and as JSON.
    out["use_json_bytes"] = len(json.dumps(real_use, sort_keys=True, separators=(",", ":")))
    tracemalloc.start()
    before = tracemalloc.take_snapshot()
    copies = {f"draw:wf-{i}": copy.deepcopy(real_use) for i in range(10_000)}
    after = tracemalloc.take_snapshot()
    tracemalloc.stop()
    used = sum(s.size_diff for s in after.compare_to(before, "filename"))
    out["use_memory_bytes"] = used // 10_000
    del copies

    # 3. Per-step costs as the backlog grows.
    base = 2_000_000
    rows = []
    for w in (1_000, 10_000, 100_000):
        m.state.beacon_wanted.clear()
        m.state.beacon_relayable.clear()
        for i in range(w):
            m.state.beacon_wanted[base + i] = 1
            m.state.beacon_relayable[base + i] = 1
        m.rebuild_waiting_rounds()  # the state was written directly (§11.4 item 3)
        height = m._exec_height()
        top = base + min(w, cap) - 1  # the highest round that may still be forced: the costliest to rank
        payload = {"network_id": net, "source": "drand", "round": top, "signature": "00"}
        row = {
            "waiting_rounds": w,
            "forceable_rounds_ms": round(median_ms(lambda h=height: m._forceable_rounds(h), 5), 2),
            "role_of_ms": round(median_ms(lambda p=payload: m.role_of("beaconRound", p), 5), 3),
            "relayable_rounds_ms": round(median_ms(lambda: relayable_rounds(m.state), 5), 2),
        }
        row["role_of_ms_for_g_max_ops"] = round(row["role_of_ms"] * min(w, m.params.g_max), 1)
        rows.append(row)
    out["by_backlog"] = rows

    # 4. Recording rounds: the state machine's work per beaconRound, verification included.
    m.state.beacon_wanted.clear()
    m.state.beacon_relayable.clear()
    n = 200
    rounds = [base + i for i in range(n)]
    for r in rounds:
        m.state.beacon_wanted[r] = 1
    m.rebuild_waiting_rounds()
    sigs = {r: tb.sign(r) for r in rounds}
    t = time.perf_counter()
    for r in rounds:
        m._validate_drand_round({"network_id": net, "source": "drand", "round": r, "signature": sigs[r]})()
    out["record_round_ms"] = round((time.perf_counter() - t) * 1000 / n, 2)

    # 5. The relay's pass: one fetch per due, unheld round, in order, whatever the backlog.
    calls = []

    def source(r: int) -> str | None:
        calls.append(r)
        time.sleep(0.01)
        return None

    from dgi.beacon import TestBeacon

    old = TestBeacon(b"measure", genesis_time=int(time.time()) - 86_400)  # every round below is due
    relay = RoundRelay(old.chain, source, max_fetch=2 * cap, max_held=2 * cap)
    due = list(range(1, 1001))
    t = time.perf_counter()
    relay.refresh(due)
    out["relay_pass_s_for_1000_due_rounds_at_10ms_each"] = round(time.perf_counter() - t, 2)
    out["relay_fetches_in_one_pass"] = len(calls)

    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()

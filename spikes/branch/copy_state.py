"""What happens if a group simply copies the ledger's state and goes on under another name (ADR 0017 §2).

Two workflows finish on network A and a third is under way, with its roles assigned. Then the state is put, as it is, on a
network B, where nobody but the copier takes part. Run: ``python spikes/branch/copy_state.py``
"""

from __future__ import annotations

import json
import time
from dataclasses import replace
from pathlib import Path

from dgi.config import build_federation, load_config
from dgi.nodes import build_exit_node
from dgi.operations import build_missed_deadline
from dgi.orderer import StateHasher, decode_operation
from dgi.registry import BlockContext, Context, RegistryError, StateMachine
from dgi.snapshot import restore_state
from dgi.state import NodeRecord, RegistryState
from dgi.statetree import canonical
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parents[2]


def copied(state: RegistryState) -> RegistryState:
    """A state with the same leaves, as a snapshot gives it."""
    return restore_state([(p, k, json.loads(canonical(v))) for p, k, v in state.leaves()], json.loads(canonical(state.scalars())))


def pass_blocks(m: StateMachine, until: int, *ops) -> list:
    """Blocks on the bare state machine up to ``until``; ``ops`` in the last one."""
    results = []
    while m.state.height < until:
        h = m.state.height + 1
        m.begin_block(BlockContext(height=h, network_id=m.network_id, block_hash="sha256:" + "0" * 64, last_commit_round=0))
        for op in ops if h == until else ():
            results.append(m.apply(*op, Context(m._block, 0)))
        m.end_block()
    return results


def main() -> None:
    cfg = replace(load_config(ROOT / "configs" / "pool-mock.toml"), allow_code_execution=False)
    tasks = load_tasks(ROOT / "benchmarks" / "math-120.jsonl")[:3]
    a = build_federation(cfg, tasks, clock=True)
    for t in tasks[:2]:
        a.workflow.run(t)
    wid = a.workflow._workflow_id(tasks[2])
    a.workflow._assign(tasks[2], wid)
    ops = [tx for b in a.registry.orderer.app.store.records() for tx in b["txs"]]

    other = "a-branch"
    m = StateMachine(other, a.registry.machine.params, tuple(a.registry.machine.checker_operators.items()))
    m.restore(copied(a.registry.state))
    print(f"network A: height {a.registry.height}, {len(a.registry.state.nodes)} nodes")

    print("\n1. Which of A's operations does another network take?")
    for name in (other, cfg.network_id):
        taken = 0
        for tx in ops:
            try:
                decode_operation(tx, name)
                taken += 1
            except ValueError:
                pass
        print(f"   under the name {name!r}: {taken} of {len(ops)} are of that network")

    print("\n2. Nodes whose operators never agreed to take part in B:")
    print(f"   {sum(m.is_active(n) for n in m.state.nodes)} are Active in B, and would be drawn")
    wf = m.workflow(wid)
    holder = wf.holder("hypothesis")
    before = m.state.records.get("liveness", {}).get(holder["node_id"], {})
    print(f"   one holds a role in B, of the workflow under way; its liveness record: {dict(before)}")
    late = build_missed_deadline(other, workflow_id=wid, role="hypothesis", node_id=holder["node_id"])
    result, = pass_blocks(m, m.role_deadline(wf, "hypothesis", holder["node_id"]) + 1, ("recordWithdrawal", late))
    assert result.code == 0, result.log
    print(f"   after its deadline in B:                                      {dict(m.state.records['liveness'][holder['node_id']])}")

    print("\n3. What A does later doesn't reach B:")
    op = holder["operator_id"]
    rec = a.registry.state.nodes[holder["node_id"]]
    a.registry._append("exitNode", build_exit_node(cfg.network_id, node_id=rec.node_id, operator_id=op, version=rec.operator_version,
                                                   operator_key=a.operator_keys[op]))
    print(f"   {rec.node_id} exits from A: {a.registry.machine.node_status(rec.node_id)} in A, {m.node_status(rec.node_id)} in B")

    print("\n4. How long one pass over a state takes (every leaf hashed):")
    sample = next(iter(a.registry.state.nodes.values()))
    for n in (1_000, 10_000, 50_000):
        big = StateMachine("big")
        for i in range(n):
            big.state.operators[f"op-{i}"] = sample.public_key
            big.state.nodes[f"n-{i}"] = NodeRecord(**{**sample.__dict__, "node_id": f"n-{i}", "operator_id": f"op-{i}"})
        start = time.perf_counter()
        StateHasher.full(big, "sha256:" + "0" * 64)
        print(f"   {n:>6} operators with a node each: {time.perf_counter() - start:.1f} s")


if __name__ == "__main__":
    try:
        main()
    except RegistryError as e:
        raise SystemExit(f"refused: {e}") from e

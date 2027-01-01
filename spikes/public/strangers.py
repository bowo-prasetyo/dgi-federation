"""What one stranger gets who registers many nodes, each under an operator of its own (ADR 0020 §2.2). Nobody has to agree
to a registration, and nobody checks what it declares. About a minute:

    python spikes/public/strangers.py

Three cases: the stranger's nodes say that they run one model; they claim a different one each; and the same, but all operators
that nobody has vouched for are guests, which share one place in the draw and have 200 places for nodes (the rule of ADR 0020
§3.2, ``guests``, as it was built). Then a flood of registrations."""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import replace
from pathlib import Path

from dgi import selection
from dgi.affiliations import pool_now
from dgi.canonical import canonical_bytes
from dgi.config import build_federation, load_config
from dgi.guests import PLACES
from dgi.keys import KeyPair
from dgi.local_registry import LocalRegistry
from dgi.operations import build_activation, build_registration
from dgi.orderer import encode_operation
from dgi.registry import RegistryError
from dgi.tasks import load_tasks

ROOT = Path(__file__).resolve().parents[2]
CFG = load_config(ROOT / "configs" / "pool-mock.toml")
SPEC = CFG.nodes[1].spec
MINE = "x-"


def key(text: str) -> KeyPair:
    return KeyPair.from_seed(hashlib.sha256(text.encode()).digest())


def registration(i: int, lie: bool) -> dict:
    model = replace(SPEC.model, family=f"family-{i}", model_id=f"model-{i}", provider=f"maker-{i}", known_ancestors=(f"base-{i}",),
                    lineage_status="declared", synthetic_teachers=()) if lie else SPEC.model
    spec = replace(SPEC, node_id=f"{MINE}{i}", operator_id=f"{MINE}op-{i}", model=model)
    return build_registration(CFG.network_id, spec, key(f"operator {i}"), key(f"node {i}"))


def draws(lie: bool, together: bool) -> None:
    fed = build_federation(CFG, tasks := load_tasks(ROOT / "benchmarks" / "math-120.jsonl")[:1])
    fed.workflow.run(tasks[0])
    reg, had = fed.registry, 0
    if together:  # the six of the pool are known, and the stranger's aren't
        reg.machine.params = replace(reg.machine.params, guests=True)
        reg.state.operators_served.update({r.operator_id: 1 for r in reg.state.nodes.values()})
    requirements = next(iter(reg.state.workflows.values())).requirements
    for n in (6, 24, 54, PLACES if together else 300):
        for i in range(had, n):
            reg.register_node(registration(i, lie))
            reg.activate_node(build_activation(CFG.network_id, f"{MINE}{i}", key(f"operator {i}")))
        had, frozen = n, reg.machine._pool_snapshot(requirements)
        pool = pool_now(reg.state, reg.machine.params, frozen, reg.machine.counting(reg.machine.params))
        times = 1000 if n < 100 else 150
        some = both = 0
        began = time.perf_counter()
        for j in range(times):
            drawn = selection.draw(pool, hashlib.sha256(b"%d" % j).hexdigest(), f"wf-{j}", requirements)
            role = {a["role"]: a["node_id"].startswith(MINE) for a in drawn["assignments"]}
            some += any(role.values())
            both += role["hypothesis"] and role["derivation"]
        took = 1000 * (time.perf_counter() - began) / times
        print(f"  {n:4} nodes of {n + 6:4}: a role in {some / times:4.0%} of the workflows, both solvers in {both / times:4.0%}; "
              f"{took:5.1f} ms a draw, {len(canonical_bytes(frozen)) / 1024:4.0f} KB kept for each open workflow")
    if together:
        try:
            reg.register_node(registration(had, lie))
        except RegistryError as e:
            print(f"  One more: {e}")


def flood(n: int = 3000) -> None:
    ops = [registration(i, True) for i in range(n)]
    size = sum(len(encode_operation(CFG.network_id, "registerNode", o).encode()) for o in ops) / n
    reg = LocalRegistry(CFG.network_id)
    began = time.perf_counter()
    for o in ops:
        reg.register_node(o)
    each = (time.perf_counter() - began) / n
    print(f"Flood: {size:.0f} bytes and {1000 * each:.2f} ms for each registration. A full mempool of 5,000 is {5000 * each:.1f} s of "
          f"work for every node, and {5000 * size / 2**20:.1f} MB in every copy of the ledger.")


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    for title, lie, together in (("One model declared for all", False, False), ("A different model claimed for each", True, False),
                                 ("The same, with one place for all strangers together", True, True)):
        print(title)
        draws(lie, together)
    flood()

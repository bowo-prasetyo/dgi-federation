"""The work report (ADR 0018 §3.2 item 11): every workflow there has been, and what came of it, from the blocks. What the
office for Research looks at. A pure computation."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from typing import Any

from .canonical import hash_value
from .consensus import Genesis
from .gateway.reconcile import replay

OPEN, WITHOUT_STATUS = "open", "without_status"


def work(genesis: Genesis, blocks: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """The report, as of the last block. A workflow's status is that of its last synthesis; one that ended without any has
    none, and ``outcome`` says how its draw or the validators ended it. ``flags``: a disputed result."""
    for _, _, machine in replay(genesis, blocks):
        pass
    state, rows = machine.state, []
    known = {**{wid: a["workflow"] for wid, a in machine.archive.items()}, **dict(state.workflows.items())}
    for wid, wf in sorted(known.items(), key=lambda x: (x[1].height, x[0])):
        status = wf.syntheses[-1]["record"]["status"] if wf.syntheses else OPEN if wf.ended_at is None else WITHOUT_STATUS
        rows.append({"workflow_id": wid, "requester_id": wf.body["requester_id"], "registered_at": wf.height, "ended_at": wf.ended_at,
                     "outcome": wf.outcome, "status": status, "syntheses": len(wf.syntheses), "withdrawals": len(wf.withdrawals),
                     "roles": {a["role"]: a["node_id"] for a in wf.current}})
    report = {"network_id": genesis.chain_id, "height": state.height, "workflows": rows,
              "count": dict(sorted(Counter(r["status"] for r in rows).items())),
              "flags": [f"workflow {r['workflow_id']} is disputed" for r in rows if r["status"] == "disputed"]}
    return {**report, "report_hash": hash_value(report)}

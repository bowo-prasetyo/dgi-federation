"""Reports read from committed state, outside consensus: the settlement report (ADR 0007
§11.5.2 item 5) and what an identity test on a drand round rests on. Moved here from
:mod:`dgi.registry`, which re-exports them."""

from __future__ import annotations

from typing import Any

from .registry import StateMachine
from .state import WorkflowState
from .verification import bounded


def all_workflows(source: Any) -> list[WorkflowState]:
    """Every workflow registered so far, retired ones included (Amendment 14, §31.3 item 7), from a
    registry or a state machine; from a bare state, those in it. For reports, outside consensus."""
    machine = getattr(source, "machine", source)
    if isinstance(machine, StateMachine):
        return machine.all_workflows()
    state = getattr(source, "state", source)
    return sorted(state.workflows.values(), key=lambda wf: (wf.height, wf.workflow_id))


def settlement_report(state: Any, workflow_ids: Any = None) -> dict[str, Any]:
    """What a report over workflows with a real check states (ADR 0007 §11.5.2 item 5): it counts
    every revealed workflow, not only the synthesized ones, and states separately the missed
    reveals and missed syntheses. Outcomes are counted by how they settled, and the identity tests
    give the sum of their error bounds, log2 of sum eps_i (§11.5.1 item 8), None if there are none.
    ``outcomes_by_comparison`` splits the outcomes by the workflow's comparison type (§9 item 7).
    A report, read from committed state outside consensus: it may use floating point."""
    import math

    # ``state``: a registry or a state machine, so retired workflows count too (Amendment 14); or a state.
    chosen = sorted((wf for wf in all_workflows(state)
                     if wf.checks is not None and (workflow_ids is None or wf.workflow_id in workflow_ids)),
                    key=lambda wf: wf.workflow_id)
    kinds = ("recomputed_exact", "recomputed_identity_test", "attested")
    outcomes = dict.fromkeys(kinds, 0)
    by_type: dict[str, dict[str, int]] = {}
    epsilons = []
    over_one = 0  # identity tests whose round had more than one candidate (ADR 0009 Amendment 1)
    rounds: dict[str, set[int]] = {}  # drand chain hash -> the rounds r* of identity tests (ADR 0009 §3 item 7)
    for wf in chosen:
        for o in wf.checks["outcomes"].values():
            if o["settled_by"] == "attested":
                kind = "attested"
            elif o["method"] == bounded.IDENTITY_TEST:
                kind = "recomputed_identity_test"
                k = o.get("candidates", 1)
                epsilons.append(bounded.log2_epsilon(o["degree_bound"], o["points"], candidates=k))
                over_one += k > 1
                r = wf.checks.get("beacon")
                if r is not None:
                    rounds.setdefault(r["chain_hash"], set()).add(r["round"])
            else:
                kind = "recomputed_exact"
            outcomes[kind] += 1
            by_type.setdefault(wf.body["comparison"]["type"], dict.fromkeys(kinds, 0))[kind] += 1
    top = max(epsilons, default=None)
    from .beacon import backlog_figures

    backlog = backlog_figures(getattr(state, "machine", state))
    return {
        "workflows": len(chosen),
        "revealed": sum(1 for wf in chosen if wf.checks["revealed"] is not None),
        "settled": sum(1 for wf in chosen if wf.checks["outcomes_settled_at"] is not None),
        "synthesized": sum(1 for wf in chosen if wf.checks["revealed"] is not None and wf.syntheses),
        "missed_reveals": sum(1 for wf in chosen if wf.checks["missed_reveal"]),
        "missed_syntheses": sum(1 for wf in chosen if wf.checks["missed_synthesis"] is not None),
        "outcomes": outcomes,
        "outcomes_by_comparison": dict(sorted(by_type.items())),
        "identity_tests": len(epsilons),
        "sum_epsilon_log2": None if top is None else top + math.log2(sum(2 ** (e - top) for e in epsilons)),
        **({"beacon": {"source": "drand", "rounds": {h: sorted(rs) for h, rs in sorted(rounds.items())},
                       "identity_tests_with_candidates_over_1": over_one,
                       "draws_with_candidates_over_1": sum(
                           1 for wf in chosen if wf.assignment is not None
                           and (wf.assignment.get("seed") or {}).get("candidates", 1) > 1),
                       # From a registry or a state machine; a bare state has no derived index (§11.4 item 6).
                       **({"backlog": backlog} if backlog is not None else {}),
                       "assumption": DRAND_ASSUMPTION}} if rounds or backlog is not None else {}),
    }


# What an identity test on a drand round rests on (ADR 0009 §3 items 7 and 8, Amendment 1; ADR 0007 §11.5.1 item 6).
DRAND_ASSUMPTION = ("the points were unknown when the answers were fixed unless a threshold of drand's members "
                    "colluded to know a round early; a coalition able to stall consensus could choose among the "
                    "candidate rounds each record counts, and the stated bound covers that choice; honest "
                    "validators commit within beacon_margin_ms - beacon_skew_ms of a block's time (partial "
                    "synchrony); a coalition with a third or more of the voting power is not covered; BLS on "
                    "BLS12-381 is assumed secure")

"""The availability report (ADR 0013 §3.2 item 12): of each artifact of an open workflow, how many copies the
gateways' logs show, from the blocks and those logs. A pure computation, as reconciliation is.

What another gateway found of a copy comes before what its holder says of it: that is a proof, and the holder's
own check is its word. A receipt or a hash alone never counts.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from ..canonical import hash_value
from ..consensus import Genesis
from ..gateways import COPIES, current_policy, gateway_of, policy_at
from .copies import HELD, PROVED, stored
from .log import check_events, check_signatures
from .reconcile import ReconcileError, _malformed, replay

AVAILABLE, DEGRADED, UNAVAILABLE, UNVERIFIED = "available", "degraded", "unavailable", "unverified"
STATES = (AVAILABLE, DEGRADED, UNAVAILABLE, UNVERIFIED)


class _Said:
    """What the logs say of one gateway's copy of one artifact within the last interval."""

    def __init__(self) -> None:
        self.own: tuple[int, bool, str] | None = None  # (height, did it have the content in the end, what it found)
        self.others: dict[str, tuple[int, str]] = {}  # who asked -> (height, what it found), its last

    def row(self, signers: Iterable[str]) -> dict[str, Any] | None:
        """None: nobody has looked. Only who signed for the artifact too can have asked for a proof."""
        own, others = self.own, {g: x for g, x in self.others.items() if g in signers}
        if own is None and not others:
            return None
        last = max((h for h, _ in others.values()), default=-1)
        # Of the others' last findings, a proof at the same height outweighs a silence: one of them reached it.
        proved = [g for g, (h, what) in others.items() if h == last and what == PROVED]
        missing = own is not None and not own[1] and own[0] >= last
        held = not missing and (bool(proved) if others else own is not None and own[1])
        return {"held": held, "proved_to": sorted(proved),
                "last_asked": None if not others else {"height": last, "found": sorted(
                    {what for h, what in others.values() if h == last})},
                "own_check": None if own is None else {"height": own[0], "found": own[2], "held": own[1]}}


def availability(genesis: Genesis, blocks: Iterable[dict[str, Any]], logs: dict[str, list[dict[str, Any]]]
                 ) -> dict[str, Any]:
    """The report, as of the last block. ``logs``: gateway id -> its whole log. A gateway whose log is not given is
    known only by what others found of it. An event the gateway says it made at a height the blocks don't reach, or
    on another chain, counts for nothing."""
    network = genesis.chain_id
    checked = {gid: check_events(lines, network, gid, None) for gid, lines in logs.items()}
    looked: dict[int, list[tuple[str, dict[str, Any]]]] = {}
    for gid in sorted(checked):
        for line in checked[gid][1:]:
            event = line["event"]
            if event["kind"] == "copies" and _malformed(event) is None:
                looked.setdefault(event["body"]["view"]["height"], []).append((gid, event["body"]))
    top, seen, history = 0, [], []
    for height, app_hash, machine in replay(genesis, blocks):
        top = height
        seen += [(height, gid, body) for gid, body in looked.get(height, ()) if body["view"]["app_hash"] == app_hash]
    state = machine.state
    keys = {gid: g["public_key"] for gid, g in state.gateways.items()}
    for gid in sorted(checked):
        if gid not in keys:
            raise ReconcileError(f"the ledger has no gateway {gid}")
        check_signatures(checked[gid], keys[gid])

    said: dict[tuple[str, str, str], _Said] = {}  # (workflow, digest, gateway)
    policy = current_policy(state)
    interval = 0 if policy is None else policy["anchor_interval"]
    for height, gid, body in seen:
        for row in body["copies"]:
            slot = (row["workflow_id"], row["content_hash"])
            if row["own"] != HELD:
                history.append({"height": height, "gateway_id": gid, "workflow_id": slot[0], "content_hash": slot[1],
                                "found": row["own"], "repaired_from": row["repaired_from"]})
            if height < top - interval:
                continue
            said.setdefault((*slot, gid), _Said()).own = (height, row["own"] == HELD or row["repaired_from"] is not None,
                                                          row["own"])
            for other, what in row["others"].items():
                if other != gid:  # nobody proves anything to itself
                    said.setdefault((*slot, other), _Said()).others[gid] = (height, what)
    artifacts = []
    for wf in state.workflows.values():
        if wf.ended_at is not None or wf.stopped is not None:
            continue
        for cp, receipts in stored(machine, wf):
            grant = wf.grants[cp["authorization"]["capability_grant_id"]]
            asked = policy_at(state, grant["constraints"]["valid_from"])[COPIES]  # type: ignore[index]
            digest, holders = cp["artifact"]["content_hash"], {}
            for gid in sorted(receipts):
                row = said.get((wf.workflow_id, digest, gid), _Said()).row(receipts)
                if gateway_of(state, gid)["stopped_at"] is not None:  # type: ignore[index]
                    row = {**(row or {}), "held": False, "stopped": True}  # it gives nobody anything
                holders[gid] = row
            held = sum(r is not None and r["held"] for r in holders.values())
            artifacts.append({
                "workflow_id": wf.workflow_id, "role": cp["participants"][0]["role"], "content_hash": digest,
                "copies": asked, "held": held, "gateways": holders,
                "state": UNVERIFIED if all(r is None for r in holders.values()) else AVAILABLE if held >= asked
                else DEGRADED if held else UNAVAILABLE})
    artifacts.sort(key=lambda a: (a["workflow_id"], a["role"]))
    report = {"network_id": network, "height": top, "interval": interval, "artifacts": artifacts,
              "states": {s: sum(a["state"] == s for a in artifacts) for s in STATES}, "losses": history,
              "missing_logs": sorted(set(keys) - {g for g, lines in logs.items() if lines})}
    return {**report, "report_hash": hash_value(report)}

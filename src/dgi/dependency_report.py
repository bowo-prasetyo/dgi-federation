"""The dependency report (ADR 0014 §3.2 items 8 and 9): what stops if everything that depends on one name fails at
once, for validators, gateways and nodes together. A pure computation from the blocks, and no score.

Each answer is given twice: for the operators that disclosed the name, and as if every operator that didn't disclose
that kind were there too. The second is the worst case: silence never looks like diversity.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from . import selection
from .affiliations import KINDS, dependencies_of, owners
from .canonical import hash_value
from .consensus import Genesis
from .gateway.copies import stored
from .gateway.reconcile import replay
from .gateways import copies_asked, current_policy
from .registry import StateMachine
from .validators import AFFILIATION, NOTHING_SAID, power_at, validator_report

# How an open finding ended.
PASSED, DROPPED = "passed", "dropped"


class _Network:
    """What runs at one height, and what is left of it when some operators fail."""

    def __init__(self, machine: StateMachine) -> None:
        self.machine, state = machine, machine.state
        self.power: dict[str, int] = {}
        for rec in state.validators.values():
            if p := power_at(rec, state.height + 1):
                self.power[rec["operator_id"]] = self.power.get(rec["operator_id"], 0) + p
        policy = current_policy(state)
        # A gateway stopped for good gives nobody anything, and one no policy lists any more still holds copies.
        self.gateways = {gid: g["operator_id"] for gid, g in state.gateways.items() if g["stopped_at"] is None}
        self.listed = [] if policy is None else [g["gateway_id"] for g in policy["gateways"]
                                                 if g["gateway_id"] in self.gateways]
        self.copies = None if policy is None else copies_asked(state, policy)
        self.nodes = {n: rec.operator_id for n, rec in state.nodes.items() if machine.is_active(n)}
        self.artifacts = [
            {"workflow_id": wf.workflow_id, "role": cp["participants"][0]["role"], "content_hash": cp["artifact"]["content_hash"],
             "gateways": sorted(receipts)}
            for wf in state.workflows.values() if wf.ended_at is None and wf.stopped is None
            for cp, receipts in stored(machine, wf)]
        self.artifacts.sort(key=lambda a: (a["workflow_id"], a["role"]))
        # A draw is asked of the network as it is now: for each kind of task by the default rules, and by those of each
        # open workflow.
        asked = [(selection.SelectionConfig().requirements(kind), None) for kind in selection.TASK_KINDS]
        asked += [(wf.requirements, wf.workflow_id) for wf in state.workflows.values()
                  if wf.ended_at is None and wf.stopped is None and wf.requirements]
        self.draws: dict[str, dict[str, Any]] = {}
        for req, wid in asked:
            row = self.draws.setdefault(hash_value(req), {
                "requirements": req, "task_kind": req["task_kind"], "mode": req["mode"], "independence": req["independence"],
                "workflows": []})
            row["workflows"] += [] if wid is None else [wid]
        self.runs = {op: {"power": self.power.get(op, 0), "gateways": sorted(g for g, o in self.gateways.items() if o == op),
                          "nodes": sorted(n for n, o in self.nodes.items() if o == op)}
                     for op in sorted({*self.power, *self.gateways.values(), *self.nodes.values()})}
        self._answers: dict[frozenset[str], dict[str, Any]] = {}
        self.now = self.without(())

    def without(self, operators: Iterable[str]) -> dict[str, Any]:
        """What still works when everything these operators run fails."""
        gone = frozenset(operators)
        if gone not in self._answers:
            total, left = sum(self.power.values()), sum(p for op, p in self.power.items() if op not in gone)
            up = [g for g in self.listed if self.gateways[g] not in gone]
            down = frozenset(n for n, op in self.nodes.items() if op in gone)
            self._answers[gone] = {
                "power_left": left, "blocks": None if not total else 3 * left > 2 * total,
                "new_work": None if self.copies is None else
                len(owners(self.machine.state, (self.gateways[g] for g in up))) >= self.copies,
                "lost_artifacts": [a for a in self.artifacts
                                   if not any(self.gateways.get(g, "") not in {"", *gone} for g in a["gateways"])],
                "no_draw": [{k: v for k, v in d.items() if k != "requirements"} for d in self.draws.values()
                            if not self.machine.could_draw(d["requirements"], down)]}
        return self._answers[gone]

    def stopped(self, operators: Iterable[str]) -> dict[str, Any]:
        """What works now, and not without these operators."""
        ops = sorted(set(operators))
        then = self.without(ops)
        return {"operators": ops, "power_left": then["power_left"],
                **{k: None if then[k] is None else bool(self.now[k] and not then[k]) for k in ("blocks", "new_work")},
                **{k: [x for x in then[k] if x not in self.now[k]] for k in ("lost_artifacts", "no_draw")}}


def _in_words(total: int, stops: dict[str, Any], start: dict[str, Any] | None = None) -> list[str]:
    """What stops, beyond what ``start`` says already."""
    start = start or {"blocks": False, "power_left": total, "new_work": False, "lost_artifacts": [], "no_draw": []}
    lost = [a for a in stops["lost_artifacts"] if a not in start["lost_artifacts"]]
    draws = [d for d in stops["no_draw"] if d not in start["no_draw"]]
    kinds = ", ".join(sorted({f"{d['task_kind']} ({d['independence']})" for d in draws}))
    return [*([f"blocks ({stops['power_left']} of {total} power left)"]
              if stops["blocks"] and stops["power_left"] < start["power_left"] else []),
            *(["new work, for want of gateways"] if stops["new_work"] and not start["new_work"] else []),
            *([f"{len(lost)} artifacts of open workflows"] if lost else []),
            *([f"draws for {kinds}"] if draws else [])]


def _names(network: _Network, of: dict[str, dict[str, list[str]]], kind: str) -> dict[str, Any]:
    silent = [op for op in network.runs if kind not in of[op]]
    on: dict[str | None, list[str]] = {}
    for op in network.runs:
        for name in of[op].get(kind, ()):
            on.setdefault(name, []).append(op)
    if not on and silent:
        on[None] = []  # nobody named one, and all who said nothing may depend on the same
    return {"undisclosed": silent, "names": [
        {"name": name, "disclosed": network.stopped(ops), "worst": network.stopped([*ops, *silent])}
        for name, ops in sorted(on.items(), key=lambda x: x[0] or "")]}


def _flags(network: _Network, kinds: dict[str, Any]) -> list[str]:
    now, total = network.now, sum(network.power.values())
    flags = [f"with nothing failing, {what}" for what, bad in (
        ("no gateway of the policy is left", now["new_work"] is False),
        (f"{len(now['lost_artifacts'])} artifacts of open workflows have no gateway left", now["lost_artifacts"]))
        if bad]
    for kind, table in kinds.items():
        for row in table["names"]:
            sure, more = _in_words(total, row["disclosed"]), _in_words(total, row["worst"], row["disclosed"])
            if sure:
                flags.append(f"if {kind} {row['name']} fails, it stops: {'; '.join(sure)}")
            if more:
                unsaid = f"the {len(table['undisclosed'])} operators whose {kind} is undisclosed"
                flags.append(f"if {kind} {row['name']} fails and {unsaid} depend on it too, it "
                             f"{'also ' if sure else ''}stops: {'; '.join(more)}" if row["name"] else
                             f"if {unsaid} depend on one name and it fails, it stops: {'; '.join(more)}")
    return flags


class _Changes:
    """What changed in the affiliations after a height (item 9)."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []
        self._said: dict[str, dict[str, Any]] = {}
        self._open: dict[str, dict[str, Any]] = {}

    @staticmethod
    def _findings(machine: StateMachine) -> dict[str, dict[str, Any]]:
        return {pid: p for pid, p in machine.state.validator_proposals.items() if p["kind"] == AFFILIATION}

    def start(self, machine: StateMachine) -> None:
        self._said, self._open = dict(machine.state.validator_affiliations), self._findings(machine)

    def block(self, height: int, machine: StateMachine) -> None:
        said, still = machine.state.validator_affiliations, self._findings(machine)

        def row(op: str, what: str, **more: Any) -> None:
            self.rows.append({"height": height, "operator_id": op, "what": what, **more})

        for pid in sorted(set(still) - set(self._open)):
            p = still[pid]
            row(p["operator_id"], "challenged", proposal_id=pid, evidence_hash=p["evidence_hash"],
                **{k: p[k] for k in ("group", "dependencies") if k in p})
        for op in sorted(said):
            was, now = self._said.get(op, NOTHING_SAID), said[op]
            # At most one finding about an operator passes in a block, after every declaration in it.
            finding = now["findings"] > was["findings"]
            about_owner = finding and now["evidence_hash"] is not None and now["found"] == was["found"]
            moved = {} if was["group"] == now["group"] else {"group": [was["group"], now["group"]]}
            listed = _differences(was["dependencies"], now["dependencies"])
            if now["version"] > was["version"] and (listed or moved and not about_owner or not was["version"]):
                row(op, "declared", **({} if about_owner else moved), dependencies=listed)
            if about_owner:
                row(op, "found", **moved, evidence_hash=now["evidence_hash"])
            elif finding:
                row(op, "found", evidence_hash=now["found"]["evidence_hash"], dependencies=_differences(
                    (was["found"] or {"dependencies": {}})["dependencies"], now["found"]["dependencies"]))
        for pid in sorted(set(self._open) - set(still)):
            p = self._open[pid]
            op, held = p["operator_id"], said.get(p["operator_id"], NOTHING_SAID)
            stands = {k: held[k] for k in ("group", "evidence_hash")} if "group" in p else held["found"] or {}
            passed = held["findings"] == p["version"] > self._said.get(op, NOTHING_SAID)["findings"] \
                and all(p[k] == v for k, v in stands.items())
            row(op, "challenge_ended", proposal_id=pid, ended=PASSED if passed else DROPPED)
        self.start(machine)


def _differences(was: dict[str, Any], now: dict[str, Any]) -> dict[str, list[Any]]:
    """Each key whose value differs -> [before, after]; None: there was none."""
    return {k: [was.get(k), now.get(k)] for k in sorted({*was, *now}) if was.get(k) != now.get(k)}


def _shares(machine: StateMachine) -> dict[str, dict[str, int]]:
    report = validator_report(machine.state, machine.params, machine.state.height)
    out = {kind: {name: s["permille"] for name, s in table.items()} for kind, table in report["shares"].items()}
    return {**out, "undisclosed": {kind: s["permille"] for kind, s in report["undisclosed"].items()}}


def dependencies(genesis: Genesis, blocks: Iterable[dict[str, Any]], since: int | None = None) -> dict[str, Any]:
    """The report, as of the last block; ``since``: with what changed after that height."""
    changes, before = _Changes(), None
    for height, _, machine in replay(genesis, blocks):
        if since is not None and height > since:
            changes.block(height, machine)
        elif height == since:
            before = _shares(machine)
            changes.start(machine)
    state = machine.state
    if since is not None and before is None:
        raise ValueError(f"the blocks have no height {since}: they end at {state.height}")
    network = _Network(machine)
    of = {op: dependencies_of(state, op) for op in network.runs}
    kinds = {kind: _names(network, of, kind) for kind in KINDS}
    report = {"network_id": genesis.chain_id, "height": state.height, "total_power": sum(network.power.values()),
              "operators": {op: {**runs, "group": state.validator_affiliations.get(op, {}).get("group"),
                                 "dependencies": of[op]} for op, runs in network.runs.items()},
              "now": network.now, "kinds": kinds, "flags": _flags(network, kinds)}
    if before is not None:
        after = _shares(machine)
        report["since"] = {"height": since, "changes": changes.rows, "shares": {
            kind: moved for kind in after if (moved := _differences(before[kind], after[kind]))}}
    return {**report, "report_hash": hash_value(report)}

"""What a trial has shown so far (ADR 0020 §3.4 items 18 to 20), from the blocks: whether who took part, how long it ran, how
steadily blocks came and how work ended were as the design asks, and which of the exercises the ledger has traces of.

**The ledger can't show all of it.** That four people don't work for each other, that a newcomer had no help, or that somebody
switched machines off on purpose is the word of those who were there: the plan names them (:func:`read_plan`). An exercise counts
when the ledger shows what it would leave there and somebody has said that it was done.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .admission import PASSED
from .affiliations import dependencies_of, owner_of
from .asking import reason_of
from .beacon import quicknet
from .canonical import hash_value
from .consensus import START_TIME, Genesis, signers
from .gateway.reconcile import replay
from .incident_report import APPLIED, RELEASED, _Ledger
from .orderer import BlockStore
from .rule_changes import IN_FORCE, VERSION, change_id
from .validators import power_at

MINUTE, HOUR, DAY = 60_000, 3_600_000, 86_400_000
DAYS, OWNERS, PROVIDERS, COUNTRIES, MINUTES_PERMILLE = 30, 4, 3, 2, 990  # items 18 and 20
# Item 19: each is done once, and has to succeed. What the ledger shows of it is found below, under the same name.
EXERCISES = {
    "validator_away": "one validator gone for a day, and back",
    "provider_off": "a provider's machines switched off for an hour at least, and back",
    "newcomer": "somebody new joins by the guide alone, and its AI node does work",
    "key_replaced": "a key replaced",
    "validator_admitted": "a validator admitted, and its trial passed",
    "validator_removed": "a validator removed by a vote",
    "rule_changed": "a rule changed",
    "new_release": "a new release taken over",
    "incident": "an incident from report to end",
    "recovery": "all validators stopped, and the network recovered",
}
ROTATIONS = ("rotateKey", "rotateOperatorKey", "rotateValidatorKey")


class PlanError(ValueError):
    """The plan of the trial can't be read."""


def _time(said: Any) -> int:
    try:
        return int(datetime.strptime(said, START_TIME).replace(tzinfo=UTC).timestamp() * 1000)
    except (TypeError, ValueError):
        raise PlanError(f"{said!r} is no time as 2027-06-01T12:00:00Z") from None


def _window(said: dict[str, Any]) -> tuple[int, int]:
    low, high = _time(said.get("from")), _time(said.get("until"))
    if high <= low:
        raise PlanError(f"a time ends after it begins: {said['from']} to {said['until']}")
    return low, high


def read_plan(said: Any) -> dict[str, Any]:
    """``from_height`` and ``until_height``: the blocks that count. ``stops``: each {from, until, why}, announced before it began.
    ``exercises``: what was done, by name, each with ``by``, who says so; ``newcomer`` with its ``operator_id``, and
    ``provider_off`` with the ``provider`` as the ledger names it, ``from`` and ``until``."""
    if not isinstance(said, dict) or set(said) != {"from_height", "until_height", "stops", "exercises"}:
        raise PlanError("a plan is {from_height, until_height, stops, exercises}")
    low, high = said["from_height"], said["until_height"]
    if type(low) is not int or type(high) is not int or not 0 < low < high:
        raise PlanError("from_height and until_height are heights, the first below the second")
    if not isinstance(said["stops"], list) or any(not isinstance(s, dict) or set(s) != {"from", "until", "why"} for s in said["stops"]):
        raise PlanError("stops is a list, and each in it is {from, until, why}")
    done = said["exercises"]
    if not isinstance(done, dict) or set(done) - set(EXERCISES):
        raise PlanError(f"exercises are by name: {', '.join(EXERCISES)}")
    for name, e in done.items():
        want = {"by", *{"newcomer": ("operator_id",), "provider_off": ("provider", "from", "until")}.get(name, ())}
        if not isinstance(e, dict) or set(e) - {"note"} != want or not all(isinstance(v, str) and v for v in e.values()):
            raise PlanError(f"{name} is {{{', '.join(sorted(want))}}}, and a note if you like")
    return {"from": low, "until": high, "stops": sorted(_window(s) for s in said["stops"]),
            "off": _window(done["provider_off"]) if "provider_off" in done else None, "exercises": done}


# -- one's own word on the blocks ------------------------------------------------------------------------------------------------

def witness(genesis: Genesis, blocks: Path, height: int, who: str) -> dict[str, Any]:
    """What this node has at ``height``, or at its last block before that: the hash of the block and of the state after it. Each
    block names the two before it, so those who agree here agree on everything before."""
    store = BlockStore(blocks, genesis.chain_id, "application", genesis.start)
    record = store.get(min(height, store.last_height()))
    if record is None:
        raise ValueError(f"{blocks} has no block at height {height} or before")
    return {"network_id": genesis.chain_id, "who": who, "height": record["height"], "block_hash": record["block_hash"],
            "app_hash": record["app_hash"]}


# -- the report ---------------------------------------------------------------------------------------------------------------------

class _Away:
    """The times in which a validator with power signed nothing while blocks came."""

    def __init__(self, operator_id: str) -> None:
        self.operator_id, self.since, self.for_ms, self.blocks = operator_id, 0, 0, 0
        self.longest: dict[str, Any] = {"ms": 0}

    def missed(self, at: int, step: int) -> None:
        if not self.blocks:
            self.since = at
        self.blocks += 1
        self.for_ms += min(step, MINUTE)  # while the whole network stands still, nobody is away

    def signed(self, at: int) -> None:
        if self.for_ms > self.longest["ms"]:
            self.longest = {"ms": self.for_ms, "from": self.since, "until": at, "blocks": self.blocks}
        self.for_ms = self.blocks = 0


class _Trial:
    def __init__(self, genesis: Genesis, plan: dict[str, Any], at_heights: set[int]) -> None:
        self.genesis, self.plan, self.at_heights = genesis, plan, at_heights
        self.entries = self.height = self.signed_in_range = 0
        self.first: int | None = None
        self.last: int | None = None
        self.before: int | None = None  # the time of the block before
        self.minutes: set[int] = set()
        self.gaps: list[tuple[int, int]] = []
        self.hashes: dict[int, tuple[str, str]] = {}
        self.days: dict[int, dict[str, Any]] = {}
        self.away: dict[str, _Away] = {}
        self.seen: dict[str, list[Any]] = {name: [] for name in EXERCISES}
        self.named = {v.public_key.hex(): v for v in genesis.validators}
        self.known = signers(genesis)  # by name: whoever isn't in it is new
        self.status: dict[str, str] = {}
        self.left: set[str] = set()
        self.passed: set[str] = set()
        self.versions: set[str] = set()  # the proposals for a new version of the software
        self.incidents = _Ledger()
        self.off = {"hosted": [], "signed": 0, "after": False, "blocks": 0}
        self.models: dict[str, str] = {}

    # one block
    def block(self, record: dict[str, Any], machine: Any) -> None:
        height, at = record["height"], record.get("time_ms")
        if at is None:
            raise ValueError("these blocks have no times: a trial runs with the real beacon, whose blocks do")
        self.height = height
        if height in self.at_heights:
            self.hashes[height] = (record["block_hash"], record["app_hash"])
        self.incidents.block(machine, height)
        fresh = [e["entry"] for e in machine.entries[self.entries:]]
        self.entries = len(machine.entries)
        counts = self.plan["from"] <= height <= self.plan["until"]
        if counts:
            if self.first is None:
                self.first = at
            elif at - (self.before or at) >= MINUTE:
                self.gaps.append((self.before or at, at))
            self.last = at
            self.minutes.add(at // MINUTE)
            if at // DAY not in self.days or height == self.plan["until"]:
                self.days[at // DAY] = self._who(machine, height)
            self._signatures(record, machine, at)
            for how, cid, _ in machine.rule_events:
                if how == IN_FORCE:
                    self.seen["new_release" if cid in self.versions else "rule_changed"].append({"change_id": cid, "height": height})
        self._operations(fresh, machine, height, counts)
        self._validators(machine, height, counts)
        self.before = at

    def _who(self, machine: Any, height: int) -> dict[str, Any]:
        state = machine.state
        ops = sorted({v["operator_id"] for v in state.validators.values() if power_at(v, height) > 0})
        depends = {op: dependencies_of(state, op) for op in ops}
        return {"height": height, "operators": ops, "owners": len({owner_of(state, op) for op in ops}),
                "providers": sorted({h for d in depends.values() for h in d.get("hosting", ())}),
                "countries": sorted({r for d in depends.values() for r in d.get("region", ())}),
                "said_nothing": [op for op in ops if not {"hosting", "region"} <= set(depends[op])]}

    def _signatures(self, record: dict[str, Any], machine: Any, at: int) -> None:
        """A block names who signed the one before it."""
        if record.get("signers") is None:
            return
        signed, step, off = set(record["signers"]), at - (self.before or at), self.plan["off"]
        if off and not self.off["hosted"] and at >= off[0]:
            provider = self.plan["exercises"]["provider_off"]["provider"]
            self.off["hosted"] = sorted(v["address"] for v in machine.state.validators.values() if power_at(v, record["height"]) > 0
                                        and provider in dependencies_of(machine.state, v["operator_id"]).get("hosting", ()))
        if off and off[0] + MINUTE <= at <= off[1]:  # a minute for the last votes
            self.off["blocks"] += 1
            self.off["signed"] += len(signed & set(self.off["hosted"]))
        elif off and at > off[1] and signed.issuperset(self.off["hosted"]):
            self.off["after"] = True
        for v in machine.state.validators.values():
            if power_at(v, record["height"] - 1) <= 0:
                continue
            row = self.away.setdefault(v["address"], _Away(v["operator_id"]))
            if v["address"] in signed:
                row.signed(at)
            else:
                row.missed(at, step)

    def _operations(self, fresh: list[dict[str, Any]], machine: Any, height: int, counts: bool) -> None:
        for entry in fresh:
            operation, payload = entry["operation"], entry["payload"]
            body = payload.get("body", {})
            if operation == "proposeRuleChange" and any(c["name"] == VERSION for c in body["changes"]):
                self.versions.add(change_id(body))
            elif operation == "exitValidator":
                self.left.add(body["validator_key"])
            elif operation == "leaveNetwork":
                self.left |= {k for k, v in machine.state.validators.items() if v["operator_id"] == body["operator_id"]}
            elif operation in ROTATIONS and counts:
                self.seen["key_replaced"].append({"operation": operation, "height": height})
            elif operation == "recordCheckpoint" and counts:
                for p in payload["participants"]:
                    node = machine.state.nodes.get(p["node_id"])
                    if node is None:
                        continue
                    self.models[node.node_id] = node.model["provider"]
                    if node.operator_id not in self.known:
                        self.seen["newcomer"].append({"operator_id": node.operator_id, "node_id": node.node_id, "height": height})

    def _validators(self, machine: Any, height: int, counts: bool) -> None:
        for key, v in machine.state.validators.items():
            trial = (v.get("trial") or {"result": PASSED})["result"]  # one that the network began with had none
            if v["status"] == "exited" and self.status.get(key) not in (None, "exited") and key not in self.left and "rotated_to" not in v \
                    and trial == PASSED and counts:
                self.seen["validator_removed"].append({"validator_key": key, "operator_id": v["operator_id"], "height": height})
            self.status[key] = v["status"]
            if counts and v.get("trial") and trial == PASSED and v["trial"]["ended"] >= self.plan["from"] and key not in self.passed:
                self.passed.add(key)
                self.seen["validator_admitted"].append({"validator_key": key, "operator_id": v["operator_id"], "height": height})

    # what came of it
    def steadiness(self) -> dict[str, Any]:
        first, last = (self.first or 0) // MINUTE + 1, (self.last or 0) // MINUTE  # whole minutes alone
        planned = {m for low, high in self.plan["stops"] for m in range(max(first, low // MINUTE), min(last, high // MINUTE + 1))}
        want = [m for m in range(first, last) if m not in planned]
        without = [m for m in want if m not in self.minutes]
        return {"minutes": len(want), "without_a_block": len(without), "planned_stops": len(planned),
                "permille": (1000 * (len(want) - len(without)) // len(want)) if want else 0,
                "gaps": [{"from": _said(a), "until": _said(b), "seconds": (b - a) // 1000} for a, b in self.gaps
                         if any(m not in planned for m in range(a // MINUTE + 1, b // MINUTE))]}

    def evidence(self) -> dict[str, list[Any]]:
        out, off = dict(self.seen), self.plan["off"]
        out["validator_away"] = [
            {"operator_id": a.operator_id, "from": _said(one["from"]), "until": _said(one["until"]), "blocks": one["blocks"],
             "hours": one["ms"] // HOUR} for a in self.away.values() for one in [a.longest]
            if one["ms"] >= DAY and not (off and one["from"] <= off[1] and off[0] <= one["until"])]
        if off and off[1] - off[0] >= HOUR and (self.first or 0) <= off[0] and self.off["hosted"] and not self.off["signed"] and self.off["after"]:
            out["provider_off"] = [{"validators": self.off["hosted"], "blocks_meanwhile": self.off["blocks"]}]
        who = self.plan["exercises"].get("newcomer", {}).get("operator_id")
        out["newcomer"] = [e for e in self.seen["newcomer"] if e["operator_id"] == who][:1]
        out["recovery"] = [{"after_height": r.height} for r in self.genesis.recoveries if self.plan["from"] <= r.height < self.plan["until"]]
        out["incident"] = self._incidents()
        return out

    def _incidents(self) -> list[dict[str, Any]]:
        """Those in which nodes were contained or suspended, and released after a review: none just ran out."""
        found: dict[str, list[Any]] = {}
        for one in self.incidents.all.values():
            if "incident_id" in one.body and one.status == APPLIED:
                found.setdefault(one.body["incident_id"], []).extend(one.effects)
        return [{"incident_id": i, "nodes": sorted({e["node_id"] for e in effects if "node_id" in e})} for i, effects in sorted(found.items())
                if (held := [e for e in effects if "until" in e]) and all(e["how"] == RELEASED for e in held)
                and all(e["from"] >= self.plan["from"] for e in held)]

    def work(self, machine: Any) -> dict[str, Any]:
        """Each workflow asked for while it counted. One without a result needs a reason on the ledger."""
        known = {**{wid: a["workflow"] for wid, a in machine.archive.items()}, **dict(machine.state.workflows.items())}
        count: Counter[str] = Counter()
        lost = []
        for wid, wf in sorted(known.items()):
            if not self.plan["from"] <= wf.height <= self.plan["until"]:
                continue
            why = wf.syntheses[-1]["record"]["status"] if wf.syntheses else reason_of(wf)
            count[why or "no reason"] += 1
            if why is None:
                lost.append({"workflow_id": wid, "requester_id": wf.body["requester_id"], "registered_at": wf.height, "roles_done": sorted(wf.contributed),
                             "waits_for_checkers": bool(wf.checks and wf.checks["attest_roles"] and wf.checks["outcomes_settled_at"] is None)})
        return {"asked": sum(count.values()), "ended": dict(sorted(count.items())), "without_reason": lost}


def _said(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, UTC).strftime(START_TIME)


def trial(genesis: Genesis, blocks: Iterable[dict[str, Any]], plan: dict[str, Any], witnesses: Iterable[dict[str, Any]] = ()) -> dict[str, Any]:
    """The report, as of the last block. ``plan``: :func:`read_plan`'s. ``flags``: what is missing for the trial to pass."""
    witnesses = list(witnesses)
    run = _Trial(genesis, plan, {w["height"] for w in witnesses})
    now: dict[str, Any] = {}

    def watched() -> Iterator[dict[str, Any]]:
        for record in blocks:
            now["record"] = record
            yield record
    machine = None
    for _, _, machine in replay(genesis, watched()):
        if "record" in now:
            run.block(now["record"], machine)
    if machine is None or run.first is None:
        raise ValueError(f"these blocks end before height {plan['from']}, from which the trial counts")

    steady, work, evidence, flags = run.steadiness(), run.work(machine), run.evidence(), []
    days = (run.last - run.first) / DAY  # type: ignore[operator]
    if run.height < plan["until"]:
        flags.append(f"it isn't over: the last block here is {run.height}, and it ends with {plan['until']}")
    if days < DAYS:
        flags.append(f"it ran for {days:.1f} days, and has to run for {DAYS}")
    if genesis.beacon != quicknet():
        flags.append("its beacon isn't drand's quicknet")
    for name, least, what in (("owners", OWNERS, "owners of validators"), ("providers", PROVIDERS, "providers"), ("countries", COUNTRIES, "countries")):
        few = [_said(d * DAY)[:10] for d, who in sorted(run.days.items()) if (who[name] if name == "owners" else len(who[name])) < least]
        if few:
            flags.append(f"fewer than {least} {what} by what validators say of themselves, on {len(few)} of {len(run.days)} days, first on {few[0]}")
    if mock := sorted(n for n, provider in run.models.items() if provider == "mock"):
        flags.append(f"these nodes have no real model: {', '.join(mock)}")
    if not work["asked"]:
        flags.append("nobody asked for work")
    if steady["permille"] < MINUTES_PERMILLE:
        flags.append(f"{steady['without_a_block']} of {steady['minutes']} minutes outside the planned stops had no block: more than 1%")
    if work["without_reason"]:
        flags.append(f"{len(work['without_reason'])} workflows have no result, and no reason on the ledger")
    flags += _disagreements(genesis, run, witnesses)
    exercises = {name: {"what": what, "on_the_ledger": evidence[name][:20], "said": plan["exercises"].get(name),
                        "done": bool(evidence[name]) and name in plan["exercises"]} for name, what in EXERCISES.items()}
    flags += [f"not done: {e['what']}" + ("" if e["on_the_ledger"] or not e["said"] else " (the ledger doesn't show it)")
              + ("" if e["said"] or not e["on_the_ledger"] else " (the plan doesn't say who did it)") for e in exercises.values() if not e["done"]]
    report = {"network_id": genesis.chain_id, "height": run.height, "from_height": plan["from"], "until_height": plan["until"],
              "first_block": _said(run.first), "last_block": _said(run.last),  # type: ignore[arg-type]
              "hours": int(days * 24),
              "who": {_said(d * DAY)[:10]: w for d, w in sorted(run.days.items())}, "steadiness": steady, "work": work,
              "away": sorted(({"operator_id": a.operator_id, "longest_seconds": a.longest["ms"] // 1000, "now_away_seconds": a.for_ms // 1000}
                              for a in run.away.values()), key=lambda r: r["operator_id"]),
              "witnesses": witnesses, "exercises": exercises, "flags": flags}
    return {**report, "report_hash": hash_value(report)}


def _disagreements(genesis: Genesis, run: _Trial, witnesses: list[dict[str, Any]]) -> list[str]:
    """Item 20: no two nodes disagree on a block. Each of those who ran a validator gives its word (:func:`witness`)."""
    out, until = [], run.plan["until"]
    for w in witnesses:
        have = run.hashes.get(w["height"])
        if w["network_id"] != genesis.chain_id:
            out.append(f"{w['who']} speaks of another network: {w['network_id']}")
        elif have is None:
            out.append(f"{w['who']} speaks of height {w['height']}, which isn't among these blocks")
        elif have != (w["block_hash"], w["app_hash"]):
            out.append(f"{w['who']} has another block at height {w['height']}, or another state after it")
        elif w["height"] < until:
            out.append(f"the node of {w['who']} ended at height {w['height']}, before the last")
    last = run.days[max(run.days)]["operators"]
    if missing := sorted(set(last) - {w["who"] for w in witnesses}):
        out.append(f"no word yet on the blocks that they have from {', '.join(missing)}")
    return out

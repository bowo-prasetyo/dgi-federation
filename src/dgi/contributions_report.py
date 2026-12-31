"""The report on contributions (ADR 0019 §3.1): what each owner did in each period, from the blocks. A pure computation.

It counts, and gives no total: adding unlike things would be a judgement. Everything counts in the period in which it happened,
so an answer given at the end of one and judged in the next is in both, and a period that is over never changes. The one
exception is who has one owner, which is as it is known at the last block: what is found out later counts for the past too.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from typing import Any

from . import records
from .affiliations import owner_of
from .canonical import hash_value
from .consensus import Genesis, Validator, consensus_key_bytes
from .gateway.reconcile import replay
from .gateways import gateway_of
from .registry import INCLUSION_REPORTS
from .validators import power_at

# Whose request the work was for. Unknown: no operator has registered the requester.
OTHERS, ITSELF, UNKNOWN = "for_others", "for_itself", "for_unknown_requesters"
# What came of a role that was done. A review is right if its verdict is what the check of the hypothesis gave.
PASSED, IN_PART, FAILED, WITHHELD = "passed", "passed_in_part", "failed", "withheld"
RIGHT, WRONG, UNCLEAR = "right", "wrong", "unclear"
NO_CHECK, NO_RESULT = "no_check", "no_result"  # the task has none; or it has one, and it gave nothing for this role
# What an operation in governance is about: a vote changed later is still one.
GOVERNANCE: dict[str, tuple[str, ...]] = {
    "answerStatement": ("statement_id",), "approveValidatorChange": ("proposal_id",), "challengeApplication": ("application_id",),
    "publishStatement": ("office", "since", "number"), "reviewRuleChange": ("change_id",), "voteAsMember": ("ballot_id",),
    "voteOnApplication": ("application_id",), "voteOnCandidate": ("candidacy_id",), "voteOnHolder": ("office", "since"),
    "voteOnRuleChange": ("change_id",), "voteOnTreasuryGrant": ("grant_id",)}
NOT_SHOWN = ("whether work on a task without a check was any good (no_check)",
             "whether a check's answer key was right: its requester chose it",
             "whether operators have one owner, where nobody declared or found it",
             "whether a gateway still has what it once confirmed as stored")


def _verdict(check: dict[str, Any], verdict: str) -> str | None:
    truth = records.definitive(check)
    if truth is None:
        return None
    return UNCLEAR if verdict == "unclear" else RIGHT if (verdict != "reject") == truth else WRONG


def _answer(check: dict[str, Any] | None) -> str | None:
    if check is None or check["outcome"] not in ("passed", "failed"):
        return None
    return FAILED if check["outcome"] == "failed" else PASSED if check.get("complete", False) else IN_PART


def _outcomes(wf: Any, checkpoints: dict[str, Any], judged: int | None) -> dict[str, tuple[int, str]]:
    """role -> (height, what came of it), for each role that was done. ``judged``: the height of its first synthesis. A role
    has none while its workflow runs and nothing has judged it."""
    cr, out, record = wf.checks, {}, wf.syntheses[0]["record"] if wf.syntheses else None
    checks = {c["subject"]: c for c in record["objective_checks"]} if record else {}
    stored = {cp["authorization"]["capability_grant_id"] for cp in checkpoints.values() if "storage" in cp}
    for role in wf.contributed:
        what, height = None, judged
        if role == "review":
            what = record and _verdict(checks["hypothesis"], record["review"]["verdict"])
        elif cr is None:
            what = _answer(checks.get(role))
        elif role in cr["outcomes"]:
            what, height = _answer(cr["outcomes"][role]["result"]), cr["outcomes_settled_at"]
        elif role in cr["missed"]:  # its author held nothing back if gateways had it (ADR 0013 §3.1 item 4)
            what, height = NO_RESULT if cr["answer_roles"][role]["grant_id"] in stored else WITHHELD, cr["answer_deadline"]
        height = wf.ended_at if height is None else height
        if height is not None:
            out[role] = height, what or (NO_CHECK if cr is None else NO_RESULT)
    return out


class _Book:
    def __init__(self, machine: Any, first: int, period: int) -> None:
        self.state, self.first, self.period = machine.state, first, period
        self.periods: dict[int, dict[str, dict[str, Any]]] = {}
        self.open: dict[str, Counter[str]] = {}

    def owner(self, operator: str) -> str:
        return owner_of(self.state, operator)

    def number(self, height: int) -> int:
        return (height - self.first) // self.period + 1

    def add(self, height: int, who: tuple[str, str], *path: str, n: int = 1) -> None:
        """``who``: a kind of row ("owners", "unknown_requesters", "unknown_validators") and its name."""
        self.add_in(self.number(height), who, *path, n=n)

    def add_in(self, number: int, who: tuple[str, str], *path: str, n: int = 1) -> None:
        kinds = self.periods.setdefault(number, {"owners": {}, "unknown_requesters": {}, "unknown_validators": {}})
        row = kinds[who[0]].setdefault(who[1], {})
        for key in path[:-1]:
            row = row.setdefault(key, {})
        row[path[-1]] = row.get(path[-1], 0) + n

    def workflow(self, wf: Any, checkpoints: dict[str, Any], judged: int | None, scored: int | None) -> None:
        requester = wf.body["requester_id"]
        operator = self.state.requester_operators.get(requester)
        asks = ("unknown_requesters", requester) if operator is None else ("owners", self.owner(operator))
        self.add(wf.height, asks, "requests", "without_a_check" if wf.checks is None else "with_a_check")

        def whose(owner: str) -> str:
            return UNKNOWN if operator is None else ITSELF if asks[1] == owner else OTHERS

        outcomes, done_by = _outcomes(wf, checkpoints, judged), {}
        for gid, grant in wf.grants.items():
            role, status = grant["capability"]["scope"]["role"], wf.grant_status[gid]
            owner = self.owner(self.state.nodes[grant["subject"]["node_id"]].operator_id)
            row = ("owners", owner), "work", whose(owner), role
            self.add(grant["constraints"]["valid_from"], *row, "given")
            if status == "used":
                done_by[role] = row
                self.add(wf.contributed[role], *row, "done")
                if role in outcomes:
                    self.add(outcomes[role][0], *row, outcomes[role][1])
                else:
                    self.open.setdefault(owner, Counter())["done_and_not_judged"] += 1
            elif status == "closed":
                self.add(wf.ended_at, *row, "closed")
            elif status == "active":
                self.open.setdefault(owner, Counter())["roles"] += 1
        for w in wf.withdrawals:
            owner = self.owner(w["operator_id"])
            self.add(w["height"], ("owners", owner), "work", whose(owner), w["role"], w["reason"])
        if scored is not None:
            self._sealed(wf, scored, done_by)
        for cp in checkpoints.values():
            for gid in cp["storage"]["receipts"] if "storage" in cp else ():
                owner = self.owner(gateway_of(self.state, gid)["operator_id"])  # type: ignore[index]
                at = wf.contributed[wf.grants[cp["authorization"]["capability_grant_id"]]["capability"]["scope"]["role"]]
                self.add(at, ("owners", owner), "stored", whose(owner), "artifacts")
                self.add(at, ("owners", owner), "stored", whose(owner), "bytes", n=cp["storage"]["size"])
        if wf.checks is not None:
            self._checked(wf, asks, outcomes)
        if wf.claim is not None and wf.claim["outcome"] in ("false", "unproved") and wf.ended_at is not None:
            self.add(wf.ended_at, asks, "requests", f"claims_{wf.claim['outcome']}")

    def _checked(self, wf: Any, asks: tuple[str, str], outcomes: dict[str, tuple[int, str]]) -> None:
        """What a requester's own checks gave: a false key shows as many that failed."""
        for role in records.SOLVING_ROLES:
            if role in outcomes:
                self.add(outcomes[role][0], asks, "requests", f"answers_{outcomes[role][1]}")
        if wf.checks["missed_reveal"]:
            self.add(wf.ended_at, asks, "requests", "missed_reveals")
        if wf.checks["missed_synthesis"] is not None:
            self.add(wf.checks["missed_synthesis"]["height"], asks, "requests", "missed_syntheses")
        for a in wf.checks["attestations"]:
            self.add(a["height"], ("owners", self.owner(a["operator_id"])), "attestations")

    def _sealed(self, wf: Any, height: int, done_by: dict[str, Any]) -> None:
        """A sealed answer, revealed later, judges what no check had (ADR 0001 §18). It comes on top of ``no_check``."""
        record = wf.syntheses[0]["record"]
        checks = {c["subject"]: c for c in record["objective_checks"]}
        for role, right in wf.sealed_score.items():
            if right is not None and records.definitive(checks[role]) is None:
                self.add(height, *done_by[role], f"sealed_{RIGHT if right else WRONG}")
        hypothesis = wf.sealed_score["hypothesis"]
        if hypothesis is not None and records.definitive(checks["hypothesis"]) is None:
            said = _verdict({"outcome": "passed" if hypothesis else "failed", "complete": True}, record["review"]["verdict"])
            self.add(height, *done_by["review"], f"sealed_{said}")


def _validators(machine: Any, genesis: Genesis, height: int, known: dict[str, str]) -> frozenset[str]:
    """The addresses of the validators with power at ``height``. ``known`` keeps who their operators are, and were."""
    if not machine.state.validators:
        return frozenset(v.address for v in genesis.validators)
    out = set()
    for key, rec in machine.state.validators.items():
        address = Validator(consensus_key_bytes(key), 1).address
        known[address] = known[key] = rec["operator_id"]
        if power_at(rec, height) > 0:
            out.add(address)
    return frozenset(out)


def contributions(genesis: Genesis, blocks: Iterable[dict[str, Any]], period: int | None = None) -> dict[str, Any]:
    """The report, as of the last block. ``period``: its length in blocks, counted from the network's first; by default that
    of an office's reports in the genesis. Periods in which nothing happened are left out."""
    period, first = genesis.params.office_report_period if period is None else period, genesis.start + 1
    if period < 1:
        raise ValueError("a period is one block or more")
    from .orderer import decode_operation

    votes: Counter[tuple[int, frozenset[str], frozenset[str]]] = Counter()
    operators: dict[str, str] = {}
    reports: list[Any] = []  # the votes in the block just read, if it has any

    def reading() -> Iterable[dict[str, Any]]:
        for record in blocks:
            op = decode_operation(record["txs"][0], genesis.chain_id) if record["txs"] else {"operation": None}
            reports[:] = [op["payload"]["votes"]] if op["operation"] == INCLUSION_REPORTS and record["results"][0][0] == 0 else []
            yield record

    seated: frozenset[str] = frozenset()
    for height, _, machine in replay(genesis, reading()):
        if reports:
            votes[(height - first) // period + 1, seated, frozenset(v["validator"] for v in reports[0])] += 1
        seated = _validators(machine, genesis, height, operators)

    book, state = _Book(machine, first, period), machine.state
    judged: dict[str, int] = {}
    scored: dict[str, int] = {}
    seen: set[tuple[Any, ...]] = set()
    for entry in machine.entries:
        operation, payload, height = (entry["entry"][k] for k in ("operation", "payload", "height"))
        if operation == "recordSynthesis":
            judged.setdefault(payload["workflow_id"], height)
        elif operation == "scoreCalibration":
            scored[payload["workflow_id"]] = height
        elif operation in GOVERNANCE:
            body = payload["body"]
            owner = book.owner(body["operator_id"] if "operator_id" in body else operators[body["validator_key"]])
            about = operation, owner, *(body[k] for k in GOVERNANCE[operation])
            if about not in seen:
                seen.add(about)
                book.add(height, ("owners", owner), "governance", operation)
    for wf, checkpoints in [*((a["workflow"], a["checkpoints"]) for a in machine.archive.values()),
                            *((wf, {c: state.checkpoints[c] for c in wf.checkpoint_ids}) for wf in state.workflows.values())]:
        book.workflow(wf, checkpoints, judged.get(wf.workflow_id), scored.get(wf.workflow_id))
    for (number, expected, voted), n in votes.items():
        def named(addresses: frozenset[str]) -> set[tuple[str, str]]:  # an owner with several counts once in a block
            return {("owners", book.owner(operators[a])) if a in operators else ("unknown_validators", a) for a in addresses}
        for who in named(expected):
            book.add_in(number, who, "validator", "blocks", n=n)
        for who in named(voted):
            book.add_in(number, who, "validator", "voted", n=n)
    owners: dict[str, list[str]] = {}
    for op in sorted(state.operators):
        owners.setdefault(book.owner(op), []).append(op)
    report = {"network_id": genesis.chain_id, "height": state.height, "period": period, "owners": owners,
              "periods": [{"number": n, "from": first + (n - 1) * period, "to": min(first + n * period - 1, state.height),
                           "over": first + n * period - 1 <= state.height, **rows} for n, rows in sorted(book.periods.items())],
              "open": {owner: dict(c) for owner, c in sorted(book.open.items())}, "not_shown": list(NOT_SHOWN)}
    return {**report, "report_hash": hash_value(report)}

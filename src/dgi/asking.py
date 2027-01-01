"""Asking a network for work, and checking what comes of it, each as a program of its own (ADR 0020 §13).

:class:`Asker` is a registered requester: it has tasks done by the network's own nodes, through its gateways. :class:`Checker` is
a registered checker: once a workflow's checks are revealed it runs those that the ledger can't decide, and attests what they give.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import tomllib
from collections.abc import Callable
from http.client import HTTPException
from pathlib import Path
from typing import Any

from .canonical import hash_value, parse_json
from .gateway import GatewayRefused
from .keys import KeyPair
from .operations import build_attestation
from .registry import RegistryError, check_result_dict
from .rules.commit_reveal import MAX_ATTESTED_TEXT
from .selection import SelectionConfig
from .tasks import Task
from .transport import TransportError
from .verification import check

OUTAGE = (OSError, HTTPException, RuntimeError, TransportError)  # the chain or the gateways can't be reached, for now
AGAIN = 10.0  # seconds after which an outage is tried again
TRIES = 30  # of what the ledger or a gateway refuses, for a workflow that is under way
UNCHECKED = "unchecked"  # it waits for checkers; asked again later, it goes on
# What one check of a formula may take: a stranger wrote it, and a short one can ask for a number that fills any machine.
CHECK_SECONDS, CHECK_BYTES = 60, 2 * 2**30


def _say(line: str) -> None:
    print(line, file=sys.stderr, flush=True)


def _fatal(e: BaseException) -> bool:
    """The replica and the chain disagree, or the replica has stopped: trying again is no use."""
    from .cometbft.orderer import AgreementError, OrdererClosed
    from .orderer import NodeStopped, RecoveryError
    from .versions import UnknownVersion

    return isinstance(e, (AgreementError, OrdererClosed, NodeStopped, RecoveryError, UnknownVersion))


def open_registry(genesis: Path, rpc: str, ledger: Path | None) -> Any:
    """One's own copy of the ledger, over one's own full node, in which heights pass by themselves."""
    from .cometbft.app import load_genesis
    from .cometbft.net import FullNode
    from .cometbft.orderer import NetworkOrderer
    from .local_registry import LocalRegistry

    orderer = NetworkOrderer(FullNode(rpc), load_genesis(genesis), clock=True, ledger=ledger)
    orderer.follow()
    return LocalRegistry(orderer.network_id, orderer=orderer, clock=True)


def selection_of(config: Path | None) -> SelectionConfig:
    """How the nodes are to be drawn: the ``[selection]`` of a file, or what is usual."""
    from .config import _selection

    return SelectionConfig() if config is None else _selection(tomllib.loads(config.read_text(encoding="utf-8")), [])


# -- asking ----------------------------------------------------------------------------------------------------------------

class Asker:
    def __init__(self, registry: Any, requester_id: str, key: KeyPair, selection: SelectionConfig, *, beacon_source: Any = None,
                 say: Callable[[str], None] = _say) -> None:
        from .beacon import HttpRelay, relays_from_env
        from .gateway.client import GatewayNetwork
        from .gateway.mail import GatewayBus
        from .provenance import dependency_versions, software_hash
        from .workflow import Requester, Workflow

        known = registry.state.requesters.get(requester_id)
        if known is None:
            raise ValueError(f"requester {requester_id} isn't registered on {registry.network_id}: dgi do registerRequester")
        if known != key.public:
            raise ValueError(f"the ledger names another key for requester {requester_id}")
        self.registry, self.requester_id, self.say = registry, requester_id, say
        network = GatewayNetwork(registry.network_id)
        self.bus = GatewayBus(network, registry, requester_id, key)
        requester = Requester(requester_id, key, self.bus, registry.network_id, lambda: int(time.time()))
        self.workflow = Workflow(
            registry, None, {}, requester, selection, allow_code_execution=False, run_label=requester_id, gateway=network,  # type: ignore[arg-type]
            checker_environment={"software_hash": software_hash(), "dependencies": dict(dependency_versions()),
                                 "verification_policy": {"code_execution": False}})
        self.workflow.others_check = True
        beacon = registry.machine.beacon
        if beacon is not None:
            self.workflow.beacon_source = beacon_source or HttpRelay(beacon, relays_from_env())
        self.stopping = threading.Event()

    def begun(self, task: Task) -> str | None:
        """A workflow of this requester for this very task that hasn't ended."""
        shown = hash_value(task.public_view())
        return next((wid for wid, wf in self.registry.state.workflows.items()
                     if wf.body["requester_id"] == self.requester_id and wf.body["task_id"] == task.task_id
                     and wf.body["task_hash"] == shown and wf.ended_at is None and not wf.syntheses), None)

    def ask(self, task: Task) -> dict[str, Any] | None:
        """What came of the task. Through an outage it waits, and goes on with what it had begun. None: told to stop."""
        from .workflow import NotChecked

        wid, said, refused = None, None, 0
        while not self.stopping.is_set():
            try:
                self.registry.orderer.follow()
                wid = self.begun(task) or wid
                if wid is not None and (why := self.ended(wid)) is not None:
                    return why
                result = self.workflow.run(task, wid)
                return {"task_id": task.task_id, "workflow_id": result.workflow_id, "status": result.record["status"],
                        "checkpoints": result.checkpoint_ids, "record": result.record}
            except (RegistryError, GatewayRefused, *OUTAGE) as e:
                if _fatal(e):
                    raise
                if isinstance(e, NotChecked):
                    return {"task_id": task.task_id, "workflow_id": wid or self.begun(task), "status": UNCHECKED, "why": str(e)}
                wid = wid or self.begun(task)
                refused += isinstance(e, (RegistryError, GatewayRefused))
                if isinstance(e, RegistryError) and wid is None or refused > TRIES:
                    return {"task_id": task.task_id, "workflow_id": wid, "status": "refused", "why": str(e)}
                if str(e) != said:
                    said = str(e)
                    self.say(f"{task.task_id}: {type(e).__name__}: {e}. Trying again every {AGAIN:g} seconds")
                self.stopping.wait(AGAIN)
        return None

    def ended(self, wid: str) -> dict[str, Any] | None:
        """How a workflow ended that this process was no part of any more, or None."""
        wf = self.registry.any_workflow(wid)
        if wf.ended_at is None and not wf.syntheses:
            return None
        return {"task_id": wf.body["task_id"], "workflow_id": wid,
                "status": wf.syntheses[-1]["record"]["status"] if wf.syntheses else "ended",
                "why": reason_of(wf), **({"record": wf.syntheses[-1]["record"]} if wf.syntheses else {})}

    def run(self, tasks: list[Task], out: Path, every: float = 0.0) -> int:
        """Ask for each task that ``out`` has no line of yet, one after the other, and write one line of each. ``every``:
        seconds from the start of one to that of the next, at least. How many are still unchecked: those get no line."""
        done = {json.loads(line)["task_id"] for line in out.read_text(encoding="utf-8").splitlines()} if out.exists() else set()
        unchecked = 0
        for task in tasks:
            if task.task_id in done or self.stopping.is_set():
                continue
            began = time.monotonic()
            found = self.ask(task)
            if found is None:
                break
            if found["status"] == UNCHECKED:
                unchecked += 1
            else:
                with out.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(found, ensure_ascii=False) + "\n")
            self.say(f"{task.task_id}: {found['status']} ({found['workflow_id']})" + (f": {found['why']}" if found.get("why") else ""))
            self.stopping.wait(max(0.0, every - (time.monotonic() - began)))
        return unchecked

    def close(self) -> None:
        self.bus.mail.close()
        self.registry.orderer.close()


def reason_of(wf: Any) -> str | None:
    """Why a workflow ended without a synthesis, as the ledger has it, or None: it goes on, it has a synthesis, or no reason is there."""
    cr = wf.checks or {}
    if wf.syntheses:
        return None
    if wf.stopped is not None:
        return "stopped by the validators"
    if cr.get("missed_reveal"):
        return "its requester didn't reveal the checks in time"
    if cr.get("missed_synthesis") is not None:
        return "its synthesis was missed"
    if wf.claim is not None and wf.claim["outcome"] == "unproved":
        return "its requester didn't prove its claim that the answers agree"
    if wf.outcome in ("insufficient", "unassigned"):
        return {"insufficient": "too few nodes could do it", "unassigned": "its draw never came"}[wf.outcome]
    return None


# -- checking -----------------------------------------------------------------------------------------------------------------

def checked_apart(verifier: dict[str, Any], answer: Any, allow_code: bool) -> dict[str, Any]:
    """One check, of a task and an answer by strangers. A formula is worked out in a process of its own, with a limit on its time
    and its memory; code has limits and a sandbox anyway (:mod:`dgi.verification.code_pytest`)."""
    task = Task("", "general", "", "", verifier)
    if verifier.get("type") == "pytest":
        return check_result_dict(check(task, answer, allow_code_execution=allow_code))
    failed = {"outcome": "error", "method": str(verifier.get("type"))[:100], "detail": "the check took too much time or memory", "complete": False}
    try:
        done = subprocess.run([sys.executable, "-m", "dgi.asking"], input=json.dumps({"verifier": verifier, "answer": answer}), text=True,
                              capture_output=True, timeout=CHECK_SECONDS, check=False,
                              env={**{k: os.environ[k] for k in ("PATH", "PYTHONPATH") if k in os.environ}, "PYTHONHASHSEED": "0"})
    except subprocess.TimeoutExpired:
        return failed
    return json.loads(done.stdout) if done.returncode == 0 else failed


def _check_here() -> None:
    import resource

    resource.setrlimit(resource.RLIMIT_AS, (CHECK_BYTES, CHECK_BYTES))
    said = json.load(sys.stdin)
    result = check(Task("", "general", "", "", said["verifier"]), said["answer"], allow_code_execution=False)
    print(json.dumps({k: v[:MAX_ATTESTED_TEXT] if isinstance(v, str) else v for k, v in check_result_dict(result).items()}))


class Checker:
    def __init__(self, registry: Any, checker_id: str, key: KeyPair, config: Any, *, say: Callable[[str], None] = _say) -> None:
        from .config import checker_environment

        known = registry.state.checkers.get(checker_id)
        if known is None:
            raise ValueError(f"checker {checker_id} isn't registered on {registry.network_id}: dgi do registerChecker")
        if known["public_key"] != key.public:
            raise ValueError(f"the ledger names another key for checker {checker_id}")
        if known["environment"] != json.loads(json.dumps(checker_environment(config))):
            raise ValueError(f"checker {checker_id} is registered with another environment than this machine has: others rely on what "
                             "the ledger says of it. Register a new checker for this one")
        self.registry, self.checker_id, self.key, self.say = registry, checker_id, key, say
        self.allow_code = config.allow_code_execution
        self.stopping = threading.Event()
        self.seen: set[str] = set()  # attested, or refused for good

    def waiting(self) -> list[str]:
        """The workflows whose checks wait for checkers, this one among them."""
        out = []
        for wid, wf in self.registry.state.workflows.items():
            cr = wf.checks
            if cr is None or not cr["attest_roles"] or cr["outcomes_settled_at"] is not None or wf.ended_at is not None \
                    or wf.stopped is not None or wid in self.seen or self.registry.comparison_pending(wf):
                continue
            if all(a["checker_id"] != self.checker_id for a in cr["attestations"]):
                out.append(wid)
        return out

    def outcomes(self, wid: str) -> dict[str, dict[str, Any]]:
        """What each check gives that the ledger left open, from what the ledger says alone."""
        wf = self.registry.workflow(wid)
        verifier, out = self.registry.machine.verifier_of(wf), {}
        for role in wf.checks["attest_roles"]:
            try:
                said = parse_json(wf.checks["answers"][role]["text"])
            except ValueError:
                said = None
            out[role] = checked_apart(verifier, said.get("answer") if isinstance(said, dict) else None, self.allow_code)
        return out

    def step(self) -> int:
        """Look once. How many it attested."""
        self.registry.orderer.follow()
        attested = 0
        for wid in self.waiting():
            if self.stopping.is_set():
                break
            outcomes = self.outcomes(wid)
            if any(o["outcome"] == "skipped" for o in outcomes.values()):
                self.seen.add(wid)
                self.say(f"checker {self.checker_id} leaves {wid} to others: it runs no code (allow_code_execution)")
                continue
            try:
                self.registry.attest_checks(build_attestation(self.registry.network_id, workflow_id=wid, checker_id=self.checker_id,
                                                              checker_key=self.key, outcomes=outcomes))
                attested += 1
            except RegistryError as e:  # settled meanwhile, or its operator has part in the work
                self.say(f"checker {self.checker_id} could not attest {wid}: {e}")
            self.seen.add(wid)
        return attested

    def run(self, every: float = 1.0) -> None:
        """Until ``stopping`` is set. Through an outage it waits."""
        said = None
        while not self.stopping.is_set():
            try:
                self.step()
                said = None
            except OUTAGE as e:
                if _fatal(e):
                    raise
                if str(e) != said:
                    said = str(e)
                    self.say(f"checker {self.checker_id} can't reach the chain: {type(e).__name__}: {e}")
            self.stopping.wait(every)


if __name__ == "__main__":
    _check_here()

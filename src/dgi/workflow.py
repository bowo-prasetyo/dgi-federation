"""Phase 1 workflow: hypothesis -> independent derivation -> adversarial review
-> objective verification -> synthesis (spec §4.2, §4.5), with task-scoped
role assignment (ADR 0001).

For each task::

    registerWorkflow (requester, height h; pool frozen at h)
    beaconRound      (seed: first beacon at height >= h + k; Phase 1 stand-in)
    roleAssignment   (deterministic draw, recomputed by the registry; issues grants)

    cp1 hypothesis  (assigned node) ──> cp3 review (assigned node)  ──┐
    cp2 derivation  (assigned node, no parent) ───────────────────────┼──> recordSynthesis
                                                                      │    (a computation anyone can submit)

The derivation has **no parent**: its contributor solves the task without
seeing the hypothesis, and the provenance graph shows that. No node holds a
permanent role: the requester only registers the workflow and relays
messages, and the derivation contributor has no special part in synthesis.

Synthesis is deterministic code, not a model call, so the status rules can be
audited and tested, and anyone can recompute it from the ledger and the
artifacts (:func:`reproduce_synthesis`). The central rules:

* model agreement never makes a claim "supported"; only an objective check can
  (spec §1.3, §4.5);
* "reproduced" means *independently* reproduced, so it also requires the
  hypothesis and derivation nodes to be established as independent in the
  registry (spec §4.3, §4.4). Node count is not independence;
* when the objective check is only partial (it can pass a wrong answer), two
  answers that both pass it but disagree are a material disagreement: the
  status is "disputed" and no answer is accepted (spec §4.7). This is where an
  independent second model can catch what the check misses;
* where the task has no objective check, an answer reproduced by a derivation
  node established as independent is "agreed": a signal, below "supported",
  never proof. A reviewer's rejection makes it "disputed"; a reviewer's
  acceptance never raises a status (ADR 0002 Part B);
* a role assignment that had to be weakened (``run_weaker``) caps the status:
  never "reproduced", never "agreed" (ADR 0001 §4.5);
* a reviewer that rejects an answer equivalent to its own answer contradicts
  itself: that rejection is recorded as "unclear" (:func:`effective_review`);
* the status is the evidence and names a *candidate* answer; the workflow's
  acceptance policy decides whether it is accepted (ADR 0003, :mod:`dgi.acceptance`).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import acceptance, schemas, selection
from .affiliations import UNDECLARED
from .artifacts import ArtifactStore, SignedArtifact, artifact_of
from .beacon import DRAW, POINTS, build_round, relayable_rounds
from .canonical import hash_value
from .gateway import Collected, GatewayRefused
from .incidents import STOPPED, open_work_stopped
from .keys import KeyPair
from .node import METHOD_REFERENCE, WORKFLOW_TYPE, FederationNode
from .operations import read_contribution
from .registry import (
    LocalRegistry,
    RegistryError,
    all_workflows,
    build_agreement_claim,
    build_attestation,
    build_missed_deadline,
    build_publish_answer,
    build_reveal,
    build_withdrawal_request,
    build_workflow_registration,
    check_result_dict,
    checks_commitment,
    checks_of,
    expiring_workflow_id,
    rounded_register_by,
)
from .rules import GRANT_TTL
from .tasks import Task
from .transport import LocalBus, TransportError
from .verification import (
    CheckResult,
    agreement,
    can_differ,
    check,
    check_is_derivable,
    comparison_spec,
    comparison_task,
)
from .verification.bounded import Beacon

SYNTHESIS_METHOD = "dgi.workflow.synthesize@" + METHOD_REFERENCE
UNREADABLE = "unavailable"  # a contribution could not be read from any gateway (ADR 0013 §3.2 item 10)
NOT_RUN = ("insufficient_participants", "pending", STOPPED, UNREADABLE)


@dataclass
class WorkflowResult:
    workflow_id: str
    task_id: str
    record: dict[str, Any]
    checkpoint_ids: list[str]
    hypothesis_answer: str | None
    derivation_answer: str | None
    model_calls: int
    artifacts: dict[str, SignedArtifact] = field(default_factory=dict)
    roles: dict[str, str] = field(default_factory=dict)  # role -> node_id that contributed it
    assignment_outcome: str = ""  # assigned | assigned_weaker | insufficient | stopped
    withdrawals: int = 0

    @property
    def ran(self) -> bool:
        """False when the workflow gave no result: too few participants, stopped by the validators, or a contribution
        that nobody could give."""
        return self.status not in NOT_RUN

    @property
    def status(self) -> str:
        return self.record["status"]

    @property
    def accepted_answer(self) -> str | None:
        return self.record["accepted_answer"]


SELF_CONTRADICTION = "self_contradiction"


def effective_review(task: Task, review: dict[str, Any], hypothesis_answer: str | None, *,
                     beacon: Beacon | None = None) -> dict[str, Any]:
    """The verdict the protocol records, and the model's own verdict, with the rule that changed it, if any.

    The review prompt asks the reviewer to work the task out before comparing
    (``own_answer``). A rejection of an answer that is equivalent to the
    reviewer's own answer contradicts itself: its concerns are about something
    other than the result. Such a rejection is recorded as ``unclear``, never as
    ``accept``. Equivalence is the same comparison synthesis uses for agreement
    between hypothesis and derivation; it never looks at the reference answer.
    When it cannot be determined, the verdict stands.
    """
    verdict = review.get("verdict", "unclear")
    own = review.get("own_answer") or None
    out = {"verdict": verdict, "model_verdict": verdict, "rule": None}
    if verdict == "reject" and own is not None and agreement(task.verifier, own, hypothesis_answer, beacon=beacon) is True:
        out.update(verdict="unclear", rule=SELF_CONTRADICTION)
    return out


# How a record says what its independence rests on, by evidence level (ADR 0014 §3.1 item 5).
_EVIDENCE = {"declared": "declared, not attested", "undeclared": "not even declared",
             "attested": "attested by the validators, not proved", "challenged": "challenged"}


def synthesize(task: Task, *, hypothesis: dict[str, Any], derivation: dict[str, Any], review: dict[str, Any],
               hyp_check: CheckResult, der_check: CheckResult, diversity_info: dict[str, Any],
               derivation_independence: dict[str, Any], expected_models: dict[str, str],
               role_assignment: dict[str, Any] | None = None,
               acceptance_policy: dict[str, str] | None = None,
               corroboration: dict[str, Any] | None = None, corroboration_asked: bool = False,
               third_reasons: list[str] | None = None,
               outcomes: dict[str, dict[str, Any]] | None = None, validate: bool = True,
               beacon: Beacon | None = None) -> dict[str, Any]:
    """Apply the Phase 1 status rules. Pure function: same inputs, same record.

    ``derivation_independence`` is :func:`dgi.diversity.independence` for the
    hypothesis node and the derivation node. ``reproduced`` claims an
    *independent* reproduction, so it requires that independence to be
    established; otherwise the claim is only ``supported``.

    ``third_reasons`` says why the third solver isn't independent of a solver, if it isn't: its agreement
    then counts for nothing (ADR 0014 §3.1 item 4).

    ``role_assignment`` describes how the contributors were chosen (ADR 0001).
    If the assignment was weakened, the status is capped below ``reproduced``,
    and an answer without a check cannot be ``agreed``.

    Where the task has no objective check (``not_applicable``), the status is
    ``agreed`` only if the derivation's answer is equivalent to the
    hypothesis, the pair is established as independent, and the effective
    review verdict is not ``reject`` (ADR 0002 Part B). An independent pair
    whose agreement the reviewer rejects is ``disputed``. Every other case
    keeps the Phase 1 rule: ``inconclusive`` if the answers agree (or cannot
    be compared), ``disputed`` if they differ. Tasks with a check are not
    affected: there the review never changes the status (ADR 0002 Part A).

    The status names a *candidate* answer where the evidence allows one; whether it
    is accepted is decided by ``acceptance_policy`` (ADR 0003, :mod:`dgi.acceptance`;
    the default is the Phase 1 behaviour) and recorded in ``acceptance``.

    ``outcomes`` says how each check outcome was settled (ADR 0007 §6.3): derived, recomputed by
    the state machine, or attested by checkers. It goes in the record as it is.

    ``beacon``: the round that formulas with variables are compared with, if the workflow has one. Whether answers agree is
    worked out in bounded work (:func:`dgi.verification.agreement`), so it can stay undecided. Two answers that passed a
    partial check then support nothing: they may differ (ADR 0007 §47).
    """
    h, d = hypothesis.get("answer"), derivation.get("answer")
    agrees = agreement(task.verifier, h, d, beacon=beacon)
    dissent: list[str] = []
    limitations: list[str] = []
    accepted, accepted_from = None, None
    eff = effective_review(task, review, h, beacon=beacon)
    verdict = eff["verdict"]
    weakened = bool(role_assignment and role_assignment["weakened"])

    if hyp_check.outcome == "passed" and der_check.outcome == "passed" and agrees is False and not hyp_check.complete:
        status = "disputed"
        dissent.append("hypothesis and independent derivation both passed a partial objective check but disagree; "
                       "the check cannot tell which (if either) is right")
    elif hyp_check.outcome == "passed" and der_check.outcome == "passed" and agrees is None and not hyp_check.complete \
            and can_differ(task.verifier):
        status = "inconclusive"
        limitations.append("hypothesis and independent derivation both passed a partial objective check, and whether they "
                           "agree was not decided; the check cannot tell which (if either) is right")
    elif hyp_check.outcome == "passed":
        accepted, accepted_from = h, "hypothesis"
        status = "supported"
        if der_check.outcome == "passed":
            if derivation_independence["established"]:
                status = "reproduced"
            else:
                limitations.append(
                    "derivation also passed the objective check, but it does not count as an independent "
                    f"reproduction: {derivation_independence['a']}/{derivation_independence['b']} are not established "
                    "as independent (" + "; ".join(derivation_independence["reasons"]) + ")")
        elif der_check.outcome == "failed":
            dissent.append("independent derivation produced an answer that failed the objective check")
    elif hyp_check.outcome == "failed":
        status = "refuted"
        if der_check.outcome == "passed":
            accepted, accepted_from = d, "derivation"
            limitations.append("the candidate answer comes from the independent derivation; it was not adversarially "
                               "reviewed")
    elif (hyp_check.outcome == der_check.outcome == "not_applicable" and agrees is True
          and derivation_independence["established"] and not weakened):
        # No objective check exists for this task, and an independent derivation reproduced the answer
        # (ADR 0002 Part B). Agreement is a signal, never proof; the review can only lower it.
        if verdict == "reject":
            status = "disputed"
            dissent.append("adversarial reviewer rejected an answer the independent derivation reproduced; "
                           "with no objective check, the rejection prevents 'agreed': "
                           + "; ".join(review.get("concerns", [])[:3]))
        else:
            status = "agreed"
            accepted, accepted_from = h, "hypothesis"
            limitations.append("no objective check: the candidate answer rests on an independent derivation "
                               "reproducing it, and model agreement is not verification")
    else:
        # No objective check was possible (or it could not decide). Agreement is recorded but is not
        # evidence of truth, and accepts nothing here.
        status = "disputed" if agrees is False else "inconclusive"
        if agrees:
            limitations.append("hypothesis and derivation agree, but model agreement is not verification")
            if hyp_check.outcome == "not_applicable" and not derivation_independence["established"]:
                limitations.append(
                    "the answers agree, but this is not 'agreed': "
                    f"{derivation_independence['a']}/{derivation_independence['b']} are not established as "
                    "independent (" + "; ".join(derivation_independence["reasons"]) + ")")
            elif hyp_check.outcome == "not_applicable" and weakened:
                limitations.append("the answers agree, but this is not 'agreed': the role assignment was weakened")

    if eff["rule"] == SELF_CONTRADICTION:
        dissent.append("adversarial reviewer rejected an answer equivalent to its own; recorded as 'unclear': "
                       + "; ".join(review.get("concerns", [])[:3]))
    if verdict == "reject" and accepted_from == "hypothesis":
        dissent.append("adversarial reviewer rejected a hypothesis that passed the objective check: "
                       + "; ".join(review.get("concerns", [])[:3]))
    if verdict == "accept" and hyp_check.outcome == "failed":
        dissent.append("adversarial reviewer accepted a hypothesis that failed the objective check")
    if hyp_check.outcome == "passed" and not hyp_check.complete:
        limitations.append(f"objective check ({hyp_check.method}) has partial coverage; passing it is not proof of correctness")
    if hyp_check.outcome == "skipped":
        limitations.append("objective check was skipped by configuration")
    for label, out in (("hypothesis", hypothesis), ("derivation", derivation), ("review", review)):
        if out.get("error"):
            limitations.append(f"{label} provider error: {out['error']}")
        served, expected = out.get("served_model"), expected_models.get(label)
        if served and expected and served != expected:
            limitations.append(f"{label} was served by '{served}', not the registered model '{expected}'")
    limitations.extend(diversity_info.get("warnings", []))
    independence = dict(derivation_independence)
    if role_assignment is not None:
        level = independence.setdefault("evidence_level", UNDECLARED)
        if weakened:
            limitations.append("role assignment was weakened because the pool could not meet: "
                               + ", ".join(role_assignment["weakened"]) + "; the outcome cannot be 'reproduced'")
            if status == "reproduced":
                status = "supported"
        if status in ("reproduced", "agreed"):
            limitations.append(f"'{status}' relies on operator independence that is {_EVIDENCE[level]} "
                               "(ADR 0014 §3.1 item 5)")

    checks = [
        {"subject": "hypothesis", **hyp_check.to_dict(), "complete": hyp_check.complete},
        {"subject": "derivation", **der_check.to_dict(), "complete": der_check.complete},
    ]
    third_entry = None
    if corroboration_asked:
        # ADR 0005: a third independent solver, blind to both answers. It agrees when its answer is
        # equivalent to the candidate, by the same comparison as hypothesis and derivation.
        third_answer = (corroboration or {}).get("answer")
        third_entry = {"answer": third_answer,
                       "agrees": bool(accepted is not None and third_answer is not None
                                      and agreement(task.verifier, accepted, third_answer, beacon=beacon) is True)}
        if third_reasons:  # one owner with a solver, since it was drawn: its agreement counts for nothing
            third_entry["not_independent"] = third_reasons
    decision = acceptance.entry(acceptance.DEFAULT if acceptance_policy is None else acceptance_policy,
                                status=status, candidate=accepted, candidate_from=accepted_from,
                                checks={c["subject"]: c for c in checks}, verdict=verdict,
                                third=None if third_entry is None else acceptance.third_counts(third_entry),
                                differing=bool(accepted_from and (outcomes or {}).get(accepted_from, {})
                                               .get("differing", 0)))
    if accepted is not None and not decision["accepted"]:
        limitations.append(f"the candidate answer is not accepted under the workflow's acceptance policy: "
                           f"{decision['reason']} (ADR 0003)")
    record = {
        "task_id": task.task_id,
        "status": status,
        "accepted_answer": accepted if decision["accepted"] else None,
        "accepted_from": accepted_from if decision["accepted"] else None,
        "acceptance": decision,
        "objective_checks": checks,
        "review": {"verdict": verdict, "concerns": list(review.get("concerns", [])),
                   "model_verdict": eff["model_verdict"], "rule": eff["rule"]},
        "derivation_agrees": agrees,
        "dissent": dissent,
        "diversity": {"pairs": diversity_info["pairs"]},
        "independence": {"hypothesis_vs_derivation": independence},
        "limitations": limitations,
        "method_reference": METHOD_REFERENCE,
    }
    if role_assignment is not None:
        record["role_assignment"] = role_assignment
    if third_entry is not None:
        record["corroboration"] = third_entry
    if outcomes is not None:
        record["outcomes"] = outcomes
    if validate:
        schemas.validate("verification_record", record)
    return record


class Requester:
    """Registers workflows and relays requests to assigned nodes.

    The requester holds no role and decides nothing about the outcome: the
    draw, the grants and the synthesis are all computed from the ledger. Its
    key signs workflow registrations, messages, and claims that an assigned
    node was unavailable (a claim Phase 1 cannot verify; see ADR 0001 §10).
    """

    def __init__(self, requester_id: str, key: KeyPair, bus: LocalBus, network_id: str, clock) -> None:
        self.requester_id, self.key, self.bus, self.network_id, self.clock = requester_id, key, bus, network_id, clock

    def request(self, recipient: str, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        env = LocalBus.envelope(self.network_id, self.key, self.requester_id, recipient, kind, payload, self.clock())
        return self.bus.request(env)["payload"]


def build_synthesis(network_id: str, workflow_id: str, inputs: dict[str, dict[str, str]], record: dict[str, Any],
                    checker_environment: dict[str, Any], contents: dict[str, str]) -> dict[str, Any]:
    """The ``recordSynthesis`` payload. It names no submitter: identical
    computations by different members are the same ledger operation.

    ``contents`` is the signed content of every input, so the registry can check that the
    record follows from what the nodes signed (ADR 0006)."""
    return {"network_id": network_id, "workflow_id": workflow_id, "inputs": inputs, "contents": contents,
            "record": record, "record_hash": hash_value(record), "checker_environment": checker_environment,
            "method_reference": SYNTHESIS_METHOD}


def input_contents(store: ArtifactStore, inputs: dict[str, dict[str, str]]) -> dict[str, str]:
    """The signed content of each input, as text (integrity-checked by the store)."""
    return {role: store.get(ref["content_hash"]).decode("utf-8") for role, ref in inputs.items()}


def synthesis_from_contents(registry: LocalRegistry, wf: Any, task: Task, content: dict[str, dict[str, Any]],
                            hyp_check: CheckResult, der_check: CheckResult, *, validate: bool = True) -> dict[str, Any]:
    """The synthesis record from the ledger, the signed contents and the objective check results.

    The one place the record is computed: the workflow calls it with checks it ran, and the
    registry calls it with the recorded check results to check a submitted record (ADR 0006).
    Answers are compared as the workflow registered (``comparison``), never with the reference.
    """
    compare = comparison_task(task.task_id, wf.requirements["task_kind"], wf.body["comparison"])
    known = registry.independence_of(wf)
    return synthesize(
        compare, hypothesis=content["hypothesis"], derivation=content["derivation"], review=content["review"],
        hyp_check=hyp_check, der_check=der_check, diversity_info=known["diversity"],
        derivation_independence=known["solvers"], expected_models=known["models"],
        role_assignment={"mode": wf.requirements["mode"], "outcome": wf.outcome, "weakened": list(wf.weakened),
                         "selection_protocol": selection.SELECTION_PROTOCOL,
                         "randomness_source": wf.assignment["seed"]["source"], "withdrawals": len(wf.withdrawals)},
        acceptance_policy=acceptance.policy_of(wf.requirements),
        corroboration=content.get(selection.CORROBORATION),
        corroboration_asked=wf.corroboration is not None, third_reasons=known.get("third"),
        outcomes=registry.settlement_of(wf), validate=validate, beacon=registry.points_beacon(wf),
    )


def compute_synthesis(registry: LocalRegistry, store: ArtifactStore, task: Task, workflow_id: str,
                      inputs: dict[str, dict[str, str]], *, allow_code_execution: bool) -> dict[str, Any]:
    """Recompute a workflow's synthesis record from the ledger and the signed artifacts.

    Everything comes from recorded evidence: the contributions (integrity-checked
    by content hash), the registered node records, the role assignment. The
    objective checks run in the caller's environment, which the synthesis
    record names (ADR 0001 §8).
    """
    wf = registry.workflow(workflow_id)
    content = {role: read_contribution(text) for role, text in input_contents(store, inputs).items()}
    if wf.checks is not None:  # a real check: the outcomes the ledger settled (ADR 0007 §11.5.2 item 4)
        settled = registry.settled_checks(wf)
        hyp_check, der_check = settled["hypothesis"], settled["derivation"]
    else:
        hyp_check = check(task, content["hypothesis"]["answer"], allow_code_execution=allow_code_execution)
        der_check = check(task, content["derivation"]["answer"], allow_code_execution=allow_code_execution)
    return synthesis_from_contents(registry, wf, task, content, hyp_check, der_check)


def reproduce_synthesis(registry: LocalRegistry, store: ArtifactStore, task: Task, workflow_id: str, *,
                        allow_code_execution: bool, checker_environment: dict[str, Any]) -> dict[str, Any]:
    """What any member would submit for a recorded workflow: the same record, in this member's environment. A
    workflow has one synthesis, so submitting it records nothing new (ADR 0007 §48)."""
    wf = registry.workflow(workflow_id)
    if not wf.syntheses:
        raise ValueError(f"workflow {workflow_id} has no recorded synthesis to reproduce")
    inputs = wf.syntheses[0]["inputs"]
    record = compute_synthesis(registry, store, task, workflow_id, inputs, allow_code_execution=allow_code_execution)
    return build_synthesis(registry.network_id, workflow_id, inputs, record, checker_environment,
                           input_contents(store, inputs))


def reproduce_checks(registry: LocalRegistry, tasks: dict[str, Task], *,
                     allow_code_execution: bool) -> dict[str, Any]:
    """Run every recorded synthesis's objective checks again, from the answers in the ledger.

    Anyone who has the tasks runs them here: for a workflow with a real check, against the record and
    against the outcome settled in state (ADR 0007 §11.5.2 item 2), where the bounded comparison or
    checkers fixed it. Returns how many were reproduced and every outcome that differs (§9 item 7: 0).
    """
    reproduced, mismatches = 0, []
    for wf in all_workflows(registry):
        if not wf.syntheses or wf.body["task_id"] not in tasks:
            continue
        task, first = tasks[wf.body["task_id"]], wf.syntheses[0]
        recorded = {c["subject"]: c for c in first["record"]["objective_checks"]}
        settled = {role: o["result"] for role, o in wf.checks["outcomes"].items()} if wf.checks else {}
        for role in ("hypothesis", "derivation"):
            answer = read_contribution(first["contents"][role])["answer"]  # as the state machine reads it (§48.5)
            got = check(task, answer, allow_code_execution=allow_code_execution)
            for source, outcome in (("record", recorded[role]), ("settled", settled.get(role))):
                if outcome is not None and (got.outcome, got.complete) != (outcome["outcome"],
                                                                          outcome.get("complete", False)):
                    mismatches.append({"workflow_id": wf.workflow_id, "role": role, "source": source,
                                       "recorded": outcome["outcome"], "reproduced": got.outcome})
        reproduced += 1
    return {"workflows": reproduced, "mismatches": mismatches}


class NotChecked(RuntimeError):
    """The checkers of others haven't attested in time."""


def recorded_contribution(registry: Any, wf: Any, role: str, node_id: str) -> tuple[SignedArtifact, str]:
    """What the ledger has of a role that is done. It doesn't keep the artifact's own signature, and its checkpoint, which the
    node signed, stands for that."""
    checkpoint = registry.state.checkpoints[registry.state.checkpoints_by_workflow[wf.workflow_id][f"{role}/{node_id}"]]
    return SignedArtifact(**artifact_of(checkpoint)), checkpoint["checkpoint_id"]


class Workflow:
    """Runs one workflow per task under task-scoped role assignment (ADR 0001)."""

    def __init__(self, registry: LocalRegistry, store: ArtifactStore, nodes: dict[str, FederationNode],
                 requester: Requester, selection_config: selection.SelectionConfig, *, allow_code_execution: bool,
                 checker_environment: dict[str, Any], run_label: str = "",
                 checkers: list[tuple[str, KeyPair]] | None = None, gateway: Any = None) -> None:
        self.registry = registry
        self.gateway = gateway  # with one, the requester too reads only through it (ADR 0011 §3.2 item 12)
        self._collected: Collected | None = None  # the workflow in progress's
        self.store = store
        self.nodes = nodes
        self.requester = requester
        self.selection = selection_config
        self.allow_code_execution = allow_code_execution
        self.checker_environment = checker_environment
        self.run_label = run_label
        self.checkers = list(checkers or [])  # (checker_id, key): the runner attests as these (ADR 0007 §7.4)
        self._runs = 0
        # On a drand network: where the runner fetches a named round's signature (ADR 0009 §3 item 5),
        # such as :class:`dgi.beacon.HttpRelay`; it returns None while the round is not published.
        self.beacon_source: Callable[[int], str | None] | None = None
        # In a network whose checkers are other people's: wait for their outcomes, and attest nothing (ADR 0020 §13).
        self.others_check = False

    def _contents(self, wid: str) -> Any:
        """Where the requester reads what the workflow's roles contributed: it has the store's ``get``."""
        if self.gateway is None:
            return self.store
        if self._collected is None or self._collected.workflow_id != wid:
            self._collected = Collected(self.gateway, self.registry, self.requester.requester_id, self.requester.key, wid)
        return self._collected

    def _workflow_id(self, task: Task) -> str:
        self._runs += 1
        n = self._runs
        prefix = f"wf-{self.run_label}-" if self.run_label else "wf-"
        # The id carries its registration's expiry (ADR 0007 Amendment 14, §31.3 item 2); a name is not
        # used twice, whatever expiry an earlier workflow carried, retired ones included.
        by = rounded_register_by(self.registry)
        taken = {wid.rsplit(".r", 1)[0] for wid in self.registry.state.workflows} | \
            {wid.rsplit(".r", 1)[0] for wid in self.registry.machine.archive}

        def wid(n: int) -> str:
            return expiring_workflow_id(f"{prefix}{task.task_id}-{n}", by)

        # Ledgers written before ADR 0001 hold checkpoints of unregistered workflows.
        while f"{prefix}{task.task_id}-{n}" in taken or f"{wid(n)}.cp1" in self.registry.state.checkpoints:
            n += 1
        return wid(n)

    def _salt(self, wid: str) -> str:
        """The salt of a workflow's commitment (ADR 0007 §7.1 item 1): secret to the requester until
        the reveal, and derived from its key so a run is reproducible. 256 bits."""
        signature = self.requester.key.sign(self.registry.network_id, "checksSalt", {"workflow_id": wid})
        return hash_value({"checks_salt": signature})[len("sha256:"):]

    def _assign(self, task: Task, wid: str) -> None:
        """Register the workflow and have its roles drawn: what of this the ledger has already isn't done again."""
        if wid not in self.registry.state.workflows:
            self._register(task, wid)
        while self.registry.seed_for(wid) is None:
            if self.registry.machine.beacon is not None:
                self._await_round(wid, DRAW)
                if self.registry.workflow(wid).outcome in ("unassigned", STOPPED):
                    return
                continue
            self.registry.append_beacon(self.selection.beacon_seed or self.registry.network_id)
        if self.registry.workflow(wid).assignment is None:
            self.registry.record_role_assignment(self.registry.prepare_role_assignment(wid))

    def _register(self, task: Task, wid: str) -> None:
        checked = not check_is_derivable(comparison_spec(task))
        requirements, machine = self.selection.requirements(task.kind), self.registry.machine
        self.registry.register_workflow(build_workflow_registration(
            self.registry.network_id, workflow_id=wid, workflow_type=WORKFLOW_TYPE, task_id=task.task_id,
            task_hash=hash_value(task.public_view()), requirements=requirements,
            comparison=comparison_spec(task),
            seed_delay=self.selection.seed_delay, requester_id=self.requester.requester_id,
            requester_key=self.requester.key,
            checks_commitment=checks_commitment(self.registry.network_id, wid, task.task_id, checks_of(task),
                                                self._salt(wid)) if checked else None,
            pay_at_most=machine.work_cost(requirements)["total"] if machine.params.coin else None))  # ADR 0019 §3.3

    def _await_round(self, wid: str, kind: str) -> None:
        """On a drand network: relay every round the network waits on that drand has published, not
        only this workflow's, else let a block pass (ADR 0009 §3 items 5 and 6). Clock mode only:
        replay mode's stand-in rounds do not exist on a drand network."""
        if self.beacon_source is None or not self.registry.clock:
            raise RuntimeError("a runner on a drand network needs clock mode and a beacon source (ADR 0009 §3 item 5)")
        if self.relay_rounds() == 0:
            self.registry.advance(1)

    def relay_rounds(self) -> int:
        """Relay each round the network waits on and drand has published (ADR 0009 §3 item 5); the
        number relayed."""
        relayed = 0
        for round_ in relayable_rounds(self.registry.machine.state):
            signature = self.beacon_source(round_) if self.beacon_source is not None else None
            if signature is None:
                continue
            try:
                self.registry.record_beacon(build_round(self.registry.network_id, round_, signature))
            except RegistryError:  # recorded meanwhile by another relayer, such as a validator
                continue
            relayed += 1
        return relayed

    def _contribute(self, wid: str, role: str, kind: str, payload: dict[str, Any]) -> tuple[SignedArtifact, str] | None:
        """Request the role's contribution from its holder; move the role on when it gets none (ADR 0004).

        Silence is a liveness event, not an epistemic result. A holder that replies without an
        answer signs a ``no_answer``; a holder that does not reply is recorded as a missed
        deadline once its grant has expired, which the registry checks against its own height,
        not against the requester's word. Either way the next node in the same draw takes the
        role, and nothing is checked or scored for the silent node.
        """
        wf = self.registry.workflow(wid)
        while True:
            holder = wf.holder(role)
            if holder is None or wf.outcome in ("insufficient", STOPPED):
                return None
            node_id = holder["node_id"]
            if role in wf.contributed:
                return recorded_contribution(self.registry, wf, role, node_id)  # before this requester was started again
            grant_id = self.registry.active_grant(wf, role, node_id)
            stopped = self._stopped(wf, role, node_id, grant_id)
            if stopped is not None:  # it can record nothing: the role moves on without waiting for its deadline
                self.registry.record_withdrawal(self.registry.prepare_withdrawal(build_withdrawal_request(
                    self.registry.network_id, workflow_id=wid, role=role, node_id=node_id, reason=stopped,
                    signer_kind="ledger", signer_id="", key=None)))
                continue
            try:
                rep = self.requester.request(node_id, kind, {**payload, "workflow_id": wid, "role": role,
                                                             "grant_id": grant_id})
            except TransportError:
                if self._moved_on(wf, role, node_id) or self._stopped(wf, role, node_id, grant_id) is not None:
                    continue
                self._wait_out(wf, role, node_id)
                if self._moved_on(wf, role, node_id):  # a node on the network records its own work, late as it may be
                    continue
                request = build_missed_deadline(self.registry.network_id, workflow_id=wid, role=role, node_id=node_id)
                self.registry.record_withdrawal(self.registry.prepare_withdrawal(request))
                continue
            if "no_answer" in rep:
                self.registry.record_withdrawal(self.registry.prepare_withdrawal(rep["no_answer"]))
                continue
            if role not in wf.contributed:  # a node on the network has recorded it (ADR 0012 §3.3 item 16)
                self.registry.record_checkpoint(rep["checkpoint"])
            return SignedArtifact(**rep["artifact"]), rep["checkpoint"]["checkpoint_id"]

    @staticmethod
    def _moved_on(wf: Any, role: str, node_id: str) -> bool:
        """Does the ledger have the role's contribution, or no more use for one from this node?"""
        holder = wf.holder(role)
        return holder is None or holder["node_id"] != node_id or role in wf.contributed or wf.stopped is not None

    def _stopped(self, wf: Any, role: str, node_id: str, grant_id: str | None) -> str | None:
        """Why the ledger says the holder of a role can't contribute, as a withdrawal's reason, or None. A draw
        may name a node that its operator has suspended or taken out (ADR 0012 §3.1 item 2)."""
        if grant_id in wf.authority_revoked:
            return "revoked"
        status = self.registry.machine.node_status(node_id)
        if status in ("Suspended", "Exited"):
            return status.lower()
        machine = self.registry.machine
        # In the block to come, as the node's status is.
        return "contained" if open_work_stopped(machine.state.nodes[node_id], role, self.registry.height + 1) else None

    def _reveal(self, task: Task, wid: str) -> None:
        """Once no role of the workflow is open: publish each contributed answer, then reveal the
        checks (ADR 0007 §7.1 item 2, §11.5.2 item 1). An answer too large for a deadline-sensitive
        operation is carried in the reveal instead, which has the same deadline.

        An answer no gateway gives holds nothing up: its author publishes it (ADR 0013 §3.2 item 10), or it is
        recorded missed at the deadline, and the checks are revealed then."""
        wf = self.registry.workflow(wid)
        carried: dict[str, str] = {}
        unread: list[str] = []
        if wf.checks["revealed"] is not None:  # before this requester was started again
            self._attest(task, wid)
            return
        for role, answer in sorted(wf.checks["answer_roles"].items()):
            try:
                text = self._contents(wid).get(answer["content_hash"]).decode("utf-8")
            except GatewayRefused as e:
                if not e.unavailable:
                    raise
                unread.append(role)
                continue
            try:
                self.registry.publish_answer(build_publish_answer(self.registry.network_id, workflow_id=wid,
                                                                  role=role, text=text))
            except RegistryError:
                carried[role] = text
        while wf.stopped is None and any(r not in wf.checks["answers"] and r not in wf.checks["missed"] for r in unread):
            self.registry.wait_past(self.registry.height, self.selection.beacon_seed or self.registry.network_id)
            wf = self.registry.workflow(wid)
        carried = {r: text for r, text in carried.items() if r not in wf.checks["missed"] and r not in wf.checks["answers"]}
        self.registry.reveal_checks(build_reveal(self.registry.network_id, workflow_id=wid, checks=checks_of(task),
                                                 salt=self._salt(wid), answers=carried))
        self._attest(task, wid)

    def _attest(self, task: Task, wid: str) -> None:
        """Run today's check on each answer the bounded comparison left to attestation, and attest the
        outcomes as each of the runner's checkers until they settle (ADR 0007 §7.4, §11.5 item 2). While
        the workflow waits in the settlement queue, blocks pass first (Amendment 9)."""
        while self.registry.comparison_pending(self.registry.workflow(wid)):
            if self.registry.machine.beacon is not None and f"{POINTS}:{wid}" in self.registry.machine.state.beacon_uses:
                self._await_round(wid, POINTS)
                continue
            self.registry.wait_past(self.registry.height, self.selection.beacon_seed or self.registry.network_id)
        cr = self.registry.workflow(wid).checks
        if not cr["attest_roles"]:
            return
        if self.others_check:
            self._await_checkers(wid)
            return
        if not self.checkers:
            return
        outcomes = {}
        for role in cr["attest_roles"]:
            answer = read_contribution(cr["answers"][role]["text"])["answer"]
            outcomes[role] = check_result_dict(check(task, answer, allow_code_execution=self.allow_code_execution))
        for checker_id, key in self.checkers:
            cr = self.registry.workflow(wid).checks
            if cr["outcomes_settled_at"] is not None:
                return
            if any(a["checker_id"] == checker_id for a in cr["attestations"]):
                continue  # before this requester was started again
            self.registry.attest_checks(build_attestation(self.registry.network_id, workflow_id=wid,
                                                          checker_id=checker_id, checker_key=key, outcomes=outcomes))

    def _await_checkers(self, wid: str) -> None:
        """Until enough checkers of others have attested. The rules give them no deadline (ADR 0007 §7.4), so after as long
        as a role has, this gives up with :class:`NotChecked`. It can be taken up again when they are back."""
        wf = self.registry.workflow(wid)
        until = self.registry.height + wf.requirements.get("deadline", GRANT_TTL)
        while wf.checks["outcomes_settled_at"] is None and wf.stopped is None:
            if self.registry.height >= until:
                raise NotChecked(f"too few checkers attested the checks of workflow {wid} by height {until}")
            self.registry.advance(1)

    def _wait_out(self, wf: Any, role: str, node_id: str) -> None:
        """Let the ledger pass the holder's deadline. In replay mode beacon rounds stand in for the
        passing of time, as in Phase 1; in clock mode empty blocks pass it (ADR 0007 §4, §11.6 item 2)."""
        self.registry.wait_past(self.registry.role_deadline(wf, role, node_id),
                                self.selection.beacon_seed or self.registry.network_id)

    def _not_run(self, task: Task, wid: str, calls: int) -> WorkflowResult:
        wf = self.registry.workflow(wid)
        if wf.stopped is not None:
            record = {"task_id": task.task_id, "status": STOPPED, "accepted_answer": None, "accepted_from": None,
                      "review": {"verdict": "none", "concerns": []}, "stopped": dict(wf.stopped),
                      "limitations": [("the validators stopped the workflow: it has no status, and its task can be "
                                       "registered again (ADR 0012 §3.2 item 8)")]}
            return WorkflowResult(workflow_id=wid, task_id=task.task_id, record=record, checkpoint_ids=[],
                                  hypothesis_answer=None, derivation_answer=None, model_calls=calls,
                                  assignment_outcome=STOPPED, withdrawals=len(wf.withdrawals))
        unmet = list(wf.assignment["unmet"]) if wf.assignment["outcome"] == "insufficient" else \
            [f"{w['role']}: no replacement for {w['node_id']} ({w['reason']})" for w in wf.withdrawals
             if w["outcome"] == "insufficient"]
        policy = wf.requirements["insufficient_policy"]
        status = "pending" if policy == "wait" else "insufficient_participants"
        record = {"task_id": task.task_id, "status": status, "accepted_answer": None, "accepted_from": None,
                  "review": {"verdict": "none", "concerns": []}, "unmet": unmet, "insufficient_policy": policy,
                  "limitations": ["the workflow did not run: the frozen pool could not meet its constraints"
                                  + (" (it waits for a later pool; Phase 1 does not retry automatically)"
                                     if policy == "wait" else "")]}
        return WorkflowResult(workflow_id=wid, task_id=task.task_id, record=record, checkpoint_ids=[],
                              hypothesis_answer=None, derivation_answer=None, model_calls=calls,
                              assignment_outcome="insufficient", withdrawals=len(wf.withdrawals))

    @staticmethod
    def _unread(contents: Any, arts: dict[str, tuple[SignedArtifact, str]]) -> GatewayRefused | None:
        """Read every contribution, once; why one can't be read from any gateway, or None."""
        try:
            for artifact, _ in arts.values():
                contents.get(artifact.content_hash)
        except GatewayRefused as e:
            if not e.unavailable:
                raise
            return e
        return None

    def _unreadable(self, task: Task, wid: str, arts: dict[str, Any], why: GatewayRefused) -> WorkflowResult:
        """Every role did its part, and no gateway gives what one of them wrote: there is no synthesis to submit."""
        wf = self.registry.workflow(wid)
        record = {"task_id": task.task_id, "status": UNREADABLE, "accepted_answer": None, "accepted_from": None,
                  "review": {"verdict": "none", "concerns": []},
                  "limitations": [(f"a contribution could not be read from any gateway ({why.reason}): the workflow has no "
                                  "synthesis, and its task can be registered again (ADR 0013 §4)")]}
        return WorkflowResult(workflow_id=wid, task_id=task.task_id, record=record,
                              checkpoint_ids=[cp for _, cp in arts.values()], hypothesis_answer=None, derivation_answer=None,
                              model_calls=len(arts), artifacts={role: art for role, (art, _) in arts.items()},
                              roles={a["role"]: a["node_id"] for a in wf.current}, assignment_outcome=wf.outcome,
                              withdrawals=len(wf.withdrawals))

    def run(self, task: Task, wid: str | None = None) -> WorkflowResult:
        """``wid``: a workflow of this requester for this task that was begun before, to be finished."""
        wid = wid or self._workflow_id(task)
        try:
            return self._run(task, wid)
        except (RegistryError, GatewayRefused, TransportError):
            # The validators may stop a workflow between any two steps; each step after is then refused.
            if wid not in self.registry.state.workflows or self.registry.workflow(wid).stopped is None:
                raise
            return self._not_run(task, wid, len(self.registry.workflow(wid).contributed))

    def _run(self, task: Task, wid: str) -> WorkflowResult:
        self._assign(task, wid)
        if self.registry.workflow(wid).outcome in ("insufficient", STOPPED):
            return self._not_run(task, wid, 0)

        # What the task's nodes see of it, without its checks (ADR 0012 §3.3 item 15).
        shown = {"task_id": task.task_id, "task": task.public_view()}

        # 1. Hypothesis and 2. independent derivation: neither sees the other.
        hyp = self._contribute(wid, "hypothesis", "solve", {**shown, "sequence": 1,
                                                           "artifact_type": "hypothesis"})
        der = self._contribute(wid, "derivation", "solve", {**shown, "sequence": 2,
                                                           "artifact_type": "independent_derivation"}) if hyp else None
        # 3. Adversarial review of the hypothesis.
        rev = self._contribute(wid, "review", "review", {**shown, "sequence": 3,
                                                        "artifact": hyp[0].to_dict(), "parent": hyp[1]}) if der else None
        if rev is None:
            return self._not_run(task, wid, sum(1 for x in (hyp, der) if x))
        if self.registry.workflow(wid).checks is not None:
            self._reveal(task, wid)

        # 4. Objective verification + 5. synthesis: a computation, submitted to the ledger.
        arts = {"hypothesis": hyp, "derivation": der, "review": rev}
        contents = self._contents(wid)
        inputs = {role: {"checkpoint_id": cp, "content_hash": art.content_hash} for role, (art, cp) in arts.items()}
        why = self._unread(contents, arts)
        if why is not None:
            return self._unreadable(task, wid, arts, why)
        record = compute_synthesis(self.registry, contents, task, wid, inputs,
                                   allow_code_execution=self.allow_code_execution)
        calls = 3
        wf = self.registry.workflow(wid)
        if record["status"] == "agreed" and acceptance.needs_third(acceptance.policy_of(wf.requirements)):
            # ADR 0005: the policy accepts agreement only if a third independent solver confirms it.
            # It is drawn now, from the ledger, on the requester's word that the answers agree. The synthesis
            # proves it, and shows the answers, only once the third solver has given its own (§6).
            if wf.claim is None and wf.corroboration is None:
                claim = build_agreement_claim(self.registry.network_id, workflow_id=wid, requester_key=self.requester.key)
                self.registry.assign_corroboration(self.registry.prepare_corroboration(wid, claim["signature"]))
            third = self._contribute(wid, selection.CORROBORATION, "solve",
                                     {**shown, "sequence": 4, "artifact_type": "corroboration"})
            if third is not None:
                calls += 1
                arts[selection.CORROBORATION] = third
                inputs[selection.CORROBORATION] = {"checkpoint_id": third[1], "content_hash": third[0].content_hash}
                why = self._unread(contents, arts)
                if why is not None:
                    return self._unreadable(task, wid, arts, why)
            record = compute_synthesis(self.registry, contents, task, wid, inputs,
                                       allow_code_execution=self.allow_code_execution)
        self.registry.submit_synthesis(build_synthesis(self.registry.network_id, wid, inputs, record,
                                                       self.checker_environment, input_contents(contents, inputs)))
        content = {role: read_contribution(contents.get(art.content_hash).decode("utf-8")) for role, (art, _) in arts.items()}
        return WorkflowResult(
            workflow_id=wid, task_id=task.task_id, record=record,
            checkpoint_ids=[cp for _, cp in arts.values()],
            hypothesis_answer=content["hypothesis"]["answer"], derivation_answer=content["derivation"]["answer"],
            model_calls=calls, artifacts={role: art for role, (art, _) in arts.items()},
            roles={a["role"]: a["node_id"] for a in wf.current}, assignment_outcome=wf.outcome,
            withdrawals=len(wf.withdrawals),
        )

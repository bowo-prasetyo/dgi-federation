"""Phase 1 workflow: hypothesis -> independent derivation -> adversarial review
-> objective verification -> synthesis (spec §4.2, §4.5).

Checkpoint graph for one task::

    cp1 hypothesis (node A)  ──┬──> cp3 review (node B) ──┐
                               │                          ├──> cp4 synthesis (node C)
    cp2 derivation (node C)  ──┴──────────────────────────┘

The derivation has **no parent**: node C solves the task before it sees the
hypothesis, and the provenance graph shows that.

Synthesis is deterministic code, not a model call, so the status rules can be
audited and tested. The central rules:

* model agreement never makes a claim "supported"; only an objective check can
  (spec §1.3, §4.5);
* "reproduced" means *independently* reproduced, so it also requires the
  hypothesis and derivation nodes to be established as independent in the
  registry (spec §4.3, §4.4). Node count is not independence;
* when the objective check is only partial (it can pass a wrong answer), two
  answers that both pass it but disagree are a material disagreement: the
  status is "disputed" and no answer is accepted (spec §4.7). This is where an
  independent second model can catch what the check misses.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from . import diversity, schemas
from .artifacts import SignedArtifact
from .node import METHOD_REFERENCE, FederationNode
from .registry import LocalRegistry
from .tasks import Task
from .verification import CheckResult, answers_equivalent, check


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

    @property
    def status(self) -> str:
        return self.record["status"]

    @property
    def accepted_answer(self) -> str | None:
        return self.record["accepted_answer"]


def synthesize(task: Task, *, hypothesis: dict[str, Any], derivation: dict[str, Any], review: dict[str, Any],
               hyp_check: CheckResult, der_check: CheckResult, diversity_info: dict[str, Any],
               derivation_independence: dict[str, Any], expected_models: dict[str, str]) -> dict[str, Any]:
    """Apply the Phase 1 status rules. Pure function: same inputs, same record.

    ``derivation_independence`` is :func:`dgi.diversity.independence` for the
    hypothesis node and the derivation node. ``reproduced`` claims an
    *independent* reproduction, so it requires that independence to be
    established; otherwise the claim is only ``supported``.
    """
    h, d = hypothesis.get("answer"), derivation.get("answer")
    agrees = answers_equivalent(task, h, d)
    dissent: list[str] = []
    limitations: list[str] = []
    accepted, accepted_from = None, None

    if hyp_check.outcome == "passed" and der_check.outcome == "passed" and agrees is False and not hyp_check.complete:
        status = "disputed"
        dissent.append("hypothesis and independent derivation both passed a partial objective check but disagree; "
                       "the check cannot tell which (if either) is right")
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
            limitations.append("accepted answer comes from the independent derivation; it was not adversarially reviewed")
    else:
        # No objective check was possible. Agreement is recorded but is not evidence of truth.
        status = "disputed" if agrees is False else "inconclusive"
        if agrees:
            limitations.append("hypothesis and derivation agree, but model agreement is not verification")

    verdict = review.get("verdict", "unclear")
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

    record = {
        "task_id": task.task_id,
        "status": status,
        "accepted_answer": accepted,
        "accepted_from": accepted_from,
        "objective_checks": [
            {"subject": "hypothesis", **hyp_check.to_dict()},
            {"subject": "derivation", **der_check.to_dict()},
        ],
        "review": {"verdict": verdict, "concerns": list(review.get("concerns", []))},
        "derivation_agrees": agrees,
        "dissent": dissent,
        "diversity": {"pairs": diversity_info["pairs"]},
        "independence": {"hypothesis_vs_derivation": derivation_independence},
        "limitations": limitations,
        "method_reference": METHOD_REFERENCE,
    }
    schemas.validate("verification_record", record)
    return record


class Workflow:
    """Runs the workflow, coordinated by the synthesis node."""

    def __init__(self, registry: LocalRegistry, hypothesis: FederationNode, reviewer: FederationNode,
                 synthesizer: FederationNode, *, allow_code_execution: bool) -> None:
        self.registry = registry
        self.hypothesis = hypothesis
        self.reviewer = reviewer
        self.synthesizer = synthesizer
        self.allow_code_execution = allow_code_execution
        self._runs = 0

    def _record(self, checkpoint: dict[str, Any]) -> str:
        self.registry.record_checkpoint(checkpoint)
        return checkpoint["checkpoint_id"]

    def run(self, task: Task) -> WorkflowResult:
        self._runs += 1
        n = self._runs
        while f"wf-{task.task_id}-{n}.cp1" in self.registry.state.checkpoints:  # persisted earlier runs
            n += 1
        wf = f"wf-{task.task_id}-{n}"
        c = self.synthesizer

        # 1. Hypothesis (node A), requested over the signed bus.
        rep = c.request(self.hypothesis.node_id, "solve", {"task_id": task.task_id, "workflow_id": wf,
                                                             "sequence": 1, "artifact_type": "hypothesis"})
        hyp_art, cp1 = SignedArtifact(**rep["artifact"]), self._record(rep["checkpoint"])

        # 2. Independent derivation (node C) - produced before C reads the hypothesis.
        der = c.solve(task, wf, 2, "independent_derivation")
        cp2 = self._record(der.checkpoint)

        # 3. Adversarial review (node B) of the hypothesis.
        rep = c.request(self.reviewer.node_id, "review", {"task_id": task.task_id, "workflow_id": wf, "sequence": 3,
                                                           "artifact": hyp_art.to_dict(), "parent": cp1})
        rev_art, cp3 = SignedArtifact(**rep["artifact"]), self._record(rep["checkpoint"])

        # 4. Objective verification + 5. synthesis (node C).
        hyp = json.loads(c.store.get(hyp_art.content_hash))
        rev = json.loads(c.store.get(rev_art.content_hash))
        hyp_check = check(task, hyp["answer"], allow_code_execution=self.allow_code_execution)
        der_check = check(task, der.content["answer"], allow_code_execution=self.allow_code_execution)
        nodes = [self.registry.node(n.node_id) for n in (self.hypothesis, self.reviewer, c)]
        # Judged from the registered records, not from what the nodes claim at run time.
        hyp_vs_der = diversity.independence(diversity.pair_relationships(nodes[0], nodes[2]))
        record = synthesize(
            task, hypothesis=hyp, derivation=der.content, review=rev, hyp_check=hyp_check, der_check=der_check,
            diversity_info=diversity.describe(nodes), derivation_independence=hyp_vs_der,
            expected_models={"hypothesis": self.hypothesis.spec.model.model_id,
                             "derivation": c.spec.model.model_id,
                             "review": self.reviewer.spec.model.model_id},
        )
        syn = c.produce(workflow_id=wf, artifact_type="research_synthesis", content=record, sequence=4,
                        parents=[cp1, cp2, cp3])
        cp4 = self._record(syn.checkpoint)

        return WorkflowResult(
            workflow_id=wf, task_id=task.task_id, record=record, checkpoint_ids=[cp1, cp2, cp3, cp4],
            hypothesis_answer=hyp["answer"], derivation_answer=der.content["answer"], model_calls=3,
            artifacts={"hypothesis": hyp_art, "derivation": der.artifact, "review": rev_art, "synthesis": syn.artifact},
        )

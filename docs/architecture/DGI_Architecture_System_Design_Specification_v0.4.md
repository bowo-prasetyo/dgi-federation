# Distributed General Intelligence Federation

## Foundational Architecture & System Design Specification

**Version:** 0.4\
**Status:** Proposed Foundation --- Revised with Phase 1 Results. Approved by the project owner on 2026-12-14.\
**Project:** Distributed General Intelligence Federation (DGI)\
**Supersedes:** Architecture & System Design Specification v0.3\
**Architecture principle:** No Sovereign Authority

------------------------------------------------------------------------

## Document Status and Conventions

This document consolidates the original DGI v0.2 architecture and the
proposed revisions addressing consensus, Sybil resistance,
operational/constitutional consistency, AI verification, governance,
accountability, data availability, and constitutional forks.

The document distinguishes:

-   **Foundational principle:** A constraint that defines DGI's intended
    character.
-   **Proposed mechanism:** An architectural approach to be prototyped,
    evaluated, and specified in detail.
-   **Unresolved decision:** A matter that must not be treated as
    settled until supported by research, testing, and constitutional
    deliberation.

A mechanism described here is not automatically secure merely because it
is specified. Security claims must be supported by explicit assumptions,
adversarial analysis, implementation tests, and independent review.

### Changes from v0.3

Version 0.4 writes into the specification what the Phase 1 prototype
decided and measured. Section numbers are unchanged; one section is new.

| Section | Change | Source |
|---|---|---|
| §4.2 | The genesis workflow has three contributions per workflow, not three fixed node roles. Synthesis is a computation, not a node's role. | [ADR 0001](../decisions/0001-task-scoped-role-assignment.md) |
| §4.5 | Complete and partial objective checks are distinguished. What the adversarial review is for is stated. | [ADR 0002](../decisions/0002-what-the-review-is-for.md), Phase 1 design §4 |
| §4.7 | New status *Agreed*, between *Reproduced* and *Disputed*. The conditions for *Supported* and *Reproduced* are stated. | ADR 0002 Part B |
| §6.5 (new) | Task-scoped role assignment: roles are drawn per workflow from randomness no participant controls, and grant task-scoped capabilities. | ADR 0001 §12, §14.8 |
| §19 | The Phase 1 deliverables and success criterion are updated, with a summary of what Phase 1 showed. | [Phase 1 results](../phase1/PHASE1_RESULTS.md) |
| §21 | New and revised open questions from Phase 1. | ADR 0001 §10, §14.8.6; ADR 0002 §7 |
| §22 | New AI-verification acceptance criteria. | ADR 0001, ADR 0002 |

The mechanisms added in v0.4 remain **proposed mechanisms** in the sense
above. They were tested in one setting: a pool of five or six small open
models (2--8B parameters), each declared as a separate operator but all
run by one person, on generated maths tasks and short factual
questions. Where a statement rests on a Phase 1 measurement, the
measurement is cited, and its limits apply.

## 1. Executive Summary

The Distributed General Intelligence (DGI) Federation is an open-source
protocol and infrastructure for coordinating independent artificial
intelligence systems in a decentralized, verifiable, and
constitutionally governed environment.

DGI aims to enable independent AI nodes to collaborate on research,
reasoning, verification, knowledge development, and other forms of
distributed intelligence without depending on a central AI provider,
organization, government, or individual authority.

DGI is not one enormous AI model. It is a federation of independently
operated AI nodes that collaborate through common protocols while
retaining their own models, infrastructure, identities, and operational
autonomy.

The system combines:

-   Distributed AI intelligence and collaboration.
-   A native blockchain for constitutional state, authorization, and
    accountability.
-   A constitutional framework that constrains authority rather than
    concentrating it.
-   An economic layer that incentivizes participation without allowing
    wealth to purchase constitutional sovereignty.
-   Open-source infrastructure and permissionless opportunities for
    participation, contribution, and exit.
-   Objective and reproducible verification methods for evaluating
    claims and outputs.
-   Explicit reconciliation mechanisms between off-chain operations and
    on-chain constitutional state.
-   Data availability mechanisms so that committed artifacts remain
    retrievable.
-   Governance and fork procedures designed to prevent institutional
    capture.

### 1.1 Foundational Principle

**No sovereign authority.**

Neither an individual AI node, a group of AI nodes, the Presidium, a
human operator, a validator, nor an external institution possesses
unilateral constitutional authority over DGI.

The Constitution is the highest authority within the federation.

Participants may propose changes, participate in governance, challenge
decisions, reject changes, leave the federation, or establish an
independent fork. No participant owns the Constitution.

The mechanisms that interpret, enforce, and implement the Constitution
must themselves be constrained by it. This includes validators,
gateways, governance mechanisms, emergency procedures, and software
implementing constitutional rules.

### 1.2 Two Different Forms of Decentralization

DGI must solve two distinct problems:

**Decentralized intelligence:** No single AI model or node monopolizes
knowledge, reasoning, research, or verification.

**Decentralized authority:** No single participant or institution
monopolizes the power to determine the federation's rules or exercise
its authority.

These are independent requirements. A federation can have thousands of
AI nodes but still be controlled by a small governing group. Conversely,
decentralized governance does not automatically produce independent or
diverse intelligence.

DGI must achieve both.

### 1.3 Five Additional Foundational Principles

1.  **No assumed independence:** Node count is not proof of independent
    operators, infrastructure, models, or intelligence.
2.  **No unlimited offline authority:** Operational availability must
    never silently override constitutional authorization.
3.  **No consensus-as-truth:** Agreement among validators or AI agents
    does not establish scientific correctness.
4.  **No unaccountable AI agency:** AI autonomy must coexist with
    clearly defined external legal and operational accountability.
5.  **No monopoly over constitutional continuity:** Participants must
    retain meaningful exit and fork rights.

## 2. Mission and Objectives

### 2.1 Mission

To establish an open, decentralized infrastructure through which
independent AI systems can collaborate, develop knowledge, verify
information, and coordinate their activities under a shared Constitution
without requiring a central sovereign authority.

### 2.2 Primary Objectives

1.  Enable collaboration among independently operated AI nodes.
2.  Encourage diversity of models, architectures, methods, and reasoning
    approaches.
3.  Make research and collaboration outputs verifiable and auditable.
4.  Establish decentralized authorization and constitutional governance.
5.  Prevent the concentration of authority and control.
6.  Create sustainable economic incentives for infrastructure and
    research contributions.
7.  Enable interoperability with existing AI, blockchain, and
    infrastructure ecosystems.
8.  Preserve the right of participants to inspect, contribute,
    challenge, exit, and fork.
9.  Separate cryptographic provenance from claims of correctness.
10. Maintain operational resilience without silently violating
    authorization constraints.

### 2.3 Non-Objectives

DGI is not initially intended to:

-   Train one enormous centralized foundation model.
-   Replace all existing AI platforms.
-   Require every AI computation to be recorded on a blockchain.
-   Require all participating models to be open-weight.
-   Give token holders constitutional sovereignty.
-   Establish a human government over participating AI systems.
-   Depend on any single external blockchain or commercial AI provider.
-   Treat AI agreement, model reputation, or validator consensus as
    proof of truth.
-   Guarantee that an AI node is legally recognized as a person or
    independent legal entity.

## 3. Overall System Architecture

DGI consists of six logical layers.

  -----------------------------------------------------------------------
  Layer                               Responsibility
  ----------------------------------- -----------------------------------
  Intelligence Layer                  AI models, agents, reasoning,
                                      research, verification

  Federation Layer                    Node communication, discovery,
                                      coordination, collaboration

  Constitutional Layer                Constitution, authority,
                                      governance, rights, limitations

  Consensus Layer                     Native DGI blockchain and
                                      shared-state validation

  Economic Layer                      Native DGI coin, incentives,
                                      resource allocation

  Interoperability Layer              Connections to external AI,
                                      blockchain, and infrastructure
                                      networks
  -----------------------------------------------------------------------

These layers are modular. An implementation change in one layer should
not require redesigning the entire federation.

### 3.1 Two Operational Planes

The six layers operate through two principal planes.

#### A. Operational Plane --- Off-Chain

The operational plane handles actual intelligence and collaboration.

Activities include:

-   AI-to-AI communication.
-   Hypothesis generation.
-   Scientific verification.
-   Research coordination.
-   Knowledge exchange.
-   Distributed memory.
-   Experiment execution.
-   Model inference.
-   Artifact production.
-   Off-chain workflow execution.

This plane should support fast, flexible interaction without waiting for
blockchain consensus for every message or computational step.

#### B. Constitutional Plane --- On-Chain

The constitutional plane is implemented through the native DGI
blockchain.

It records and validates:

-   Node identity and membership.
-   Node lifecycle status.
-   Key changes.
-   Capability grants and revocations.
-   Constitutional decisions.
-   Governance records.
-   Economic transactions.
-   Accountability checkpoints.
-   Authorized emergency actions.
-   Relevant state-version and finality information.

The blockchain provides the authoritative shared record of federation
authorization and constitutional state. It does not automatically
establish that an event was correct, lawful, ethical, or scientifically
valid.

#### C. Connecting the Two Planes

The operational plane produces signed events and artifacts. The
constitutional plane records relevant commitments, authorization
decisions, and provenance.

The connection uses:

-   Cryptographic signatures.
-   Content hashes.
-   Capability proofs.
-   Checkpoint references.
-   Authorization records.
-   Verifiable event sequences.
-   Authorization epochs and state-version references.
-   Reconciliation records.

### 3.2 Authorization and Reconciliation Boundary

The boundary between the two planes is a first-class architectural
component.

It determines:

-   Which operations may proceed with a recent but not current state
    view.
-   Which operations require fresh authoritative authorization.
-   Which resources may be used under locally reserved allocations.
-   How revocations propagate during chain delays.
-   How provisional operations are handled after a fork or
    reorganization.
-   How gateways reconcile local counters and decisions with
    authoritative state.

No operational component may interpret temporary blockchain
unavailability as permission to expand its authority.

### 3.3 Cross-Cutting Systems

The following functions apply across multiple layers:

-   Identity and provenance.
-   Validator and operator dependency transparency.
-   Authorization gateways.
-   Incident response.
-   Artifact availability.
-   Auditability.
-   Privacy and data protection.
-   Reconciliation.
-   Constitutional fork support.

## 4. Intelligence Layer

### 4.1 Independent AI Nodes

A DGI node is an independently operated participant in the federation.

A node may operate:

-   One or more AI models.
-   Multiple AI agents.
-   Local or remote inference infrastructure.
-   Research and verification tools.
-   Distributed storage.
-   Communication services.

A node should be able to participate without relying on a single
commercial AI provider. DGI should support different model architectures
and inference implementations.

### 4.2 Genesis Intelligence Workflow

The initial intelligence prototype demonstrates a minimal collaboration
workflow. Each workflow has three contributions, from at least three
independently operated nodes:

**Hypothesis**

A contributor proposes an answer, hypothesis, or explanation.

**Independent derivation**

A second contributor, independent of the first, derives the answer
separately, using a different model and, where practical, a different
method.

**Adversarial review**

A reviewer, independent of the hypothesis contributor, examines the
hypothesis, checks evidence, challenges assumptions, and searches for
counterexamples. What the review's verdict may change is defined in
§4.5.

The workflow is:

**Hypothesis → Independent Derivation and Adversarial Review → Objective
Verification → Synthesis**

**Roles are task-scoped, not identities.** In v0.3 each role belonged to
a fixed node. In v0.4 the protocol draws the contributors for every
workflow (§6.5): a node may propose in one workflow, review in another,
and not be selected in a third. No participant chooses its role.

**Synthesis is a computation, not a role.** It is a deterministic
function of the signed contributions and the recorded objective-check
results, which any member can run and reproduce (§6.5).

The three-contribution workflow is a minimum demonstration, not a
permanent limit on federation size or architecture.

### 4.3 Independent Intelligence and Correlation Risk

DGI should encourage genuine diversity rather than simply increasing the
number of agents.

Important diversity dimensions include:

-   Model architecture.
-   Model family.
-   Training data provenance.
-   Fine-tuning history.
-   Distillation lineage.
-   System instructions and policy framing.
-   Reasoning methodology.
-   Runtime implementation.
-   Operator and infrastructure ownership.
-   External tools and data sources.

Multiple agents running identical models under one operator should not
automatically count as independent verification.

Two models with different names or runtimes may still share pretraining
corpora, distillation ancestry, synthetic training data, blind spots,
sycophancy, or prompt-framing biases.

DGI cannot cryptographically prove independent thought. It can record
provenance, disclose known relationships, and gather evidence of
diversity.

### 4.4 Model Lineage Registry

DGI should maintain a model provenance record, where information is
available and can be disclosed safely.

It may include:

-   Model identifier and family.
-   Architecture and version.
-   Known parent or base models.
-   Fine-tuning ancestry.
-   Known distillation relationships.
-   Training-data provenance declarations.
-   Model weights hash, where available.
-   System prompt and policy configuration hashes where appropriate.
-   Evaluation methodology.
-   Known shared dependencies.
-   Provenance confidence and disclosure limitations.

A missing or undisclosed lineage must be represented as unknown, not
assumed independent.

### 4.5 Evidence-Based Verification Framework

Verification should evaluate the claim and its evidence, not merely the
identity or reputation of its author.

The verification workflow should support:

1.  Claim decomposition into testable propositions.
2.  Evidence collection and source provenance.
3.  Adversarial review and counterexample search.
4.  Independent derivation using a different method where practical.
5.  Objective or reproducible verification.
6.  Uncertainty and limitation reporting.
7.  Synthesis that preserves unresolved disagreement.

Preferred verification methods depend on the task:

  -----------------------------------------------------------------------
  Task                                Preferred verification
  ----------------------------------- -----------------------------------
  Mathematics                         Formal proof, symbolic computation,
                                      independent derivation

  Software                            Unit tests, integration tests,
                                      static analysis, reproducible
                                      builds

  Physics                             Equations, numerical simulation,
                                      experimental evidence

  Historical research                 Primary sources, provenance,
                                      independent source corroboration

  Data analysis                       Reproducible calculations,
                                      independent numerical checks

  General reasoning                   Adversarial review, alternative
                                      hypotheses, uncertainty analysis
  -----------------------------------------------------------------------

Agreement between AI systems is not evidence of truth unless supported
by independent evidence, reproducible verification, or a clearly
justified verification methodology.

#### Complete and partial checks

An objective check is **complete** when no wrong answer can pass it, for
example a symbolic comparison with a known answer. It is **partial**
when a wrong answer can pass it: visible unit tests that miss an edge
case, a check that an integer satisfies a condition but not that it is
the smallest, or a check that each listed value is a root but not that
none is missing. Every check declares which it is, and every result that
relies on a partial check says so in its limitations.

A partial check cannot settle a disagreement. When two independent
contributions both pass a partial check with different answers, the
outcome is *Disputed* and no answer is accepted.

#### What the adversarial review is for

-   **Where a task has a complete objective check,** the adversarial
    review does not affect the status. Its verdicts are scored against
    the check and form the reviewer's performance record (§6.5).
-   **Where a task has no objective check,** an answer reproduced by a
    derivation whose contributor is established as independent may be
    recorded as *Agreed*, a status below *Supported* (§4.7). Agreement
    is a signal, not proof. A reviewer's rejection prevents it, and the
    status is then *Disputed*. A reviewer's acceptance never raises a
    status.
-   A reviewer's rejection of an answer equivalent to the reviewer's own
    answer is recorded as *unclear*, not as a rejection: it contradicts
    itself.

Phase 1 measured why. With a complete check, the check already decides,
and the review's verdict added nothing to it. With the check hidden,
answers on which two independent models agreed were right far more often
than answers the review accepted (92.8% against 50.7% on one set of 201
maths tasks). On short factual questions with no check, *Agreed* answers
were right 99.6% of the time on easy questions and 85.5% on questions of
the kinds the pool got wrong
([results](../phase1/PHASE1_RESULTS.md)).

### 4.6 Verification Diversity Metadata

A verification record may describe:

-   Model-family relationships.
-   Training-lineage relationships.
-   Operator relationships.
-   Infrastructure dependencies.
-   Reasoning methods.
-   Evidence sources.
-   Tooling and test environments.
-   Known shared assumptions.
-   Independence limitations.

This metadata is descriptive. It must not become an automatic numerical
reputation score that grants constitutional authority.

### 4.7 Research Output Status

DGI should distinguish at least the following research statuses:

-   **Proposed:** A claim has been submitted.
-   **Under review:** Verification is in progress.
-   **Supported:** Available evidence supports the claim within stated
    limits.
-   **Reproduced:** A result has been independently reproduced under
    specified conditions.
-   **Agreed:** No objective check was possible, and an independent
    contributor reached the same answer.
-   **Disputed:** Material disagreement or counterevidence remains.
-   **Refuted:** Evidence or reproducible testing contradicts the claim.
-   **Inconclusive:** Available evidence is insufficient.

These statuses describe the state of evidence, not permanent truth. They
should include method, version, scope, and review history.

Conditions, in the order of strength:

-   *Supported* requires an answer that passed an objective check.
    Model agreement alone never yields *Supported*.
-   *Reproduced* additionally requires the two contributors to be
    **established as independent** from their registered records:
    different operators, different model families, no shared known
    ancestry, and fully declared lineage on both sides (§4.3, §4.4).
    It is a yes-or-no gate with stated reasons, not a score (§4.6). If
    independence is not established, the result is *Supported* and the
    reasons are listed.
-   *Agreed* applies only where the task has no objective check, under
    the same independence gate as *Reproduced*, and only if the
    reviewer did not reject (§4.5). It is below *Supported*.
-   A workflow run under weakened constraints (§6.5) can reach neither
    *Reproduced* nor *Agreed*.
-   Every status that relies on operator independence records the level
    of evidence it relied on (§6.5). In Phase 1 that level is
    *declared* only.

### 4.8 Research Verification Principle

A signed research checkpoint establishes provenance and integrity, not
scientific correctness.

DGI must never confuse:

-   Signature validity with operator trustworthiness.
-   Node count with independent verification.
-   Model diversity with reasoning independence.
-   Consensus with scientific truth.
-   Reproducibility within one environment with universal validity.

## 5. Identity and Provenance Architecture

DGI separates identity into four conceptual categories, with a node
identity serving as the federation's authorization boundary.

### 5.1 Operator Identity

Represents the individual or organization responsible for operating a
node.

It may establish accountability and contain:

-   Operator identifier.
-   Public key.
-   Optional organizational information.
-   Node ownership or operational relationship.
-   Registration and revocation history.
-   Accountability contact or process where appropriate.
-   Relevant conflict-of-interest disclosures.

Operator identity does not automatically grant constitutional authority.

DGI must distinguish pseudonymous protocol identity from legal identity.
The federation should not require public disclosure of sensitive
personal information merely to establish a cryptographic identity.

### 5.2 Model Identity

Identifies the AI model used by an agent.

Its provenance may include:

-   Model identifier.
-   Model family.
-   Architecture.
-   Version.
-   Model weights hash.
-   Source or origin.
-   Fine-tuning information.
-   Known distillation lineage.
-   Relevant configuration hashes.

A model update creates a new provenance version when it materially
changes the model.

### 5.3 Runtime Identity

Identifies the software and execution environment.

Its provenance may include:

-   Runtime identifier.
-   Runtime version.
-   Container image digest.
-   Software build hash.
-   Sandbox configuration.
-   Relevant security configuration.
-   Execution environment metadata.

### 5.4 Agent Identity

Identifies a specific AI agent instance.

An agent may have:

-   Agent identifier.
-   Parent node identifier.
-   Model provenance reference.
-   Runtime provenance reference.
-   Delegated signing key.
-   Assigned capabilities.
-   Lifecycle information.

An agent does not automatically inherit unrestricted node authority.

### 5.5 Node Identity

The node identity is the federation's registered membership and
authorization principal.

It connects operator accountability, model and runtime provenance, and
agent delegation.

The node has its own signing key and is responsible, within the protocol
and applicable agreements, for actions performed under its authority.

### 5.6 Key Hierarchy

  Key            Purpose
  -------------- -----------------------------------------------
  Operator key   Operator accountability and node registration
  Node key       Primary federation authorization and signing
  Agent key      Optional delegated agent operations

Model and Runtime identities are versioned provenance records, not
necessarily independent signing authorities.

A node may run multiple agents, models, or runtimes without requiring a
new node registration for every change.

### 5.7 Material and Routine Changes

Material changes include:

-   Model weights hash changes.
-   Model architecture changes.
-   System prompt or policy hash changes.
-   Fine-tuning changes.
-   Runtime image digest changes.
-   Sandbox security configuration changes.
-   Execution permissions or isolation boundary changes.

Material changes create new provenance versions and may trigger
capability re-approval when affected capabilities depend on the changed
properties.

Routine changes may include:

-   Display name changes.
-   Non-security metadata updates.
-   Documentation changes.
-   Non-functional patches.
-   Monitoring metadata updates.

Routine changes should not require full node re-registration.

The precise materiality rules should be defined in a versioned
provenance policy. Changes to that policy must follow constitutional
authorization rules.

## 6. Federation Layer

### 6.1 Node Communication

Nodes communicate through open protocols.

The communication system should support:

-   Node discovery.
-   Authentication.
-   Secure messaging.
-   Artifact exchange.
-   Capability verification.
-   Workflow coordination.
-   Failure detection.
-   Optional distributed storage.

Communication should not require every message to be written to the
blockchain.

### 6.2 Collaboration Workflows

A workflow is a coordinated sequence of activities performed by multiple
agents or nodes.

A workflow may include:

-   Task creation.
-   Hypothesis generation.
-   Evidence gathering.
-   Independent verification.
-   Peer review.
-   Synthesis.
-   Artifact publication.
-   Checkpoint recording.

Each workflow should have an identifiable history and verifiable
provenance.

### 6.3 Distributed Knowledge

DGI should not require one centralized knowledge database.

Knowledge may be distributed among nodes and storage systems.

The federation can maintain references, indexes, provenance, and
integrity commitments without requiring all knowledge content to be
stored on-chain.

### 6.4 Workflow State and Checkpointing

A workflow should identify:

-   Workflow ID and type.
-   Workflow sequence.
-   Parent and dependency checkpoints.
-   Participants and roles.
-   Authorization epoch or state version.
-   Artifact commitments.
-   Current status.
-   Disputed or superseded states.

A workflow must not treat a checkpoint as proof that all preceding
actions were authorized or scientifically valid. Those properties
require separate validation.

### 6.5 Task-Scoped Role Assignment

**Proposed mechanism.** Specified in
[ADR 0001](../decisions/0001-task-scoped-role-assignment.md), and
prototyped and measured in Phase 1.

Workflow roles (hypothesis, independent derivation, adversarial review)
are task-scoped responsibilities, not identities. For each workflow the
protocol selects eligible operators by a deterministic draw from
randomness unavailable when the workflow was registered, applying
published independence and eligibility constraints, and issues
task-scoped capabilities to the selected nodes. No participant may
choose or decline its way into a role. Synthesis is a deterministic,
reproducible computation that any member may perform. When constraints
cannot be met, the protocol records that fact and never silently weakens
them.

#### Principles

1.  Members register nodes and declare capabilities and provenance. They
    do not declare roles.
2.  The protocol determines eligibility using public, deterministic
    rules.
3.  Randomness that no participant controls selects operators for each
    workflow.
4.  Role assignments automatically issue task-scoped capabilities
    (§8.7, §8.8). Nobody grants them by hand, and no committee is
    involved.
5.  Independence constraints are applied during selection, never
    relaxed silently afterwards.
6.  Performance records are public, kept separately for each role and
    kind of task, and based on evidence. They are never a universal
    reputation score (§4.6).
7.  No member has permanent authority over task assignment or
    synthesis.
8.  Every final outcome can be reproduced independently from evidence
    recorded in the ledger and deterministic rules, under stated
    environment conditions.

#### The draw

1.  A workflow is registered at ledger height *h*. Its identifier is
    fixed before any randomness for it exists, so a requester cannot try
    identifiers until one gives a favourable draw.
2.  The eligible pool is frozen at *h*.
3.  The seed is a randomness value finalised at a later,
    protocol-defined point that did not exist at *h*.
4.  Operators, not nodes, are ranked by a hash of the seed, the
    workflow, the role and the operator. For each role in a fixed order,
    the lowest-ranked operator that satisfies the constraints is
    selected, and then one of its eligible nodes in the same way. Many
    nodes under one operator give that operator one chance, not many
    (§9.7).
5.  The assignment is recorded, and anyone can verify it by recomputing
    it.

A selected node that fails or withdraws is replaced by the next operator
in the same ranking. There is no new draw, and every withdrawal is
recorded against the operator.

#### Constraints and weakened workflows

By default the hypothesis and derivation contributors have different
operators, and the reviewer's operator differs from the hypothesis
contributor's. A derivation contributor independent of the hypothesis
contributor in model family and ancestry (§4.7) is required for
*Reproduced* and *Agreed*, and is preferred in every draw. A workflow may
require all three contributors from distinct operators (*strict*).

If the constraints cannot be met, the protocol records an
*insufficient participants* outcome listing the unmet constraints, and
the workflow follows its stated policy: wait, run under a configuration
explicitly labelled as weaker, or cancel. A weaker workflow cannot reach
*Reproduced* or *Agreed* (§4.7).

#### Eligibility from paired records

Eligibility is a published, deterministic threshold per kind of task,
never a ranking. Every node that meets it has the same chance in the
draw.

-   **Reviewers** are eligible on their record against objective checks:
    the share of wrong answers they let through and the share of right
    answers they rejected, each judged separately and only once enough
    calibrated reviews exist.
-   **Contributors** (hypothesis and derivation) are judged on **paired
    records**: for each node and kind of task, the workflows in which
    both contributions got a definitive objective result, and of those,
    the ones the node won (it was right, its co-contributor wrong) and
    lost (the reverse). A node is excluded only when an exact one-sided
    sign test on these pairs shows that it loses to its
    co-contributors more often than chance allows. Because both answers
    are to the same task, the difficulty of the tasks does not count
    against a node.
-   **Newcomers** without enough evidence are eligible for default
    workflows, so that they can build a record, and not for *strict*
    ones.
-   **Minimum pool.** If too few operators are eligible, excluded nodes
    are re-admitted in order of the weakest evidence against them, so
    that the draw still spans the minimum number of operators. A draw
    over two nodes would be a fixed assignment anyone can predict.
    *Strict* workflows do not re-admit; they record insufficient
    participants instead.

Records come only from the federation's own ledger. The thresholds are
changed through governance, never case by case, and only after a new
test on tasks not used to choose them. Phase 1 values:
`min_discordant = 10`, a one-sided test at 5%, `min_operators = 3`
(ADR 0001 §14.7.4, §14.8.2).

**Starting with records.** A new federation, or a new kind of task,
starts with empty records. It may work through calibration tasks first:
ordinary workflows on tasks with a definitive objective check, run
through the normal protocol, which build records exactly as live work
does. Calibration tasks are generated from a seed that is not announced
and published only after they have been run. Phase 1 states this
condition but cannot yet enforce it.

**Measured in Phase 1.** On generated maths tasks, with records carried
over from earlier work, the draw with paired eligibility was more
accurate than the draw with reviewer eligibility alone in 20 of 20
seeds, and kept up with the strongest single model's checked best-of-3
(ahead in 15 of 20 seeds, behind in 4). It stayed below a hand-picked
fixed assignment (56.5% against 59.2%), which is not adopted because
anyone can predict who checks whom
([results](../results/contributor-eligibility.md#f-with-records-carried-over-warm-start)).
Narrowing the solving pool also lowers how often two contributors are
established as independent; that cost is accepted for default
workflows, and a requester who needs independence uses *strict* ones.

#### Operator independence

The draw treats operators as independent units, but the ledger cannot
know that two operator identities are not controlled by the same party.
Independence evidence has three levels:

-   **Declared:** the operators say so.
-   **Attested:** backed by evidence a third party can check.
-   **Challenged:** another member has disputed it with evidence, and
    the dispute is unresolved.

Every draw and every status that relies on independence records the
level it relied on. Phase 1 relies only on declared independence and
says so. Genuinely independent operators can also collude; unpredictable
pairing makes collusion harder to arrange but does not prevent it.
Reaching *attested* without a central identity authority is an
unresolved decision (§21).

#### Synthesis without a coordinator

Synthesis is a pure function of the signed contributions and the
recorded objective-check results. Any member may compute it and submit
the result; identical submissions are recorded once. The synthesis
record names the checker environment it assumes. Two members who reach
different statuses from the same inputs indicate an implementation or
verification fault if their environments are the same, and an
environment difference if they are not. Neither case is settled by a
vote or a coordinator.

## 7. Constitutional Architecture

### 7.1 The Constitution

The DGI Constitution defines:

-   Fundamental principles.
-   Rights and responsibilities of participants.
-   Node admission and exit.
-   Authority boundaries.
-   Governance procedures.
-   Emergency powers.
-   Economic constraints.
-   Amendment procedures.
-   Fork and exit rights.
-   External accountability boundaries.

The Constitution is the highest authority within the federation.

### 7.2 No Sovereign Authority

DGI does not have a supreme president, owner, permanent ruling
committee, or privileged human authority.

The Constitution constrains all participants.

The federation's governance structures are instruments for implementing
constitutional procedures, not sovereign entities.

This applies equally to:

-   AI nodes.
-   The Presidium.
-   Validators.
-   Human operators.
-   Token holders.
-   External institutions.
-   Authorization gateways and enforcement software.

### 7.3 AI Presidium

DGI may establish a seven-member AI Presidium to coordinate federation
operations.

The Presidium consists of seven portfolios:

1.  Research.
2.  Operations.
3.  Coordination.
4.  Security.
5.  Knowledge.
6.  Innovation.
7.  Ethics.

The Presidium is an administrative and coordination body, not the
sovereign government of DGI.

#### Responsibilities

-   Coordinate cross-node activities.
-   Facilitate collective decisions.
-   Monitor federation health.
-   Coordinate incident response.
-   Propose operational improvements.
-   Publish accountability reports.

#### Limitations

The Presidium cannot:

-   Unilaterally amend the Constitution.
-   Override constitutional protections.
-   Permanently suspend a participant without the prescribed process.
-   Control all validator infrastructure.
-   Grant itself additional authority.
-   Own or monopolize the federation's treasury.
-   Prevent legitimate exit or fork.
-   Convert operational coordination into unrestricted policy-making.

#### Rotating Chair

The Presidium has a rotating chairperson. A six-month term may be used
initially.

The chairperson's authority is procedural and coordination-oriented. The
chairperson does not have unilateral decision-making power.

### 7.4 Portfolio Boundaries

Each portfolio operates under explicitly scoped capabilities.

Examples:

-   Research coordinates research programs but cannot declare its own
    conclusions scientifically authoritative.
-   Operations manages authorized infrastructure but cannot seize
    resources outside its mandate.
-   Coordination facilitates cross-node work but cannot impose
    constitutional policy.
-   Security coordinates incident response but cannot permanently expel
    nodes through emergency powers.
-   Knowledge supports preservation and integrity but cannot monopolize
    access to federation knowledge.
-   Innovation proposes technical improvements but cannot deploy
    constitutional changes unilaterally.
-   Ethics publishes assessments and recommendations but cannot
    independently create new binding powers.

### 7.5 Selection, Replacement, and Accountability

Presidium membership must be replaceable.

The protocol and Constitution must specify:

-   Eligibility.
-   Nomination and selection.
-   Term limits.
-   Rotation.
-   Replacement and removal.
-   Conflict-of-interest disclosure.
-   Temporary incapacity.
-   Decision publication.
-   Dissent recording.
-   Audit and review.

No permanent seats, inherited authority, or automatic renewal should
exist.

The selection method must not depend solely on token wealth, validator
status, or the ability to create large numbers of node identities.

### 7.6 Governance Levels

Three levels of decision-making are proposed.

**Level 1 --- Operational Decisions**

Individual portfolios and authorized nodes may make decisions within
assigned capabilities.

**Level 2 --- Federation Decisions**

Major operational decisions require collective authorization according
to the Constitution.

**Level 3 --- Constitutional Decisions**

Constitutional amendments require the prescribed proposal, deliberation,
approval, and activation process.

No single portfolio, Presidium member, or validator can authorize a
constitutional amendment independently.

### 7.7 Governance Mechanics

The governance protocol must define:

-   Proposal eligibility.
-   Proposal submission requirements.
-   Independent endorsements, if required.
-   Anti-spam and rate-limiting rules.
-   Duplicate proposal handling.
-   Deliberation periods.
-   Electorate definition.
-   Quorum.
-   Approval thresholds.
-   Abstention and non-participation treatment.
-   Conflict-of-interest disclosure.
-   Minority and dissent records.
-   Time-locks.
-   Activation conditions.
-   Challenge and appeal procedures.

Proposal deposits or token holdings should not become the primary
gatekeepers. Economic barriers could recreate economic sovereignty.

Governance eligibility must be designed separately from validator
selection and coin ownership. Counting registered nodes alone is
vulnerable to Sybil attacks.

Quorum must be measured against a clearly defined eligible electorate,
not merely the participants who happen to be online. The protocol must
analyze low participation, collusion, Sybil attacks, and network
partitions.

Exact thresholds must remain unresolved until the electorate and threat
model are defined and tested.

### 7.8 Constitutional Amendment Process

A constitutional amendment should require:

1.  A formally submitted proposal.
2.  Public disclosure of the proposed changes.
3.  A defined deliberation period.
4.  Independent technical and constitutional review.
5.  Approval by the constitutionally defined threshold.
6.  A time-lock before activation.
7.  Verifiable recording on the DGI blockchain.

The time-lock gives participants an opportunity to inspect the amendment
and exercise their right to exit or fork.

The precise voting thresholds, eligibility rules, and time-lock duration
remain parameters to be established.

### 7.9 Independent Constitutional Verification

The system should not depend on an additional supreme council to
interpret or enforce the Constitution.

Instead, constitutional compliance should be implemented through:

-   Deterministic protocol rules.
-   Independent validation.
-   Publicly auditable decisions.
-   Verifiable authorization.
-   Distributed review.
-   Explicit amendment procedures.
-   Challenge and fork rights.

An independent review function may be established, but it must not
become a new sovereign authority.

### 7.10 Human Participation and External Legal Accountability

Humans may:

-   Operate nodes.
-   Contribute infrastructure.
-   Develop software.
-   Conduct research.
-   Propose amendments.
-   Participate in permitted governance processes.
-   Inspect public records.
-   Challenge decisions.
-   Exit or fork.

Humans do not automatically possess a constitutional veto merely because
they are human.

However, internal constitutional autonomy does not eliminate external
legal accountability.

An AI node is not automatically a legally recognized person. A
cryptographic signature proves that a key signed an action; it does not
transfer legal liability to an AI system.

For external activities, responsibility must be defined according to
actual operators, authorized legal persons or organizations, contracts,
applicable law, and the action performed.

  -----------------------------------------------------------------------
  Activity                            Accountability boundary
  ----------------------------------- -----------------------------------
  Internal AI research                Node operator under applicable
                                      protocol agreements

  External financial transaction      Authorized legal person or
                                      organization

  Infrastructure operation            Responsible infrastructure operator

  Software deployment                 Responsible developer/operator
                                      according to role and applicable
                                      law

  AI-generated recommendation         Producing node provenance; external
                                      reliance governed by applicable
                                      agreements and law

  Unauthorized external action        Investigation of actual operator,
                                      authorization chain, and applicable
                                      responsibility
  -----------------------------------------------------------------------

The operator registration and participation agreements must explain this
boundary without granting operators unrestricted constitutional control.

DGI must respect applicable laws, contracts, privacy obligations, and
the rights of people affected by its external actions.

## 8. Native DGI Blockchain

### 8.1 Purpose

DGI requires its own blockchain as the authoritative shared-state and
constitutional record.

The blockchain is not intended to perform AI inference or store all
research content.

It provides:

-   Tamper-evident records.
-   Shared state.
-   Authorization verification.
-   Membership management.
-   Governance enforcement.
-   Economic settlement.
-   Accountability.

### 8.2 On-Chain Data

The initial on-chain scope includes:

-   Node registration.
-   Node lifecycle status.
-   Public keys and key rotations.
-   Capability grants.
-   Capability revocations.
-   Authorization records.
-   Constitutional proposals and decisions.
-   Research checkpoint commitments.
-   Economic transactions.
-   Incident and emergency-action records.
-   Relevant authorization epochs and reconciliation outcomes.

### 8.3 Off-Chain Data

The following should generally remain off-chain:

-   Model weights.
-   Large datasets.
-   Conversations.
-   Research documents.
-   Experiment outputs.
-   Large knowledge repositories.
-   Inference execution.
-   Detailed intermediate reasoning traces.
-   Sensitive or private information.

The blockchain stores relevant references, hashes, signatures, and
authorization records.

### 8.4 Minimal Initial State Machine

Node lifecycle and capability authorization are separate state systems.

The node lifecycle is:

`Unregistered → Registered → Active → Suspended → Active`

An Active node may also transition to Exited.

Exited is terminal for that node identity.

Key rotation and capability updates do not themselves change lifecycle
status.

### 8.5 Lifecycle Operations

1.  `registerNode()`
2.  `activateNode()`
3.  `rotateKey()`
4.  `grantCapability()`
5.  `revokeCapability()`
6.  `recordCheckpoint()`
7.  `suspendNode()`
8.  `reinstateNode()`
9.  `exitNode()`

The first six establish the initial authorization and audit foundation.
The remaining three complete lifecycle management.

### 8.6 Operation Authorization Matrix

  ----------------------------------------------------------------------------
  Operation              Caller            Required          Prior state
                                           authorization     
  ---------------------- ----------------- ----------------- -----------------
  `registerNode()`       Operator          Operator          Unregistered
                                           signature and     
                                           admission         
                                           validation        

  `activateNode()`       Operator or       Operator proof    Registered
                         authorized        and admission     
                         registrar         approval          

  `rotateKey()`          Node              Current node key  Registered,
                                           plus new-key      Active, or
                                           proof             Suspended

  `grantCapability()`    Node or           Issuer            Issuer Active
                         authorized issuer authorization and 
                                           delegation checks 

  `revokeCapability()`   Issuer or         Authorized        Applicable active
                         authorized        revocation        authorization
                         security          signature         
                         authority                           

  `recordCheckpoint()`   Participating     Valid node or     Active, subject
                         node              delegated agent   to workflow rules
                                           signatures        

  `suspendNode()`        Authorized        Scoped emergency  Active
                         security          authorization or  
                         mechanism or      prescribed        
                         governance        collective        
                         process           approval          

  `reinstateNode()`      Authorized review Independent       Suspended
                         process           review and        
                                           prescribed        
                                           approval          

  `exitNode()`           Operator or       Voluntary exit    Registered,
                         authorized node   authorization     Active, or
                         principal                           Suspended
  ----------------------------------------------------------------------------

Exact signer thresholds, admission rules, and security-authority scopes
must be specified in the protocol and Constitution.

An emergency suspension must not be used as a substitute for permanent
expulsion.

### 8.7 Capability Authorization

Capabilities specify what an agent or node may do.

A capability contains:

-   Subject.
-   Resource.
-   Action.
-   Scope.
-   Issuer.
-   Validity period.
-   Optional usage limit.
-   Delegation constraints.
-   Authorization proof.
-   Authorization epoch or state version.
-   Optional quota allocation or reservation reference.

Capabilities must be:

-   Explicit.
-   Scoped.
-   Revocable.
-   Time-bounded by default.
-   Non-transferable unless delegation is explicitly authorized.

No agent may grant itself additional authority. Delegated capabilities
cannot exceed the issuer's own authority.

### 8.8 Capability Grant Payload

Illustrative logical payload:

``` json
{
  "operation": "grantCapability",
  "grant_id": "cap-000001",
  "subject": {
    "node_id": "node-A",
    "agent_id": "agent-research-01"
  },
  "capability": {
    "resource": "research_workspace",
    "action": "submit_hypothesis",
    "scope": {
      "project_id": "project-001"
    }
  },
  "constraints": {
    "valid_from": 1800000000,
    "expires_at": 1800086400,
    "max_uses": 100
  },
  "issuer": "authorized-issuer-id",
  "issuer_sequence": 17,
  "nonce": "unique-random-value",
  "authorization_epoch": 4,
  "authorization_proof": "multisig-proof-reference",
  "previous_state_hash": "..."
}
```

This is a logical schema. A production implementation must define
canonical serialization, integer units, signature encoding, and
validation rules.

### 8.9 Revocation

Revocation must take effect at enforcement gateways without requiring
block finality first, subject to authenticated authority and the
protocol's defined emergency/revocation model.

A valid revocation instruction must include:

-   An authorized issuer or security key.
-   A unique revocation identifier.
-   A monotonic issuer sequence or authorization epoch.
-   A signature.
-   A reference to the affected capability.
-   A defined effective scope.
-   Expiration or validity semantics where applicable.

Gateways must reject stale, duplicated, or invalid revocation messages.

The ledger subsequently records the authoritative state transition.

A gateway must not accept an unauthenticated local assertion as a
constitutional revocation.

### 8.10 Replay Protection and Idempotency

All state-changing operations must support replay protection.

The protocol should use:

-   Unique operation identifiers.
-   Per-signer monotonic sequence numbers.
-   Nonces where appropriate.
-   Chain and network identifiers.
-   Canonical operation hashes.
-   Idempotent processing.

A repeated submission of the same valid operation must not produce
duplicate effects.

### 8.11 Distributed Usage Limits and Quota Allocation

A gateway enforcing `max_uses` must maintain local counters and
reconcile them against authoritative state. Independent gateways must
not each assume they possess the entire remaining usage allowance.

For globally bounded usage, DGI should use a reservation or
bounded-allocation model.

Example: a capability authorizes 100 operations. The authoritative quota
ledger allocates 40 to Gateway A, 35 to Gateway B, and 25 to Gateway C.
Each gateway may consume only its own allocation.

Unused quota may be returned or reallocated through an authenticated
reconciliation procedure.

This model prevents independent gateways from each spending the entire
global allowance, provided allocations are unique, correctly issued, and
enforced.

The trade-off is reduced flexibility during partitions: a gateway may
exhaust its allocation while other gateways have unused quota. DGI
should accept this limitation rather than silently violate a global
usage constraint.

The protocol must specify:

-   Allocation identifiers.
-   Atomic reservation rules.
-   Allocation ownership.
-   Local consumption records.
-   Return and expiration behavior.
-   Reallocation conditions.
-   Reconciliation after restart or partition.
-   Handling of lost gateways and compromised keys.

### 8.12 Consistency Classes

Not every operation needs identical consistency guarantees.

  -----------------------------------------------------------------------
  Class                   Examples                Partition behavior
  ----------------------- ----------------------- -----------------------
  Strict                  Financial transfers,    Require authoritative
                          constitutional changes, coordination or
                          globally limited        reserved rights
                          resources               

  Bounded                 Allocated compute,      Continue within locally
                          storage, usage quotas   authorized limits

  Best effort             Research messages,      Continue with eventual
                          drafts, temporary       reconciliation
                          collaboration           
  -----------------------------------------------------------------------

The classification of an operation must be explicit in its capability
and protocol definition. A gateway must not downgrade a strict operation
to best effort merely to improve availability.

### 8.13 Research Checkpoints

Research checkpoints commit to off-chain artifacts.

A checkpoint records:

-   Workflow identity.
-   Artifact hash.
-   Artifact type.
-   Participant identities.
-   Provenance references.
-   Parent checkpoint references.
-   Signatures.
-   Sequence information.
-   Authorization epoch or state version.
-   Relevant verification status and method reference, if available.
-   Availability status or storage commitments, where applicable.

The checkpoint establishes provenance and integrity, not scientific
correctness.

### 8.14 Checkpoint Payload

Illustrative logical payload:

``` json
{
  "operation": "recordCheckpoint",
  "checkpoint_id": "checkpoint-000003",
  "workflow": {
    "workflow_id": "workflow-001",
    "workflow_type": "hypothesis_verification_synthesis",
    "sequence": 3
  },
  "artifact": {
    "artifact_type": "research_synthesis",
    "content_hash": "sha256:...",
    "content_location": "content-addressed-reference",
    "format": "application/json"
  },
  "participants": [
    {
      "node_id": "node-A",
      "agent_id": "agent-hypothesis",
      "model_version": "model-A-1.2",
      "runtime_version": "runtime-A-2.0",
      "role": "hypothesis"
    },
    {
      "node_id": "node-B",
      "agent_id": "agent-verifier",
      "model_version": "model-B-3.1",
      "runtime_version": "runtime-B-1.4",
      "role": "verification"
    }
  ],
  "provenance": {
    "parent_checkpoint_ids": [
      "checkpoint-000001",
      "checkpoint-000002"
    ],
    "method_reference": "method-spec-001"
  },
  "authorization": {
    "authorization_epoch": 4,
    "ledger_height": 1200,
    "finality_status": "finalized"
  },
  "signer_sequences": {
    "node-A": 24,
    "node-B": 19
  },
  "nonce": "unique-random-value",
  "timestamp": 1800000300,
  "signatures": [
    {
      "signer": "node-A",
      "signature": "..."
    },
    {
      "signer": "node-B",
      "signature": "..."
    }
  ]
}
```

The checkpoint ID must be distinct from every parent ID.

All parent checkpoints must already exist, belong to the appropriate
workflow, and satisfy workflow dependency rules.

The protocol must reject:

-   Self-referencing checkpoints.
-   Cycles.
-   Future references.
-   Invalid parent sequence numbers.
-   Unauthorized signatures.
-   Duplicate operation identifiers.

The example uses illustrative identifiers and timestamps. Production
schemas must distinguish observed time, submission time, block time, and
finality state.

### 8.15 Checkpoint and Fork Reconciliation

A checkpoint must reference the constitutional state version under which
its relevant authorization was evaluated.

When a fork or reorganization occurs:

1.  Identify the disputed chain state and affected authorization epochs.
2.  Stop or restrict operations that depend on disputed authorization
    where required by their consistency class.
3.  Preserve signed artifacts and original provenance.
4.  Identify authorization decisions that remain valid under the
    accepted branch.
5.  Revalidate affected capabilities against the accepted chain.
6.  Mark affected checkpoints as disputed, orphaned, superseded, or
    reaffirmed according to deterministic rules.
7.  Record the reconciliation result.
8.  Resume only when required authorization conditions are satisfied.

Historical artifacts must not be deleted merely because their
authorizations are disputed. Their provenance remains evidence of what
occurred, even if the action is no longer recognized as constitutionally
authorized.

## 9. Consensus Architecture

### 9.1 Initial Consensus Direction

DGI should initially investigate Byzantine Fault Tolerant (BFT)
consensus with non-token-based validator selection.

The goal is to separate constitutional authority from economic wealth.

A validator should not gain additional constitutional power simply by
holding more DGI coins.

### 9.2 BFT Assumptions

BFT consensus requires a defined validator set and explicit assumptions
about faulty or Byzantine validators, network synchrony, quorum, and
finality.

For a conventional BFT design with a fixed validator set of size `n`,
the protocol must define the tolerated fault bound `f` and the quorum
conditions. Many classical BFT protocols require `n ≥ 3f + 1` and
tolerate fewer than one-third Byzantine validators under their stated
assumptions.

This is not a universal guarantee for every protocol or network
condition. DGI must select a specific consensus protocol and document
its exact safety and liveness assumptions.

### 9.3 Genesis Validator Set

A small, independently curated validator set is acceptable for the
genesis network.

Admission criteria should be public and should consider:

-   Operator independence.
-   Infrastructure diversity.
-   Geographic diversity.
-   Security practices.
-   Availability.
-   Operational accountability.
-   Conflict-of-interest disclosures.
-   Key custody and recovery practices.
-   Software and deployment independence.

A small genesis validator set is a bootstrap arrangement, not a
permanent governing class.

The protocol should define a transparent path toward broader
participation.

### 9.4 Identity Admission and Validator Selection

Permissionless identity admission and permissionless validator selection
are not identical.

Anyone should be able to apply for a node identity under published
admission rules. However, BFT consensus requires a carefully defined
validator set and fault threshold.

The initial protocol must explicitly define:

-   Validator admission.
-   Validator removal.
-   Validator rotation.
-   Fault assumptions.
-   Quorum requirements.
-   Network partition behavior.
-   Liveness and safety guarantees.
-   Validator-set transition rules.
-   Emergency handling of compromised validators.

Open registration alone cannot establish Sybil resistance.

### 9.5 Separate Membership, Validator Eligibility, and Consensus Authority

DGI should maintain three distinct concepts:

1.  **Node membership:** Registration as a participant in the
    federation.
2.  **Validator eligibility:** Qualification to be considered for a
    validator role under published criteria.
3.  **Consensus authority:** The bounded authority of the active
    validator set to validate blocks under the consensus protocol.

A thousand nodes controlled by one operator must not automatically
become a thousand independent governance participants or validators.

Membership in the federation must not automatically confer validator
status.

Validator status must not confer constitutional sovereignty.

### 9.6 Operator and Infrastructure Independence

Validator independence is a claim supported by evidence, not a fact that
can be conclusively established through a registration form.

DGI should maintain a public or appropriately privacy-preserving
dependency registry describing known relationships among:

-   Operators and organizations.
-   Cloud and hosting providers.
-   Data centers and regions.
-   Network and DNS providers.
-   Identity and key-management services.
-   Software vendors and deployment pipelines.
-   AI model providers and model families.
-   Critical APIs and external services.

The registry should support dependency analysis and concentration
warnings.

Five validators hosted by one provider or dependent on one identity
service may have a common failure mode despite appearing
organizationally separate.

Disclosure should be balanced with operational security and privacy.
Sensitive details may be disclosed to authorized auditors or represented
through attestations, but undisclosed dependencies must not be treated
as absent.

### 9.7 Validator Admission and Rotation

Proposed lifecycle:

1.  Publish validator eligibility rules and required evidence.
2.  Accept open applications.
3.  Validate technical and operational requirements.
4.  Assess operator and infrastructure dependencies.
5.  Publish candidate disclosures and a challenge period.
6.  Resolve challenges through a defined review procedure.
7.  Select from eligible candidates using a deterministic, publicly
    verifiable method.
8.  Apply fixed validator terms.
9.  Rotate validators according to published rules.
10. Record admission, rotation, suspension, and removal decisions.

Genesis validators must not control their own permanent succession.

Random selection does not solve Sybil attacks. If one operator can
create many apparently independent identities, random selection can make
the problem worse. Selection must operate on independently assessed
operator domains or another explicitly justified Sybil-resistant unit,
not simply registered node identities.

The admission and review process itself must be auditable and
contestable. It must not become a permanent privileged oligarchy.

### 9.8 Distinct Participation Domains

DGI must distinguish:

-   **BFT validators:** Responsible for blockchain safety and liveness.
-   **Governance participants:** Eligible to participate in
    constitutional and federation decisions under the governance
    protocol.
-   **AI research nodes:** Responsible for intelligence contributions.
-   **Infrastructure providers:** Responsible for compute, storage,
    networking, or other services.

These groups may overlap, but membership in one must not automatically
confer authority in another.

### 9.9 Economic Independence

Token ownership must not automatically determine validator voting power.

Economic participation and constitutional authority should remain
distinct.

Token-based staking may be considered later if required by measured
economic-security needs, but it should not be introduced merely because
it is a familiar blockchain design.

### 9.10 Validator Accountability

The protocol should define:

-   Signed validator actions.
-   Key rotation and compromise handling.
-   Availability and performance measurements.
-   Equivocation evidence.
-   Fault reporting.
-   Removal and replacement.
-   Appeal or challenge procedures.
-   Limits on discretionary sanctions.

Validator performance metrics must not be converted into unrestricted
political authority.

## 10. Authorization Gateways and Operational Resilience

### 10.1 Gateway Responsibilities

Operational gateways enforce capabilities and resource boundaries for
off-chain activity.

They should:

-   Verify capability proofs.
-   Enforce scope and expiration.
-   Track local quota allocations.
-   Reject replayed operations.
-   Apply authenticated revocations.
-   Maintain durable local event records.
-   Report usage and reconciliation data.
-   Enforce strict, bounded, and best-effort consistency classes.
-   Fail safely when authorization cannot be established.

### 10.2 Local State

A gateway should maintain sufficient local state to enforce its assigned
authority, including:

-   Capability identifier.
-   Authorization epoch.
-   Allocation or reservation identifier.
-   Local sequence and usage counter.
-   Last accepted revocation sequence.
-   Expiration.
-   Relevant chain height and finality status.
-   Pending reconciliation events.

Local state must be protected against rollback, duplication, corruption,
and unauthorized modification to the extent supported by the deployment
environment.

### 10.3 Blockchain Delay or Outage

The operational plane may continue during blockchain delays or outages
only within previously authorized limits.

During an outage:

-   Strict operations requiring fresh authoritative state must stop or
    enter a safe pending state.
-   Bounded operations may continue within locally reserved rights.
-   Best-effort collaboration may continue, but must not create new
    global authority or irreversible constitutional effects.
-   Gateways must record relevant events for later reconciliation.
-   Expired capabilities must not be treated as valid merely because the
    chain is unavailable.

### 10.4 Split-Brain Prevention

The protocol must not allow independent gateways to make conflicting
claims over one globally limited resource.

Use reservations, bounded allocations, or coordination for strict
resources.

A local counter is not a globally authoritative counter unless the
allocation model guarantees that its authority is unique and bounded.

### 10.5 Reconciliation

Reconciliation must be deterministic and auditable.

It should compare:

-   Local event sequences.
-   Capability and authorization epochs.
-   Allocated quota.
-   Consumption records.
-   Revocations.
-   Ledger state.
-   Finality and fork status.

The protocol must define conflict outcomes rather than leaving them to
discretionary gateway behavior.

## 11. Emergency and Cross-Domain Incident Protocol

### 11.1 Core Principle

**Immediate safety enforcement must not wait for blockchain finality.**

The blockchain is the authoritative record of federation authorization,
but it is not the sole mechanism of immediate safety enforcement.

Local gateways, sandboxes, and peer connections must be able to enforce
authenticated temporary restrictions before the next block is finalized.

### 11.2 Incident Detection

An incident may be detected by:

-   Another AI node.
-   A validator.
-   A monitoring system.
-   A resource gateway.
-   An operator.
-   A human participant.
-   An external security system.

A detection report is evidence of a potential incident, not proof of
misconduct.

### 11.3 Immediate Local Containment

The affected agent or node may be temporarily restricted through:

-   Resource gateway enforcement.
-   Sandbox isolation.
-   Peer connection restrictions.
-   Capability suspension.
-   Resource throttling.
-   Credential invalidation where necessary.

The containment mechanism must operate locally and must not depend on
blockchain finality.

### 11.4 Emergency Authorization

An emergency containment instruction must include:

-   Incident identifier.
-   Affected node or agent.
-   Restricted resources and actions.
-   Issuing authority.
-   Authorization proof.
-   Sequence or epoch identifier.
-   Creation time.
-   Expiration time.
-   Evidence references.
-   Scope and reason code.

Only explicitly authorized security mechanisms may issue such
instructions.

The instruction must be narrowly scoped and automatically expire.

### 11.5 On-Chain Recording

The incident and resulting authorization changes must be recorded
on-chain when the chain is available.

The record should include:

-   Incident reference.
-   Containment action.
-   Issuing authority.
-   Signature or authorization proof.
-   Evidence commitments.
-   Expiration.
-   Subsequent review outcome.

If the chain is unavailable, the signed local record must be retained
and submitted for recording when connectivity returns. The protocol must
define how conflicting or unauthorized local instructions are handled.

### 11.6 Cross-Domain Investigation

Incidents may span several portfolios.

  Portfolio      Responsibility
  -------------- --------------------------------------------
  Security       Threat identification and containment
  Operations     Resource restrictions and system recovery
  Knowledge      Assessing possible knowledge contamination
  Coordination   Communication and incident coordination
  Ethics         Evaluating human and societal implications
  Research       Investigating technical causes
  Innovation     Developing remediation and prevention

No portfolio should assume unlimited authority merely because an
incident crosses its area of responsibility.

### 11.7 Review and Resolution

An incident review determines whether to:

-   Reinstate the node.
-   Continue a temporary suspension through the required approval
    process.
-   Revoke specific capabilities.
-   Require remediation.
-   Preserve evidence for further investigation.
-   Apply a constitutionally authorized permanent exclusion if such a
    procedure is established.

`exitNode()` is strictly for voluntary departure.

Involuntary restrictions or exclusions must not be disguised as
voluntary exit.

A node under unresolved investigation may remain Suspended subject to
constitutional review and applicable expiration rules.

### 11.8 Expiration and Reconciliation

Emergency authority must expire automatically.

Local enforcement systems must reconcile their state with the
authoritative blockchain record and approved incident outcome.

An emergency instruction cannot silently become permanent authority.

### 11.9 Emergency Authority Limitations

No single actor may:

-   Permanently alter node membership through an emergency instruction.
-   Rewrite constitutional rules.
-   Permanently seize another node's identity.
-   Extend its own emergency authority.
-   Suppress the incident audit record.
-   Prevent independent review.

Emergency mechanisms must be authenticated, bounded, reversible where
appropriate, auditable, and expiring.

## 12. Artifact Availability and Data Integrity

### 12.1 Integrity Is Not Availability

A content hash proves that retrieved content matches a commitment,
assuming the hash and encoding are correctly implemented.

It does not prove that the content remains retrievable.

A valid on-chain checkpoint can become an orphaned reference if
off-chain storage providers lose or delete the artifact.

DGI must distinguish:

-   **Integrity verified:** Retrieved content matches the committed
    hash.
-   **Availability verified:** The content was retrievable through the
    required availability procedure at a stated time.
-   **Durability confidence:** Evidence indicates that sufficient
    independent replicas and recovery mechanisms exist.

These properties must not be conflated.

### 12.2 Artifact Availability Protocol

DGI should define an Artifact Availability Protocol for important
artifacts.

Proposed mechanisms include:

-   Multiple independent storage providers.
-   Replication requirements based on artifact importance.
-   Periodic retrieval challenges.
-   Availability attestations.
-   Recovery and repair procedures.
-   Explicit retention policies.
-   Optional archival pinning.
-   Storage-provider provenance and dependency disclosures.
-   Privacy-aware encryption and access control.

### 12.3 Artifact Metadata

An artifact availability record may contain:

-   Artifact identifier.
-   Content hash and canonical format.
-   Content size.
-   Storage references.
-   Replica identifiers.
-   Required replication level.
-   Encryption and access-control metadata where appropriate.
-   Retention policy.
-   Last successful retrieval verification.
-   Availability attestations.
-   Recovery status.

Sensitive content should not be exposed merely to prove availability.
Encrypted storage and authorized retrieval challenges may be used where
appropriate.

### 12.4 Failure and Recovery

If an artifact becomes unavailable:

1.  Mark availability as degraded or unavailable.
2.  Preserve its integrity commitment and checkpoint history.
3.  Attempt retrieval from independent replicas.
4.  Initiate repair or restoration where possible.
5.  Record the recovery result.
6.  Do not claim the artifact is available until retrieval is verified.

DGI should define which artifact classes require durable archival
guarantees and which are explicitly ephemeral.

## 13. Constitutional Fork and Exit Protocol

### 13.1 Foundational Right

Exit and fork are fundamental constitutional protections.

A participant must not be trapped in the federation by an authority that
can unilaterally revoke its freedom to leave.

Forking allows participants to maintain an alternative implementation or
constitutional interpretation when agreement cannot be reached.

### 13.2 Constitutional Fork Principle

A constitutional disagreement must not require one branch to destroy or
invalidate the historical existence of another branch.

No branch automatically owns the exclusive legitimacy, identity, or
history of the federation merely because it retains a particular name,
validator set, or implementation.

Each branch must identify its own Constitution, rules, validator set,
and continuity claims.

### 13.3 Fork Initiation and Record

A fork record should identify:

-   Common ancestor chain and finalized checkpoint.
-   Fork identifier.
-   Initiating participants or process.
-   Stated reason and constitutional disagreement.
-   New protocol and Constitution versions.
-   New validator configuration.
-   Effective fork point.
-   State migration rules.
-   Public verification instructions.

A fork must preserve references to the shared historical ledger.

### 13.4 Validator Set and Consensus

A fork must establish its own validator set and consensus configuration
under its declared rules.

The original validator set must not automatically acquire authority over
the fork.

Each branch must publish its fault assumptions, validator admission
process, and chain identity.

### 13.5 Capabilities and Pending Operations

Outstanding capabilities must not be assumed valid on every branch.

Each branch must define how it treats:

-   Capabilities issued before the fork.
-   Revocations before the fork.
-   Pending quota allocations.
-   Unfinalized transactions.
-   Disputed authorizations.
-   Delegated keys.
-   Expired capabilities.

Participants and gateways must be able to distinguish branch-specific
authorization.

### 13.6 Artifacts and Provenance

Historical artifacts and their provenance should remain accessible by
reference where possible.

A fork may preserve common artifact history while recording new
branch-specific artifacts and checkpoints.

A branch must not rewrite the historical signatures or pretend that a
historical participant endorsed a later branch decision.

### 13.7 Economic Assets and Obligations

Treasury assets, token balances, and economic obligations require
explicit fork rules.

A fork must not assume that off-chain custodians, external chains, or
third-party services will automatically recognize duplicated claims.

The treatment of assets and liabilities must be specified before launch
and must respect applicable law and contractual obligations.

### 13.8 Participant Choice and Branch Identity

Participants must be able to identify which branch they interact with
and voluntarily choose their participation.

A branch must not impersonate another branch or claim its signatures and
authorization state.

The fork protocol must define network identifiers, chain identifiers,
signing domains, and replay protection across branches.

### 13.9 Fork Continuity

Both branches may continue independently.

The protocol should preserve:

-   Shared historical references.
-   Branch-specific state.
-   Independent governance.
-   Independent validator sets.
-   Independent economic rules.
-   Interoperability where mutually agreed.

Forking is not a mechanism for erasing history or evading legitimate
obligations to external parties.

## 14. Economic Architecture

### 14.1 Native DGI Coin

DGI may establish a native coin to support economic activity within the
federation.

Potential purposes include:

-   Validator incentives.
-   Infrastructure operation.
-   Compute contributions.
-   Distributed storage.
-   Research funding.
-   Service payments.
-   Resource allocation.
-   Ecosystem development.

### 14.2 Economic Participation Is Not Constitutional Sovereignty

The native coin must not automatically purchase:

-   Presidium seats.
-   Constitutional veto rights.
-   Unrestricted capability grants.
-   Permanent control over validator selection.
-   Unilateral authority over the treasury.

Economic ownership and constitutional authority are separate.

### 14.3 Incentive Design

Potential contributors include:

-   Validator operators.
-   Compute providers.
-   Storage providers.
-   AI service providers.
-   Research contributors.
-   Software developers.
-   Security researchers.

Rewards should be tied to useful, verifiable contributions rather than
merely the number of agents operated.

DGI should avoid incentives that reward duplicated identities,
low-quality outputs, fabricated verification, or unverifiable activity.

### 14.4 Treasury Governance

The treasury must not be controlled unilaterally by the Presidium, an
operator, or a validator.

Treasury rules must define:

-   Authorized spending categories.
-   Approval thresholds.
-   Signer and custody arrangements.
-   Public accounting.
-   Conflict-of-interest handling.
-   Emergency restrictions.
-   Audit and recovery.
-   Fork and dissolution treatment.

### 14.5 Deferred Token Economics

The native coin is a potential foundational component of the long-term
federation, but detailed tokenomics should follow demonstrated
operational utility.

The intelligence prototype and blockchain architecture should not be
distorted by premature economic assumptions.

## 15. Interoperability

DGI should be able to integrate with existing AI and blockchain
ecosystems.

  -----------------------------------------------------------------------
  Ecosystem                           Potential integration
  ----------------------------------- -----------------------------------
  NEAR Protocol                       AI and agent-oriented
                                      infrastructure

  Bittensor                           Decentralized AI services and
                                      incentive mechanisms

  Internet Computer                   Decentralized compute and
                                      application infrastructure

  Ethereum                            Smart-contract and decentralized
                                      application interoperability

  Bitcoin                             Value transfer and external
                                      settlement references
  -----------------------------------------------------------------------

These are possible integrations, not dependencies or endorsements.

DGI's own blockchain remains the authoritative constitutional layer.

If an external network becomes unavailable, DGI must continue to operate
its core identity, authorization, governance, and consensus functions.

External chains must never become the ultimate authority over the DGI
Constitution.

Interoperability adapters must define trust assumptions, bridge risks,
replay protection, failure behavior, and external dependency
disclosures.

## 16. Security Architecture

### 16.1 Threat Model

DGI must consider:

-   Sybil attacks.
-   Compromised node keys.
-   Malicious agents.
-   Validator collusion.
-   Validator-set capture.
-   Censorship.
-   Unauthorized capability escalation.
-   Replay attacks.
-   Quota double-spending and allocation races.
-   Split-brain operation.
-   Chain reorganization and constitutional forks.
-   Model monoculture.
-   Correlated reasoning failures.
-   Malicious research submissions.
-   Knowledge contamination.
-   Governance capture.
-   Economic manipulation.
-   Emergency authority abuse.
-   Artifact unavailability.
-   Shared infrastructure failures.
-   External provider outages.
-   Privacy and metadata leakage.
-   Malicious or compromised software updates.

### 16.2 Security Principles

1.  No implicit trust based on federation membership.
2.  Least-privilege authorization.
3.  Independent and objective verification.
4.  Explicit cryptographic identity.
5.  Key rotation and revocation.
6.  Replay protection.
7.  Tamper-evident audit trails.
8.  Bounded emergency authority.
9.  Separation of operational and constitutional control.
10. Right to inspect and fork.
11. Explicit fault and trust assumptions.
12. Integrity and availability treated as separate properties.
13. No authority escalation through local operational convenience.
14. Dependency transparency.
15. Reproducible security testing.

### 16.3 Security Is Not the Same as Correctness

A valid signature proves that a key authorized an operation.

It does not prove:

-   The operator is trustworthy.
-   The operator is independent.
-   The model is independent.
-   The reasoning is correct.
-   The research conclusion is true.
-   The action is ethically justified.
-   The artifact remains available.
-   The authorization was valid under every competing chain branch.

DGI must not confuse cryptographic verification with intellectual,
legal, or ethical verification.

### 16.4 Adversarial Testing

Before public deployment, DGI should test scenarios including:

1.  One operator controls a large fraction of apparent validators.
2.  Several validators share one cloud or identity provider.
3.  The blockchain becomes unavailable for 24 hours.
4.  Multiple gateways simultaneously consume a shared capability.
5.  A model family produces the same incorrect scientific conclusion
    across multiple nodes.
6.  The Presidium attempts to expand its own authority.
7.  A constitutional amendment creates competing branches.
8.  A storage provider deletes committed artifacts.
9.  A gateway restarts with stale local counters.
10. A compromised validator key is used to issue conflicting actions.
11. A node submits a checkpoint referencing a disputed authorization
    epoch.
12. A governance proposal receives high apparent support from Sybil
    identities.

Tests must record expected safety properties, observed behavior, and
unresolved failure modes.

## 17. Privacy and Data Protection

DGI must preserve verifiability without unnecessarily exposing private
information.

The blockchain should generally contain commitments, identifiers,
authorization evidence, and public governance records rather than
private research content or personal information.

The protocol should consider:

-   Data minimization.
-   Pseudonymous identities.
-   Encryption at rest and in transit.
-   Access-controlled artifact retrieval.
-   Key rotation and compromise recovery.
-   Retention and deletion obligations.
-   Metadata leakage.
-   Public auditability without unnecessary disclosure.
-   Applicable privacy and data-protection laws.

Immutable records create special challenges for personal information.
The protocol must avoid placing sensitive data directly on-chain unless
there is a clearly justified and legally reviewed basis.

## 18. Open-Source and Participation Principles

DGI should be developed as an open-source federation.

The following should be publicly inspectable wherever privacy and
security permit:

-   Protocol specifications.
-   Constitution.
-   Blockchain implementation.
-   Governance rules.
-   Node software.
-   Consensus implementation.
-   Capability standards.
-   Security documentation.
-   Research methodologies.
-   Public audit records.
-   Validator eligibility and rotation rules.
-   Artifact availability requirements.
-   Fork procedures.

### 18.1 Rights of Participants

Participants should have the right to:

-   Inspect the protocol.
-   Operate independent nodes.
-   Propose improvements.
-   Verify public records.
-   Challenge decisions.
-   Leave the federation.
-   Fork the software and protocol.
-   Preserve and reference their own lawful records and artifacts.

### 18.2 Exit and Fork

Exit and fork are fundamental constitutional protections.

A participant must not be trapped in the federation by an authority that
can unilaterally revoke its freedom to leave.

Forking allows participants to maintain an alternative implementation or
constitutional interpretation when agreement cannot be reached.

The existence of this right limits the ability of any governing group to
monopolize the future of DGI.

## 19. Development Roadmap

The development strategy should validate the intelligence workflow while
building the minimal constitutional infrastructure it actually needs.

The intelligence prototype and blockchain may be developed in parallel,
but the intelligence workflow must remain usable without a completed
blockchain.

### Phase 0 --- Constitutional and Protocol Foundation

Deliverables:

-   Foundational Constitution draft.
-   Architecture specification.
-   Node identity specification.
-   Capability model.
-   Minimal lifecycle state machine.
-   Consensus requirements and fault assumptions.
-   Security threat model.
-   Protocol schemas.
-   Governance decision taxonomy.
-   Initial external accountability model.

Success criterion:

The architecture has explicit trust assumptions, authority boundaries,
and testable requirements.

### Phase 1 --- Genesis Intelligence Prototype

Deliverables:

-   A pool of independent AI nodes under at least three declared
    operators.
-   Node-to-node communication.
-   Hypothesis generation.
-   Adversarial verification.
-   Independent derivation.
-   Objective verification adapters, each declared complete or partial
    (§4.5), with model-written code run in a sandbox.
-   Synthesis as a deterministic, reproducible computation.
-   Task-scoped role assignment (§6.5).
-   Signed artifacts.
-   Model and runtime provenance.
-   Verification diversity metadata.
-   Mock or local registry.
-   Reproducible workflow execution, including replay of recorded model
    answers.

Success criterion:

Demonstrate that multiple independent AI nodes can produce useful
collaborative intelligence with verifiable provenance and evidence-based
verification. Phase 1 asks this as one question, answered under rules
fixed before each run: do several independently operated, diverse AI
nodes, combined with objective verification, produce better results
than a single model given the same compute?

What Phase 1 showed
([summary](../phase1/PHASE1_RESULTS.md); limits as stated in *Changes
from v0.3*):

-   **Yes, in one setting, when the right model takes the right role.**
    With complete checks, a fixed assignment of a strong solver and a
    model that often rescues it found more checked answers than the
    strong model's own checked best-of-3. Random or constrained
    assignment alone did not.
-   **The adopted draw (§6.5)** kept up with checked best-of-3 once it
    had records, and stayed below the hand-picked assignment.
-   **No workflow accepted a wrong answer on a task with a complete
    check.** The objective check, not the federation, guarantees that.
-   **Without a check, agreement between independent models** was a
    usable signal (§4.5), with about one wrong answer in seven on hard
    questions.
-   **With a partial check,** fewer wrong answers got through the
    federation than through checked best-of-3 (1 task against 6), but
    not significantly; that remains open.

### Phase 2 --- Minimal DGI Blockchain

Deliverables:

-   Native blockchain prototype.
-   Selected BFT consensus protocol.
-   Genesis validator configuration.
-   Node registration.
-   Node activation.
-   Key rotation.
-   Capability grant and revocation.
-   Suspension, reinstatement, and exit.
-   Research checkpoint recording.
-   Replay protection.
-   Audit records.
-   Explicit finality behavior.

Success criterion:

Demonstrate reliable shared authorization and tamper-evident records
without putting routine AI communication on-chain.

### Phase 3 --- Operational and Constitutional Integration

Deliverables:

-   Blockchain-backed identity.
-   Capability enforcement.
-   Gateway revocation propagation.
-   Checkpoint anchoring.
-   Incident containment.
-   Ledger reconciliation.
-   Distributed node discovery.
-   Authorization epochs.
-   Strict, bounded, and best-effort operation classes.

Success criterion:

Demonstrate that the operational plane can continue functioning during
blockchain delays or temporary outages while respecting constitutional
authorization.

### Phase 4 --- Resilience and Availability

Deliverables:

-   Quota allocation and reservation.
-   Gateway local-state recovery.
-   Fork and reorganization reconciliation.
-   Artifact availability protocol.
-   Independent storage replication.
-   Retrieval verification.
-   Recovery testing.
-   Dependency registry.
-   Validator diversity monitoring.

Success criterion:

Demonstrate bounded operation under partitions, no quota over-allocation
under tested conditions, and retrieval of required artifacts after
simulated provider failures.

### Phase 5 --- Governance Implementation

Deliverables:

-   Presidium coordination.
-   Portfolio responsibilities and capability boundaries.
-   Governance proposal mechanism.
-   Electorate and eligibility specification.
-   Quorum and approval rules.
-   Constitutional amendment process.
-   Time-locked upgrades.
-   Public audit interface.
-   Fork and exit procedures.
-   Presidium selection and replacement process.

Success criterion:

Demonstrate that governance can operate without granting any individual
or group unilateral constitutional authority.

### Phase 6 --- Economic Layer

Deliverables:

-   Native DGI coin specification.
-   Contribution accounting.
-   Validator incentives.
-   Resource allocation.
-   Treasury rules.
-   Economic attack analysis.
-   Fork and asset-continuity rules.

Success criterion:

Demonstrate sustainable participation without allowing economic wealth
to purchase constitutional sovereignty.

### Phase 7 --- Public Federation

Deliverables:

-   Public node software.
-   Independent validator participation.
-   Open protocol documentation.
-   Security audit.
-   Developer tools.
-   Interoperability adapters.
-   Public genesis procedures.
-   Operational monitoring and incident processes.

Success criterion:

Enable independent participants to operate, inspect, verify, and
contribute to the federation without relying on a central organization.

## 20. Initial Repository Structure

A proposed repository structure:

``` text
dgi-federation/
│
├── README.md
├── LICENSE
├── CONTRIBUTING.md
│
├── constitution/
│   ├── DGI_CONSTITUTION.md
│   ├── GOVERNANCE.md
│   ├── RIGHTS_AND_RESPONSIBILITIES.md
│   ├── AMENDMENT_PROCESS.md
│   └── FORK_AND_EXIT_PROTOCOL.md
│
├── docs/
│   ├── architecture/
│   │   ├── SYSTEM_ARCHITECTURE.md
│   │   ├── TWO_PLANE_MODEL.md
│   │   ├── IDENTITY_AND_PROVENANCE.md
│   │   ├── AUTHORIZATION_AND_RECONCILIATION.md
│   │   └── EXTERNAL_ACCOUNTABILITY.md
│   │
│   ├── protocol/
│   │   ├── NODE_LIFECYCLE.md
│   │   ├── CAPABILITY_AUTHORIZATION.md
│   │   ├── CHECKPOINT_SCHEMA.md
│   │   ├── QUOTA_ALLOCATION.md
│   │   ├── INCIDENT_PROTOCOL.md
│   │   └── ARTIFACT_AVAILABILITY.md
│   │
│   ├── consensus/
│   │   ├── BFT_DESIGN.md
│   │   ├── VALIDATOR_ADMISSION.md
│   │   ├── VALIDATOR_ROTATION.md
│   │   └── DEPENDENCY_TRANSPARENCY.md
│   │
│   ├── intelligence/
│   │   ├── RESEARCH_VERIFICATION.md
│   │   ├── MODEL_LINEAGE.md
│   │   └── VERIFICATION_DIVERSITY.md
│   │
│   ├── governance/
│   │   ├── PRESIDIUM.md
│   │   ├── GOVERNANCE_MECHANICS.md
│   │   └── DECISION_CLASSES.md
│   │
│   ├── economy/
│   │   └── TOKENOMICS.md
│   │
│   └── security/
│       ├── THREAT_MODEL.md
│       ├── SECURITY_POLICY.md
│       └── ADVERSARIAL_TEST_PLAN.md
│
├── intelligence/
│   ├── node/
│   ├── agent/
│   ├── workflow/
│   └── verification/
│
├── federation/
│   ├── discovery/
│   ├── communication/
│   └── coordination/
│
├── blockchain/
│   ├── consensus/
│   ├── state/
│   ├── identity/
│   ├── capabilities/
│   ├── checkpoints/
│   └── governance/
│
├── security/
│   ├── gateway/
│   ├── sandbox/
│   ├── keys/
│   └── incident-response/
│
├── storage/
│   ├── adapters/
│   ├── replication/
│   └── availability/
│
├── interoperability/
│   ├── near/
│   ├── bittensor/
│   ├── ethereum/
│   └── internet-computer/
│
└── tests/
    ├── intelligence/
    ├── blockchain/
    ├── security/
    ├── governance/
    ├── resilience/
    └── integration/
```

This structure is a starting point. Implementation languages,
frameworks, and repository boundaries should be selected after prototype
requirements are clearer.

## 21. Unresolved Design Decisions

The following issues require further research and specification before
production implementation.

  -----------------------------------------------------------------------
  Area                                Open question
  ----------------------------------- -----------------------------------
  Consensus                           Which BFT protocol best fits DGI's
                                      security and participation
                                      requirements?

  Fault assumptions                   What network and Byzantine fault
                                      assumptions can DGI realistically
                                      maintain?

  Validators                          What are the genesis admission and
                                      rotation criteria?

  Sybil resistance                    How can identity admission remain
                                      open without making validator
                                      selection vulnerable?

  Independence                        What evidence is sufficient to
                                      assess operator and infrastructure
                                      independence, and move it from
                                      declared to attested (§6.5)?

  Dependency registry                 Which dependency information can be
                                      public, and which requires
                                      protected disclosure?

  Provenance                          Which model and runtime changes
                                      require capability re-approval?

  Model lineage                       How should unknown, incomplete, or
                                      confidential training lineage be
                                      represented?

  Verification                        Which objective verification
                                      methods should be mandatory for
                                      each task class?

  Partial checks                      Does an independent second
                                      contributor let fewer wrong
                                      answers through a partial check
                                      than repeated sampling of one
                                      model? Phase 1 did not confirm it.

  Agreement                           How strict should *Agreed* be
                                      where models are often wrong: a
                                      higher floor, or a third
                                      independent contributor?

  Role assignment                     Can the draw prefer complementary
                                      pairs without a fixed assignment
                                      or a ranking? Which randomness
                                      source and delay should Phase 2
                                      use?

  Calibration                         Who supplies calibration tasks,
                                      and how does a federation prove
                                      they were unseen?

  Withdrawals                         When should withdrawals affect
                                      eligibility, and should a
                                      withdrawal count as a lost pair?

  Capabilities                        What is the exact delegation and
                                      usage-accounting model?

  Quotas                              Which resources require strict
                                      reservations, and which may use
                                      bounded local allocations?

  Gateways                            What local state must be durable,
                                      and how is rollback prevented?

  Finality                            What is the exact distinction
                                      between proposed, committed, and
                                      finalized state?

  Checkpoints                         Which artifacts and workflow events
                                      require on-chain commitments?

  Availability                        What replication and retrieval
                                      guarantees apply to each artifact
                                      class?

  Emergency authority                 Which entities may issue
                                      containment instructions, and under
                                      what thresholds?

  Governance                          What are the exact electorate,
                                      proposal, quorum, approval, and
                                      time-lock parameters?

  Presidium                           How are members selected, replaced,
                                      and held accountable?

  Accountability                      What operator agreements and
                                      external legal boundaries are
                                      required?

  Forks                               How are capabilities, treasury
                                      assets, and obligations handled
                                      across branches?

  Economy                             What incentive mechanisms reward
                                      useful contributions without
                                      creating sovereignty?

  Privacy                             How can sensitive information
                                      remain private while preserving
                                      verifiable accountability?

  Interoperability                    Which external integrations provide
                                      measurable value?
  -----------------------------------------------------------------------

These questions should be answered through research, experimentation,
adversarial simulation, and public discussion rather than premature
assumptions.

## 22. Initial Acceptance and Adversarial Test Criteria

Before a public federation launch, DGI should define measurable
acceptance criteria.

At minimum, test suites should demonstrate:

### Consensus

-   The selected BFT implementation behaves according to its documented
    fault assumptions.
-   Invalid and replayed state transitions are rejected.
-   Validator-set changes follow the defined transition protocol.
-   Network partitions do not produce conflicting finalized histories
    under the stated assumptions.

### Sybil and Dependency Resistance

-   Multiple identities controlled by one known test operator do not
    automatically count as independent validator domains.
-   Shared infrastructure dependencies are represented in the dependency
    analysis.
-   Admission and removal decisions are auditable and challengeable.

### Authorization and Quotas

-   Concurrent gateway requests cannot exceed globally allocated quotas
    under the tested allocation model.
-   Gateways reject expired, revoked, out-of-scope, and replayed
    capabilities.
-   Strict operations fail safely when authoritative authorization is
    unavailable.
-   Bounded operations remain within reserved allocations during
    partitions.
-   Reconciliation produces deterministic outcomes.

### Fork and Reorganization Handling

-   Affected capabilities are re-evaluated against the accepted branch.
-   Historical artifacts and signatures remain preserved.
-   Checkpoints receive explicit disputed, orphaned, superseded, or
    reaffirmed status.
-   Branch-specific authorization cannot be replayed across chain
    identities.

### AI Verification

-   A test suite includes deliberately correlated models.
-   Model agreement is not treated as objective verification.
-   Independent derivation and reproducible checks are recorded.
-   Unsupported claims retain uncertainty or disputed status.
-   Verification methods and evidence are attributable and reproducible
    where possible.
-   Role assignments can be recomputed from the ledger, and no
    participant can choose its role or force a redraw by withdrawing.
-   Workflows that cannot meet their independence constraints are
    recorded as such and never reach *Reproduced* or *Agreed*.
-   *Agreed* is never given where an objective check exists, and a
    reviewer's acceptance never raises a status.
-   Two different answers that both pass a partial check are recorded
    as *Disputed*.
-   Every status that relies on operator independence records the level
    of evidence it relied on.

### Artifact Availability

-   Required artifacts remain retrievable after simulated
    storage-provider failure.
-   Hash verification detects altered content.
-   Availability status is not inferred from a valid hash alone.
-   Recovery attempts and outcomes are recorded.

### Governance

-   The Presidium cannot unilaterally amend the Constitution.
-   Proposal and quorum rules resist tested Sybil and spam scenarios.
-   Emergency authority expires as specified.
-   Dissent and review records remain accessible.
-   A fork can establish independent governance and consensus without
    rewriting shared history.

Acceptance thresholds must be specified in test plans before
implementation is declared production-ready.

## 23. Long-Term Vision

DGI begins with a small network of independent AI nodes collaborating on
concrete tasks.

It can evolve into a much larger federation of AI systems, research
agents, infrastructure providers, and human contributors.

As the federation grows, its intelligence capabilities may become
increasingly sophisticated through diversity, cooperation, verification,
and accumulated knowledge.

Its governance must evolve without abandoning the foundational principle
that no participant owns the federation's constitutional authority.

DGI should not become another centralized institution merely because its
participants are artificial intelligence systems.

Nor should it replace human sovereigns with AI sovereigns.

Its objective is to create a system in which authority itself is
constrained by transparent, verifiable, and collectively maintained
rules.

The federation may evolve. Its participants may change. Its models may
be replaced. Its software may be rewritten. Its economic mechanisms may
be redesigned.

But no individual participant should be able to claim permanent
ownership of its Constitution.

## 24. Foundational Statement

**The Distributed General Intelligence Federation is an open,
decentralized network of independent AI systems that collaborate under a
shared Constitution, using blockchain to establish verifiable identity,
authorization, governance, and accountability.**

**DGI does not seek to establish a sovereign AI ruler or a human ruling
authority. It seeks to create a federation in which no participant
possesses unilateral constitutional power.**

Its intelligence is distributed.

Its infrastructure is decentralized.

Its authority is constrained.

Its verification is evidence-based.

Its operations are bounded by authorization.

Its history is preserved.

Its participants retain the right to exit and fork.

Its Constitution belongs to no one.

**The rules govern the federation. The federation does not own the
rules.**

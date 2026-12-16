# Phase 1 Design: Three-Node Intelligence Prototype

**Status:** Implemented as a reference prototype (`src/dgi/`)
**Spec:** [DGI Architecture & System Design Specification v0.3](../architecture/DGI_Architecture_System_Design_Specification_v0.3.md), §19 Phase 1. [Spec v0.4](../architecture/DGI_Architecture_System_Design_Specification_v0.4.md), approved 2026-12-14, writes this design's decisions into the spec; section numbers are unchanged.

## 1. Purpose

Phase 1 tests the riskiest assumption in the spec before any blockchain, governance or token work starts:

> Do several independently operated, diverse AI nodes, combined with objective verification, produce better results than a single model given the same compute?

Everything in this phase serves that question. The constitutional plane is reduced to a local, hash-chained registry (the spec allows a "mock or local registry" here), so the ledger interface exists and is exercised, but no consensus is built.

## 2. Success criterion, made measurable

The spec's Phase 1 criterion ("useful collaborative intelligence with verifiable provenance") is turned into an evaluation with four arms that use the same task set:

| Arm | What it is | Model calls per task |
|---|---|---|
| `single` | Node A's model, one answer, always accepted | 1 |
| `self_consistency_3` | Node A's model, three samples, majority vote | 3 |
| `verified_best_of_3` | Node A's model, first of up to three samples that passes the objective check, else abstain | ≤ 3 |
| `federation` | The workflow below (three contributions) | 3 |

The call counts above are what each arm would cost if run on its own, which is the fair basis for comparing them. The evaluation does not run the baseline arms separately: they share node A's three samples, so every arm is judged on the same model outputs (needed for the paired comparison) and each task costs 6 calls rather than 10–12. The report lists both the per-arm counts and the calls actually made per node, failed calls included.

Metrics: accuracy, **precision** (correct ÷ accepted), coverage, **wrong-but-accepted** count, and model calls, overall and by task difficulty and category. The federation is also compared task by task with `verified_best_of_3` and `single`: only tasks where exactly one arm is correct carry information, and an exact two-sided sign test says whether the split could be chance.

Evaluations are resumable. Each finished task is appended to `progress.jsonl` in the output directory, together with a fingerprint of the federation config; a later run with the same config skips finished tasks, and one with a different config is refused, so results from different setups are never mixed.

How to read the result:

- `federation` vs `single` mixes two effects: verification and diversity.
- `federation` vs `verified_best_of_3` isolates **model diversity**. If the federation does not beat this arm, diversity added nothing on that task set, whatever the absolute numbers say.
- **Error correlation** (phi coefficient between the hypothesis node's and the derivation node's raw errors), compared with same-model sample-to-sample correlation, measures how independent the nodes actually are (spec §4.3).
- **Rescue rate**: on the tasks the hypothesis node got wrong, how often the derivation node (a different model) was right, set beside the same figure for a second sample of the same model, and beside how often the federation's accepted answer was right. Phi alone misleads when one node is much weaker than the other: it can be low because the weak node is wrong almost everywhere, not because it catches the strong node's errors. Each report row stores every node's own answer (`node_answers`), so this can be checked task by task.

Mock providers make the pipeline and the metrics testable offline. **Mock numbers say nothing about real models.** The real experiment is `configs/live.example.toml` on a larger task set.

## 3. Workflow

Roles are task-scoped and assigned by the protocol ([ADR 0001](../decisions/0001-task-scoped-role-assignment.md), accepted). No node holds a permanent role, and no node coordinates.

```
registerWorkflow  (requester signs; height h; the eligible pool is frozen at h)
beaconRound       (seed = first beacon round at height >= h + k; Phase 1 stand-in)
roleAssignment    (deterministic draw; the registry recomputes it; issues one grant per role)

cp1 hypothesis  (assigned) ──┬──> cp3 adversarial review (assigned) ──┐
                             │                                        ├──> recordSynthesis
cp2 derivation  (assigned) ──┴────────────────────────────────────────┘    (anyone may submit)
```

1. **Registration and draw.** A requester registers the workflow: task, kind of task and requirements. Its id is fixed before any randomness exists. The roles are then drawn (§3.1), and each selected node receives a capability grant for its role in this workflow only.
2. **Hypothesis.** The requester relays a signed request to the hypothesis contributor, which checks in the ledger that it holds the grant, answers, signs the artifact and signs a checkpoint that cites the grant.
3. **Independent derivation.** Another assigned contributor solves the task without seeing the hypothesis. Its checkpoint has no parent, so the provenance graph shows the independence.
4. **Adversarial review.** The assigned reviewer checks the hypothesis artifact's signature and integrity, then reviews it. The verdict is recorded as an opinion, not as evidence.
5. **Objective verification and synthesis.** A deterministic computation, `compute_synthesis`, runs the task's verifier on both answers and applies the status rules. Its result is submitted as a `recordSynthesis` ledger operation that cites the three checkpoints and names the checker environment (DGI source hash, dependency versions, verification policy). The operation names no submitter, so identical computations by different members are one operation and are recorded once. Anyone can recompute it from the ledger and the artifacts (`reproduce_synthesis`). A different result under the same environment is a fault to investigate; under a different environment it is an environment difference, recorded as a second synthesis.

The requester only registers the workflow and relays messages. It decides nothing: the draw, the grants and the synthesis are computed from the ledger.

Each artifact is signed only by the node that produced it. A signature means "this node produced this under this provenance". It never means "this is correct" (spec §8.13).

### 3.1 Role assignment (ADR 0001)

- **The draw** (`selection.py`): rendezvous hashing over **operators**, then over the chosen operator's nodes, `H(seed | workflow_id | role | id)`, in the fixed order hypothesis, derivation, review. The assignment is the first in rank order that meets every constraint. An operator running ten nodes gets one ticket, not ten.
- **Constraints** (never relaxed silently): every assigned node declares the kind of task (`capabilities`); three distinct nodes; the derivation and review contributors' operators differ from the hypothesis contributor's. `independence = "strict"` adds: all three operators distinct and the derivation contributor established as independent (`diversity.independence`). Under default independence the draw *prefers* an independent derivation contributor and, if the pool has none, records that the outcome can be at most `supported`.
- **Insufficient participants:** if the frozen pool cannot meet the constraints, the `roleAssignment` records `insufficient` and the unmet constraints. The workflow's policy then applies: `cancel` (status `insufficient_participants`), `wait` (status `pending`; Phase 1 does not retry automatically) or `run_weaker` (runs, labelled `assigned_weaker`, the broken constraints listed in the synthesis record, and never `reproduced`).
- **Grants:** each assignment issues a `grantCapability` record per role (`issuer = protocol:role-selection:v1`, `authorization_proof` = the hash of the assignment, scoped to the workflow, single use, non-delegable). A checkpoint of a registered workflow is accepted only with an unused, unrevoked grant whose subject and action match its participant and role.
- **Withdrawal and replacement:** a node's operator can withdraw it, and the requester can record it as unavailable (a claim Phase 1 cannot verify). The replacement is the next operator in the same ranking that meets the constraints: no new draw, no new seed. The withdrawn operator cannot be drawn again in that workflow, its grant is revoked, and the withdrawal counts in its public record. Under F, a withdrawal its own operator signs from a solving role counts as a lost pair in the node's paired record; an unavailability claim does not ([ADR 0001 §15](../decisions/0001-task-scoped-role-assignment.md#15-amendment-2-withdrawals-in-the-paired-record)).
- **Hidden calibration sets:** a supplier records a commitment to a set of tasks before any of them runs (`commitCalibration`), the tasks run as ordinary workflows, and the supplier reveals them only after all have finished (`revealCalibration`). The registry checks the order and labels those workflows ([ADR 0001 §17](../decisions/0001-task-scoped-role-assignment.md#17-amendment-4-hidden-calibration-sets-committed-before-they-run)). A set can also seal its reference answers: after the reveal, `scoreCalibration` scores the nodes' signed answers on tasks without a check against them ([§18](../decisions/0001-task-scoped-role-assignment.md#18-amendment-5-sealed-answers-for-tasks-without-a-check)).
- **Performance records** (`records.py`): counted by the registry from synthesis records, per node, role and kind of task. They are records, not scores. A review is *calibrated* when the hypothesis got a definitive objective result (it failed a check, or passed a complete one). Mode `eligible` excludes a reviewer whose missed-error rate or false-rejection rate, each over at least `reviewer_min_reviews` calibrated cases, exceeds its published threshold. Rates are judged separately because one error rate over all reviews flatters a reviewer that accepts everything when most hypotheses are right.
- **Modes:** `fixed` (configuration A: the config's `role` fields, the pre-ADR setup), `random` (B: structural constraints only), `constrained` (C), `eligible` (D), `eligible_contributors` (E, ADR 0001 §14, not adopted) and `paired_contributors` (F, ADR 0001 §14.7), which is the default since ADR 0001 §14.8 for any config without a `mode`. A three-node config with one hypothesis, one review and one synthesis/derivation node and no `[selection]` table stays `fixed`, so existing configs and their numbers are unchanged; the correlated config is now labelled `assigned_weaker`, because its hypothesis and derivation nodes share an operator.
- **Phase 1 stand-ins, stated in every report:** the seed comes from `local-standin-beacon`: round *r* is `H(beacon_seed | r)`. Like a real beacon, it does not depend on the ledger's contents. Unlike one, anyone who knows the beacon seed can compute every future round, so it is **not manipulation-resistant**. Operator independence is **declared** only: in a local pool one person runs every "operator".

## 4. Status rules (spec §4.7)

| Hypothesis check | Derivation check | Status | Accepted answer |
|---|---|---|---|
| passed (partial check) | passed, but the answers **differ** | `disputed` | none |
| passed | passed, nodes established as independent | `reproduced` | hypothesis |
| passed | passed, independence **not** established | `supported` | hypothesis |
| passed | not passed | `supported` | hypothesis |
| failed | passed | `refuted` | derivation (flagged as not reviewed) |
| failed | not passed | `refuted` | none |
| no objective check | answers agree, nodes established as independent, review verdict not `reject` | `agreed` | hypothesis |
| no objective check | answers agree, nodes established as independent, review verdict `reject` | `disputed` | none |
| no objective check | answers agree, independence **not** established | `inconclusive` | none |
| no objective check | answers differ | `disputed` | none |
| check skipped or could not decide | answers agree, or cannot be compared | `inconclusive` | none |
| check skipped or could not decide | answers differ | `disputed` | none |

**Status and acceptance are separate** ([ADR 0003](../decisions/0003-status-and-acceptance.md), accepted). The last column is the *candidate* answer the status names. It is accepted under the default acceptance policy, which is the behaviour this table describes. A workflow can register a stricter policy, which may decline it. A complete check is always accepted.

"No objective check" means the task has none (verifier type `none`, outcome `not_applicable`). A check that was skipped by configuration or could not evaluate an answer is not that case, and keeps the Phase 1 rule. "Review verdict" is the verdict after the self-contradiction rule: a rejection of an answer equivalent to the reviewer's own answer is recorded as `unclear` ([reviewer prompt](../results/reviewer-prompt.md)). A weakened role assignment (ADR 0001 §4.5) caps the status below `reproduced` and, without a check, below `agreed`: agreement is then `inconclusive`. Records made under these rules carry the method reference `…synthesis@0.2`; `@0.1` records predate `agreed`.

Rules that always hold:

- **Model agreement never yields `supported`** (spec §1.3 "no consensus-as-truth"). Agreement without an objective check gives at most `agreed`, with the limitation "model agreement is not verification" stated.
- **`agreed` is a signal, never proof** ([ADR 0002](../decisions/0002-what-the-review-is-for.md) Part B). It sits below `supported`, which stays reserved for answers that passed a check. It is given only where the task has no objective check, the derivation's answer is equivalent to the hypothesis (the comparison used everywhere in synthesis), the two nodes are established as independent by the same gate as `reproduced`, and the reviewer did not reject. The hypothesis's answer is accepted for that status. Like `reproduced`, it relies on declared operator independence, and the record says so.
- **The review can only lower, and only where there is no check.** A reviewer's rejection turns an agreed answer into `disputed`. A reviewer's acceptance never raises a status. Where the task has a check, the verdict never changes the status or the accepted answer (ADR 0002 Part A); it is scored against the check and kept as dissent.
- **`reproduced` means independently reproduced** (spec §4.3, §4.4). It requires the hypothesis node and the derivation node to be *established* as independent from their registered records: different operators, different model families, no shared known ancestry, and fully declared lineage on both sides. Otherwise the status is `supported` and the reasons are listed. The verified answer is still accepted; only the strength of the claim changes. This is a yes/no gate with stated reasons, not a score (spec §4.6). Shared hosting or a shared provider is recorded but does not block it, because it is an availability risk rather than evidence of shared reasoning.
- Reviewer disagreement with the objective result is kept in `dissent`. It is never discarded.
- Partial-coverage checks (visible tests) are disclosed in `limitations`.
- **A partial check cannot settle a disagreement.** When the check can pass a wrong answer (`complete` is false) and the hypothesis and the derivation both pass it with different answers, the status is `disputed` and nothing is accepted. This is the case where a second, independent model adds something an objective check cannot: it exposes a wrong answer that the check let through. With a complete check, two passing answers are equivalent by construction, so the rule never fires there. Code answers cannot be compared for equivalence, so on the code track the rule cannot fire either; that is a known gap (differential testing of the two programs would close it).
- A provider error, or a reply served by a different model than the registered one (for example a provider-side fallback), is recorded as a limitation.
- Diversity relationships (same operator, family, provider, ancestry, infrastructure; unknown lineage) are recorded descriptively, with **no score** (spec §4.6).

## 5. Objective verification adapters

| Verifier | Method | Coverage |
|---|---|---|
| `sympy_antiderivative` | differentiate the answer, compare with the integrand | complete |
| `sympy_roots` | substitute each root; compare with `solveset` for completeness | complete |
| `sympy_roots` with `complete = false` | substitute each root only (optionally `domain = "real"`); missing roots are not detected | **partial** |
| `integer_condition` | the answer is a positive integer (plain digits, bounded) for which every condition expression is 0; for "the smallest n such that …" minimality is not checked | **partial** |
| `sympy_equivalent` | symbolic difference simplifies to zero; with `form = "expanded"` the answer must also be fully expanded | complete |
| `pytest` | run visible tests against the candidate module | **partial** (hidden tests used for scoring only) |
| `none` | none; general-reasoning tasks. Answers are compared only with each other, by `answer_type` if one is declared (below) | n/a |

Notation must not decide the result. `log(|u|)` is treated as `log(u)` when checking antiderivatives (both have derivative u'/u; SymPy's complex symbols otherwise reject the correct `log(abs(x))`), and `arctan`, `arcsin`, `arccos` are accepted as spellings.

Models also write the same answer in different notations. `normalize_notation` rewrites them before parsing: `i` for the imaginary unit (`7i`, `i*sqrt(43)`), lowercase `e` for Euler's number, `√` (`i√47`, `3√3/2 i`), list items written as strings (`["5i", "-5i"]`), braces as brackets, Unicode `π · × − ∞ ² ³`, `sin^2(x)`, and the LaTeX final answers use (`\frac`, `\dfrac`, `\sqrt{…}`, `\arctan` and other function names, `\pi`, `\left`/`\right`, `\cdot`). In the first 120-task run with real models, 13 correct complex-root answers were refuted for writing `i`; because the workflow's own verifier shares this parser, the federation abstained on all 13. What is still rejected, on purpose: decimals in place of exact values (`1.7320508…` for `sqrt(3)`), unbalanced brackets (no guessing what was meant), answers that are not a final value (`atan(x) + C` for a definite integral, `… from 1 to 2`, `d/dx … = …`) and code (`sp.I`).

**Comparing answers on tasks without a check.** There, agreement between the hypothesis and the derivation is the only signal (`agreed`, §4), so the comparison decides the status. A `none` task can declare `answer_type` in its verifier, and both synthesis and scoring then compare answers as that type (`verification/answers.py`):

| `answer_type` | Read as | Equal, for example | Cannot be read |
|---|---|---|---|
| `number` | exactly one number: integers, decimals, simple fractions, scientific notation, thousands in comma groups of three; compared as exact values; words, units and `%` around it ignored | `0.5` and `1/2`; `1,000` and `1000.` | `3 or 4`, `1,5`, `1960s`, `forty-two` |
| `year` | a `number` that is a non-zero integer, with optional `BC`/`BCE` (negative) or `AD`/`CE` | `1969` and `In 1969.` | `1969.5`, `the 1960s` |
| `choice` | one letter: `B`, `(b)`, `B)`, `B.`, `Option B`; with `choices = "ABCD"`, only those | `B` and `(b)` | `A or B`, a letter outside `choices` |
| `name` | text after Unicode normalisation, without accents, case, punctuation or a leading article | `The Eiffel Tower` and `eiffel tower.`; `Zürich` and `Zurich` | punctuation only |

- An answer that cannot be read as its type makes agreement unknown, which is `inconclusive`, never `agreed`. Scoring counts it as wrong.
- The comparison never reads the reference answer. A task whose reference answer cannot be read as its type is refused when loaded, since every answer would otherwise score wrong.
- Because units are ignored, a task's `answer_format` must fix the unit ("in kilometres", "as a percentage").
- Tasks that declare no `answer_type` keep the Phase 1 comparison: lowercased text, surrounding space and a final full stop removed. No existing benchmark declares one, so their records do not change.

Code checks are the slow step (each starts a fresh interpreter), and the same answer is often checked more than once. Their results are cached per process, keyed on the solution, the tests and the resource limits. `error` results are never cached because they may be transient.

Safety notes:

- SymPy's parser evaluates Python. Model output is restricted to a character allow-list and allow-listed identifiers before it is parsed (`verification/math_sympy.py`). Notation rewriting happens before those checks and only rewrites text, so its output must pass the same allow-lists; LaTeX nesting depth and the rewritten length are bounded.
- Code verification runs model-written code in a fresh, isolated interpreter with CPU, memory and time limits and a minimal environment. It is off by default (`allow_code_execution = false`). When it is on, the code runs in a **bubblewrap sandbox** by default (`code_sandbox = "bubblewrap"`, `verification/code_pytest.py`): no network, the system and the Python installation read-only, a private `/tmp`, its own process, IPC and host-name namespaces, and its working directory as the only writable place. A config with code execution on refuses to load when the sandbox cannot run, and `dgi check-sandbox` checks a machine before a run. Its limits: it shares the host kernel, so a kernel exploit escapes it; no seccomp filter narrows the system calls; and the number of processes is not limited, so a fork bomb can load the machine until the time limit ends it. `code_sandbox = "none"` keeps the limits only, which is not a sandbox. The sandbox in use is part of the verification policy in every node's runtime provenance.

## 6. Identity, provenance and the local registry

- **Keys:** Ed25519. Signatures are domain-separated by protocol version, network id and purpose, so a signature cannot be replayed across networks or across operation types (spec §8.10, §13.8).
- **Canonical form:** sorted keys, compact separators, UTF-8, **no floats** (integer units, spec §8.8).
- **Provenance ids:** the content hash of the model or runtime record, so a material change produces a new id (spec §5.7). The records describe what a node **actually runs**, not only which model it names. The same weights behind the prompt "Always agree with the previous research" are a different agent, and get a different id. Fields are of two kinds:

  | Record | Declared in the node config | Derived by the software (cannot be set in config) |
  |---|---|---|
  | model | model id, family, provider, version, architecture, ancestors, lineage status, weights hash | `system_prompt_hash` (the system prompt texts and the source of the prompt templates), `prompt_template_version`, `inference_config_hash` (sampling, token limits, JSON mode, effort, fallbacks, endpoint, provider type, SDK version), `provider_sdk` |
  | runtime | runtime id, container image digest, sandbox label | DGI version, `software_hash` (every `.py` and schema file in the package), dependency versions (Python, cryptography, jsonschema, SymPy, pytest), verification policy (code execution on or off, resource limits) |

  Derived values are read from the provider object that will serve requests, at start-up. Editing a prompt constant, or changing a setting, changes the id without anyone remembering to bump a version. Settings that only affect availability (timeouts) and credentials (the API key and the name of its variable) are left out; under §5.7 they are routine. Sampling left unset is recorded as `server_default`. That is honest, but the server's default can change with a server or model update, so comparable runs should set it.
- **Provenance versions:** a node whose provenance differs from its registered version is refused at start-up, with the changed fields listed. With `--accept-provenance-change`, the operator signs an `updateProvenance` entry: the new records, the previous ids, an incrementing `provenance_version` and the list of changed fields, which the registry recomputes and checks. Checkpoints are validated against the version current at their position in the log, so earlier checkpoints stay valid on replay and a node cannot sign under provenance it no longer declares. The authorization epoch is bumped, because capabilities may depend on the changed properties. Evaluation progress files are fingerprinted with the provenance ids, so results from different setups are never merged into one report.
- **Limit: self-reported.** A dishonest operator can publish the hashes of a setup it does not run. Hashes make honest changes visible and lies detectable by audit (rerun the declared setup and compare); they do not prevent them. Enforcement needs remote attestation or spot-check reproduction (see §7).
- **Registry** (`registry.py`): an append-only JSONL log. Each entry commits to the previous entry's hash. Loading replays and re-validates every entry. It implements:
  - `registerNode` (operator signature plus node proof-of-possession; an operator id is bound to its first key) and `activateNode`;
  - `recordCheckpoint`, with the rules of spec §8.14: no self-reference, parents must already exist (which rules out cycles and future references), same workflow, parent sequence lower than child, every participant signs exactly once, signers must be Active, participant provenance must match registration, signer sequences strictly increase, authorization epoch and height may not be in the future;
  - replay protection through unique operation ids and per-signer sequences;
  - task-scoped roles (§3.1): `registerWorkflow` (requester signature; the pool snapshot is taken at this height), `beaconRound`, `roleAssignment` and `recordWithdrawal` (both recomputed by the registry from its own state and rejected if they differ, grants included), and `recordSynthesis` (inputs must be the role holders' checkpoints, with matching content hashes; the first synthesis of a workflow updates the performance records). Ledgers written before these operations replay unchanged; checkpoints of workflows that were never registered need no grant.
- **Transport** (`transport.py`): an in-process bus with signed envelopes. Only Active registered nodes and requesters known to the ledger are accepted as senders, each message id is accepted once, and routine messages are never written to the registry (spec §6.1).

## 7. Deliberately out of scope for Phase 1

| Item | Phase | Note |
|---|---|---|
| BFT consensus, validators, finality | 2 | The registry is single-writer. `finality_status` is always `local_mock`. |
| Capability enforcement by gateways, quotas | 3–4 | Role grants are issued, checked on checkpoints and revoked on withdrawal by the registry (§3.1). Gateways that enforce capabilities on resources do not exist yet. |
| A manipulation-resistant randomness beacon | 2 | Phase 1 uses `local-standin-beacon` (§3.1). |
| Attested operator independence | open | Phase 1 independence is declared only (ADR 0001 §7, §10). |
| Hidden calibration tasks | built | Every task with a definitive check counts as calibration (§3.1). Hidden sets are committed before they run and revealed after (ADR 0001 §17); on tasks without a check, their sealed answers score the nodes after the reveal (§18). |
| Suspension, reinstatement, exit, key rotation | 2 | |
| Network transport and discovery | 3 | |
| Provenance attestation (proving a node runs the setup it declares) | 4+ | Phase 1 provenance is self-reported; see §6. |
| Artifact replication and availability challenges | 4 | Integrity is checked on every read; availability is only "present in the local store". |
| Governance, Presidium, economics | 5–6 | |

## 8. Repository layout

```
src/dgi/
  canonical.py      canonical JSON + content hashes
  keys.py           Ed25519 keys, domain-separated signatures
  provenance.py     model / runtime / node provenance records
  artifacts.py      content-addressed store, signed artifact envelopes
  registry.py       local hash-chained registry (mock constitutional plane), incl. role assignment
  selection.py      task-scoped role draw, constraints, replacement (ADR 0001)
  records.py        per-node, per-role, per-kind performance records
  replay.py         record model answers once (dgi record), replay them for many draws (--replay)
  transport.py      signed in-process message bus
  node.py           federation node: produce + sign artifacts and checkpoints
  workflow.py       hypothesis -> derivation -> review -> verification -> synthesis
  diversity.py      descriptive verification-diversity metadata
  verification/     SymPy and pytest adapters
  providers/        mock, Anthropic (SDK), OpenAI-compatible (stdlib HTTP)
  eval/             four-arm evaluation harness, metrics, markdown report;
                    experiment.py: role-assignment configurations A-D over many seeds
  schemas/          JSON Schemas (checkpoint, capability grant, registration, verification record)
  cli.py            dgi run | eval | experiment | record | verify-ledger
configs/            genesis-mock, correlated-mock, pool-mock (six-node pool), live.example,
                    colab-ollama.example, colab-pool.example (five-model pool), ollama-code.example
benchmarks/         phase1-smoke.jsonl (15 tasks: math, code, general)
                    math-120.jsonl (120 SymPy-checked tasks) + generate_math.py
                    hard-60.jsonl (complete-check, partial-check and code tracks) + generate_hard.py
tests/              unit, integration and adversarial tests
docs/decisions/     architecture decision records (ADRs)
docs/phase1/        this design, and PHASE1_RESULTS.md: where the Phase 1 question stands
docs/results/       each tested question, with its rule fixed before the run and its result
```

## 9. Next steps

Where the Phase 1 question stands, what it rests on and what is open: [PHASE1_RESULTS.md](PHASE1_RESULTS.md). Done so far: a real five-model pool recorded and replayed (`dgi record`, `--replay`), fixed roles confirmed against checked best-of-3 on maths, the review prompt and the self-contradiction rule, and configuration F adopted as the default (ADR 0001 §14.8), and the `agreed` status tested on tasks that really have no check.

1. ~~**Build the *agreed* status**~~ **Done.** Synthesis records `agreed` for tasks without a check ([ADR 0002](../decisions/0002-what-the-review-is-for.md) Part B, accepted after the [replay test](../results/review-gating.md#results)): an answer reproduced by a derivation node established as independent, unless the reviewer rejects it (§4). Eval reports count accepted answers per status, and the experiment reports `agreed` and `agreed_wrong` apart. **Measured on the real pool** (six models, short factual questions with no check): it held on easy questions, 99.6% precise ([results](../results/nocheck-agreement.md#confirmation-nocheck-confirm)), and on questions of the kinds the pool gets wrong, 85.5% precise with 18.9% of hypotheses accepted ([results](../results/nocheck-targeted.md#results)). Whether `agreed` should be stricter where models are often wrong is open.
2. ~~**Put the code verifier inside a sandbox**~~ **Done.** Model-written code runs in bubblewrap by default (§5). It works without Docker, but it needs user namespaces, which Kaggle's container does not allow (`dgi check-sandbox` there: `No permissions to create new namespace`). Code tasks are therefore recorded on Kaggle without running any code (`dgi record --code-tasks`) and checked on GitHub Actions, where the sandbox works ([Code tasks](../kaggle/real-pool-experiment.md#code-tasks)). Colab has not been checked. A stronger sandbox (gVisor, a microVM) is still needed against kernel exploits.
3. **Run the pool on other kinds of task:** hard-60's code and partial-check tracks, where "verified" and "correct" can differ. What the exploratory run measures, and what each outcome leads to, is fixed in [partial-checks.md](../results/partial-checks.md). **Run:** on hard-60 neither track led to a confirmation with this pool. The partial-check maths was beyond it, and on code the visible tests were nearly complete ([results](../results/partial-checks.md#results)). **Partial checks, then tested on easier tasks:** a first easier set was also beyond the pool, by one answer ([partial-easy](../results/partial-easy.md#results)), and the one further set allowed was within it and confirmed on 134 tasks ([partial-easier](../results/partial-easier.md#confirmation-partial-easier-confirm)). The federation let fewer wrong answers through a partial check than checked best-of-3 (1 task against 6), but not significantly (p = 0.125), so that question stays open. Accepting the derivation's answer when the hypothesis fails a partial check (`refuted`) was right 19 times in 20, so the rule stays. **Code** with harder hidden tests is not run.
4. ~~**Write the ADR 0001 wording into spec v0.4**~~ **Done.** [Spec v0.4](../architecture/DGI_Architecture_System_Design_Specification_v0.4.md), approved 2026-12-14 (§4.2, §4.5, §4.7, the new §6.5, §19, §21, §22; listed in its *Changes from v0.3*).
5. ~~**Pair complementarity, hidden calibration tasks, full lineage declarations and withdrawals**~~ **Done** (ADR 0001 §14.8.6, §15–§18). Full lineage declarations: every node declares its lineage from its model card, and F's own independence cost on this pool is zero ([result](../results/f-independence-cost.md#results)). Withdrawals: an operator's own withdrawal from a solving role counts as a lost pair (§15). Pair complementarity: configuration G avoids pairs whose errors coincide; it matched F and was not adopted (§16, [result](../results/complementary-pairs.md#results)). Hidden calibration: sets are committed before they run and revealed after (§17), and on tasks without a check their sealed answers score the nodes after the reveal (§18, accepted after its test on the real recordings; [results](../results/sealed-answers.md#results)). Preferring pairs that rescue each other without ranking pairs, configuration H, passed its exploratory stage with a small gain but failed its confirmation, and was not adopted (§19, [result](../results/rescue-pairs.md#results)). Nodes that go silent: silence is a liveness event, not an epistemic result (ADR 0004, proposed; [check](../results/liveness.md)). Still open: attested operator independence ([PHASE1_RESULTS](PHASE1_RESULTS.md)).
6. **Start Phase 2** behind the `LocalRegistry` interface, using an existing BFT engine rather than new consensus code.

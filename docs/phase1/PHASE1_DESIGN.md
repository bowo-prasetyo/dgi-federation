# Phase 1 Design: Three-Node Intelligence Prototype

**Status:** Implemented as a reference prototype (`src/dgi/`)
**Spec:** [DGI Architecture & System Design Specification v0.3](../architecture/DGI_Architecture_System_Design_Specification_v0.3.md), §19 Phase 1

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
| `federation` | The three-node workflow below | 3 |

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

```
cp1 hypothesis (node A) ──┬──> cp3 adversarial review (node B) ──┐
                          │                                      ├──> cp4 synthesis (node C)
cp2 derivation (node C) ──┴──────────────────────────────────────┘
```

1. **Hypothesis.** Node C, which coordinates, sends a signed request over the bus. Node A answers, signs the artifact and signs a checkpoint for it.
2. **Independent derivation.** Node C solves the task *before* it reads the hypothesis. Its checkpoint has no parent, so the provenance graph shows the independence.
3. **Adversarial review.** Node B checks the hypothesis artifact's signature and integrity, then reviews it. The verdict is recorded as an opinion, not as evidence.
4. **Objective verification.** Node C runs the task's verifier on both answers.
5. **Synthesis.** Deterministic code on node C applies the status rules and signs a `research_synthesis` artifact whose parents are cp1–cp3.

Each artifact is signed only by the node that produced it. A signature means "this node produced this under this provenance". It never means "this is correct" (spec §8.13).

## 4. Status rules (spec §4.7)

| Hypothesis check | Derivation check | Status | Accepted answer |
|---|---|---|---|
| passed (partial check) | passed, but the answers **differ** | `disputed` | none |
| passed | passed, nodes established as independent | `reproduced` | hypothesis |
| passed | passed, independence **not** established | `supported` | hypothesis |
| passed | not passed | `supported` | hypothesis |
| failed | passed | `refuted` | derivation (flagged as not reviewed) |
| failed | not passed | `refuted` | none |
| no objective check | answers agree | `inconclusive` | none |
| no objective check | answers differ | `disputed` | none |

Rules that always hold:

- **Model agreement never yields `supported`** (spec §1.3 "no consensus-as-truth"). Agreement without an objective check gives `inconclusive`, with that limitation stated.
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
| `none` | none; general-reasoning tasks | n/a |

Notation must not decide the result. `log(|u|)` is treated as `log(u)` when checking antiderivatives (both have derivative u'/u; SymPy's complex symbols otherwise reject the correct `log(abs(x))`), and `arctan`, `arcsin`, `arccos` are accepted as spellings.

Models also write the same answer in different notations. `normalize_notation` rewrites them before parsing: `i` for the imaginary unit (`7i`, `i*sqrt(43)`), lowercase `e` for Euler's number, `√` (`i√47`, `3√3/2 i`), list items written as strings (`["5i", "-5i"]`), braces as brackets, Unicode `π · × − ∞ ² ³`, `sin^2(x)`, and the LaTeX final answers use (`\frac`, `\dfrac`, `\sqrt{…}`, `\arctan` and other function names, `\pi`, `\left`/`\right`, `\cdot`). In the first 120-task run with real models, 13 correct complex-root answers were refuted for writing `i`; because the workflow's own verifier shares this parser, the federation abstained on all 13. What is still rejected, on purpose: decimals in place of exact values (`1.7320508…` for `sqrt(3)`), unbalanced brackets (no guessing what was meant), answers that are not a final value (`atan(x) + C` for a definite integral, `… from 1 to 2`, `d/dx … = …`) and code (`sp.I`).

Code checks are the slow step (each starts a fresh interpreter), and the same answer is often checked more than once. Their results are cached per process, keyed on the solution, the tests and the resource limits. `error` results are never cached because they may be transient.

Safety notes:

- SymPy's parser evaluates Python. Model output is restricted to a character allow-list and allow-listed identifiers before it is parsed (`verification/math_sympy.py`). Notation rewriting happens before those checks and only rewrites text, so its output must pass the same allow-lists; LaTeX nesting depth and the rewritten length are bounded.
- Code verification runs model-written code in a subprocess with CPU, memory and time limits, an isolated interpreter and a minimal environment. **That is not a security sandbox.** It is off by default (`allow_code_execution = false`) and should run inside a container before real models are used.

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
  - replay protection through unique operation ids and per-signer sequences.
- **Transport** (`transport.py`): an in-process bus with signed envelopes. Only Active registered senders are accepted, each message id is accepted once, and routine messages are never written to the registry (spec §6.1).

## 7. Deliberately out of scope for Phase 1

| Item | Phase | Note |
|---|---|---|
| BFT consensus, validators, finality | 2 | The registry is single-writer. `finality_status` is always `local_mock`. |
| Capability enforcement, gateways, revocation, quotas | 3–4 | The capability **schema** exists (`schemas/capability_grant.schema.json`), including `consistency_class`. |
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
  registry.py       local hash-chained registry (mock constitutional plane)
  transport.py      signed in-process message bus
  node.py           federation node: produce + sign artifacts and checkpoints
  workflow.py       hypothesis -> derivation -> review -> verification -> synthesis
  diversity.py      descriptive verification-diversity metadata
  verification/     SymPy and pytest adapters
  providers/        mock, Anthropic (SDK), OpenAI-compatible (stdlib HTTP)
  eval/             four-arm evaluation harness, metrics, markdown report
  schemas/          JSON Schemas (checkpoint, capability grant, registration, verification record)
  cli.py            dgi run | eval | verify-ledger
configs/            genesis-mock, correlated-mock, live.example, colab-ollama.example, ollama-code.example
benchmarks/         phase1-smoke.jsonl (15 tasks: math, code, general)
                    math-120.jsonl (120 SymPy-checked tasks) + generate_math.py
                    hard-60.jsonl (complete-check, partial-check and code tracks) + generate_hard.py
tests/              unit, integration and adversarial tests
docs/decisions/     architecture decision records (ADRs)
```

## 9. Next steps

1. Run `configs/live.example.toml` with three genuinely different model families on a larger benchmark (at least 100 tasks per kind) and publish the four-arm table and the error correlations. On math-120 (all checks complete) Qwen3 8B alone was right on 118 of 120 and `verified_best_of_3` on 120, so a second model had nothing to add; `hard-60` is the follow-up, built so that "verified" and "correct" can differ.
2. Feed the results back into spec v0.4. In particular: is the adversarial reviewer worth its cost, given how often it agrees with the objective check?
3. Put the code verifier inside a container sandbox before running untrusted models.
4. Start Phase 2 behind the `LocalRegistry` interface, using an existing BFT engine rather than new consensus code.
5. Replace the fixed one-node-per-role setup with task-scoped role assignment: roles drawn per workflow from a pool of operators, synthesis as a computation anyone can reproduce, and the four-configuration experiment. See [ADR 0001](../decisions/0001-task-scoped-role-assignment.md).

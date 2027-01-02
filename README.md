<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/logo-dark.svg">
    <img src="docs/brand/logo.svg" alt="DGI Federation" height="96">
  </picture>
</h1>

Distributed General Intelligence Federation: an open protocol for independent AI nodes that collaborate under a shared constitution, with no sovereign authority.

- Architecture spec: [`docs/architecture/DGI_Architecture_System_Design_Specification_v0.4.md`](docs/architecture/DGI_Architecture_System_Design_Specification_v0.4.md) (with the Phase 1 decisions; [v0.3](docs/architecture/DGI_Architecture_System_Design_Specification_v0.3.md) for history)
- Phase 1 design: [`docs/phase1/PHASE1_DESIGN.md`](docs/phase1/PHASE1_DESIGN.md)
- Phase 2: [`docs/phase2/START_HERE.md`](docs/phase2/START_HERE.md), the consensus boundary ([ADR 0007](docs/decisions/0007-consensus-boundary.md)), the randomness beacon ([ADR 0009](docs/decisions/0009-randomness-beacon.md)), and the operations' schemas ([OPERATION_SCHEMAS.md](docs/phase2/OPERATION_SCHEMAS.md))
- Phases 3 to 6: the ADRs named under [Status](#status-phase-6-the-economic-layer-in-progress)
- Joining a network, step by step: [`docs/join`](docs/join/README.md)
- The plan for the trial on machines of different people: [`docs/trial`](docs/trial/README.md)
- Changing the code: [`CONTRIBUTING.md`](CONTRIBUTING.md); reporting a security problem: [`SECURITY.md`](SECURITY.md)
- Every decision: [`docs/decisions`](docs/decisions/README.md)
- The logo and how to use it: [`docs/brand`](docs/brand/README.md)

## Status: Phase 6 (the economic layer), built

This is a prototype for research and testing. No network runs it.

| Phase | What it is about | State |
|---|---|---|
| 1 | An intelligence prototype with three nodes | Complete |
| 2 | A minimal DGI blockchain | Built |
| 3 | Operational and constitutional integration | Built: ADR [0010](docs/decisions/0010-authorization-gateways.md), [0011](docs/decisions/0011-gateways-on-the-ledger-and-the-network.md), [0012](docs/decisions/0012-incident-containment-and-discovery.md) |
| 4 | Resilience and availability | Built: ADR [0013](docs/decisions/0013-artifact-availability.md), [0014](docs/decisions/0014-operator-dependencies.md) |
| 5 | Governance | Built: who admits validators, and for how long, ADR [0015](docs/decisions/0015-validator-admission-and-terms.md); how the rules are changed, ADR [0016](docs/decisions/0016-changing-the-rules.md); and leaving and branching, ADR [0017](docs/decisions/0017-leaving-and-branching.md). Members are admitted, and settings, rules and the version of the software can be changed by a vote. Of the last part, the Presidium, the seven offices and what they publish are built, ADR [0018](docs/decisions/0018-the-presidium.md) |
| 6 | The economic layer | Built: ADR [0019](docs/decisions/0019-the-economic-layer.md). It has four steps: a report of who contributed what, a coin with a treasury, off by default, paying with it for work and for validators, and passing coins on, which is off by default too. An operator's key can be replaced. |
| 7 | A public federation | In progress: ADR [0020](docs/decisions/0020-a-public-federation.md). Built: tools and [a guide](docs/join/README.md) for joining, and guests: strangers share one place in the draw until others vouch for them, which is off by default. Also built: [a first genesis](docs/join/starting-a-network.md) that everybody it names signs, with [drafts of its texts](docs/texts/README.md). Prepared: [a trial](docs/trial/README.md) on machines of different people, with programs for asking and for checking, and a report that says whether it passed. To come: the trial itself, and an independent audit |

"Built" means built and tested on one machine. Each ADR says what it leaves open.

### Phase 1

Phase 1, the three-node intelligence prototype, tested one question before any chain, governance or token work:

> Do diverse, independently operated AI nodes plus objective verification beat a single model given the same compute?

Where that question stands is in [PHASE1_RESULTS.md](docs/phase1/PHASE1_RESULTS.md).

### Phase 2

Phase 2 is a minimal DGI blockchain: shared authorization and tamper-evident records, without putting routine AI communication on-chain. Built and tested, under [ADR 0007](docs/decisions/0007-consensus-boundary.md) and [ADR 0009](docs/decisions/0009-randomness-beacon.md):

- **The state machine.** Every operation is validated and applied by one deterministic state machine. Its app hash covers the whole state, and each of its 68 operations has a JSON Schema.
- **Consensus.** The state machine runs behind CometBFT v0.40.1 validators, with forced inclusion of deadline-sensitive operations through vote extensions, so a proposer cannot keep them out. The mock runs give the same results on four validators as on the single-validator orderer.
- **Validators.** A validator set that the validators themselves can change, with one key per validator and per-operator caps. How one gets in is part of Phase 5.
- **Node lifecycle.** Registration and activation, key rotation, capability grants and revocation, and suspension, reinstatement and exit. Records carry an explicit finality label.
- **Recovery and state sync.** Recovery when validators lose their CometBFT store, and state sync from snapshots checked against the app hash.
- **Randomness.** Role draws from drand `quicknet` on a network whose genesis names it. Each round is verified in the state machine and forced like any operation.

All of this runs as local processes on one machine, in the tests and CI. It has not been run across machines, and no live `quicknet` round has been verified yet (ADR 0009 item 14). Who controls an operator is known only from what it declares and what the validators find ([ADR 0014](docs/decisions/0014-operator-dependencies.md)), and each result says which.

### Phase 3

The first part is under [ADR 0010](docs/decisions/0010-authorization-gateways.md): an **authorization gateway**, off by default. It decides each model call, artifact read and artifact write from its own replica of the ledger. When the chain is down, work within fixed limits continues, reading another node's work waits, and an operator's signed suspension takes effect before the chain records it. Its signed log is reconciled with the ledger afterwards. See [An authorization gateway](#an-authorization-gateway).

The second part is under [ADR 0011](docs/decisions/0011-gateways-on-the-ledger-and-the-network.md): validators can approve the gateways and their limits on the ledger, each grant keeps the policy it was issued under, and gateways record their logs' heads there, so that a restored old log is found. Each gateway can run as its own process, reached over TLS pinned to its key on the ledger; it alone holds the artifacts, and nodes and requesters read them only through it.

The third part is under [ADR 0012](docs/decisions/0012-incident-containment-and-discovery.md): the validators can bar nodes from single roles for a time and stop a workflow whose recorded work can't be trusted, a report shows each incident from the blocks and logs, and requesters and nodes reach each other through the gateways, so that a node can run as a process of its own with no port open.

### Phase 4

- **Copies of artifacts** ([ADR 0013](docs/decisions/0013-artifact-availability.md)). Gateways of different operators can keep copies of each artifact. A lost copy then doesn't stop a workflow, and nobody is blamed for what they couldn't read. `dgi availability` shows how many copies there are.
- **What operators depend on** ([ADR 0014](docs/decisions/0014-operator-dependencies.md)). Operators declare who controls them and which providers they need, and the validators can record what they find. Operators with one owner count as one. `dgi dependencies` shows what would stop if a provider failed.

### Phase 5

The first part is under [ADR 0015](docs/decisions/0015-validator-admission-and-terms.md). Anyone may apply to become a validator, under criteria whose hash is in the genesis. Others may challenge the application, the validators vote in the open, and a trial comes before full power. A network can also give its validators terms: a random draw among the accepted applicants then fills each seat. `dgi admissions` shows all of it.

The second part is under [ADR 0016](docs/decisions/0016-changing-the-rules.md): how the network changes its own rules. A change needs two groups, the validators and separately admitted members. It is open to view first, then voted on, and takes effect after a wait. `dgi governance` shows the members, the rules in force and every vote. A new version of the software also waits until enough validators are ready, and only for the release whose source hash was voted on. A node with any other build stops before its first block, unless that build names the voted one. `dgi version` prints what a proposal of the installed release names.

The third part is under [ADR 0017](docs/decisions/0017-leaving-and-branching.md): leaving the network, and going on separately. An operator can leave with everything it runs in one operation, and come back later with its old record. A group that can't accept a decision can go on as a branch of the network, from any block that the next one confirms: `dgi branch plan`, `sign` and `check` make it from their own copies of the ledger. Names, keys and records go along, unfinished work ends without blame, and each operator takes part only once it has signed for the branch.

The last part is under [ADR 0018](docs/decisions/0018-the-presidium.md): a Presidium of seven offices that coordinates and can't command. Both steps are built. A member or a validator's operator that runs an AI node stands for an office, the members accept it or not, and a draw picks among those accepted, for a term of about a year. Either group can vote a holder out. No other rule looks at who holds an office, so a network without one, which is the default, works the same. An office publishes a report in every period, and calls and assessments. Members and validators' operators agree or disagree in the open, and a holder that misses two reports in a row loses its office. `dgi presidium` shows all of it, and computes again what the reports are based on. `dgi work` shows every workflow and what came of it.

### What Phase 1 built, and still runs

- A pool of nodes, each with its own operator, model, Ed25519 key, provenance record and declared capabilities. For each task the protocol draws who contributes the hypothesis, the independent derivation and the adversarial review, under published independence constraints, and issues each a single-use capability grant ([ADR 0001](docs/decisions/0001-task-scoped-role-assignment.md)). No node holds a permanent role. By default a node whose record against its co-solvers shows it is the weaker solver is kept out of the solving roles (configuration F, [§14.8](docs/decisions/0001-task-scoped-role-assignment.md#148-adoption)); a new pool builds those records by running calibration tasks through the normal protocol with `dgi run --state-dir`. The original three-node setup with fixed roles still runs unchanged.
- Synthesis as a deterministic computation that anyone can reproduce from the ledger and submit; identical submissions are recorded once.
- Signed artifacts and checkpoints, recorded in a hash-chained registry that enforces the checkpoint rules of spec §8.14 and replay protection. The registry is the Phase 2 state machine: the commands below run it on a single-validator orderer in one process, and with `DGI_ORDERER=cometbft` (and `DGI_COMETBFT_BIN`) the evaluations run on four local CometBFT validators instead, keeping no ledger between runs, so not with `--state-dir` (see [The chain on local validators](#the-chain-on-local-validators)).
- Objective verification adapters: SymPy (integrals, roots, equivalence) and pytest (code).
- Deterministic synthesis rules: model agreement never marks a claim supported.
- An evaluation harness comparing the federation with three single-model baselines, plus error-correlation measurement.
- Providers: deterministic mock (offline), Anthropic (official SDK), and any OpenAI-compatible endpoint (including self-hosted open-weight models).

## Quick start

Requires Python 3.11+.

```bash
python -m venv .venv && . .venv/bin/activate
```

```bash
pip install -e .
```

```bash
python -m pytest
```

With the `test` extra installed, `python -m pytest -n 4 --dist loadfile` runs the tests on four cores, as CI does. A pull request that changes only documents (`README.md`, or Markdown files under `docs/`) runs no tests, unless it changes `docs/join` or `docs/trial`, whose commands tests run; a push to `main` always runs all of them.

Run the offline mock evaluation:

```bash
dgi eval --config configs/genesis-mock.toml --tasks benchmarks/phase1-smoke.jsonl --out eval-results/mock
```

Compare with a federation whose "independent" nodes secretly share a model family and operator:

```bash
dgi eval --config configs/correlated-mock.toml --tasks benchmarks/phase1-smoke.jsonl --out eval-results/correlated
```

Run one workflow with persisted state, then replay and verify the ledger:

```bash
dgi run --config configs/genesis-mock.toml --tasks benchmarks/phase1-smoke.jsonl --task-id math-005 --state-dir .dgi
```

```bash
dgi verify-ledger --state-dir .dgi --network-id dgi-local-mock
```

### An authorization gateway

Add this to a configuration to put a gateway between its nodes and their models, the artifact store and the message bus:

```toml
[gateway]
enabled = true
```

Results are the same as without it. With `--state-dir`, the gateway keeps a signed log there. This judges every use in that log against the ledger, and exits with 1 on a violation, a dispute or an exceeded limit:

```bash
dgi gateway-reconcile --state-dir .dgi --network-id dgi-local-mock
```

This lists each incident: what the validators or an operator ordered, who approved it, when it held on the ledger and at each gateway, and how it ended ([ADR 0012](docs/decisions/0012-incident-containment-and-discovery.md)):

```bash
dgi incidents --state-dir .dgi --network-id dgi-local-mock
```

This says, for each artifact of an open workflow, how many gateways were last shown to hold it ([ADR 0013](docs/decisions/0013-artifact-availability.md)):

```bash
dgi availability --state-dir .dgi --network-id dgi-local-mock
```

This says what stops if a provider that operators depend on fails: blocks, new work, artifacts or draws. It counts those who said nothing about it as possible victims, and exits with 1 if anything stops ([ADR 0014](docs/decisions/0014-operator-dependencies.md)):

```bash
dgi dependencies --state-dir .dgi --network-id dgi-local-mock
```

This says who applied to become a validator, what was said about it, who voted how and who didn't, and how each trial ended. Where validators have terms, it also shows every seat and every draw, and exits with 1 if a seat is overdue ([ADR 0015](docs/decisions/0015-validator-admission-and-terms.md)):

```bash
dgi admissions --state-dir .dgi --network-id dgi-local-mock
```

This says who the members are, which of them count and until when, and how everybody voted on applications, removals and changes of the rules. It also shows each rule in force, with its earlier values. It exits with 1 if too few members count, or while an accepted change waits to take effect ([ADR 0016](docs/decisions/0016-changing-the-rules.md)):

```bash
dgi governance --state-dir .dgi --network-id dgi-local-mock
```

These say who holds the seven offices, what each of them said and who agreed, and what came of every workflow. The first exits with 1 if a report was missed or names figures that the blocks don't give, or if nothing came of a call. The second exits with 1 if a result is disputed ([ADR 0018](docs/decisions/0018-the-presidium.md)):

```bash
dgi presidium --state-dir .dgi --network-id dgi-local-mock
```

```bash
dgi work --state-dir .dgi --network-id dgi-local-mock
```

This says what each owner did in each period: roles taken, done and given up, what the checks gave, work asked for, artifacts stored, and votes on blocks and in governance. Work for one's own requests stands apart. It gives no total score ([ADR 0019](docs/decisions/0019-the-economic-layer.md)):

```bash
dgi contributions --state-dir .dgi --network-id dgi-local-mock --period 100
```

A network can have a coin, which is off by default. All coins start in a treasury that nobody has a key to, and leave it only by a vote of both the validators and the members. Whoever asks for work pays one price for each role, the same for everybody, and a fee that the validators share with the treasury. An answer that fails its check isn't paid, and the requester doesn't get that money back. A balance gives no vote, no seat and no better place in a draw. This shows all coins, accounts, paid work and grants ([ADR 0019 §11 and §13](docs/decisions/0019-the-economic-layer.md)):

```bash
dgi treasury --state-dir .dgi --network-id dgi-local-mock
```

In this repository the nodes and the store share one process, so the gateway shows the rule and does not confine a hostile node ([ADR 0010 §4](docs/decisions/0010-authorization-gateways.md#4-what-it-proves-and-what-it-does-not)). A gateway of its own process does. Once the validators have approved it, run it beside a full CometBFT node that is not a validator ([ADR 0011 §3.2](docs/decisions/0011-gateways-on-the-ledger-and-the-network.md#32-on-the-network)):

```bash
dgi gateway serve --gateway-id gw-0 --genesis genesis.json --rpc http://127.0.0.1:26657 \
  --state-dir gateway-state --log-key log.key --tls-key tls.key --listen 0.0.0.0:8443
```

A registered node can then run as a process of its own too. It collects its work from the ledger's gateways and records it itself, so it needs no address and opens no port ([ADR 0012 §3.3](docs/decisions/0012-incident-containment-and-discovery.md#33-step-2-messages-through-the-gateways)):

```bash
dgi node serve --node-id node-a --config federation.toml --genesis genesis.json --rpc http://127.0.0.1:26657 --key node-a.key
```

### Task-scoped roles: a pool and the A–F experiment

`configs/pool-mock.toml` is a six-node mock pool under five declared operators, with roles drawn per task:

```bash
dgi eval --config configs/pool-mock.toml --tasks benchmarks/math-120.jsonl --out eval-results/pool-mock
```

Compare the role-assignment configurations of ADR 0001 §9.1 (A fixed, B random, C random with independence constraints, D C plus reviewer eligibility) and §14 (E, D plus contributor eligibility: weak solvers kept out of the hypothesis and derivation roles; F, its revision: each node judged against its co-solvers on the same tasks, and excluded only when a sign test shows it is weaker), each over many seeds, with seed-by-seed comparisons:

```bash
dgi experiment --config configs/pool-mock.toml --tasks benchmarks/math-120.jsonl --seeds 10 --out eval-results/experiment
```

Every run is also compared task by task with the baseline node's own *single answer* and *checked best-of-3*, from the same answers, with an exact sign test. Two limits appear in every report of these runs: the randomness comes from the stand-in beacon of local and mock networks, which anyone who knows its seed can predict (a network whose genesis names drand uses its rounds instead, [ADR 0009](docs/decisions/0009-randomness-beacon.md)), and operator independence is only *declared* (here one person runs every "operator").

### Real models: record once, replay for many draws

Run live, the experiment would be thousands of model calls. A draw only changes *who* answers *which* role, so `dgi record` asks every model once for everything a draw could need: its answer to each task, and its review of every other model's answer. Answers are saved after each call, so a cut-off run resumes. `--replay` (on `dgi experiment`, `dgi eval` and `dgi run`) then serves those answers, and any number of seeds runs on a CPU:

```bash
dgi record --config configs/colab-pool.example.toml --tasks benchmarks/math-60.jsonl --cache pool-cache
```

```bash
dgi experiment --config configs/colab-pool.example.toml --tasks benchmarks/math-60.jsonl --replay pool-cache --seeds 20 --out eval-results/pool-experiment
```

A comparison picked after seeing these results is exploratory: the same answers suggest it and test it. To confirm it on fresh tasks, record and replay `benchmarks/math-60b.jsonl`, the other half of math-120, which shares no task with math-60, or `benchmarks/math-confirm.jsonl`, 201 newly generated tasks for a test with enough differing tasks to decide. `benchmarks/math-confirm2.jsonl` is a second such set. `dgi experiment --warm-up-tasks … --warm-up-replay …` first runs an earlier set unmeasured, so the nodes' records start from it (ADR 0001 §14.7.6). What was tested, how, and with what result is recorded in [docs/results](docs/results/a-vs-best-of-3.md). Where the Phase 1 question stands overall: [PHASE1_RESULTS.md](docs/phase1/PHASE1_RESULTS.md).

Replay refuses answers recorded under different prompts or inference settings, and fails loudly on anything not recorded. Each recorded call keeps the model's reply text, so a reply the parser could not read can be parsed again after a parser fix, without the GPU: `dgi reparse --cache pool-cache --out pool-cache-reparsed`, then `dgi record` on the new cache asks only for reviews of answers that changed. After a review-prompt change, `dgi record --answers-from pool-cache --cache pool-cache-reviews` starts from the recorded answers and asks only for the reviews, and `dgi reviews --cache …` scores every recorded review against the objective check, so the two prompts are compared on the same answers ([why the review prompt changed](docs/results/reviewer-prompt.md)). `dgi gating --cache …` hides the check and compares ways of accepting an answer without it: the review alone, agreement between hypothesis and derivation, and both ([ADR 0002](docs/decisions/0002-what-the-review-is-for.md)). Reports and provenance say the answers were replayed. Step-by-step cells for a five-model pool on one GPU: [Colab](docs/colab/real-pool-experiment.md), or [Kaggle](docs/kaggle/real-pool-experiment.md) as one cell that runs unattended, with `dgi record --stop-after` to finish within Kaggle's 12-hour limit.

> Mock results exercise the pipeline and the metrics. They say nothing about real models.

### Taking part in a network

`dgi key` makes a key that a password protects, `dgi setup` and `dgi start` make and run a node, and `dgi status` says whether anything needs you. `dgi do` makes any operation that a person sends, such as registering a node, applying, voting or leaving: it shows every field, asks, signs and sends it. [`docs/join`](docs/join/README.md) uses them step by step.

`dgi ask` has a network's AI nodes do tasks, and goes on where it was after a stop. `dgi checker serve` runs a checker. `dgi trial report` says from the blocks whether [the trial](docs/trial/README.md) passed, and what is missing.

### The chain on local validators

The CometBFT tests start four validators as local processes. Each validator's application listens on a Unix socket of its own (ADR 0007 §40). They need the protobuf extra and a CometBFT v0.40.1 binary, built with Go as CI builds it:

```bash
pip install -e '.[cometbft,test]'
```

```bash
go mod download github.com/cometbft/cometbft@v0.40.1 && (cd "$(go env GOMODCACHE)/github.com/cometbft/cometbft@v0.40.1" && go build -o "$HOME/cometbft-bin/cometbft" ./cmd/cometbft)
```

```bash
DGI_COMETBFT_BIN=$HOME/cometbft-bin/cometbft python -m pytest tests/test_cometbft.py -v
```

Without `DGI_COMETBFT_BIN` these tests skip themselves. The CometBFT job in [`.github/workflows/ci.yml`](.github/workflows/ci.yml) lists every such test file, in two parts that run at the same time. It also runs the mock evaluation on four validators with `DGI_ORDERER=cometbft`, and checks that the results equal the single-validator orderer's.

## Running with real models

Copy `configs/live.example.toml`, choose three different model families, and point each node at its provider. For the Anthropic node, install the extra and sign in:

```bash
pip install -e '.[anthropic]'
```

```bash
ant auth login   # or set ANTHROPIC_API_KEY
```

Credentials never go in config files. OpenAI-compatible nodes read their key from the environment variable named in `api_key_env`. Real runs cost money: the smoke benchmark makes about six model calls per task. Code verification runs model-written code and is **off by default**; read `src/dgi/verification/code_pytest.py` before enabling it.

### Free option: Google Colab with Ollama

`configs/colab-ollama.example.toml` runs three open-weight models from different families (Qwen3 8B, Gemma 3 4B, Phi-4-mini) on one free Colab T4 through Ollama's OpenAI-compatible API. For OpenAI-compatible nodes, `max_tokens`, `timeout` and `json_mode` can be set under `[nodes.provider]`. Reasoning models such as Qwen3 put a `<think>` block before the reply; it is stripped before parsing, but it uses up `max_tokens`, so give those nodes a larger limit. All three nodes belong to one operator on one machine, so they are not independent: verified agreement is reported as `supported`, never `reproduced`.

### When a node's setup changes

A node's provenance covers what it actually runs: its system prompts, inference settings (sampling, token limits, endpoint), the DGI source code, dependency versions and the verification policy, besides the declared model record. If any of these changed since the node was registered in `--state-dir`, `dgi run` and `dgi eval` stop and list what changed, because results from before and after are not comparable. To continue with the same ledger, add `--accept-provenance-change`: the change is recorded as a new, operator-signed provenance version. Updating the code (for example `git pull`) changes the software hash, so expect to need this after an update.

### Larger maths benchmark, in several sessions

`benchmarks/math-120.jsonl` has 120 maths tasks in six categories (antiderivatives, roots, derivatives, definite integrals, limits, expansion), 40 each at easy, medium and hard. Every answer is checked by SymPy, so no task depends on model agreement. It is generated by `benchmarks/generate_math.py` (fixed seed), which checks that every reference answer passes its verifier and every mock distractor fails it.

With real models on a free GPU it takes several hours, so an evaluation can be run in parts. With `--out`, each finished task is saved to `progress.jsonl` there, and running the same command again continues where it stopped. `--max-tasks N` stops after N new tasks and writes the report so far:

```bash
dgi eval --config configs/colab-ollama.example.toml --tasks benchmarks/math-120.jsonl --out eval-results/math-120 --max-tasks 30
```

The report adds results by difficulty and by category, and a paired comparison of the federation with `verified_best_of_3` and `single` on the same tasks, with an exact sign-test p-value. Each task row keeps every node's own answer (`node_answers`), and a *rescue rate* section shows, on the tasks the hypothesis node got wrong, how often the other model was right, compared with a second sample of the same model.

Answers are accepted in common notations, not only SymPy syntax: `7i` and `i√43` for complex numbers, `e^3`, `π/4`, `["5i", "-5i"]`, and simple LaTeX such as `\frac{1}{2}\arctan(x)`. Decimals in place of exact values are still marked wrong.

### Hard benchmark: where checks can be fooled

On `math-120` every check is complete, so whatever passes it is right, and a second model has nothing to add: Qwen3 8B with a checker (`verified_best_of_3`) got all 120 tasks. `benchmarks/hard-60.jsonl` (made by `benchmarks/generate_hard.py`) is built to show where a federation can matter. It has three tracks of 20 tasks, interleaved so a partial run still covers all three:

- **complete-check**: harder maths whose check still decides correctness (antiderivatives with partial fractions or repeated integration by parts, closed-form sums, quartics with nested radicals).
- **partial-check**: maths whose check confirms a necessary condition only. For "the smallest n such that …" the condition is checked but not minimality; for "all real roots" each listed value must be a root, but missing roots are not detected. A plausible wrong answer passes.
- **code**: a few visible tests that the nodes see; hidden edge-case tests decide the score. Needs code execution.

When both the hypothesis and the derivation pass a partial check but disagree, the federation marks the task `disputed` and accepts nothing, instead of trusting the check. The report adds a breakdown by track.

```bash
dgi eval --config configs/colab-ollama.example.toml --tasks benchmarks/hard-60.jsonl --out eval-results/hard-60
```

That skips the 20 code tasks. To include them, use `configs/ollama-code.example.toml`, which turns code execution on. Model-written code then runs in a [bubblewrap](https://github.com/containers/bubblewrap) sandbox (`[verification] code_sandbox`, the default): no network, a read-only system and only its own working directory writable. Install it with `apt-get install -y bubblewrap` and check it with `dgi check-sandbox`; a config with code execution on refuses to load if the sandbox cannot run. `code_sandbox = "none"` runs the code with resource limits only. The sandbox shares the host kernel and does not limit the number of processes, so a throwaway session with nothing private attached is still the safer place for untrusted models.

`benchmarks/nocheck-explore.jsonl` and `benchmarks/nocheck-confirm.jsonl` (made by `benchmarks/generate_nocheck.py`) are for tasks that really have no objective check ([ADR 0002](docs/decisions/0002-what-the-review-is-for.md) §4): 200 short factual questions each (60 years, 45 numbers, 55 names, 40 multiple choice), sharing no question. With no check, the federation can at best record an answer as `agreed`, when an independent derivation reproduces it. The questions and reference answers were written by hand. `benchmarks/nocheck-hard.jsonl` (made by `benchmarks/generate_nocheck_hard.py`) is one more set of 200, with the same mix, asking about less often repeated facts, for the [test on harder questions](docs/results/nocheck-hard.md). `benchmarks/nocheck-targeted.jsonl` (made by `benchmarks/generate_nocheck_targeted.py`) has 200 questions of only the kinds the pool got wrong on that set (authors, scientists, composers, chromosome counts, polyhedra and atom counts), for the [targeted test](docs/results/nocheck-targeted.md).

`benchmarks/partial-explore.jsonl` (made by `benchmarks/generate_partial.py`) has 100 maths tasks whose checks are partial, at a level the five-model pool can reach: half "the smallest positive integer n such that …" (the condition is checked, not minimality) and half "all real roots of …" (each listed value is checked, missing roots are not). It is the exploratory set of the [test on partial checks](docs/results/partial-easy.md); the confirmation set is generated after it, with the size that test fixes. That set proved too hard for the pool, so `benchmarks/partial-easier.jsonl`, made by the same generator, is the one easier set the test allows: the kinds the pool solved, with smaller numbers, and easier forms of the others ([partial-easier.md](docs/results/partial-easier.md)).

## Task format

`benchmarks/*.jsonl`, one task per line:

- `verifier`: the objective check nodes may run (`sympy_antiderivative`, `sympy_roots`, `sympy_equivalent`, `pytest`, `none`).
- `reference`: ground truth for scoring only. Never shown to nodes.
- `mock`: correct and incorrect fixture answers, used only by the mock provider.
- `category`, `difficulty` (optional): used only to break down evaluation results.
- `verifier.form` (optional, `sympy_equivalent` only): `"expanded"` requires a fully expanded answer, so restating the question does not pass.
- `verifier.answer_type` (optional, `none` only): `number`, `year`, `choice` or `name`, so that answers are compared by value rather than wording; `verifier.choices` (e.g. `"ABCD"`) limits a `choice` answer. See [design §5](docs/phase1/PHASE1_DESIGN.md#5-objective-verification-adapters).

## External dependencies and trust

What the protocol relies on outside this repository, and for what (spec §16.2 items 11 and 14):

- **drand `quicknet`**, the randomness beacon of a network whose genesis names it ([ADR 0009](docs/decisions/0009-randomness-beacon.md)). Role draws and the identity test's points take its rounds. Their unpredictability rests on drand's threshold of independent members and on BLS signatures on BLS12-381: a collusion of that threshold could know rounds early. The genesis names the chain, and every record that uses a round names the chain hash and the round. Local and mock networks, and every run in this README, use the stand-in beacon instead, which anyone who knows its seed can predict.
- **drand's HTTP relays** (`api.drand.sh`, `drand.cloudflare.com`, `api2.drand.sh`, or those `DGI_DRAND_RELAYS` names), from which validators, runners and `dgi beacon-relay` fetch the rounds a drand network waits on. A relay can withhold a round but not forge one: every round is verified against the genesis's key. Settlement needs one honest validator or relayer that can reach a relay.
- **`py-arkworks-bls12381`** (pinned), which verifies drand rounds in the state machine; `py_ecc` checks it in the tests.
- **CometBFT v0.40.1**, for ordering on more than one validator (ADR 0007).

## License

Apache 2.0. See [LICENSE](LICENSE).

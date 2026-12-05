# DGI Federation

Distributed General Intelligence Federation: an open protocol for independent AI nodes that collaborate under a shared constitution, with no sovereign authority.

- Architecture spec: [`docs/architecture/DGI_Architecture_System_Design_Specification_v0.3.md`](docs/architecture/DGI_Architecture_System_Design_Specification_v0.3.md)
- Phase 1 design: [`docs/phase1/PHASE1_DESIGN.md`](docs/phase1/PHASE1_DESIGN.md)

## Status: Phase 1 (three-node intelligence prototype)

This repository currently implements Phase 1 of the roadmap. It tests one question before any chain, governance or token work:

> Do diverse, independently operated AI nodes plus objective verification beat a single model given the same compute?

What exists:

- Three nodes (hypothesis, adversarial review, independent derivation + synthesis), each with its own operator, model, Ed25519 key and provenance record.
- Signed artifacts and checkpoints, recorded in a **local hash-chained registry** that enforces the checkpoint rules of spec §8.14 and replay protection. This registry is a stand-in for the Phase 2 chain, not a blockchain.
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

> Mock results exercise the pipeline and the metrics. They say nothing about real models.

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

## Task format

`benchmarks/*.jsonl`, one task per line:

- `verifier`: the objective check nodes may run (`sympy_antiderivative`, `sympy_roots`, `sympy_equivalent`, `pytest`, `none`).
- `reference`: ground truth for scoring only. Never shown to nodes.
- `mock`: correct and incorrect fixture answers, used only by the mock provider.

## License

Apache 2.0. See [LICENSE](LICENSE).

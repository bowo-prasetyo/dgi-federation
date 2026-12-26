# Phase 2: start here

This page is the entry point for Phase 2. It sums up what Phase 1 decided and measured, lists what Phase 1 hands on to Phase 2, and gives the conventions this repository works by. Everything it says links to the record. Where they differ, the record is right.

Written 2026-12-16, at the end of Phase 1.

## 1. Phase 1 in one page

**The question** ([design §1](../phase1/PHASE1_DESIGN.md#1-purpose)): do several independently operated, diverse AI nodes, combined with objective verification, produce better results than a single model given the same compute?

**The answer so far** ([PHASE1_RESULTS.md](../phase1/PHASE1_RESULTS.md)):
- **Yes, in one setting, when the right model takes the right role.** Fixed roles beat the best single model's checked best-of-3 on maths with complete checks: 15 to 2 on the tasks where only one side was right, p = 0.0023.
- **Mixing models as such was not shown to help.** Whether the federation beats one checked model depends on the task set.
- **No configuration accepted a wrong answer on a task with a complete check.** The check, not the federation, guarantees that.
- **Without a check, agreement between independent models is the signal:**
  - 99.6% right on easy factual questions, and 85.5% on hard ones;
  - a third independent solver cuts the wrong share further on hard questions, from 14.9% to 6.9%.

**What the protocol now is.** A local, single-writer, append-only registry (`src/dgi/registry.py`) runs every workflow:

| Area | Decision | Where |
|---|---|---|
| Roles | Task-scoped role assignment, drawn from a beacon. The default is F: paired contributor eligibility with records carried over. Amendments G and H were tried and not adopted. | [ADR 0001](../decisions/0001-task-scoped-role-assignment.md) |
| Review | With a complete check, the review only calibrates. Without one, agreement decides and the review can only veto. | [ADR 0002](../decisions/0002-what-the-review-is-for.md) |
| Acceptance | The status is evidence; a policy fixed in the ledger decides acceptance. Risk-based profiles: `default`, `reviewed`, `strict`, `high_stakes`. | [ADR 0003](../decisions/0003-status-and-acceptance.md) |
| Liveness | Silence is a liveness event, not an epistemic result. A missed deadline is checked against the ledger's height, and a liveness gate applies. | [ADR 0004](../decisions/0004-liveness.md) |
| Third solver | Under `high_stakes`, an agreed answer needs a third independent, blind solver to agree. The answers stay off the ledger until it has given its own. | [ADR 0005](../decisions/0005-third-independent-solver.md) |
| Substance | The registry recomputes every synthesis from the signed contents. It draws a third solver only for agreement it establishes itself, and works out the check outcomes of tasks without a check. | [ADR 0006](../decisions/0006-synthesis-substance.md) |

Also built and checked:
- hidden calibration sets with sealed answers (ADR 0001 §17–§18);
- full lineage declarations (ADR 0001, [f-independence-cost](../results/f-independence-cost.md));
- a sandbox for model-written code (bubblewrap; design §5).

All decisions are accepted; the index is [docs/decisions/README.md](../decisions/README.md). The architecture specification is [v0.4](../architecture/DGI_Architecture_System_Design_Specification_v0.4.md), approved 2026-12-14. ADR 0003 to 0006 postdate it; their spec changes belong in the next version.

## 2. What Phase 2 is

From the specification ([v0.4, Phase 2](../architecture/DGI_Architecture_System_Design_Specification_v0.4.md#phase-2-----minimal-dgi-blockchain)): a minimal DGI blockchain.
- **Deliverables:** a native blockchain prototype; a selected BFT consensus protocol; genesis validator configuration; node registration and activation; key rotation; capability grant and revocation; suspension, reinstatement and exit; research checkpoint recording; replay protection; audit records; explicit finality behaviour.
- **Success criterion:** "Demonstrate reliable shared authorization and tamper-evident records without putting routine AI communication on-chain."

Phase 1 left out, on purpose, as Phase 2 work ([design §7](../phase1/PHASE1_DESIGN.md#7-deliberately-out-of-scope-for-phase-1)):
- BFT consensus, validators and finality (`finality_status` is always `local_mock`);
- a manipulation-resistant randomness beacon (Phase 1 uses `local-standin-beacon`);
- suspension, reinstatement, exit and key rotation.

## 3. What Phase 1 hands on to Phase 2

These are requirements the Phase 1 decisions already assume a real ledger will meet.

1. **Validation is already a deterministic state machine.** Every operation is validated from ledger state alone and committed only if valid (`LocalRegistry._apply_entry`, and the handler table under it). Draws, replacements, grants, third-solver draws and synthesis records are all recomputed by the registry before it accepts them. This is the natural boundary for a replicated state machine: consensus orders entries, every validator applies them with the same code.
2. **Validators reproduce syntheses** ([ADR 0006 §3](../decisions/0006-synthesis-substance.md#3-what-this-closes-and-what-it-does-not)). The registry already recomputes everything except the outcomes of real objective checks, because running those needs the reference answer or hidden tests. Phase 2 must decide who may hold them: validators, a separate checker role, or sealed sets revealed after the run (ADR 0001 §18).
3. **Validators agree on time** ([ADR 0004 §5](../decisions/0004-liveness.md#5-consequences)). Deadlines are ledger heights. Missed deadlines are recorded by anyone and checked against the height, so agreeing on heights means agreeing on silence. Phase 1 advances the height with stand-in beacon rounds.
4. **A real beacon** ([ADR 0001 §9](../decisions/0001-task-scoped-role-assignment.md)). Anyone who knows the stand-in's seed can compute future rounds.
5. **Unsigned, recomputed operations.** Several operations need no signature because the registry recomputes them: role assignments, missed deadlines, third-solver draws and synthesis records. Under BFT, any validator or client may submit them, and duplicates must be idempotent. They already are: identical content is the same operation id.
6. **The first synthesis counts.** Records update only from a workflow's first synthesis, so ordering decides which one that is. Validators must order a forged submission the same way, and ADR 0006 now refuses one.
7. **Ledger format.** ADR 0004 and ADR 0006 changed payloads, so older ledgers do not replay. No recorded result depends on an old ledger: every result is replayed from recordings.
8. **Attested operator independence** is still open ([ADR 0001 §7, §10](../decisions/0001-task-scoped-role-assignment.md)). Phase 1 independence is declared only, and one person runs every operator in the test pools.

## 4. A suggested first task

**An ADR for the consensus boundary: what is replicated, and what stays local.** Concretely:
- split `LocalRegistry` into a deterministic state machine (validate and apply an ordered entry) and an ordering layer (heights, hashes, finality);
- choose the consensus protocol for the prototype (for example an existing BFT engine behind an ABCI-style interface, or a simulated multi-validator network in one process first);
- state what finality means for each operation class;
- decide where the reference answers for real checks live (item 2 above).

Proposed and accepted as [ADR 0007](../decisions/0007-consensus-boundary.md) (accepted 2026-12-17, as a design). Build step 1, part 1, the single-validator orderer, is recorded in its §13, and part 2, forced inclusion on a simulated network, in its §14. Build step 2, part 1, the state machine behind four CometBFT v0.40.1 validators as local processes, is in its §17 (proposed, with its build); Amendment 6, the block interval as a consensus parameter, is in its §18 (accepted 2026-12-18, built with it); part 2, the workflows on four validators, is in its §19 (accepted 2026-12-18, built with it), the round attack with real votes in its §20 (accepted 2026-12-18, built with it), and recovery on CometBFT in its §21 (Amendment 7, accepted 2026-12-19, built with it). Amendment 4 (§15, accepted 2026-12-18, built): the end of a workflow closes its roles, and expired grants leave the index of open roles. Amendment 5 (§16, accepted 2026-12-18, built): recovery when no validator holds the last extended commit, by a recovery certificate, so no block is made without forcing. Its Revision 1 (§16.7, accepted 2026-12-18, built): no recovery while any validator can produce the extended commit.

The first build would run the existing test suite and replays unchanged through a single-validator engine, then several validators. Fix the test conditions before the run, as every Phase 1 change did.

## 5. How this repository works

- **Docs:** plain, precise English. Every result page records its rule, fixed before the run, and is changed afterwards only to add results.
- **Decisions:** an ADR per decision, proposed in a pull request and accepted by the owner after its check. Amendments are numbered sections inside the ADR.
- **Tests and checks:** `python -m pytest -q` must pass. `ruff check src` findings may not grow. Every protocol change gets a test that fails on the code before it.
- **Model answers are recorded once and replayed:**
  - record on Kaggle with the cell in [docs/kaggle/real-pool-experiment.md](../kaggle/real-pool-experiment.md), on a T4, for a few hours per set;
  - replay on GitHub Actions (**Replay a recording**, `.github/workflows/replay.yml` and `.github/scripts/replay.sh`).
  - The replay's inputs are `kaggle_notebook` or `recording_url`, `recording`, `set`, `pool`, `configurations`, `code_execution`, `acceptance_policy`, `pair_ceiling`, `third_solver`, `sealed_answers`, `warm_up_notebook`, `warm_up` and `ref`. Kaggle credentials are repository secrets (`KAGGLE_USERNAME`, `KAGGLE_KEY`); never put them in files.
  - To show a change keeps honest results, replay the same inputs on `main` and on the branch, and compare the report tables.
- **Commits and pull requests:**
  - no model identifiers in commits, pull requests or code;
  - each pull request is opened from its own `claude/...` branch and watched until CI passes;
  - only the owner approves and merges.
- **Pools:** `configs/colab-pool.example.toml` (five nodes) and `configs/colab-pool6.example.toml` (six, adding OLMo 2), with lineage declared from model cards. Mock pools for tests: `configs/pool-mock.toml`, `configs/genesis-mock.toml`.
- **The state machine's code** was split out of `src/dgi/registry.py` by domain, in pull requests that only moved code, on 2026-12-24:
  - `registry.py`: `StateMachine` (`apply`, `check`, the block lifecycle, retirement, the handler table, roles with a deadline, the queries);
  - `local_registry.py`: `LocalRegistry`, the registry as its clients see it;
  - `reports.py`: the settlement report, read from committed state outside consensus;
  - `state.py`: the state types (`RegistryState`, `WorkflowState`, `NodeRecord`) and their change tracking;
  - `operations.py`: the operation builders (`build_*`) and the helpers for what they carry;
  - `rules/`: the operation handlers by domain, each a class mixed into `StateMachine`:
    - `rules/roles.py` (`RoleRules`): workflow registration, role assignment, withdrawals, third-solver draws, syntheses, checkpoints;
    - `rules/commit_reveal.py` (`CommitRevealRules`): requesters, checkers, answers, reveals, attestations;
    - `rules/calibration.py` (`CalibrationRules`): suppliers and calibration sets;
    - `rules/settlement.py` (`SettlementRules`): what happens at a height with no operation (deadlines, missed answers) and settlement;
    - `rules/__init__.py`: what they share (`RegistryError`, `operation_id`, the identifier rule, shared constants);
  - `validators.py`, `nodes.py` and `beacon.py`: the rules for the validator set, the node lifecycle (with node registration) and the beacon.

  `registry.py` re-exports what moved, so existing imports keep working; `LocalRegistry` and the report import `registry.py`, so it loads them on first use. New code imports them from their own modules. A test that patches a constant must patch it in every module that reads it. A pull request that only moves code is checked with `python scripts/check_move.py --base origin/main <every file it moves code from or to>`: every top-level statement and every method, other than imports and docstrings, must be unchanged, compared as a syntax tree with relative imports resolved; a method may move between classes, a change to a class itself is listed for review, and so is a new unit named with `--allow-new`.
- **Benchmarks** are generated by the scripts in `benchmarks/`, with fixed seeds, and checked by tests for reproducibility and overlap.

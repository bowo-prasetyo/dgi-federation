# A third independent solver for agreed answers: the test

[ADR 0005](../decisions/0005-third-independent-solver.md) lets `high_stakes` accept an agreed answer only when a third independent solver, blind to both answers, agrees. This page records the test ADR 0005 §5 fixed before it ran.

**Status: all three conditions met; ADR 0005 accepted by the owner.** `high_stakes` keeps `agreed: third_agrees`. Run 2026-12-16.

## Runs

GitHub Actions, *Replay a recording*, on `claude/third-solver`: configuration F, 20 seeds, `high_stakes` registered by every workflow. No new model calls: the third solver's answer is the drawn node's recorded answer.

| Run | Recording | Set | Pool |
|---|---|---|---|
| #27 | `pool-cache-nochecktargeted-pool6` (`notebook63f0a7c380`) | nocheck-targeted: hard factual questions, no check | 6 |
| #28 | `pool-cache-nocheckconfirm-pool6` (`notebook3d25191a82`) | nocheck-confirm: easy factual questions, no check | 6 |

Runs #23–#26 did not test the rule: the replay script refused `high_stakes` (#23, #24), and then the experiment command ignored `--acceptance` and ran the default policy (#25, #26). Both are fixed, and `tests/test_replay_script.py` now requires a third solver to be asked.

## The test (hard factual set)

In every workflow the experiment also scores what the default policy would have accepted from the same record: the same draws and statuses. Pooled over the 20 seeds (means per seed shown):

| | Accepted per seed | Right | Wrong | Wrong share |
|---|---|---|---|---|
| default, same records | 35.65 | 30.35 | 5.3 | 14.9% |
| `high_stakes` (third solver) | 18.76 | 17.46 | 1.3 | 6.9% |

| Condition, fixed before the run | Result | Met |
|---|---|---|
| 1. The wrong share under `high_stakes` is at most half the default's (≤ 7.4%) | 6.9% | **yes** |
| 2. `high_stakes` keeps at least half the default's right answers (≥ 15.2 per seed) | 17.46 (57.5%) | **yes** |
| 3. The floor: no more right and no more wrong answers than the default, and nothing the default would not accept | 0 accepted beyond the default in the evaluation run; holds by construction in every workflow (`third_agrees` accepts only where the default does) | **yes** |

Condition 1 holds with little margin, as in the analysis that led to it (ADR 0003 §7.4).

## Description

| | Hard set | Easy set |
|---|---|---|
| Agreed answers per seed | 35.65 | 173.95 |
| Confirmed by the third solver | 18.75 (52.6%) | 164.4 (94.5%) |
| Default: right / wrong accepted per seed | 30.35 / 5.3 | 172.95 / 1.0 |
| `high_stakes`: right / wrong accepted per seed | 17.46 / 1.3 | 164.2 / 0.2 |
| Wrong share: default → `high_stakes` | 14.9% → 6.9% | 0.57% → 0.12% |
| Model calls per seed: 600 for three roles → | 635.65 (+6%) | 773.95 (+29%) |
| Roles moved on without an answer (all roles, ADR 0004), per seed | 5.8 | 0.55 |
| Replay verified | yes | yes |

- **The third solver removes about three wrong answers in four** on the hard set (5.3 to 1.3 per seed) and four in five on the easy set, at the cost of four right answers in ten on the hard set and one in twenty on the easy one.
- **The workflow replay agrees with the analysis.** The analysis over all pairs (ADR 0003 §7.4) gave 20.2% → 9.5% and 53.3% kept; with the draw and F choosing the nodes, 14.9% → 6.9% and 57.5% kept.
- **It costs a fourth model call only where it is used**: on agreed answers under `high_stakes`. Workflows under other policies are unchanged.
- **It is not a guarantee.** About one accepted answer in fifteen on the hard set was still wrong. A third small model can share the other two's mistake.

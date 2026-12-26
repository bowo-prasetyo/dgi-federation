# ADR 0006: The registry recomputes every synthesis from what the nodes signed

- **Status:** **Accepted** (2026-12-16), by the owner, after its check. Built. Its check (§6) **met all three conditions**: every forgery is refused (the forged third-solver agreement was accepted on the code before), real recordings replay with identical results, and checks run again differ in 0 recorded outcomes ([synthesis-substance.md](../results/synthesis-substance.md)).
- **Date:** 2026-12-16
- **Spec sections:** §4.5 (verification), §4.7 (statuses), §8 (the ledger)
- **Related:** [ADR 0001](0001-task-scoped-role-assignment.md) §8 (synthesis as a computation anyone can submit) and §18 (sealed scores, which already work this way), [ADR 0003](0003-status-and-acceptance.md) (acceptance), [ADR 0005](0005-third-independent-solver.md) (the third solver, whose gap the owner found)

## 1. Context

Synthesis is a computation, not a model call, and anyone may submit it (ADR 0001 §8). The registry checked a submitted record's **provenance**:
- each input is a checkpoint of the workflow;
- each was produced by the node holding that role;
- each content hash matches its checkpoint;
- the acceptance decision follows from the record's own fields.

It did not check the record's **substance**. The registry never read what the nodes signed, so every field derived from their answers was taken on trust: the candidate and accepted answer, `derivation_agrees`, the effective review verdict, the status, and the third solver's answer and agreement (ADR 0005).

The owner found the sharpest case. Under `high_stakes`, one recorded field, `corroboration.agrees`, decides acceptance:
1. the third solver signs a wrong answer;
2. a submitted record claims it gave the candidate answer and sets `agrees: true`;
3. the registry accepts the record, because the acceptance recheck trusts that field.

It was reproduced on the code before this ADR: the forged record was accepted, and its answer recorded as accepted.

The defence until now was reproduction: anyone holding the artifacts can recompute a synthesis (`reproduce_synthesis`). Nothing ran it automatically, and only the first synthesis of a workflow counts, so a forged first submission would stand.

Sealed scores (ADR 0001 §18) already avoid this. Their payload carries the signed answers; the registry checks each against its node's content hash, then computes the score itself.

## 2. Decision

1. **A synthesis payload carries the signed content of every input:** hypothesis, derivation, review and, when drawn, the third solver. The registry refuses the payload unless each content's hash is the one its node signed in the ledger.
2. **The registry recomputes the record and requires an exact match.** It runs the same synthesis function the workflow runs (`synthesis_from_contents`: deterministic code, no models) on those contents, the ledger state and the recorded check outcomes. Every field must come out the same: answers, agreement, the effective review verdict, the third solver's answer and agreement, the status, the limitations and the acceptance decision. Otherwise the record is refused, and the fields that differ are named.
3. **A workflow registers how its answers are compared** (`comparison`): the verifier's comparison fields only (`type`, `variable`, `answer_type`, `choices`), fixed before any answer exists. Agreement depends on them, and the task hash does not cover them. Never the reference answer or hidden tests.
4. **One thing stays recorded, not recomputed: the objective check outcomes.** Running a check needs the reference answer or hidden tests, which nodes never see, and code checks need a sandbox and a named checker environment. The registry takes the outcomes as recorded and recomputes everything else from them.
5. **Anyone with the tasks runs the checks again** (`reproduce_checks`):
   - every evaluation report states how many recorded outcomes differ (must be 0);
   - `dgi verify-ledger --tasks` does the same for a persisted ledger, and fails on any difference;
   - the replay workflow runs it on the sealed-answer ledger.

## 3. What this closes, and what it does not

| A forged... | Before | After |
|---|---|---|
| third-solver agreement (the reported case) | accepted | refused: the record does not follow from the signed contents |
| hypothesis or derivation answer | accepted | refused |
| review verdict | accepted | refused |
| content the node did not sign | refused only if the hash was also forged | refused: each content must match its checkpoint |
| check outcome, with a record consistent with it | accepted | **still accepted by the registry**; caught by running the checks again (§2 item 5) |

The last row is the remaining gap, stated rather than hidden. In Phase 2 each validator would run the checks before finalising. That needs a decision on who may hold the reference answers, which this ADR does not make.

## 4. Alternatives considered

- **Check only the third solver's answer against its artifact.** It closes the reported case but leaves every other content-derived field open, and an `agrees` bit can be forged even with the true answer: agreement needs a comparison, so it has to be recomputed.
- **Give the registry the tasks and let it run the checks.** It would close the last row, but it puts reference answers and hidden tests where every node can read them, and makes ledger validation depend on a checker environment.
- **Keep reproduction off the ledger.** That is what we had: correct only if someone reproduces, and the first submission counts.

## 5. Consequences

- **Synthesis payloads grow** by the contents of their inputs, a few kilobytes.
- **Registrations carry `comparison`.**
- **Ledgers written before this ADR do not replay.** No ledger behind a recorded result is affected: results are replayed from recordings.
- **Statuses and acceptance are unchanged.** The record is computed by the same code as before. The workflow now compares answers through the registered comparison fields, which are the only verifier fields comparison ever read.
- **ADR 0005 could be accepted once this was in;** it was, with this ADR. Before this ADR its rule rested on a field the registry trusted.

## 6. Check, fixed before it runs

1. **The forgeries are refused.** `tests/test_synthesis_substance.py`:
   - a forged third-solver agreement, a forged hypothesis answer, a forged review verdict and tampered contents are each refused;
   - the honest record is accepted;
   - a forged check outcome is accepted by the registry and caught by running the checks again.

   The forged agreement is shown to be accepted on the code before this ADR.
2. **Real recordings give exactly the same results.** Each recording is replayed on this ADR's code and on main, with the same inputs:
   - **math-confirm3:** configurations A, F and H, 20 seeds, the math-confirm warm-up, under `default`;
   - **nocheck-targeted:** configuration F, 20 seeds, under `high_stakes`, with sealed answers.

   The experiment tables and the evaluation results must be identical, apart from the new line on checks run again.
3. **Every replay verifies,** and checks run again differ in 0 recorded outcomes: in the evaluation reports, and in `verify-ledger --tasks` on the sealed ledger.

## 7. Amendment 1: a third solver only for established agreement

- **Status:** **Accepted** (2026-12-16), by the owner, after its check. From the owner's finding. Built. Its check (§7.4) **met all three conditions**: a forced draw without agreement is refused (it was accepted before, and let a missed deadline be charged to a node never asked), honest replays are unchanged, and checks run again differ in 0 outcomes ([synthesis-substance.md](../results/synthesis-substance.md#amendment-1)).

### 7.1 Context

The workflow asks for a third independent solver only when its synthesis is `agreed` (ADR 0005). The registry did not check that. `assignCorroboration` is unsigned and anyone may submit it, and the registry only checked:
- the policy asks for a third solver;
- the three roles are recorded;
- none was drawn yet.

So a direct caller could force a draw on any finished workflow under `high_stakes`. It did not reopen the acceptance forgery: §2 recomputes the final record, and `third_agrees` matters only on the `agreed` route. But it could manufacture liveness events. The node drawn holds a grant it is never asked to use. Once its deadline passes, anyone can record a missed deadline against it, and that counts in its liveness record (ADR 0004).

Reproduced on the code before this amendment: a forced draw on a workflow whose nodes all disagreed was accepted. A missed deadline was then recorded against the drawn node (`node-c`), which was never asked to answer.

### 7.2 Decision

> **Items 1 and 2 are replaced by [ADR 0005 §6](0005-third-independent-solver.md) (Amendment 1, built and accepted 2026-12-26).** The contents showed the third solver both answers. The draw now carries the requester's signed claim, and the first synthesis proves it. A node that was never asked is still not charged.

1. **`assignCorroboration` carries the signed contents** of the hypothesis, derivation and review. Each must be the content its role's holder signed (its checkpoint's content hash).
2. **The registry draws a third solver only if those contents establish agreement.**
   - The task must have no objective check (registered comparison type `none`). Only then can answers be `agreed`.
   - The registry works out both check outcomes from the answers alone, recomputes the synthesis the workflow would record without a third solver, and requires its status to be `agreed`.
   - Otherwise the draw is refused, and no grant is issued.
3. **Tasks without a check: the registry works out the check outcomes in synthesis too, never taking them from the record.** Without an objective check, the outcome is `not_applicable` (or `failed` for an empty answer). It follows from the answer alone and needs no reference answer. This closes §3's remaining gap for these tasks: a record built on a forged outcome is refused. Tasks without a check are where `agreed`, and so the third-solver route, apply. That route now rests on nothing taken on trust.
4. **Check outcomes stay recorded only where a real check exists.** There, reproduction covers them (§2 item 5).

### 7.3 Consequences

- Correct draws behave as before: the workflow already asked only for agreed answers.
- `assignCorroboration` payloads grow by three contents.
- Ledgers written before this amendment do not replay. Recorded results are unaffected.

### 7.4 Check, fixed before it runs

1. **The new rules hold in tests.** In `tests/test_synthesis_substance.py`:
   - a forced draw on a workflow that is not agreed is refused, and no node is charged;
   - a draw with tampered or missing contents is refused, and the honest draw is accepted;
   - a draw on a task with an objective check is refused;
   - a record built on a forged check outcome, for a task without a check, is refused.

   The forced draw is shown to be accepted on the code before this amendment.
2. **Honest results are unchanged.** nocheck-targeted is replayed on this amendment's code and on main with the same inputs: configuration F, 20 seeds, `high_stakes`, sealed answers. nocheck-confirm is replayed the same way under `default`. Every table must be identical.
3. **Every replay verifies,** and checks run again differ in 0 recorded outcomes.

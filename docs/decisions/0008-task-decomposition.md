# ADR 0008: Splitting a task across members

- **Status:** **Proposed** (2026-12-18). Not built. To be built after Phase 2's consensus work (ADR 0007), on the state machine it defines.
- **Depends on:** [ADR 0007](0007-consensus-boundary.md): every step here is a state-machine operation, and its Amendment 4 (§15) is what ends a whole tree at once.
- **Date:** 2026-12-18
- **Spec sections:** §4.3 (independence and correlation risk), §4.5 (verification), §4.7 (statuses), §8.13 and §8.14 (checkpoints and their `parents`)
- **Related:** [ADR 0001](0001-task-scoped-role-assignment.md) (the draw), [ADR 0002](0002-what-the-review-is-for.md) (what a review is for), [ADR 0003](0003-status-and-acceptance.md) (status and acceptance), [ADR 0004](0004-liveness.md) (liveness), [ADR 0005](0005-third-independent-solver.md) (a role drawn only when needed), [ADR 0006](0006-synthesis-substance.md) (the registry recomputes what it records)

## 1. Context

Today every task runs as one workflow. The draw gives the whole task to one hypothesis node, one derivation node and one reviewer, with a third solver and a synthesis where ADR 0005 and ADR 0006 call for them. No node works on part of a task. The spec mentions decomposition only inside verification: "claim decomposition into testable propositions" (§4.5, step 1).

Splitting a task into smaller sub-tasks, each run by different members, would let the network take tasks too large for one node, spread the work, and show each node only its part. Some existing pieces fit: a registration carries a `workflow_type`, a checkpoint names its `parents`, and each workflow has its own draw.

Five things make it harder than running more workflows:

1. **A bad split can make every piece pass while the whole is wrong.** A split that leaves out a case, or changes the question, gives pieces that are each answered correctly and an answer to the parent task that is not. Checking the pieces does not check the split.
2. **Most sub-tasks have no answer key.** The requester supplies a check for the task it registers, not for pieces someone else invents. A check written by the splitter is only as good as the splitter.
3. **Independence must hold across the tree, not only inside each workflow.** An operator that holds several pieces, or a piece and the review of the split, has more influence than the draw meant to give it.
4. **Order and liveness.** A piece that needs another piece's output waits for it, and a stall in one piece stalls everything after it.
5. **Records and capacity.** A wrong composed answer cannot be pinned on one piece, and a split task holds many more roles at once under the cap `G_max` (ADR 0007 §10.6.3 item 11).

## 2. Decision

This ADR adds the smallest form of decomposition that keeps the parent task's own check as the final judge. It applies only to tasks whose parent answer has a complete objective check.

1. **A new workflow type, `decomposed`.** The requester registers a task as usual, with its check, and chooses this type. The registration also fixes the largest number of sub-tasks it allows (at most `D_max`, a network parameter; 8 to start) and what happens if no split is accepted: `fallback: whole` (the task runs as an ordinary workflow) or `fallback: none` (the workflow ends `insufficient`).

2. **A drawn decomposition role.** The draw (ADR 0001) gives one node the role `decomposition`. It sees the parent task, but not the check's reference answer, and submits a **plan**:
   - the sub-tasks, each with its text, its kind and its expected answer form;
   - the dependencies between them, as a directed acyclic graph: a sub-task may take the outputs of earlier ones as input;
   - how the outputs make the parent answer, written as a **composition instruction**.

   The state machine checks only the plan's form: no more sub-tasks than the registration allows, every dependency names an earlier sub-task, the graph has no cycle, every kind is one the network lists, and every field is within its size limit. A plan that fails any of these is rejected (result code 1) and the role moves on, as for a missed deadline (ADR 0004).

3. **An adversarial review of the split.** Once a plan is recorded, the draw gives the role `split_review` to a node of another operator. It sees the parent task and the plan, and answers one question: would correct answers to these pieces, combined as the plan says, answer the parent task as asked? Its verdict is `accept` or `reject`, with its reason. A rejection draws a new decomposer, at most twice in all. If no plan is accepted, the registration's `fallback` applies.

4. **Each sub-task runs as a child workflow.** When a plan is accepted, the state machine registers one child workflow per sub-task. A child's id is derived from the parent's id and the sub-task's index, so every replay registers the same children. A child is registered when its dependencies have produced their outputs, and its task text then includes those outputs. Each child has the normal roles and draw (hypothesis, derivation, review, and a third solver where its policy calls for one). A child may not be decomposed again.

5. **Independence across the tree.** Inside each child, the existing rules hold. Across the tree:
   - the decomposer's operator and the split reviewer's operator hold no other role in the tree;
   - the composer's operator (item 6) holds no role in any child;
   - the draw prefers, among eligible operators, those that hold the fewest roles already in the tree, so pieces spread over as many operators as the pool allows.

   The preference is part of the draw's ranking and is recomputed by the state machine, like every other draw.

6. **A composition step, judged by the parent's own check.** When every child has an output, the draw gives the role `composition` to one node. It gets the parent task, the plan and the children's outputs, follows the composition instruction, and submits the parent answer as a checkpoint whose `parents` name the children's final checkpoints. The parent answer then goes through the parent task's own check and an ordinary adversarial review. The parent's status comes from that check and that review, as for any workflow (ADR 0003). **A bad split therefore shows as a parent that fails its check, not as a wrong answer that is quietly accepted.**

7. **What a child passes on.** A child passes its candidate answer on to its dependents and to the composition if its synthesis names one (ADR 0003): today, a child that ends `supported`, `reproduced` or `agreed`, or `refuted` with a derivation that passed its check. A child whose status names no candidate (`disputed`, `inconclusive`, or `insufficient`) has no output, and the parent ends `insufficient`. A child's own acceptance under a policy is recorded, but it decides nothing: only the parent's check decides.

8. **Only the requester's check counts as a check.** The plan may give a sub-task a check, for example a test a piece of code must pass. Such a check was written by the decomposer, so it is run and recorded, but it counts as partial evidence at most, never as a complete check.

9. **Records.** In this first form, no role in a decomposed tree enters a quality record. A wrong parent answer cannot be pinned on one piece, the composer or the split, and scoring the pieces against checks the decomposer wrote would let the decomposer score others. Every role counts in the liveness record as usual (ADR 0004). A later ADR may score roles in a tree once there is evidence of how to share the blame.

10. **Liveness.** Each role in the tree has its own deadline, and silence moves it on, under ADR 0004. A child waits only for the children it depends on, so independent pieces run at the same time. A child that finds no replacement for a role ends `insufficient`, and so does its parent. Under ADR 0007 Amendment 4, the end takes effect at `end_block`: every grant still active anywhere in the tree is closed and leaves `open_grants`.

11. **Capacity.** A tree opens roles only for children whose dependencies are met, so it holds at most about three roles per runnable child at once, plus one for the decomposer, split reviewer or composer. Roles in a tree count under `G_max` like any other. An assignment that would exceed the cap is refused (`CODE_AT_CAP`) and waits, as now.

12. **Every step is a state-machine operation.** Submitting a plan, its review, a composition and every child's operations are ordered and applied under ADR 0007. Registering children, the draws and the tree's end are computed by the state machine from the ledger, not carried in operations, so every validator computes the same tree and the same app hash.

## 3. Alternatives considered

- **No decomposition.** It keeps the system simpler, but large tasks stay out of reach, and every node sees every whole task.
- **The requester supplies the split.** The requester knows its task, but a fixed split makes the requester a trusted authority over how its task is answered, and a bad split would pass unchallenged. A requester can still suggest a split in the task text; the decomposer and the split reviewer decide whether to use it.
- **Decomposition without a parent check.** Each piece would be checked or agreed and the composed answer accepted on that basis. Context item 1 rules this out: correct pieces from a bad split give a wrong whole, and nothing would show it. A later ADR may extend decomposition to tasks without a complete check, for example by having the composed answer agreed by a whole-task solver. That needs its own test.
- **Recursive decomposition.** Letting a child be split again multiplies roles and makes failures harder to trace. It can be added once one level is shown to work.
- **The state machine composes the answer itself.** This works only for compositions the state machine can compute, such as a sum or a concatenation. A drawn composer covers the general case, and the parent's check judges its answer either way.

## 4. Consequences

- **Larger tasks become possible.** No node needs to take the whole task, except the decomposer, the split reviewer and the composer, who see the task but do not solve it.
- **Confidentiality, as a side benefit.** A child node sees only its piece and the outputs it depends on, not the whole task. This is a benefit, not a guarantee: the decomposer, the split reviewer and the composer see everything, and pieces can reveal the whole.
- **More model calls and more time.** A task split into n pieces takes about 3n + 4 roles instead of three or four. Dependencies add latency.
- **A narrow start.** Only tasks with a complete objective check qualify. These are the tasks where splitting is least needed for correctness, but where it can be tested safely.
- **Small pools.** With few operators, the independence rules across the tree may leave no eligible node for some role. The role then finds no replacement and the tree ends `insufficient`, which is the honest outcome.
- **Ordinary workflows are unchanged.** Their records, draws and ledgers stay the same.
- **Spec.** The next spec version should list the workflow type, the roles `decomposition`, `split_review` and `composition`, the plan, and the links between parent and child workflows.

## 5. Test, fixed before it runs

A new benchmark set of **decomposable tasks with complete objective checks**: each task has several parts that can be answered separately and combined, such as multi-part calculations and short programs with tests. It holds at least 100 tasks. The set and its checks are fixed and published before the first run.

Each task is run twice in replays of configuration F over 20 seeds, once as an ordinary workflow and once as `decomposed` with `fallback: none`. A third run uses a **faulty decomposer**: in every plan, a fixed fault is injected by the harness (a part dropped, a part's question changed, or a composition instruction that leaves out a part), chosen in turn by task index. Pooled over the 20 seeds, decomposition is kept if all four hold:

1. **No wrong answer gets through.** In the faulty-decomposer run, no parent answer is accepted that the requester's check marks wrong. Every faulty plan is either rejected by the split reviewer or gives a parent that fails its check or ends `insufficient`.
2. **The split review catches faults before the work.** In the faulty-decomposer run, the split reviewer rejects at least half of the faulty plans, so most bad splits cost no child work.
3. **It completes nearly as often.** In the honest run, the share of tasks with an accepted parent answer is at most 10 percentage points below that of the ordinary run.
4. **Every rule holds and every replay agrees.** No tree breaks an independence rule of §2 item 5. Every run passes with `DGI_CHECK_APP_HASH=1`, and a replay of every ledger gives the same results and app hash.

The time to an accepted answer, the number of model calls, and how much of each task the largest piece holds are described, not tested. If the decision fails, the workflow type stays as an option that no default enables, and the results say which condition failed.

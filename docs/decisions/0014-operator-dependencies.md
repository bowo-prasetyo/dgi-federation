# ADR 0014: What operators depend on, and how diverse the validators are

- **Status:** **Accepted** (2026-12-27), by the owner, as a design, with the recommended answers to the five decisions of §8. Proposed on 2026-12-27. Step 1 (§3.1) is built, and its build record (§10) is accepted. Step 2 (§3.2) is built, and its build record (§11) is accepted.
- **Depends on:** [ADR 0007](0007-consensus-boundary.md) §34 (validators in the state, declared affiliations, the cap), [ADR 0011](0011-gateways-on-the-ledger-and-the-network.md) (gateways), [ADR 0013](0013-artifact-availability.md) (copies at gateways of different operators; its §7 item 3 announced this part)
- **Date:** 2026-12-27
- **Spec sections:** §9.6 (dependency registry), §6.5 (declared, attested, challenged), §4.3 and §4.7 (independence and statuses), §16.4 tests 1 and 2, and the last two deliverables of Phase 4
- **Related:** [ADR 0001](0001-task-scoped-role-assignment.md) §4.4 and §7 (constraints of the draw, declared independence), [ADR 0005](0005-third-independent-solver.md) (the third solver)

## 1. Context

Many rules here ask for *different operators*: the two solvers, the reviewer, the checkers, the gateways that hold copies, the validators under the cap. Each compares operator ids. Two ids can belong to one owner, and two owners can depend on one cloud.

The ledger already has a place to say so. Since ADR 0007 §34, an operator can declare a group, a region and a provider (`declareAffiliation`), and the validators can put an operator in a group (`proposeAffiliation`). This ADR is about what those statements change, and what is missing from them.

These are two different questions, and they need different answers:

- **Common control:** one party decides for both. Then their agreement proves nothing, and they count as one.
- **A shared dependency:** two parties use the same host or service. They still think and decide apart, but they can fail together.

## 2. What was found

Each case was run on the present code.

1. **A declared group changes nothing but the validators' cap.** The five solving operators of the mock pool and both checker operators all declared the same owner. A workflow then ended as `reproduced`, with its two solvers recorded as *established as independent*. Its outcomes were settled by two checkers of that same owner.
2. **Copies can all be with one owner.** Three gateways' operators declared one group and one provider. A contribution with two copies among them was accepted, and no report mentioned it.
3. **A gateway may serve its own group's solver.** A gateway's operator may run no nodes, because it can read hypotheses before the review (ADR 0011 §3.1 item 7). An operator of the same declared group may.
4. **An operator undoes the validators' finding alone.** More than two thirds of the power put an operator in a group. Its own next declaration took it out again.
5. **Anyone can join anyone's group.** No member has to agree. With five equal validators, one that joined another's group uninvited blocked a raise of the other's power that was accepted without it.
6. **What isn't said isn't seen.** Of four equal validators, three declared `Hetzner`, `hetzner` and `Hetzner Online`, and the fourth nothing. The report showed three providers with a quarter each, and flagged nothing. The spec says that undisclosed dependencies must not be treated as absent (§9.6).
7. **The report covers validators only.** Nothing says what stops if a provider fails: whether blocks go on, which artifacts are lost, whether roles can still be filled.
8. **Without validator operators in the genesis, nobody can declare anything.** The operation is refused.

## 3. Decision

### 3.1 Step 1: one owner counts as one

1. **A group means common control, and only that.** ADR 0007 §34.3 item 6 also allowed "infrastructure" as a reason. That moves to §3.2. An operator is in one group at most, and one without a group stands alone.

2. **How an operator gets into a group, and out:**

   | Step | Who decides |
   |---|---|
   | Start a group under a name not in use | the operator |
   | Join a group that has members | the operator, with the signature of a member's operator |
   | Be put in a group, moved, or taken out | more than two thirds of the validators' power (a *finding*) |
   | Leave by its own word | not possible |

   An admission stands until the validators find otherwise. Otherwise an operator could step out before each piece of work. The signature of a member stops strangers from joining. This matters more once a group is drawn as one (item 3), since a stranger's nodes could then take the members' turns.

3. **Wherever a rule asks for different operators, it asks for different groups:**

   | Rule | Today compares | Then |
   |---|---|---|
   | The draw: derivation and review apart from the hypothesis, all apart in `strict` | operators | groups |
   | The draw's lottery | one ticket for each operator | one for each group |
   | Enough operators to draw from (contributor and liveness minimums) | operators | groups |
   | Replacements and the third solver | operators not used yet | groups not used yet |
   | `established as independent`, for `reproduced` and `agreed` | operator, model family, lineage | and group |
   | Checkers: not of a solver's operator, and enough that agree | operators | groups |
   | Receipts for copies, and the most `copies` a policy may ask for | operators | groups |
   | `min_validator_operators` | operators | groups |
   | A gateway's operator runs no nodes | the operator | its group, checked when a policy is proposed |

   What counts *against* an operator stays with that operator: missed roles, false claims, missed reveals. A group isn't punished for a member.

4. **Later news doesn't rewrite finished work.** A draw uses the groups at its height. Independence is fixed when the last role closes, and is kept with the workflow. So a requester can always compute the same status as the ledger, and nobody can change a status by declaring something at the end.

5. **Each result says how good the evidence is** (spec §6.5). For a pair of operators, the first that applies:

   | Level | When |
   |---|---|
   | `challenged` | a finding about either is proposed and still open |
   | `attested` | the validators have made a finding about both, which may be "stands alone" |
   | `declared` | both have said so themselves |
   | `undeclared` | one of them has said nothing |

   A finding carries the hash of its evidence, as incident records do. Today every result says `declared`, even where nobody declared anything. The level is recorded, and changes no status, except where the genesis asks for declarations (§8 item 3).

6. **Any registered operator may declare**, also where the genesis names no validator operators. Findings need validators.

**A network where nobody declares a group gives the same results as today.** Only the evidence level reads differently.

### 3.2 Step 2: shared dependencies, and what fails with them

7. **A declaration lists dependencies by kind**, in place of the free text for region and provider:

   | Kind | Example |
   |---|---|
   | `hosting` | `hetzner.com` |
   | `region` | `de` |
   | `network` | `as24940` |
   | `dns` | `cloudflare.com` |
   | `keys` (key management or identity) | `aws.amazon.com` |
   | `software` (who builds what runs) | `github.com` |
   | `model_api` | `anthropic.com` |

   - Names are lower-case identifiers. For a company it is its domain name, so that two spellings are rarer. A finding can correct one.
   - A kind can say `none`. **A kind that is left out is undisclosed**, and an operator may leave it out for its security.
   - A declaration is for the whole operator. One that uses two hosts depends on both.

8. **`dgi dependencies`** reports, from the blocks, for validators, gateways and nodes together. For each name of each kind, it says what happens if everything that depends on it fails at once:

   | Question | Fails when |
   |---|---|
   | Do blocks go on? | two thirds of the power or less are left |
   | Can new work be recorded? | too few gateways are left for the policy's copies |
   | Which artifacts of open workflows are gone? | every gateway that signed for one is among them |
   | Can roles be filled? | too few groups are left for a draw |

   Each is answered twice: with what was disclosed, and **as if every undisclosed operator were there too**. The second is the worst case, and is what keeps silence from looking like diversity.

9. **Monitoring.** The report exits with 1 if one failure stops something above, so that it can run on a schedule. `--since HEIGHT` adds what changed: who joined which group, what the validators found, what is challenged, and how the shares moved. `dgi validators` uses the same names, and shows the undisclosed share. No score is computed (spec §4.6).

10. **An author prefers gateways that share no declared dependency** when it picks where to store copies. This is a preference of the client. The ledger doesn't require it (§8 item 2).

## 4. Every limit, and its way out

| Limit | Way out | Depends on |
|---|---|---|
| An operator declared a group by mistake, or has been sold | a finding takes it out | the validators |
| A wrong finding | another finding | the validators |
| Groups leave too few to draw from | the workflow is recorded as `insufficient`, as today | more independent operators |
| Groups leave fewer holders than `copies` | fewer receipts are asked for, as when gateways are stopped (ADR 0013 §3.1 item 3), and the report flags it | the validators changing the policy |
| A group is found between an author's receipts and the block | the author stores with another gateway and signs again (ADR 0013 §11) | another gateway |
| A declaration puts a group above the cap, or leaves too few groups | nothing is reduced by itself, and no change may make it worse (ADR 0007 §34.3 item 5) | the validators |
| A network without validator operators | a group, once declared, can't be left | a new genesis |

## 5. What it proves, and what it does not

- **Proved by the ledger:** who said what about themselves and when, who agreed to a join, and what the validators found, on evidence with which hash.
- **Not proved: that two operators are independent.** One person can still register two and say nothing. This remains the open question of spec §21. What changes is that an honest statement now counts, and a finding by the validators does.
- **Declaring a group brings its owner no gain.** It gives up tickets and `reproduced` results. So this helps with honest owners, and with those the validators catch. §8 item 3 adds a reason to declare: a signed lie can be held against its author, while silence can't.
- **`attested` means that the validators looked and signed for what they found.** It isn't a proof, and more than two thirds of them can be wrong together.
- **Not proved: that a declared dependency is true or complete.** The worst case in the report covers what is left out. It doesn't cover what is false.
- **Privacy:** what is declared is public for good. That is why any kind may be left out.

## 6. Checks, fixed before the build

**Step 1**

1. Joining: refused without a member's signature, with a stranger's, or with one for another operator or group. Starting a group under a used name is refused. Leaving by one's own word is refused.
2. A finding puts in, moves and takes out, needs more than two thirds of the power, and can't be undone by its subject.
3. The case of §2 item 1 no longer gives `reproduced`: with one owner for all, no draw is made. With two of five in one group, neither ever derives or reviews against the other's hypothesis, over many draws and replacements, nor is a third solver beside the other. In `strict`, they never share a workflow.
4. One group of many operators is drawn as often as one operator, within what chance allows.
5. Checkers of a solver's group are refused. Two checkers of one group count as one.
6. Two receipts of one group are refused as two copies, and a policy can't ask for more copies than groups. A policy that lists a gateway whose group runs nodes is refused.
7. A group declared or found after the last role closed changes no status. One before it does.
8. The four evidence levels, each in a run.
9. With no group declared, the mock experiments give the same results as before, apart from the evidence level.
10. Replay, snapshots and state sync give the same root. Malformed declarations and findings are refused.

**Step 2**

11. The case of §2 item 6: the report flags a possible failure of all four validators, and says that it rests on what is undisclosed.
12. For a network with validators, gateways and nodes at several providers, the report's answers are the same as what happens when everything at each provider is really stopped: blocks, new work, artifacts and draws.
13. An undisclosed kind is never counted as `none`.
14. `--since` lists each change in a run with joins, findings and challenges, and nothing else.
15. An author picks gateways with no shared dependency if there are any, and still stores its work if there are none.
16. On CometBFT: four validators and three gateways on two declared providers. One provider's processes are killed, and what the report said comes true. The workflows still complete when it said that they would.

**Both steps:** faults put into the new rules one at a time are each caught by a test.

## 7. What it does not settle

1. **How to find hidden common owners.** Evidence from outside (company registers, payments, network traces) reaches the ledger only as the hash in a finding.
2. **Who admits validators, and for how long** (spec §9.7: applications, challenge periods, terms). It is governance, in Phase 5.
3. **A stake, or legal agreements**, that make a false declaration costly (ADR 0007 §34.7 item 2).
4. **Requesters.** An owner can still have its own nodes drawn for its own requests. The draw is random, but a result doesn't say so.
5. **Moving work away from a failing provider by itself.** The report warns, and people act.
6. **Data centres** as a kind of their own, and dependencies of dependencies. A list can grow later.

## 8. The owner's decisions

All five were decided as recommended (2026-12-27).

1. **Does a declared group count everywhere, or only in the report?** Recommended: **everywhere** (§3.1 item 3). The alternative is to report it and change no rule. That is much smaller, but a result would still be called independently reproduced when its own record says that one owner made both answers.
2. **Does the ledger refuse copies that share a provider?** Recommended: **no, it is a preference and a warning** (§3.2 items 8 and 10). If it were a rule, an operator that honestly names its provider would be refused, while one that names nothing or something false would pass.
3. **Must both solvers have declared something for `reproduced` and `agreed`?** Recommended: **yes, where the genesis says so, and off by default**. Unknown model lineage already blocks these statuses (spec §4.4), and unknown control is the same kind of gap. It is off by default so that existing networks and experiments keep their results. The alternatives are always, or never.
4. **What does an open challenge do?** Recommended: **it is shown, and changes no status** (§3.1 item 5). The alternative is that it blocks `reproduced` until it is decided. But a single validator's operator can open one, and could then hold back any result it likes.
5. **Can an operator leave a group by its own word?** Recommended: **no, only by a finding** (§3.1 item 2). The alternative is that it leaves after a delay. That needs no validators, but an owner could then split itself again whenever it likes.

**Order of the build:** step 1, which changes consensus, then step 2, each with its own pull request and build record.

## 9. Considered and not chosen

- **Treating a shared host as common control.** Many honest operators use the same few clouds. They would count as one, and would stop saying where they run.
- **A diversity score.** A single number would soon be treated as authority (spec §4.6), and it hides which failure matters.
- **Linking operators in pairs instead of groups.** A could be linked to B, and B to C, but not A to C. "At least three different operators" would then have no clear meaning.
- **Finding owners automatically** from network addresses or timing. It is easy to evade, and it would accuse honest operators who share a network. ADR 0007's report shows address prefixes as a hint, and that stays.
- **Publishing a hash of private dependencies**, to be opened to an auditor. It would prove little on the ledger. An operator can show the validators what it likes, and their finding records the result.
- **Punishing a whole group for one member.** It would give one more reason not to declare.

## 10. Build record: step 1, one owner counts as one

- **Status:** **Accepted** (2026-12-27), by the owner. Proposed on 2026-12-27, with its build.

### 10.1 What was built

| §3.1 item | Where |
|---|---|
| 1, 5. What an operator counts as, and how good the evidence is | new `affiliations.py` |
| 2. Into a group, and out | `validators.py`: `declareAffiliation` takes a member's signature, and `proposeAffiliation` is a finding with the hash of its evidence |
| 3. The draw, replacements and the third solver | `selection.py`. The pool that a workflow freezes names each operator's group, if it has one |
| 3. `established as independent` | `diversity.py`, with the reason *operators of one group* |
| 3. Checkers | `rules/commit_reveal.py` and `rules/settlement.py` |
| 3. Copies and gateways | `gateways.py`, and `gateway/client.py` for an author's choice of gateways |
| 3. `min_validator_operators` | `validators.py`, in the rules and in the report |
| 4. Fixed when the last role closes | `independence` in the workflow's state, set in `rules/roles.py` |
| 6. Any operator may declare | `validators.py` |
| §4, receipts of one owner | `node.py` `store_again` |
| §8 item 3 | the genesis parameter `declared_operators`, off by default |

### 10.2 Choices made while building

1. **The validators' findings are counted apart from the operator's own declarations.** With one shared counter, an operator could declare again before each finding passed, and so escape every one.
2. **A name in an open finding counts as in use.** Otherwise a stranger could start that group first, and be counted as one with the operator the finding is about.
3. **A workflow keeps the lottery tickets of the pool it froze. Who may work with whom follows the groups at the time of the draw.** Once the random seed is known, an operator could otherwise try group names until one draws well. The record of a draw names the operators whose owner has changed since, so that anyone can compute it again.
4. **A group that forms between two roles already held can't be repaired by a replacement.** The assignment is then recorded as weakened by just that rule, and every other rule still holds for the new node. If the workflow doesn't allow a weaker assignment, it ends as `insufficient`.
5. **With one owner for all, "no draw is made" (check 3) holds where the workflow doesn't allow a weaker one.** With `run_weaker`, the draw is made and marked as weaker, as with a single operator today. It is never `reproduced`.
6. **The third solver is the last role to close when there is one**, so everything is fixed again then. If it turns out to share an owner with a solver, its answer stays in the record, with the reason why it counts for nothing. The requester's claim isn't touched: it only said that the answers agree.
7. **What is fixed covers the whole relation, not only the groups.** The model, its family and its lineage were read when the result was made, so a node could change a status by updating them after the last role closed. That is closed too.
8. **An operator that said nothing but about which the validators found something isn't `undeclared`**, and passes where the genesis asks for declarations. Its owner is known, on better evidence than its own word.
9. **An operator found to stand alone may still start or join a group.** That only makes it count for less. The finding then no longer stands, and the level is `declared` again.
10. **An attestation given before its checker was known to share an owner with a solver doesn't count.** It stays in the record.
11. **A policy is refused if the group of any gateway it lists runs nodes**, not only of a new one. The way out is to leave that gateway out.

### 10.3 The checks of §6

The tests are in `tests/test_affiliations.py`.

| Check | Tests |
|---|---|
| 1. Joining | `test_an_operator_starts_a_group…`, `test_a_signature_of_a_stranger…`, `test_nobody_leaves_or_changes…`, `test_an_operator_that_said_it_stands_alone…` |
| 2. Findings | `test_a_finding_puts_in_moves_and_takes_out…`, `test_a_finding_is_neither_undone_nor_outrun…`, `test_of_two_findings…`, `test_nobody_gets_into_a_group_ahead…` |
| 3. The draw | `test_the_probe_that_started_it…`, `test_with_one_owner_for_all…`, `test_two_of_one_group_never…` (150 draws for each level, with replacements and third solvers), `test_a_draw_uses_the_groups_at_its_height…`, `test_a_group_formed_since_the_draw…`, `test_a_replacement_on_the_ledger…` |
| 4. The lottery | `test_a_group_of_many_is_drawn_as_often…`, `test_the_fewest_operators_to_draw_from…`, `test_a_weak_solver_is_let_back_in…` |
| 5. Checkers | `test_a_checker_of_a_solvers_group…`, `test_an_attestation_counts_for_nothing…` |
| 6. Copies and gateways | `test_two_receipts_of_one_group…`, `test_as_many_copies_are_needed…`, `test_an_author_asks_gateways…`, `test_an_author_whose_gateways_turn_out…`, `test_a_policy_asks_for_no_more_copies…`, `test_a_new_gateway_of_a_group…` |
| 7. When it is fixed | `test_a_group_known_after_the_last_role_closed…`, by word and by finding, `test_a_third_solver_found…`, `test_solvers_found_to_have_one_owner…`, `test_an_update_of_a_model_after…` |
| 8. The levels | `test_each_result_says…`, `test_the_first_level_that_applies…` |
| 9. No group declared | Both mock experiments (120 tasks with a check, and 200 without one under `high_stakes`, with two seeds in six configurations) gave the same reports as before, byte for byte. The evidence level is only in the records and the federation report, which these don't print |
| 10. The state | `test_a_restored_state…`, `test_a_run_with_groups_replays…`, `test_a_malformed_declaration…`, `test_a_malformed_finding…`, and the standing checks on every operation the suite applies |

**Faults put into the rules one at a time:** 100, each caught by a test. 91 were caught at once. For eight, a test was missing or too weak, and was added. One showed a condition that could never matter, and the code was simplified.

**The whole suite:** 1,974 tests pass and one is skipped, and 108 pass with real CometBFT processes. One of those 108, `test_a_killed_gateway_and_a_lost_disk…` of ADR 0013, failed once while other tests ran on the same machine: a copy's last check hadn't been recorded yet when the test ended. It passed alone and in the full rerun.

**Three earlier tests were changed.** One checks the new wording for operators that declared nothing. Two of ADR 0005 changed a solver's lineage after its workflow's last role had closed, which no longer changes a status (choice 7).

### 10.4 Limits

- **An operator that says nothing is still only `undeclared`.** Unless the genesis asks for declarations, its results can be `reproduced`.
- **A network whose ledger already has affiliations, or finished results, from before this step can't be replayed with it.** The two operations and the evidence level in the records have changed. No such network is running.
- **`region` and `provider` are still free text**, until step 2.

## 11. Build record: step 2, what operators depend on

- **Status:** **Accepted** (2026-12-27), by the owner. Proposed on 2026-12-27, with its build.

### 11.1 What was built

| §3.2 item | Where |
|---|---|
| 7. Dependencies by kind | `affiliations.py` for the kinds and names, `validators.py` for `declareAffiliation` and `proposeAffiliation`, and their schemas |
| 8. The report | new `dependency_report.py`, and `could_draw` in `rules/roles.py` |
| 9. Monitoring | `dgi dependencies` with `--since`, and `dgi validators` |
| 10. An author's choice of gateways | `gateway/client.py` |

```bash
dgi dependencies --genesis genesis.json --blocks application.sqlite --since 12000
```

### 11.2 Choices made while building

1. **`none` is an empty list.** `"dns": []` says that there is none. A kind that isn't there is undisclosed.
2. **A finding is about the owner or about dependencies, never both.** Else the validators would attest who owns an operator each time they corrected the spelling of its host. Both kinds share the count of findings.
3. **A finding about dependencies stands before the operator's own word**, for the kinds it lists, until the next finding about dependencies replaces it. An empty one withdraws it. So an operator that moves away from a host the validators found needs them to say so.
4. **An operator fails as a whole.** If it named a name, all its validators, gateways and nodes fail with it. It may really lose less, since the declaration doesn't say what uses what.
5. **`new work` asks for as many owners of gateways as the policy's copies**, or as many as aren't stopped for good, as the ledger does.
6. **A draw counts only if it meets everything asked for.** It is computed by the ledger's own rule, for each kind of task with the default rules, and with the rules of each open workflow. A network that allows weaker draws would go on with weaker results.
7. **The exit code is 1 in the worst case too**, not only for what was disclosed. A network where many say nothing gets 1 until they speak. The report keeps the two apart, in `disclosed` and `worst`, for whoever wants to act only on the first.
8. **If nobody names a name for a kind**, the report has one row without a name: all who said nothing may depend on the same.
9. **What already doesn't work isn't blamed on a provider.** It is listed under `now`. If an open workflow's artifact has no gateway left, or the policy has none, that is flagged as well.
10. **`dgi validators` holds every kind but `region` to the cap**, as it did with the provider. A region is shown.
11. **An author chooses the whole set of gateways at once**, the one that shares the fewest names. Choosing one after the other could end with a shared provider although another set had none.
12. **`--since` lists differences between blocks.** Saying the same again isn't listed.

### 11.3 The checks of §6

The tests are in `tests/test_dependencies.py`, and those with real processes in `tests/test_cometbft_dependencies.py`.

| Check | Tests |
|---|---|
| 11. Three spellings and a silence | `test_one_host_in_three_spellings…`, `test_where_nobody_says_anything…` |
| 12. The report against real stops | `test_the_answers_are_what_happens…` for artifacts, new work and draws, at three providers and at two of them together; `test_the_answers_differ…`, `test_a_stopped_gateway…`, `test_gateways_of_one_group…`, `test_blocks_need_more_than_two_thirds`; blocks also in check 16 |
| 13. Undisclosed is not `none` | `test_an_undisclosed_kind_is_never_counted_as_none` |
| 14. `--since` | `test_since_lists_each_change_and_nothing_else`, `test_a_declaration_and_a_finding_in_one_block…`, `test_a_challenge_that_a_rival_overtook…` |
| 15. An author's choice | `test_an_author_prefers_gateways…`, `test_an_author_stores_its_work_all_the_same…`, `test_another_is_picked_apart…` |
| 16. On CometBFT | `test_what_the_report_says_of_a_provider_comes_true_when_it_fails` |

In check 16, one provider had one of four validators and one of three gateways, and the other had the rest. With the first killed, a workflow completed. With the second killed, no block came and nothing new could be stored, but every artifact was still at the first.

**A correction to check 11:** while the names still differ, the report flags the possible loss of two of the four validators, which already stops the blocks. It shows all four once findings have given the three one name. No report can tell that two names mean one company.

**Faults put into the code one at a time:** 91, each caught by a test. 69 were caught at once. For 20, a test was missing or too weak, and was added. One was no fault, since a later check refused the same input, and was replaced by a real one. One showed a check that could never matter, and the code was simplified. The first run of the new tests also found a mistake: an open finding about dependencies made another operator's declaration fail. It is fixed.

**The whole suite:** 2,031 tests pass and one is skipped, and 109 pass with real CometBFT processes. With nothing declared, both mock experiments give the same reports as before, byte for byte.

### 11.4 Limits

- **Checkers and requesters aren't in the report.** Operators that only check answers have no row, so it doesn't say when too few are left to settle a workflow.
- **It assumes that everything else is up.** A validator or gateway that is down without the ledger knowing counts as working.
- **Artifacts are listed only where the policy asks for copies.** Others carry no receipts.
- **A network whose ledger has affiliations from before this step can't be replayed with it**: `region` and `provider` are gone. No such network is running.
- Dependencies are declared, so what is false in them stays false (§5).

# ADR 0014: What operators depend on, and how diverse the validators are

- **Status:** **Accepted** (2026-12-27), by the owner, as a design, with the recommended answers to the five decisions of §8. Proposed on 2026-12-27. Nothing is built yet.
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

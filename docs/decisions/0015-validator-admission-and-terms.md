# ADR 0015: Who admits validators, and for how long

- **Status:** **Accepted** (2026-12-28), by the owner, as a design, with the recommended answers to the five decisions of §8. Proposed on 2026-12-28. Step 1 is built, and its build record (§10) is accepted. Step 2 is not built yet.
- **Depends on:** [ADR 0007](0007-consensus-boundary.md) §34 (validators in the state, the cap, approvals), [ADR 0009](0009-randomness-beacon.md) (the beacon), [ADR 0014](0014-operator-dependencies.md) (one owner counts as one, dependencies), whose §7 item 2 left this question open
- **Date:** 2026-12-28
- **Spec sections:** §9.7 (admission and rotation), §9.3 to §9.5, §9.10 (accountability), and the first part of Phase 5
- **Related:** [ADR 0012](0012-incident-containment-and-discovery.md) (one open proposal for each proposer)

## 1. Context

Since ADR 0007 §34, a validator joins, changes its power or is removed when validators with more than two thirds of the power approve. That made the set changeable. It didn't say how an outsider gets a fair hearing, or when a validator has to go.

The spec asks for more (§9.7): open applications, published disclosures, a challenge period, a verifiable selection, fixed terms and rotation. It adds that *genesis validators must not control their own permanent succession*.

This is the first part of Phase 5. §7 lists the others.

## 2. What was found

### 2.1 In what is built

Each case was run on the present code.

1. **An admission can be proposed, approved and applied in one block.** Nobody else has a chance to see it first. The operator admitted had said nothing about its owner or its dependencies.
2. **Newcomers that never start can stop the chain for good.** Three were admitted beside four working validators, each by the rules. The four then had 40 of 60 power, which isn't more than two thirds, and no block follows. Removing them would need a block.
3. **A refusal leaves no trace.** Two of four validators that don't answer block any admission. The proposal expires, and the state doesn't show who approved, who didn't, or why.
4. **A validator stays until it leaves or is voted out.** There is no term.
5. **Only an operator that runs a node, a requester or a supplier can apply**, because only those are registered. The spec keeps validators apart from nodes.
6. **A removal gives no reason**, and carries no evidence.
7. **A validator votes on itself.** With five equal validators, one raised its own power with its own vote as the fourth of the four needed.
8. **Changing its key wipes a validator's record of missed blocks.** 19 became 0.

### 2.2 In the rule for who is accepted

Terms bring in new validators regularly, so the choice of rule matters more than today. Three rules were compared in a small model: [`spikes/validator_terms/simulate.py`](../../spikes/validator_terms/simulate.py). Hostile validators always accept their friends and refuse everyone else. Honest ones sometimes accept a hostile candidate by mistake. After 20 terms, this is how often hostile validators held more than two thirds of the seats, in 1,000 runs:

| Seats | Hostile at first | Mistakes by honest validators | More than two thirds | Two thirds, but a no doesn't count after one's own term | More than half |
|---|---|---|---|---|---|
| 7 | 2 | none | 0% | 0% | 0% |
| 7 | 2 | 5%, all at once | 9% | 4% | 0% |
| 7 | 2 | 20%, all at once | 87% | 84% | 32% |
| 7 | 2 | 5%, each for itself | 0% | 0% | 0% |
| 7 | 2 | 20%, each for itself | 7% | 6% | 31% |
| 7 | 3 | none | 0% | 0% | 0% |
| 7 | 3 | 5%, all at once | 100% | 30% | 3% |
| 7 | 3 | 20%, all at once | 100% | 95% | 41% |
| 7 | 3 | 5%, each for itself | 97% | 38% | 13% |
| 7 | 3 | 20%, each for itself | 100% | 85% | 57% |
| 13 | 4 | none | 0% | 0% | 0% |
| 13 | 4 | 5%, all at once | 6% | 1% | 0% |
| 13 | 4 | 20%, all at once | 70% | 62% | 4% |
| 13 | 4 | 5%, each for itself | 0% | 0% | 0% |
| 13 | 4 | 20%, each for itself | 2% | 2% | 7% |
| 13 | 5 | none | 0% | 0% | 0% |
| 13 | 5 | 5%, all at once | 100% | 15% | 0% |
| 13 | 5 | 20%, all at once | 100% | 89% | 5% |
| 13 | 5 | 5%, each for itself | 9% | 11% | 1% |
| 13 | 5 | 20%, each for itself | 100% | 62% | 25% |
| 7 | 4 | none | 0% | 100% | 100% |
| 13 | 7 | none | 0% | 100% | 100% |

- **Two thirds is the easiest rule to capture, not the hardest**, when a false statement fools everyone at once. Once hostile validators hold a third, they can refuse everybody else, and then every mistake counts for them and none is ever undone.
- **Two thirds also lets a third refuse everyone.** With 3 hostile of 7 and no mistakes at all, no newcomer ever got in.
- **More than half can put a mistake right**, because the honest majority can still bring in others.
- **More than half does worse** if honest validators are often wrong, each for itself: 31% against 7%, with 2 of 7 hostile and one mistake in five.
- **If hostile validators hold more than half from the start**, only the two-thirds rule keeps them from taking the rest. They could already stop the chain, and that is outside what consensus assumes (less than a third).

It is a model, with made-up rates of mistakes. It compares rules, and predicts nothing.

## 3. Decision

### 3.1 Step 1: an open application, and a trial

1. **Anyone may apply**, with `applyValidator`. It replaces `proposeValidator`.
   - It is signed by the operator's key and the new validator key. It registers the operator if it is new, so no node is needed.
   - The operator must have said who controls it, or that it stands alone, or the validators must have found it (ADR 0014). An application can carry that declaration. Dependencies it leaves out are shown as undisclosed.
   - It carries the hash of a document with the rest: where it runs, how keys are kept, who is accountable, and conflicts of interest.
   - An owner has one open application at a time. It ends after `application_life`, and can be made again.

2. **The criteria are published.** The genesis holds the hash of the document that says what is asked of a validator (spec §9.3).

3. **First, time to look.** For `application_notice` heights, nobody can vote. Any registered operator may put a challenge on the ledger, with a reason code and the hash of its evidence, and the applicant may answer. A challenge blocks nothing. It is there for those who vote, and for everyone later.

4. **Then the validators vote, in the open.** Each says yes, or no with a reason code and a hash. A vote can be changed until the application is used, for example when new evidence appears.

5. **Accepted means more than half of the power**, where validators have terms (§3.2). Without terms it stays at more than two thirds, since a mistake is then never undone by itself. **Nobody votes on its own owner's application**, and that power isn't counted at all.

6. **A trial comes before power.** An accepted validator joins with power 1. After `validator_trial` heights:
   - if it signed more than half of those blocks, it gets its full power;
   - if not, it is out, and its application has ended. It can apply again.

   Only one is on trial at a time. So a validator that never starts can't stop the chain. The mark is half because a hostile proposer can leave out a signature. Those are fewer than a third, so they can't fail an honest newcomer.

7. **A removal gives a reason code and the hash of its evidence.** It still needs more than two thirds of all power. The same holds for a change of power and for a return, and there an operator's approval of its own case no longer counts. Someone who was removed may apply again.

8. **Missed blocks stay with a validator when it changes its key.**

9. **`dgi admissions`** shows, from the blocks, each application with its disclosures, challenges, answers, votes, trial and end, and **who hasn't voted**. It also shows how each validator voted over time.

### 3.2 Step 2: seats, terms and a draw

This is on where the genesis sets `validator_term`. Without it, a network has step 1 only.

10. **Seats of equal power.** The genesis sets the number of seats, at least four, and its validators all have the same power. An owner has one seat at most. `proposeValidatorPower` is refused. A genesis may have more seats than validators, so that a small start can grow.

11. **A term for each seat.** The terms of the genesis's validators end one after the other, evenly spread over the first term, in the order of the genesis. After that, each seat is up once every `validator_term` heights.

12. **When a seat is up, or empty, a draw fills it.**
    - Candidates are all applicants accepted at that height who hold no seat, and the present holder if it applied again and was accepted.
    - Each owner has one ticket. The list is fixed first, and only then a later beacon round is named, as for roles (ADR 0009). So nobody can choose the moment, and anyone can compute the draw again.
    - The one drawn starts its trial. **The old holder leaves only once the new one has passed.** If the trial fails, another is drawn.
    - One seat changes at a time. If several are up, the longest overdue goes first.

13. **At most two terms in a row for an owner.** Then it has to be out for one full term, except as in item 14. Leaving early doesn't start the count again.

14. **If nobody else was accepted, the holder stays.** Its term is shown as overdue, and the draw takes place as soon as there is a candidate. The chain never loses a validator because of a date.

15. **Leaving, removal and suspension empty the seat**, and it is filled as in item 12. A suspended validator can be brought back only while a seat is free.

16. **The reports show what the spec worries about:** seats overdue and since when, how many of the genesis's validators are still there, and which validators refused or ignored every newcomer. `dgi admissions` exits with 1 if a seat is overdue.

### 3.3 Parameters, in the genesis

| Parameter | Default | Why |
|---|---|---|
| `application_notice` | 100,000 | a little over a day, with blocks of one second |
| `application_life` | 5,000,000 | about two months, longer than the wait for the next seat below |
| `validator_trial` | 1,000 | about 17 minutes |
| `validator_seats`, `validator_term` | off | a term of 15,000,000 is about six months. With four seats, one is then up about every six weeks |
| `validator_terms_in_a_row` | 2 | §8 item 3 |

A genesis is refused if a term is too short for the trials of all its seats, or if the block-size rule fails with one validator more than there are seats, as during a trial.

## 4. Every limit, and its way out

| Limit | Way out | Depends on |
|---|---|---|
| Not accepted | apply again; the votes and reasons are public | more than half of the power |
| Not drawn | stays in the draw for each seat until the application ends | the beacon |
| A failed trial | apply again | the applicant |
| Two terms served | out for a term, then apply | time |
| Nobody accepted for a seat | the holder stays, shown as overdue | someone who applies |
| Accepted by mistake | vote changed before the draw; removal, or the end of its term | the validators, or time |
| Suspended for double signing | brought back by more than two thirds, or apply with a new key | the validators |
| Half of the power refuses everyone | none inside the protocol (§5) | a fork |

## 5. What it proves, and what it does not

- **Proved by the ledger:** who applied and what they said, who voted how, who was left out and by whom, that the draw was fair among those accepted, and how long each validator has served.
- **Not proved: that two applicants have different owners.** One person with several unknown identities gets several tickets, if the validators accept them. The vote is the protection, not the draw.
- **Those who hold power still decide who follows them.** Terms and the draw take away the choice of *which* accepted candidate gets the seat, and of staying for good while others are waiting. But half of the power can accept nobody and stay. The report makes that visible, and no rule here prevents it. A wider electorate might (§7 item 1).
- **A hostile majority takes everything within a term or two.** Under two thirds it could only stop the chain and hold its place.
- **The limit of two terms doesn't make capture less likely.** In an earlier trial of the model, it made no clear difference. It is there so that seats change hands, as the spec asks.
- **Former validators keep their old keys.** Enough of them together could sign a false history of the time when they held power. A node that joins must start from a recent block it trusts, as for state sync today. More rotation makes this more important.

## 6. Checks, fixed before the build

**Step 1**

1. An operator without a node applies and is admitted. One that said nothing about its owner is refused. So are a second open application of one owner, a used key, and a bad signature.
2. No vote is accepted before the notice ends. A challenge and its answer are recorded, and change nothing by themselves.
3. A vote can be changed, and the last one counts. Votes on one's own owner are refused, and its power isn't counted.
4. Exactly two thirds isn't enough without terms, and exactly half isn't enough with them.
5. The case of §2.1 item 2: three newcomers that never start, and the chain goes on.
6. A newcomer that signs a little more than half of its trial passes, and one that signs exactly half doesn't. With just under a third of the power leaving out its signatures, an honest one passes.
7. A removal without a reason is refused. An operator's approval of its own power or return counts for nothing.
8. Missed blocks survive a change of key.
9. `dgi admissions` lists everything that happened in a run, and nothing else.

**Step 2**

10. Every seat of the genesis comes up once in the first term, and once in each later one, also after delays.
11. No draw can be known when its list is fixed. Anyone can compute it again from the blocks. Over many draws, each owner is drawn equally often, within what chance allows, however many operators it has.
12. The old holder keeps its power until the new one has passed, at every height. No block changes more than a third of the power.
13. Two terms in a row, then out for one: also after leaving early, changing the key, and through another operator of the same group.
14. With no candidate, the holder stays and is overdue. When one is accepted, the change follows.
15. Exits, removals and suspensions at each point of a trial, a draw and a change leave a set that meets the rules, and never stop the chain.
16. On CometBFT: four seats change hands completely, one after the other, while workflows run, with a newcomer that never starts among them. Forced inclusion, recovery and state sync work across a change.
17. The build's own rules, driven by hostile and honest validators as in §2.2, give the results of the model within what chance allows.

**Both steps:** without a term set, the mock experiments give the same reports as before. Replay and snapshots give the same root. Malformed operations are refused. Faults put into the new rules one at a time are each caught by a test.

## 7. What it does not settle

1. **The rest of Phase 5.** I suggest this order, each with its own ADR:
   1. proposals, the electorate and time-locks, so that parameters and rules can change other than by a new genesis. That ADR may also give the vote of §3.1 to a wider electorate;
   2. forks and exit;
   3. the Presidium and its portfolios.

   The public audit interface grows with each, as `dgi admissions` does here.
2. **What the criteria say**, and what evidence is enough. That is a document for the federation to write. Its hash can't change until there are proposals.
3. **Paying validators, or a stake.** Phase 6.
4. **Suspending a validator that doesn't sign.** The counts exist, but no real network has been measured. Until then its term ends, or the others remove it.
5. **Turning terms on in a running network.** It takes a new genesis, until parameters can change.

## 8. The owner's decisions

All five were decided as recommended (2026-12-28).

1. **How many must accept a newcomer, where there are terms?** Recommended: **more than half of the power** (§3.1 item 5). It can undo mistakes, and a third can't keep everyone out. The alternative is more than two thirds, as today. It does better if honest validators are often wrong independently of each other, or if hostile ones already hold more than half.
2. **Who picks among those accepted?** Recommended: **a draw** (§3.2 item 12). The alternative is that the validators rank them. That could find the best candidate, but it gives them the choice of their successors back.
3. **Is there a limit on terms in a row?** Recommended: **two** (§3.2 item 13). The alternative is none, with everyone in the draw each time. That keeps experienced operators longer, but lets a seat stay with one owner for good if it is lucky or has few rivals.
4. **What if a term ends and nobody else was accepted?** Recommended: **the holder stays, and it shows** (§3.2 item 14). The alternative is that the seat becomes empty. That would force the others to accept someone, but a few refusals could then stop the chain.
5. **Do all seats have equal power?** Recommended: **yes, where there are terms** (§3.2 item 10). The alternative is a power for each candidate, decided by vote. It fits operators of different size, but brings back the question of who deserves more, and the draw would have to weigh it.

**Order of the build:** step 1, then step 2, each with its own pull request and build record.

## 9. Considered and not chosen

- **Accepting everyone who isn't refused.** It would take the choice from the validators, but one person with a hundred identities would fill the draw.
- **A no that stops counting once the voter's own term has run out**, with two thirds needed. This was the first design here. It ends the deadlock of a hostile third, but in the model it was captured almost as often as two thirds when shared mistakes were frequent, and it was as open to a hostile majority as more than half. It is also harder to explain.
- **A sponsor for each application**, against floods of them. An unaccepted application costs the validators nothing, and one without a sponsor would leave no trace.
- **Replacing all validators at once at the end of a term.** Too much power would change in one block, and nobody would have shown that they work.
- **Refusing candidates that depend on the same host as others.** Those who name their host honestly would be refused, and those who name nothing would pass (ADR 0014 §8 item 2). The votes can take it into account.
- **Validators from the most productive AI nodes.** Being good at research says nothing about running a validator, and the spec keeps the two apart (§9.8).

## 10. Build record: step 1, an open application and a trial

- **Status:** **Accepted** (2026-12-28), by the owner. Proposed on 2026-12-28, with its build.

### 10.1 What was built

| §3.1 item | Where |
|---|---|
| 1, 3 to 6. Applications, challenges, votes and the trial | new `admission.py`, with the operations `applyValidator`, `challengeApplication`, `answerChallenge`, `voteOnApplication` and `withdrawApplication` |
| 2. The criteria | `validator_criteria` in the genesis |
| 7. Reasons, and one's own case | `validators.py`: `reason_code` and `evidence_hash` in `proposeValidatorRemoval`, and which approvals count |
| 8. Missed blocks | `validators.py`, in the change of key and in the count |
| 9. The report | new `admissions_report.py`, and `dgi admissions` |
| §3.3 | `application_notice`, `application_life` and `validator_trial` in the genesis's parameters |

`proposeValidator` is gone.

### 10.2 Choices made while building

1. **An application can be withdrawn.** Otherwise a mistake in it would block its owner for up to two months.
2. **An application names its number**, as votes and answers do. So none can be sent a second time by somebody else, and the last vote is always clear.
3. **An owner has one application at a time, its trial included.** Two operators that join one group later keep the two they already have. The votes and the cap on power still apply to both.
4. **A challenge can come at any time before the application is used**, not only during the notice. Each operator has one for each application, and an owner can't challenge its own.
5. **A validator on trial doesn't vote on applications.** It also doesn't count towards the fewest operators a network needs, since it may be gone soon. Until the trial is over, its power and its key don't change.
6. **A double sign during the trial ends it for good.** There is no suspension to come back from, since it never had a place.
7. **If the rules no longer allow the full power when a trial is passed, the validator is out**, and the record says `rules`. This happens, for example, if its operator has joined the group of a validator at the cap. If only the other changes of that same block are in the way, it waits for the next one.
8. **An accepted application that the rules don't allow right now waits**, and the next accepted one goes first. The order is that of the applications, not of the votes.
9. **When a validator changes its key, its votes on open applications stop counting**, and it votes again with the new one.
10. **Only the approval of one's own power or return is left out.** An operator may still approve its own removal.
11. **On a chain with a single orderer, which keeps no signatures, every block of a trial counts as signed.**

### 10.3 The checks of §6

The tests are in `tests/test_admissions.py`, and those on real CometBFT nodes in `tests/test_cometbft_validators.py` and `tests/test_cometbft_state_sync.py`.

| Check | Tests |
|---|---|
| 1. Who can apply | `test_an_operator_without_a_node…`, `test_an_operator_that_said_nothing…`, `test_an_owner_has_one_application…`, `test_a_malformed_application…` |
| 2. Time to look | `test_nobody_votes_before…`, `test_a_challenge_and_its_answer…` |
| 3. Changed votes, own owner | `test_a_vote_can_be_changed…`, `test_nobody_votes_on_its_own_owners…` |
| 4. Exactly two thirds | `test_exactly_two_thirds…`. The half belongs to step 2 |
| 5. Newcomers that never start | `test_three_newcomers…`, and one on CometBFT |
| 6. The trial | `test_a_newcomer_passes_with_more_than_half…`, `test_an_honest_newcomer_passes…` with 4 of 13 leaving its signatures out |
| 7. Reasons, and one's own case | `test_a_removal_and_a_return_need_a_reason`, `test_an_owners_approval…` |
| 8. Missed blocks | `test_missed_blocks_stay…`, also through two changes in a row |
| 9. The report | `test_the_report_lists…`, `test_an_operator_with_two_validators…` |
| Both steps | `test_a_state_in_the_middle_of_it_all…` for snapshots. The whole suite replays every operation, and refuses malformed copies of each, the new ones included |

On CometBFT, an application for a validator that never starts was accepted among four real ones. It failed its trial, and the chain went on. The same operator then applied again with a running node, passed, and got its full power. Then one of the first four left, while a workflow ran. A node that joined by state sync was accepted too, and proposed blocks.

**Faults put into the code one at a time:** 97. 87 were caught at once. Three showed code that could never matter, which was removed. For seven, a test was missing or too weak. Those were added, and catch them.

**The whole suite:** 2,083 tests pass (1 skipped), and 109 pass with real CometBFT processes (0 skipped). Both mock experiments give the same reports as before, byte for byte.

### 10.4 Limits

- **A false declaration still works.** The ledger shows what was said, and the validators judge it.
- **The disclosure, the criteria and the evidence are hashes.** The ledger doesn't keep the documents, and can't say whether anyone read them.
- **Applications by unknown operators cost nothing**, so anyone can fill the list, as anyone can register nodes today. Each ends after `application_life`.
- **Without terms, a third of the power can still keep everyone out.** That changes with step 2. Until then, the report shows who does.
- **A genesis is not checked for room for one more validator.** An application is refused if the block-size rule would fail with it.
- **A network whose ledger has a `proposeValidator` can't be replayed with this step.** No such network is running.

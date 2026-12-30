# ADR 0016: How the network changes its own rules

- **Status:** **Accepted** (2026-12-28), by the owner, as a design, with the recommended answers to the six decisions of §8. Proposed on 2026-12-28. Step 1, the members, is built (§10). Step 2, votes on rules, is built (§11), and changes §3.2 item 9 in one point (§11.2). Step 3, new versions of the software, is built, and its record (§12) is accepted (2026-12-29). An amendment to it, the check of the source hash (§13), is accepted (2026-12-29). A second one, the exact libraries (§14), is accepted (2026-12-29). A third one, what checkers run tests with (§15), is accepted (2026-12-29). A correction to both, that a missing library is refused too (§16), is accepted (2026-12-29).
- **Depends on:** [ADR 0007](0007-consensus-boundary.md) (parameters in the genesis, §34 on validators, §35 on snapshots), [ADR 0014](0014-operator-dependencies.md) (one owner counts as one), [ADR 0015](0015-validator-admission-and-terms.md) (open applications, criteria), whose §7 items 1, 2 and 5 left this open
- **Date:** 2026-12-28
- **Spec sections:** §7.1, §7.2, §7.6 to §7.9, §9.8, §22 (Governance); the second part of Phase 5

## 1. Context

Every rule of the network is fixed today: in the genesis, in the published criteria, and in the code. That was fine for building it. A federation that is meant to last has to be able to change its rules without starting a new chain, and without giving anybody the power to change them alone.

This ADR covers proposals, who votes, how votes are counted, the wait before a change takes effect, and new versions of the software. Forks and exit, and the Presidium, come later (§7).

## 2. What was found

### 2.1 In what is built

1. **No operation changes a parameter**, the criteria, or the list of checker operators. Only a new genesis does, and that is a new chain.
2. **Nothing says which rules a node runs.** ADR 0007 §10.3 has a node check the application's version in the genesis. The build checks only the versions of Python and the maths libraries. To CometBFT, every build is version 1. The last two fixes (ADR 0007 §45, ADR 0015 §12) had to say "all validators must run this version", and nothing would notice one that doesn't.
3. **Different parameters go unnoticed.** Two nodes with another `workflow_retention` had the same app hash after three blocks. They would part only at the first workflow that one of them retires and the other doesn't.
4. **The only people who decide anything are the validators.** They admit, remove, suspend and contain. The spec asks for governance that is separate from being a validator (§7.7), and says that a place in one group must not give authority in another (§9.8).

### 2.2 In how votes are counted

Three ways were compared with exact sums: [`spikes/governance/counting.py`](../../spikes/governance/counting.py). One group has 24 voters. Hostile ones always vote. Honest ones vote with the chance shown, and one in ten is wrong. The first number is how often a **harmful** change is accepted, the second how often a **good** one is:

| Hostile | Honest who vote | Two thirds of the votes, if half vote | More than half of all | More than two thirds of all |
|---|---|---|---|---|
| none | 60% | 0% / 78% | 0% / 58% | 0% / 7% |
| none | 90% | 0% / 100% | 0% / 100% | 0% / 93% |
| 5 | 90% | 0% / 68% | 0% / 95% | 0% / 27% |
| 8 | 30% | **11%** / 0% | 0% / 0% | 0% / 0% |
| 8 | 90% | 0% / 0% | 1% / 64% | 0% / 0% |
| 12 | 90% | 4% / 0% | **68%** / 0% | 0% / 0% |
| 13 | 90% | 10% / 0% | 100% / 0% | 1% / 0% |

- **Counting only those who vote is dangerous when few do.** A third can then pass what it likes, if the others stay at home.
- **Counting against everybody who may vote** has no such gap. But members who no longer take part then block every good change. So they have to drop out of the count by some fair rule.
- **Two thirds is hard to reach.** With a fifth of the voters hostile, most good changes fail at the first try. That is the price of a strong protection, and a failed proposal can be made again.

**Two groups that must both agree** protect better than one. Here 7 validators all vote, 90% of 24 members do, and one honest voter in five is wrong. How often a harmful change is accepted:

| Hostile validators | Hostile members | Needed in each group | Validators alone | Members alone | Both |
|---|---|---|---|---|---|
| 2 of 7 | 8 of 24 | more than half | 26% | 15% | 4% |
| 4 of 7 | 8 of 24 | more than half | 100% | 15% | 15% |
| 3 of 7 | 11 of 24 | more than half | 59% | 71% | 42% |
| 2 of 7 | 8 of 24 | more than two thirds | 6% | 0.1% | 0.0% |
| 5 of 7 | 8 of 24 | more than two thirds | 100% | 0.1% | 0.1% |
| 2 of 7 | 17 of 24 | more than two thirds | 6% | 100% | 6% |
| 5 of 7 | 17 of 24 | more than two thirds | 100% | 100% | 100% |

The rates are made up, and people are not independent of each other. The sums compare rules, and predict nothing.

## 3. Decision

A genesis turns this on by naming members (§3.1). Without them, a network works as today: its rules are fixed.

### 3.1 Step 1: members, a second group beside the validators

1. **A change needs two groups: the validators and the members.** Neither can change anything alone.
   - **Validators** have to run the rules. They vote with their power.
   - **Members** are operators admitted to take part in governance. They need no validator, no node and no money. Each has one vote.

2. **An owner counts in one group only.** While an owner has a validator with power, its membership rests: it doesn't vote as a member, and isn't counted as one. Otherwise the first validators could also be the first members, and two groups would be one. The declarations and findings of ADR 0014 say who has one owner.

3. **Becoming a member is like becoming a validator** (ADR 0015 §3.1): an open application under published criteria, with a declaration of who controls the operator, time to look, challenges, and a public vote with reasons. More than half of the members must say yes. There is no trial. One membership for each owner.

   **Only members decide this, not validators.** Otherwise the validators could fill the second group with their friends.

4. **A membership has to be renewed** by its holder, with one signature, once in `member_term`. If not, it lapses, and the operator can apply again. So those who have gone don't block every change by their silence. Nobody can be dropped by someone else's trick, such as many votes in a short time.

5. **Members can remove a member** with more than two thirds, with a reason code and evidence. Its own owner doesn't vote. A member can leave at any time.

6. **At least `min_members` must count** (five by default). With fewer, no rule can change. Then the validators decide on applications, with more than two thirds of the power, until there are enough again. Otherwise a group that has died out could never come back.

### 3.2 Step 2: proposals, votes and the wait

7. **What can be changed, and how hard it is:**

   | Kind | What | Validators (power) | Members | Open to view | Voting | Wait |
   |---|---|---|---|---|---|---|
   | **Setting** | how much work fits in a block, how long things are kept, windows for work | more than half | more than half | 1 day | 7 days | 3 days |
   | **Rule** | the cap on power, admission and trials, suspensions, checker operators, the criteria, the constitution's text, the periods of this table, a new version of the software | more than two thirds | more than two thirds | 7 days | 14 days | 30 days |

   §3.4 lists every parameter. The shares are of **all** who may vote, so silence and "abstain" both count as not yes. No separate quorum is needed.

8. **Who may propose:** any member, and any operator with an active validator. An owner has one open proposal at a time. Others can ask a member to propose for them. There is no deposit.

9. **What a proposal says:** its kind, each value as it is and as it should become, the hash of a document with the full text, the reasons and any interest that the proposer has in it, and its number. It is refused if a value is no longer what it says, or if another open or waiting proposal changes the same thing. So two votes never contradict each other. *(Changed in §11.2: only an accepted change that waits blocks another.)*

10. **First, time to look.** Nobody can vote yet. For a rule, **two reviews** have to be on the ledger before the voting starts: hashes of written reviews by two members or validators of different owners, neither of them the proposer's. A review can be against the change. Without two, the proposal ends.

11. **Then the vote, for a fixed time.** Yes, no or abstain. A no gives a reason code and the hash of its reasons. A vote can be changed until the end. **The count is made once, at the end**, so nobody gains by being fast, and all objections are on record.
    - Members count if they were members when the proposal was made, and still are at the end. So nobody can bring in voters for one vote.
    - Validators count with the power they have at the end.

12. **Then the wait.** An accepted change is on the ledger with the height at which it takes effect. Whoever disagrees has time to finish work and leave. **More than half of either group can stop it** in that time, for example if a mistake is found.

13. **Then it takes effect by itself**, at the start of that block, for the whole block. The combined parameters are checked against the rules for a genesis three times: when the change is proposed, when it is accepted, and when it takes effect. If they fail the last time, it doesn't take effect, and the record says why.

14. **Nothing moves too far at once.** One change can at most double or halve a number. This also holds for the waits in this table, so nobody can remove them in one step. A change of a wait is itself subject to the old wait. The shares needed are in the code, and only a new version can change them.

15. **The state holds the rules in force.** They are part of the app hash. A node with other parameters is found out in its first block (§2.1 item 3), and a snapshot brings the current ones.

16. **What has a deadline keeps it.** A change applies to what starts afterwards. Raising a limit doesn't bring back what was already deleted.

### 3.3 Step 3: new versions of the software

17. **The rules have a version number**, which starts at 1 and is in the state. Each release says which versions it can run. It keeps the older ones, so that old blocks can still be replayed.

18. **A new version is a rule** in the sense of item 7. The proposal names the next number, the hash of the release's source, and the environment it needs (Python and the maths libraries).

19. **It starts only when enough validators are ready.** After the wait, validators with more than two thirds of the power must have said on the ledger that they run a release which knows the new version. Until then the old rules go on. If that takes more than 30 days, the change ends without effect. So a vote can't stop the chain because people were slow to install something.

20. **A node that doesn't know the new version stops** before the first block under it, and says what it needs. It doesn't sign or serve anything it can't judge. This holds for validators, gateways and every other node that follows the chain.

### 3.4 Every parameter

| Can be changed as | Parameters |
|---|---|
| Setting | `max_comparisons_per_block`, `max_retirements_per_block`, `max_beacon_rounds_per_block`, `registration_window`, `workflow_retention`, `assignment_window`, `calibration_reveal_window`, `calibration_score_window`, `max_open_calibration_sets`, `validator_proposal_window` |
| Rule | `max_operator_power_permille`, `min_validator_operators`, `application_notice`, `application_life`, `validator_trial`, `validator_terms_in_a_row`, `node_suspension_max`, `declared_operators`, the checker operators, the criteria for validators and for members, the constitution's text, and the new parameters of this ADR |
| Not by a vote on a value | the chain's name; block sizes, `g_max`, `e_max` and vote extensions; `block_interval_ms`; the beacon and its margins; `validator_seats` and `validator_term`; the two switches for reading old ledgers |

The last row is left out because CometBFT or each node's own files hold these values too, or because running work and the order of the seats hang on them. A new version (step 3) can change them, with the care that each needs.

**New parameters, in the genesis:** the members; the hash of the constitution's text; the hash of the members' criteria; `min_members` (5); `member_term` (15,000,000, about six months); and the three periods for each kind (item 7, at one second a block: 86,400, 604,800 and 259,200 for a setting; 604,800, 1,209,600 and 2,592,000 for a rule).

A genesis is refused if it names fewer than `min_members` members, if one of them also has a validator, or if the periods for a rule are shorter than those for a setting.

### 3.5 Anyone can check it

`dgi governance` shows, from the blocks: the rules in force and since when, each proposal with its reviews, votes, reasons and result, who didn't vote, changes that are waiting, members and when they lapse, and who refused every newcomer. It also shows how many owners each group really has, as far as is known. It exits with 1 while a change is waiting, so that an operator can be warned.

## 4. Every limit, and its way out

| Limit | Way out | Depends on |
|---|---|---|
| Not accepted as a member | apply again; votes and reasons are public | more than half of the members |
| Membership lapsed | apply again | the members |
| Too few members | the validators decide on applications | more than two thirds of the power |
| A proposal gets no two reviews | make it again | any two others |
| A proposal is refused | make it again, with other reasons or values | both groups |
| A harmful change was accepted | either group stops it during the wait; later, a new proposal | more than half of one group |
| Too few validators are ready for a version | the old rules go on | the validators |
| One third of either group refuses every rule change | none inside the protocol; settings still change | a fork (§7) |
| Both groups are captured | leave during the wait | each participant |

## 5. What it proves, and what it does not

- **Proved by the ledger:** what the rules are at each height, who proposed and approved each change, who objected and why, and that the waits were kept.
- **Not proved: that the two groups are separate people.** An owner that hides a second operator can be in both, or in one twice. The votes on admission are the protection, as in ADR 0015.
- **Members choose who joins them.** More than half can refuse all newcomers and renew themselves for good. They can do little with it, since they change nothing without the validators. The report shows it.
- **The text of the constitution binds nobody by itself.** The ledger holds its hash, and whether the code follows it is for reviewers to judge. The spec wants no court above the others (§7.9).
- **A new version can change anything**, also the protections here. No code can prevent that. The protections are two groups, two thirds, reviews, 30 days, and that nobody can be made to install it.
- **"Ready" is a statement.** Validators that say it and aren't can stop the chain, as they could anyway.
- **There is no fast way**, not even for a dangerous bug (§8 item 5). A bug that is fixed without changing any result needs no vote. For incidents there are the measures of ADR 0012.
- **Validators with more than two thirds of the power can keep any operation out of the blocks**, also votes and renewals. That is outside what consensus assumes.
- **Periods are counted in blocks.** If the chain is slow or stopped, they last longer, never shorter.

## 6. Checks, fixed before the build

**Step 1**

1. Who can apply, vote, renew, leave and be removed, with every refusal, as in ADR 0015 §6.
2. An owner with a validator isn't counted as a member, from the block in which it gets power until the one in which it loses it. The same holds if the common owner is only declared or found later.
3. A lapsed membership counts from no height after its term. Renewing works in the last block before.
4. Below `min_members`, the validators decide on applications, and at `min_members` they no longer do.
5. A genesis without members gives the same results as today.

**Step 2**

6. For every parameter: a change is accepted exactly as §3.4 says, and the first block under it uses the new value, with work running before and after.
7. Each share: exactly half and exactly two thirds aren't enough, in either group, with silence and "abstain" counted as not yes.
8. Voters that join, leave, lapse, get or lose a validator during a vote are counted as item 11 says.
9. No votes before the voting or after it, and none without two reviews of a rule.
10. Two proposals for one value, a value that has changed since, more than double, less than half, and combinations that a genesis couldn't have: all refused, also if the conflict arises later.
11. A stop during the wait: exactly half isn't enough, and one vote more is.
12. A node that replays all blocks, one that restores a snapshot from before, during and after a wait, and one that recovers (ADR 0007 §16) all have the same rules and app hash.
13. A node with one other parameter is found out in its first block.
14. On CometBFT: a setting and a rule change while a workflow runs.
15. The comparison of §2.2, repeated with the build's own counting.
16. Hundreds of blocks of random events, as in ADR 0015, with the totals recounted after each.

**Step 3**

17. On CometBFT, with a test release that knows version 2: the change happens in the same block everywhere; a node with the old release stops before that block, and goes on after it is updated.
18. With exactly two thirds ready, nothing happens, and after the deadline the change ends.
19. Blocks from before and after the change replay with the new release.

**All steps**

20. Every new operation has a schema, refuses malformed and repeated copies, and can't stop a validator.
21. Each rule taken out alone makes a test fail.

## 7. What it does not settle

1. **Forks and exit** (the next part of Phase 5): what a branch takes with it, and how those who leave are recognised. ([ADR 0017](0017-leaving-and-branching.md), accepted as a design.)
2. **The Presidium and its portfolios.** It would propose and coordinate, and get no vote of its own from this ADR. ([ADR 0018](0018-the-presidium.md), accepted as a design.)
3. **What the constitution and the criteria say.** The ledger holds their hashes. The texts are for the federation to write.
4. **Switching terms on, or changing the number of seats**, in a running network. It needs a version of its own.
5. **Whether validators or members are paid.** Phase 6.
6. **Appeals.** A refused applicant or a removed member can apply again. A body that hears cases would be new authority, and isn't proposed.
7. **Moving the present powers of the validators to both groups**, such as removing a validator or stopping a workflow. They stay as they are.

## 8. The owner's decisions

All six were decided as recommended (2026-12-28).

1. **Who votes?** Recommended: **two groups, validators and members, and an owner in one of them only** (§3.1). The alternatives are the validators alone, which is simpler but leaves them to make the rules for themselves, or all registered operators, which anyone can fill with false identities.
2. **How many must agree to change a rule?** Recommended: **more than two thirds in both groups** (§3.2 item 7). The alternative is two thirds of the validators and more than half of the members. With 2 of 7 validators and 5 of 24 members hostile, good changes would then pass at the first try in 58% of cases instead of 28%. With 5 of 7 and 8 of 24 hostile, harmful ones would pass in 15% instead of 0.1%.
3. **How are silent members treated?** Recommended: **they count as not yes, and a membership has to be renewed about twice a year** (§3.1 item 4). The alternative is to count only votes cast, with a quorum. More would pass, and a hostile third could use the days when few vote.
4. **How long is the wait?** Recommended: **3 days for a setting and 30 days for a rule** (§3.2 item 7). Shorter makes repairs faster. Longer gives more time to leave.
5. **Is there a fast way for emergencies?** Recommended: **no** (§5). The alternative is a shorter wait if, say, 90% of both groups agree. But whoever captures the network would use it first.
6. **Can validators be made to wait for a new version?** Recommended: **a version starts only when more than two thirds of the power is ready** (§3.3 item 19). The alternative is a fixed height. Everyone can plan for it, but if too few are ready, the chain stops there.

**Order of the build:** the three steps in order, each with its own pull request and build record.

## 9. Considered and not chosen

- **Votes by contributions to research.** One person can create both the work and the nodes that do it, and the spec keeps the two apart (§9.8).
- **Votes by coins or a deposit for proposals.** The spec rules both out as gatekeepers (§7.7).
- **A random jury of operators.** It is only as good as the list it is drawn from, and anybody can register operators.
- **Members whom the validators admit.** The second group would then depend on the first.
- **Deciding as soon as enough have said yes.** Objections that come later would never be recorded, and voters couldn't change their minds.
- **Letting members only veto settings.** It would be faster. But then silence would mean consent, which is the opposite of the rule for everything else.
- **A list of articles that no vote can change.** The code can't enforce a text, and a new version could drop the list. Stating it in the constitution remains possible.
- **Changing block sizes and the block interval by vote.** The interval is in each node's own file, so nodes would part ways until everyone had edited it.

## 10. Build record: step 1, the members

- **Status:** **Accepted** (2026-12-28), by the owner. Proposed on 2026-12-28, with its build.

### 10.1 What was built

| §3 | Where |
|---|---|
| §3.1 items 1 to 6 | new `membership.py`, with the operations `applyMember`, `voteAsMember`, `renewMembership`, `leaveMembership` and `proposeMemberRemoval` |
| Challenges, answers, withdrawals, and the validators' votes when there are too few members | `admission.py`: the operations that applications to become a validator already had |
| §3.4, the genesis | `governance` with the members and `member_criteria`; `min_members` and `member_term` in the parameters |
| §3.5, the report | new `governance_report.py`, and `dgi governance` |

The hash of the constitution's text and the periods for votes come with step 2, which is the first to use them. **No rule can be changed yet.** Without `governance` in the genesis, everything works as before.

### 10.2 Choices made while building

1. **The members' votes use the time to look and the lifetime of ADR 0015:** `application_notice` and `application_life`. A proposal to remove a member has no time to look, and lives as long as an application at most.
2. **If two members turn out to have one owner, the older membership counts** and the other rests. So nobody can choose which of its votes counts.
3. **An owner with a validator may apply.** Its membership rests until the validator has no power, so it can prepare to change sides.
4. **An owner has no vote on its own newcomer**, as with validators.
5. **While too few members count, members can't be removed either.** Otherwise the last two or three could throw each other out.
6. **Votes stay with their group.** What the validators said while they decided doesn't count once the members decide again, nor the other way round.
7. **All applications of one block are judged by the same voters.** Removals come first, one after the other, so whoever is out has no say in the next.
8. **An operator with the key of another operator can't apply**, because both are clearly the same owner.
9. **There is no "abstain" for members yet.** It would count the same as silence. It comes with the votes on rules, where the record of objections matters.

### 10.3 What to know before using it

- **Name more members than the minimum.** With exactly `min_members` in the genesis, a single one that leaves hands the applications to the validators.
- **All memberships of the genesis end in the same block** unless they are renewed. `dgi governance` shows when.
- **Validators with more than two thirds of the power can silence members.** They can record a finding that a member belongs to a validator's owner (ADR 0014). It then rests, and with too few left, the validators decide who comes in. §5 already says that such a majority is outside what the network assumes, since it could also keep the renewals out of the blocks. But this way is faster. Each finding is on record with its evidence, and the report shows who rests and why.

### 10.4 The checks of §6

The tests are in `tests/test_members.py`, and one on real CometBFT nodes in `tests/test_cometbft_members.py`.

| Check | Tests |
|---|---|
| 1. Who can apply, vote, renew, leave and be removed | `test_an_operator_becomes_a_member…`, `test_what_an_application_needs`, `test_who_votes_and_how`, `test_a_member_leaves…`, `test_a_removal_needs…` and those around them |
| 2. Counted in one group | `test_a_member_that_gets_a_validator_rests…`, `test_a_member_of_a_validators_owner_rests…` (declared and found), `test_two_members_of_one_owner…` |
| 3. The last block of a term | `test_a_membership_lapses…`, `test_a_renewal_names_the_term…`, `test_a_lapse_during_a_vote…` |
| 4. Too few members | `test_with_too_few_members…`, `test_a_group_that_died_out…`, and on CometBFT |
| 5. A genesis without members | `test_without_members_nothing_is_different`; and two mock experiments give the same results as before |
| 20. Schemas, malformed and repeated copies | The suite checks them for every operation, the new ones included |
| 21. Each rule taken out alone | 39 faults were put in, one at a time, and each made a test fail. Two did so only after the tests were improved |

Three random runs of 400 blocks each mix all of it. After every block, who counts is worked out again from nothing.

**The whole suite passes:** 2,239 tests, with 1 skipped, and 113 in the files that run on real CometBFT nodes. `ruff check` finds nothing new.

## 11. Build record: step 2, proposals, votes and waits

- **Status:** **Accepted** (2026-12-28), by the owner, with the change to the design in §11.2. Proposed on 2026-12-28, with its build.

### 11.1 What was built

| §3 | Where |
|---|---|
| §3.2, all items | new `rule_changes.py`, with the operations `proposeRuleChange`, `reviewRuleChange` and `voteOnRuleChange` |
| Item 15, the rules in force | `rules_in_force` in the state: every parameter, the checker operators, both criteria and the constitution's hash, each with the heights at which it changed. A node takes its rules from there after a restart or a snapshot |
| Item 16, what has a deadline keeps it | `registry.py`, `admission.py`, `rules/roles.py`: each looks up the parameters of the block in which something began |
| §3.4, the genesis | the constitution's hash in `governance`, and six periods in the parameters |
| §3.5, the report | `dgi governance` shows each rule with its earlier values, and each change with its reviews, votes, counts and reasons. It exits with 1 while an accepted change waits |

**The network can now change its settings and rules by a vote.** A new version of the software still needs step 3. Without members in the genesis, the rules are fixed as before.

### 11.2 One change to the accepted design

§3.2 item 9 refuses a proposal if another **open or waiting** one changes the same value. As built, **only an accepted change that waits blocks a new proposal.** Several open ones may name the same value. The first to be accepted wins, and the others end when they are counted.

The reason: as designed, a few hostile members could keep one hopeless proposal open on each value, all the time, and so stop every change without winning a vote. The purpose of item 9 is kept: two accepted changes never contradict each other. Check 10 of §6 changes in the same way.

### 11.3 Choices made while building

1. **Everybody signs with the operator's key**, validators too. The power of all validators of an operator counts together, those on trial included.
2. **The count is made at the start of the block after the last block of the vote.** A change that takes effect does so before anything else in its block.
3. **At least `min_members` of those who were members before the proposal must be left at the count.** Otherwise two or three could decide for all.
4. **A vote goes with its owner.** If a member gets a validator during the vote, its vote counts among the validators.
5. **An owner's one proposal is open until it is counted.** While it waits, the owner may make the next one.
6. **A proposal that changes a setting and a rule is a rule.** Its periods are those in force when it was made.
7. **Reviews are counted by owner when the vote opens.** Two reviewers who turn out to have one owner count once.
8. **An objection in the wait can be taken back.** Objections are counted at the end of each block, with the groups as they are then.
9. **A new checker operator must already be known to the ledger with its key, and run no node.** Otherwise somebody else could take its name first. If one is taken off the list, its checkers attest nothing new, and what they attested before still counts.
10. **`min_members` can't be raised above the number of members that count.** Otherwise no rule could change any more.
11. **`workflow_retention` can't go below what the gateways' policy promises**, and no new policy can ask for more than the ledger keeps.
12. **The parameters that can't be voted on are in the state as well.** So a difference in any of them shows in the first block.

### 11.4 What to know before using it

- **A proposal can't be withdrawn.** It runs until its count. Whoever made a mistake can ask others to vote no.
- **If too few members count, no rule can change** until enough have been admitted again. `dgi governance` says so.
- **A change that waits can still fail**, if something else changed so that the values no longer fit together. The report says why.
- **A shorter `application_life` or `member_term` applies to new applications and renewals only.** Terms that run keep their end.

### 11.5 The checks of §6

The tests are in `tests/test_rule_changes.py`, and one on real CometBFT nodes in `tests/test_cometbft_rule_changes.py`.

| Check | Tests |
|---|---|
| 6. Every parameter through a vote, at its block, with work running | `test_a_change_takes_effect_in_its_block…` for each of them, and those named `…keeps…` |
| 7. Exactly the share is not enough | `test_exactly_the_share_is_not_enough…`, `test_the_last_vote_counts…` |
| 8. Who counts | `test_a_newcomer_has_no_vote…`, `test_who_leaves_lapses_or_comes_back…`, `test_a_vote_goes_with_its_owner…`, `test_power_is_what_it_is_at_the_end…` |
| 9. Time to look, reviews, vote | `test_nobody_votes_before…`, `test_a_rule_needs_two_reviews…`, `test_who_reviews_and_when` |
| 10. What is refused, also later | `test_what_a_proposal_needs`, `test_a_combination_that_a_genesis_could_not_have…`, `test_a_conflict_that_arises_later…`, `test_an_owner_has_one_proposal_open…` |
| 11. Stopping in the wait | `test_more_than_half_of_one_group_stops…`, `test_an_objection_can_be_taken_back…` |
| 12. Replay, snapshot and recovery | `test_a_node_that_replays_restores_or_recovers…`, `test_a_snapshot_without_whole_rules…` |
| 13. A node with other parameters | `test_a_node_with_another_parameter_is_found_out…` |
| 14. Four CometBFT nodes | `test_a_setting_and_a_rule_change_while_a_workflow_runs`, then replayed to the same hashes |
| 15. The counting of §2.2 | `test_the_build_counts_as_the_comparison_did`: equal for every possible split of 7 validators and 24 members |
| 16. Random runs | `test_a_random_run_keeps_every_count_right`: three runs of 300 blocks. Each decision is worked out again from the votes |
| 20. Schemas, malformed and repeated copies | The suite checks them for every operation, the new ones included |
| 21. Each rule taken out alone | 77 faults were put in, one at a time, and each made a test fail. Four did so only after the tests were improved |

**The whole suite passes:** 2,324 tests, with 1 skipped, and 114 in the files that run on real CometBFT nodes. Two mock experiments, on networks without members, give the same results as before. `ruff check` finds nothing new.

## 12. Build record: step 3, new versions of the software

- **Status:** **Accepted** (2026-12-29), with its build.

### 12.1 What was built

| §3.3 | Where |
|---|---|
| Item 17, the version | `version` is one more rule in force, and starts at 1. New `versions.py` lists the versions that a release knows |
| Item 18, a new version is a rule | `proposeRuleChange` takes `version`: the next number, the hash of the release's source, and its environment. `dgi version` prints all three for the installed release |
| Item 19, enough must be ready | new operation `declareReady`, in `rule_changes.py` |
| Item 20, a node that doesn't know it stops | `Application` in `orderer.py` looks ahead after each block. Validators, gateways, nodes and every other follower run their blocks through it |
| §3.5, the report | `dgi governance` shows who is ready, how much power that is, and how long there is time |

There is no version 2 yet: this release knows version 1 only. The tests build a second release from a copy of the source.

### 12.2 Choices made while building

1. **A new version is alone in its proposal**, because it may start later than its wait ends, and other values shouldn't have to wait for it.
2. **Validators declare readiness once the change is accepted**, with the operator's key for all validators of that operator. They can take it back. The power counts as it is at each block, those on trial included.
3. **It starts in the first block, from the end of the wait on, before which enough were ready.** The time for this is one more wait: 30 days, as it stands when the change is proposed. After that the change ends, and the same version can be proposed again.
4. **Either group can still stop it** as long as it waits for validators.
5. **A node that stops keeps its ledger.** It says which release or environment it needs and exits with code 3. With the new release it goes on where it stopped.
6. **The version is also in CometBFT's block headers**, from its first block on. Before this, every build was version 1 there (§2.1 item 2).
7. **A validator's environment is checked against the version that its next block is under**, no longer always against the genesis. Blocks that it already has are replayed in any environment, and their results are compared.
8. **`build_ready` refuses to declare readiness for a version that the release doesn't know.** This protects against mistakes, not against a lie.

### 12.3 What to know before using it

- **A version with another environment makes every validator restart at the same moment**, since one process can't be in two environments. The chain pauses until more than two thirds of the power is back. A version that keeps the environment starts without a pause.
- **A new node that starts from the genesis needs the first version's environment**, and changes it where the version did. A node that starts from a snapshot needs only the current one.
- **A release is known by its number, not by its source hash** (changed by §13). The ledger names the hash that was voted on, but a node can't tell whether another release that also calls itself version 2 does the same. If it doesn't, the app hashes part, and that node stops. Compare `dgi version` with `dgi governance` before installing.
- **A version that adds a parameter or an operation still has to say what holds in the blocks before it.** `versions.py` says how a version is added. The first real one will show what else is needed.
- **Networks without members stay at version 1.**

### 12.4 The checks of §6

The tests are in `tests/test_versions.py`, and one on real CometBFT nodes in `tests/test_cometbft_versions.py`.

| Check | Tests |
|---|---|
| 17. The same block everywhere; an old release stops and goes on after the update | `test_a_version_starts_everywhere_at_once…` on four CometBFT nodes: three are updated one after the other while the chain runs, and the fourth stops one block before the change. A gateway's follower with the old release stops there too. A fifth node starts from a snapshot taken after the change. Also `test_a_node_that_does_not_know_the_version…` |
| 18. Exactly two thirds ready is not enough; the deadline | `test_exactly_two_thirds_are_not_enough…`, `test_after_its_time_it_ends…` |
| 19. Blocks from before and after replay with the new release | the end of the CometBFT test, `test_a_restored_copy_and_a_replay…`, `test_a_snapshot_after_the_change…` |
| 20. Schemas, malformed and repeated copies | The suite checks them for every operation, the new one included |
| 21. Each rule taken out alone | 35 faults were put in, one at a time, and each made a test fail. Six did so only after the tests were improved, and a seventh showed a line that did nothing, which was removed |

The full suite passes (2,344 tests; one skipped), and so do the test files that need a CometBFT binary (116 tests). The two mock experiments give the same results as before the change.

### 12.5 A fault found on the way

CometBFT executes a block first and commits it a moment later. A question to a validator between the two got the new block's state, labelled with the height before. This was so before this step; CI showed it in a test of the seats. Such a question now waits for the commit, at most 5 seconds, and is then told to ask again. `dgi beacon-relay` does so. The test is `test_a_query_never_shows_a_block_before_it_is_committed`.

## 13. Amendment: the source hash is checked

- **Status:** **Accepted** (2026-12-29), by the owner, with its build. It changes §12.2 items 8 and 5, and the third point of §12.3.

### 13.1 The gap

The owner found it: a vote names the hash of a release's source, but only the version's number was checked, by the declaration of readiness and by the nodes. Another build that also called itself version 2 could be declared ready and run. If its results differ, what happens depends on how much power runs it:

| Power on the other build | What happens |
|---|---|
| Less than one third | Those validators drop out, and the chain goes on |
| One third or more, up to two thirds | No block gets enough votes, and the chain stops |
| More than two thirds | The chain goes on under code that nobody voted for |

§12.3 only told operators to compare the hashes themselves.

### 13.2 What was built

1. **The declaration names the hash.** `declareReady` has a new field `source_hash`, signed by the operator. The ledger refuses a declaration whose number or hash isn't that of the accepted version, so the two thirds count only declarations for that release.
2. **`build_ready` compares the hash of its own release** with the one voted on, and its versions of Python, sympy and mpmath with the version's environment. If any differs, it refuses. It doesn't compare the hash seed, which is a setting of the validator's own process; that process checks it (§12.2 item 7).
3. **A node runs a version only if it is the release voted on, or names it.** `versions.KNOWN` now gives, for each version, the hashes of the voted releases that this one stands in for. A correction of version 2, or the release of version 3, lists the hash that was voted on for version 2. It then runs and replays that version's blocks. Any other build stops before the version's first block, as one that doesn't know the number does. This also holds for followers, gateways, reports, recovery and snapshots.
4. **A node says at once that it won't be able to go on**: when the change is accepted, and each time it is started after that. Before, it said so only when it stopped.
5. **A process takes its own hash once, when it starts.** Files changed under it don't change what it says it runs.

`dgi version` shows the hashes that a release stands in for, under `knows`.

### 13.3 What to know

- **This catches mistakes, not lies.** Anyone can change their own build so that it gives any hash. A false declaration is then signed and on the ledger, but nothing shows by itself that it is false.
- **A later release that stands in for a voted one can't be declared ready.** Only the release voted on can. A correction made during the wait therefore doesn't count, though it can run once the version has started. If the correction matters, stop the change and propose the corrected release.
- **That a later release gives the same results is its authors' word**, and only its tests support it. If it is wrong, the app hashes differ, and that node stops.
- **Every edit changes the hash**, a comment included: it covers every `.py` and `.json` file of the package.
- **The format of `declareReady` changed.** No version 2 exists, so no declaration was ever needed.

### 13.4 Tests

| What | Test |
|---|---|
| The owner's scenario: another build with the same number and other results | `test_a_version_starts_everywhere_at_once…` on CometBFT nodes: it warns once the change is accepted, stops one block before the change, and stops again when restarted. The validator then goes on with a later release that names the voted one |
| It can't be declared ready, and the ledger doesn't count its hash | `test_another_build_with_the_same_number_is_not_ready`, `test_a_release_in_another_environment_is_not_ready` |
| It stops as a node, in a replay and on a snapshot; a later release goes on, to the same app hashes | `test_another_build_with_the_same_number_stops_and_a_later_release_goes_on` |
| The early warning, once, and only when it is true | `test_a_node_that_will_not_run_it_says_so_as_soon_as_it_is_accepted`, `test_a_node_that_has_stopped_says_only_that` |

20 faults were put in, one at a time, and each made a test fail; five did so only after the tests were improved. The full suite passes (2,349 tests; one skipped), and so do the test files that need a CometBFT binary (116 tests). The two mock experiments give the same results as before the change.

## 14. Amendment: the libraries are part of the release

- **Status:** **Accepted** (2026-12-29), by the owner, with its build. It extends §3.3 item 18 and [ADR 0007](0007-consensus-boundary.md) §11.5 item 3, and builds what ADR 0007 §5.4 and §10 already say: validators run the same library versions.

### 14.1 The gap

The owner found it. The hash of the source covers only this package, and the environment named only Python, sympy, mpmath and the hash seed. Other libraries also decide what a block's result is, and any version of most of them was accepted:

| Library | What it decides |
|---|---|
| `cryptography`, with the OpenSSL built into it | which signatures count |
| `jsonschema` and what it needs | whether registrations, checkpoints, grants and verification records are accepted |
| `py-arkworks-bls12381` | which beacon rounds count |
| `protobuf` | nothing by itself: it carries CometBFT's messages |

ADR 0007 says that Ed25519 libraries differ on some signatures, and that every validator runs the same pinned library. Nothing pinned or checked it. No real difference is known: the oldest versions allowed until now (cryptography 42.0.0, jsonschema 4.20.0) gave the same answers as today's on 2,594 edge cases of signatures and in five test files.

### 14.2 What was built

1. **One list, `src/dgi/libraries.json`,** has the exact version of each of these libraries and of what they need, and the OpenSSL that `cryptography` was built with. It is part of the source, so its hash is what a vote on a release names (§13).
2. **`pyproject.toml` requires exactly those versions.** Tests check that the two agree, that the source imports no other library that could matter, and that no listed library needs one that is left out.
3. **The environment names them.** It is now `{python, pythonhashseed, libraries}`, in the genesis and in a proposal of a new version. The ledger checks only the form of the list. So a later release can need other libraries, and today's nodes still accept its proposal.
4. **A validator refuses to start** if a library in its process isn't the one its release is made for, or if its release is made for other libraries than those the network named. It reads what is installed once, when it starts. `build_ready` refuses for the same reasons. (A missing library was passed over until §16.)
5. **A correction can change a library without a vote.** Its list names the libraries it replaces, under `replaces`. It then runs on a network that named those. The validators can update one at a time.
6. **`dgi version` shows the list**, and under `installed_otherwise` what is installed in another version.

### 14.3 What to know

- **A security fix in a library needs a release of this software**, with the new version in both files and the old list in `replaces`. It needs no vote. While validators change over, both versions are in use, and the release's authors vouch that the results are the same. If they aren't, it has to be a new version, with a vote.
- **After version 1, such a release must also name the voted release's hash** in `KNOWN` (§13).
- **A new version with other libraries** can list the ones before it in `replaces` too. Its validators can then change during the wait. If it can't, because results differ, they all restart when it starts (§12.3).
- **Version numbers are checked, not files.** A library that was changed but kept its number isn't noticed.
- **Only validators check it.** A gateway or another follower compares its results with the app hashes, as before.
- **Of Python, only the first two numbers count**, as before, so its security fixes need nothing.
- **A genesis written before this is refused**, because its environment has another form. No network is known to run on one.
- **`pip install` now asks for exact versions.** Whoever uses this package next to others may need an environment of its own for it.

### 14.4 Tests

They are in `tests/test_environment.py`, unless another file is named.

| What | Test |
|---|---|
| The two lists agree, and nothing that matters is left out | `test_the_package_requires_exactly_the_listed_versions`, `test_no_library_that_the_source_uses_is_left_out`, `test_this_process_has_the_listed_versions` |
| Each library, in another version, stops the validator | `test_a_process_with_another_version_of_any_library_is_refused`; the validator's own process in `tests/test_restart_genesis.py` |
| Replacing libraries; only the exact ones are ready | `test_a_release_runs_for_the_libraries_it_is_made_for_and_those_it_replaces`, `test_only_the_libraries_voted_on_are_ready` |
| A correction with another list goes on after the voted release | `tests/test_cometbft_versions.py`, on CometBFT nodes |
| The form, in a genesis and in a proposal | `test_the_form_of_an_environment` |

22 faults were put in, one at a time, and each made a test fail; two did so only after the tests were improved. The full suite passes (2,360 tests; one skipped), and so do the test files that need a CometBFT binary (116 tests). The two mock experiments give the same results as before the change.

`tests/test_cometbft_copies.py` failed once on the way. The fault was the test's, and older than this change: it read the copies' state from logs that went on while it stopped the gateways one by one, so a gateway could find another silent. It now uses the logs from before the first is stopped.

## 15. Amendment: what checkers run tests with is exact too

- **Status:** **Accepted** (2026-12-29), by the owner, with its build. It adds to §14 and to [ADR 0007](0007-consensus-boundary.md) §7.4.

### 15.1 The gap

The owner found it. A solution's tests are run with pytest, which was required as `pytest>=8` and was in no list. Pytest also loads every plugin that happens to be installed.

**This is about checkers, not validators.** No validator runs those tests (ADR 0007 §7.4). Registered checkers run them and sign the outcomes, and the validators count the signatures. So a difference in pytest can't make two validators disagree on a block. It can do this:

- **Give a wrong outcome.** With a plugin that makes tests pass, a wrong solution was "1 passed". So was one with a `pytest.ini` in the directory above, such as `/tmp`, where the code runs without the sandbox: a second way that turned up while this was built. At least two operators must agree, but several can have the same plugin.
- **Keep honest checkers from agreeing.** The ledger compares whole outcomes, with pytest's summary line in them. If a plugin or another version only words that line differently, they don't count as the same, and the check may never settle.

A checker's registration names its pytest version. Nothing compared it with the release's, and it names no plugins.

### 15.2 What was built

1. **No installed plugin is loaded** when a solution's tests run, with the sandbox and without it.
2. **No configuration from outside is used.** An empty `pytest.ini` lies beside the tests, and pytest takes the nearest.
3. **`libraries.json` has a second list, `checkers`:** pytest and the four packages it needs. `pyproject.toml` requires exactly those versions. The list is under the source's hash, as the first is.
4. **A checker signs nothing with other versions.** `build_attestation` refuses if a package of that list is missing or in another version, or if one of the libraries of §14 is (missing ones only since §16): `sympy` decides the formulas that are left to checkers. A federation with checkers refuses before it registers anything.
5. **`dgi version` shows the second list**, and what differs from it.

The two lists do different things:

| List | Protects | Who refuses |
|---|---|---|
| `libraries` | what a block's result is | a validator, when it starts; a checker, before it signs |
| `checkers` | what a checker attests | a checker, before it signs |

A validator doesn't look at the second list, and the environment in a genesis or a proposal doesn't name it. So another pytest changes nothing that a network has voted on, except that it is a new release with a hash of its own (§13).

### 15.3 What to know

- **The ledger can't tell what a checker ran.** This stops mistakes, not lies. Against those, as before, two operators that are independent of each other must agree.
- **Tests can't use pytest plugins any more**, such as one for `async` tests. None of this repository's tasks does.
- **What else is installed can still matter.** A solution can import any package that the checker has. One that needs `numpy` passes only where it is installed.
- **The machine and Python still matter:** time limits, and the Python version, which a checker's registration names and nothing compares.
- **While checkers change to a release with another pytest**, those on the old one and those on the new one may word a summary differently, and then don't count as agreeing.

### 15.4 Tests

| What | Test |
|---|---|
| A plugin changes nothing, with and without the sandbox | `test_an_installed_plugin_changes_nothing` in `tests/test_code_sandbox.py`, which also shows that the plugin works where it is loaded |
| Nor does a configuration above | `test_a_pytest_configuration_in_a_directory_above_changes_nothing`, there |
| A checker with anything in another version, or missing, signs nothing | `test_a_checker_with_another_version_of_anything_signs_nothing` in `tests/test_environment.py` |
| A federation with such checkers doesn't start; a validator doesn't care | `test_a_federation_whose_checkers_differ_does_not_start`, `test_a_validator_does_not_look_at_what_checkers_use` |
| The lists agree, and leave out nothing that pytest needs | `test_the_package_requires_exactly_the_listed_versions`, `test_nothing_that_runs_the_tests_is_left_out` |

13 faults were put in, one at a time, and each made a test fail; one did so only after a test was improved. The full suite passes (2,367 tests; one skipped), and so do the test files that need a CometBFT binary (116 tests). The two mock experiments give the same results as before the change.

## 16. Correction: a missing library is refused too

- **Status:** **Accepted** (2026-12-29), by the owner, with its build. It corrects §14.2 item 4 and §15.2 item 4.

### 16.1 The gap

The owner found it. A library that was missing altogether was passed over, by the check of a validator's start, by `build_ready` and by a checker. The reason given was that what needs a library can't run without it. That is not so in two cases, tried with each of the 11 packages in turn:

- **Only its installation record is missing**, for example because it was copied in by hand. It works, nothing says which version it is, and every check passed. This was so for all 11.
- **The library itself is missing, and nothing has needed it yet.** For seven of them, `jsonschema` and `py-arkworks-bls12381` among them, a checker still signed and a validator's check passed. The other four stop the program as it loads.

No way was found for this to make two validators disagree on a block: from the code, one without such a library stops with an error when it needs it. But §15.2 already said that a checker with a missing library signs nothing, and that wasn't true.

### 16.2 What was built

1. **A missing library counts as a different one**, for a validator that starts, for `build_ready` and for a checker. The message says that it isn't installed, and which version it must be.
2. **One exception, for checkers only: `protobuf`.** It only carries CometBFT's messages, and it comes with the extra `cometbft`. A checker that does have it needs the exact version. A validator can't do without it.
3. **`dgi version` lists missing libraries** under `installed_otherwise`. Where the extra `cometbft` isn't installed, it says so of `protobuf`: that process can't be a validator.

**What to know:** `build_ready` now refuses where `protobuf` is missing. So an operator declares readiness in the environment that the validator runs in, and not in one without the extra `cometbft`.

### 16.3 Tests

All in `tests/test_environment.py`: each library, missing, stops a validator (`test_a_process_with_another_version_of_any_library_is_refused`), a declaration (`test_only_the_libraries_voted_on_are_ready`) and, but for `protobuf`, a checker (`test_a_checker_with_another_version_of_anything_signs_nothing`).

Six faults were put in, one at a time, and each made a test fail. The full suite passes (2,367 tests; one skipped), and so do the test files that need a CometBFT binary (116 tests). The two mock experiments give the same results as before the change.

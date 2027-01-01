# ADR 0019: The economic layer, a coin that pays for work and buys no power

- **Status:** **Accepted** (2026-12-30), by the owner, as a design, with the recommended answers to the seven decisions of §8. Proposed on 2026-12-30. Step 1, the report of who contributed what, is built; its build record (§10) is accepted (2026-12-31). Step 2, the coin and the treasury, is built, off by default; its build record (§11) is accepted (2026-12-31), with the change to item 8 that §11.2 describes. Step 3, paying for work and for validators, is built; its build record (§13) is accepted (2026-12-31), with the change to item 12 that §13.2 describes. Step 4, passing coins on and replacing an operator's key, is built, off by default for the coins; its build record (§15) is accepted (2026-12-31). §16 corrects it for two operators that had one key, §17 counts them as one owner in all of governance, and §18 does so for the validators' open proposals too.
- **Depends on:** [ADR 0007](0007-consensus-boundary.md) (settled checks, the cap on open roles), [ADR 0014](0014-operator-dependencies.md) (one owner counts as one), [ADR 0015](0015-validator-admission-and-terms.md) (validators), [ADR 0016](0016-changing-the-rules.md) (votes of two groups), [ADR 0017](0017-leaving-and-branching.md), whose §5 and §7 item 2 left the coin in a branch open
- **Date:** 2026-12-30
- **Spec sections:** §9.9, §13.7, §14, §19 (Phase 6)

## 1. Context

The spec wants an economic layer that keeps people taking part, "without allowing economic wealth to purchase constitutional sovereignty". It lists a coin, contribution accounting, incentives for validators, resource allocation, rules for a treasury, an analysis of attacks, and rules for a fork.

It also warns (§14.5) that details should follow demonstrated use, and no network runs this software yet. So this ADR decides as little as possible, puts what needs no coin first, and leaves the coin off by default.

## 2. What was found

### 2.1 In what is built

Items 1 and 2 were tried on `main` after pull request 238. The others were read.

1. **One requester can block everybody, for nothing.** With the cap on open roles set to 12, four workflows of one requester filled it, and the next draw was refused. The real cap is 1,000 roles, so 333 workflows. Registering one costs nothing. For a task without a check, the requester doesn't even have to belong to a registered operator.
2. **A requester can make right answers count as wrong.** It commits to a false answer key. Two right answers were then settled as `failed`, and both nodes got a failed check on their record. The commitment only proves that the key wasn't changed later.
3. **The ledger already records most contributions:** who did which role and when, what each check gave, who gave up, whose vote each block's reports contain, and which gateway confirmed that it stored what. Nothing adds it up for each owner.
4. **It can't tell honest work from work on a task that one asks oneself.** One owner can be the requester and own some of the nodes.
5. **An operator's key can't be replaced** (ADR 0007 §36). Today a leaked one costs an operator its nodes. With a coin it would also cost its money. (Since built: §15.)

### 2.2 In how to pay for work

Four ways were compared in [`spikes/economy/pay.py`](../../spikes/economy/pay.py). The unit is what one role costs an honest node. A role pays 1.5, and a workflow of three roles pays a fee of 1.5 on top. The table shows what each way of cheating is worth:

| Way | A workflow that one asks oneself, owning 1/6 of the roles | Owning 1/2 | A false answer key: the requester saves | An honest solver then loses | A node that answers nonsense, with a check | Without a check |
|---|---|---|---|---|---|---|
| New coins for each workflow | **+0.75** | **+2.25** | 0 | 0 | **+1.00** | **+1.00** |
| The requester pays for what is delivered | -5.25 | -3.75 | 0 | 0 | **+1.00** | **+1.00** |
| The requester pays for what is right, and keeps the rest | -5.25 | -3.75 | **3.00** | 1.50 | -0.50 | **+1.00** |
| The requester always pays, and what is wrong goes to the treasury | -5.25 | -3.75 | 0 | 1.50 | -0.50 | **+1.00** |

- **New coins for work are free money for whoever makes up work.** This is the one way that can't be repaired by changing the amounts.
- **Paying only for right answers rewards a false key,** unless the requester pays the same either way.
- **No way stops nonsense where there is no check.** Paying for agreement would, but then a node earns most by saying what others will say. The spec says that agreement isn't proof, so it shouldn't be what pays.

### 2.3 In where the coins end up

The same model runs a closed network of 40 owners over 60 periods. Ten only ask, twenty mostly work, ten do both:

| Coins | Wanted work that is paid, first 5 periods | Last 10 of 60 | Held by the twenty that mostly work | All coins, start = 1 |
|---|---|---|---|---|
| A fixed number, fees stay in the treasury | 48% | **2%** | 2% | 1.0 |
| Fees are given out again | 62% | 25% | 95% | 1.0 |
| The same, and a few new coins | 70% | 37% | 98% | 4.0 |
| The same, and many new coins | 94% | 75% | 99% | **13.0** |
| Fees are given out again, and workers sell half of what they gain | 85% | **97%** | 78% | 1.0 |

- **A treasury that only takes stops the network.** Its fees have to come out again.
- **If coins can't be passed on, they pile up with those who work,** and those who only ask run dry. New coins hide that for a while, and make every coin worth less.
- **What keeps it going is that workers can pass coins on** for something they want.

### 2.4 In what a price does against blocking

Filling the cap once costs as much as 333 usual workflows with a fixed fee, and 602 with a fee that doubles with each eighth of the cap above half of it. Today it costs nothing. The roles close within their deadlines, so whoever wants to block has to pay again and again. A rich attacker still can.

The numbers in §2.2 to §2.4 are made up. They compare ways, and predict nothing.

## 3. Decision

**The one rule behind all the others: a balance decides nothing but whether its owner can pay.** No rule that admits, votes, draws, suspends, removes or ends anything reads a balance or a payment. The coin gives no vote, no seat, no office, no better place in a draw and no earlier turn.

A network has a coin only if its genesis says so (`coin`, off by default), or if both groups introduce it by a change of a rule (ADR 0016). While it is off, the network works as today.

### 3.1 Step 1: who contributed what, without a coin

1. **`dgi contributions`** computes from the blocks, for each owner and period: roles done, given up and missed; what the checks gave; workflows asked for; blocks whose reports contain its validator's vote; what its gateways confirmed as stored; reviews, votes and statements in governance.
2. **It shows what can't be known.** Work for one's own requests is counted apart. For work without a check it says that nobody has shown it to be good. It gives **no total score**, since adding unlike things would be a judgement.
3. It needs no new operation and no state, and is of use without a coin.

### 3.2 Step 2: the coin and the treasury

4. **Whole numbers only.** An account belongs to an operator, or is the treasury. The unit is a millionth of a coin. At every height, all balances, what is locked and the treasury add up to all coins that there are.
5. **At the start all coins are in the treasury** (`coin_supply`, in the genesis or in the vote that introduces it). Nobody is appointed rich, the founders included.
6. **No new coins,** except by a change of a rule: `coin_new`, per period, 0 by default. The code allows at most 2% of all coins in twelve periods. New ones go to the treasury.
7. **The treasury has no key.** Coins leave it only by a vote or by item 13. A proposal names up to 16 operators and an amount for each, one purpose out of a fixed list (work requests, validators, gateways and storage, software, security, research), and the hash of a document with the reasons and interests.
8. **More than half of each group has to agree,** validators by power and members by number, with the times of a setting (ADR 0016 §3.2): one day to look, seven to vote, three to wait, and either group can stop it with more than half in that time. **Owners that would be paid don't vote,** and aren't counted. (Changed by §11.2: they can't say yes, but are counted.)
9. **At most a tenth of the treasury in one period.** So nobody can empty it in one go, also with both groups captured.
10. **Nobody can take coins from an account.** There is no operation for it, no fine and no stake. A vote can introduce the coin, but not abolish it, since that would take everybody's.

### 3.3 Step 3: paying for work and for validators

11. **The requester's operator pays, at a price that is the same for everybody:** `coin_role_price` for each role, `coin_fee` for the workflow. Both are rules, changed by a vote. The registration says what it accepts to pay at most. The amount for all roles, a third solver included if the policy may ask for one, is locked.
    - **No bids.** With bids, a requester could choose the price at which only its friends' nodes take part, and so steer the draw.
    - **The fee doubles with each eighth of the cap on open roles above half of it.** What it is above the usual fee goes to the treasury, so no validator gains when the network is full.

12. **When the workflow ends, each role is paid or not:** (Changed by §13.2: as soon as its result is final.)

    | What happened | The role's price goes to |
    |---|---|
    | A review, or an answer to a task without a check, was delivered | the node's operator |
    | An answer passed its check, also a partial one | the node's operator |
    | The check gave no result, or the requester didn't reveal its key | the node's operator |
    | An answer failed its check, or wasn't published in time | **the treasury, never back to the requester** |
    | Nobody did the role, or the validators stopped the workflow before it was done | back to the requester |

    A review is paid whatever it says. The fee is never paid back.

13. **Validators share half of the usual fees of a period,** and the treasury gets the other half. Each owner with a validator gets the same, however much power it has, if its votes are in the reports of at least half of the period's blocks. A proposer chooses which votes it reports, so a sharper measure could be used against a rival.
14. **Members and holders of an office aren't paid** for being one. Otherwise people would seek a seat for the money, and whoever pays would have a say.

### 3.4 Step 4: passing coins on

15. **`transferCoins`** moves coins from one operator to another. It is a rule of its own, `coin_transfers`, **off by default** also where there is a coin.
16. **An operator's key can be replaced before that,** by `rotateOperatorKey`, signed by the old key and the new one. This closes §2.1 item 5 for a key that is only at risk. A stolen one can be used by the thief first.

### 3.5 In a branch

17. **Every balance goes along, and so does the treasury.** What is locked goes back to the requester, since work under way ends (ADR 0017 item 12). An operator that is away keeps its balance and can't use it.
18. **The two are different coins.** Each is named after its network, and an operation signed for one is refused in the other. Nobody outside is bound to accept either.
19. **A branch can't change the balances of some.** Its genesis can say that it has no coin, for everybody. Otherwise it takes all as they are.

## 4. Every limit, and its way out

| Limit | Way out | Depends on |
|---|---|---|
| A requester has no coins | work, ask for a grant, or get some from another operator | itself; both groups; `coin_transfers` |
| The price is too low, and nodes leave | a vote changes it; an operator can suspend its nodes until then | more than two thirds of both groups |
| The price is too high, and nobody asks | the same | the same |
| The treasury is empty | fees fill it, or a vote allows new coins | time; both groups |
| Coins are needed fast | none beyond the tenth of item 9 | time |
| Both groups are captured | they can give themselves a tenth of the treasury in each period; balances are safe, and others can branch | nobody |
| A key is lost | the coins are lost | nobody |
| A balance came by fraud outside the network | none in the protocol | courts |

## 5. What it proves, and what it does not

- **Proved by the ledger:** every coin and where it came from, what was paid for which role, and who voted for each grant.
- **Not proved: that paid work without a check was any good** (§2.2). A lazy node earns there until requesters or validators act. Tasks with a check are the better buy.
- **A false key still hurts honest solvers.** They aren't paid, and their record suffers as today. The requester gains nothing and pays in full, so it is spite, not profit. The report of step 1 shows requesters whose keys fail unusually many answers.
- **Hidden owners can be paid twice as validators.** Admission is the protection, as before.
- **Wealth still has influence.** It buys work, attention and favours outside the network. The rule in §3 stops it from buying anything inside.
- **It doesn't show that the coin is worth anything.** If nobody wants one, nobody works for it.
- **A coin that can be passed on may be regulated,** as a payment or as an investment, and can bring taxes and duties to check on people. It differs by country. Nobody should switch on transfers in a public network without legal advice. This ADR gives none.

## 6. Checks, fixed before the build

**Step 1**

1. The report equals a count by hand for a run with each kind of contribution, and for each owner with several operators. Work for oneself is apart.

**Step 2**

2. At every height of every test, all coins add up. No operation makes a balance negative.
3. A grant with every refusal: exactly half in each group, an owner that would be paid, more than a tenth, more than 16 operators, a stop during the wait, two grants that together exceed the tenth.
4. The coin is introduced by a vote while work is under way. It can't be abolished. New coins stay within 2%.

**Step 3**

5. Every row of item 12, with a third solver, a replaced node, a stopped workflow and a missed reveal.
6. The cheating of §2.2 with the build's own rules: asking oneself, a false key, nonsense. The signs are those of the fourth row.
7. The cap is filled with a rising fee, and the cost is that of §2.4.
8. Validators: present in half of the blocks and in one less, two of one owner, a term that ends during the period, a proposer that leaves out a rival.

**Step 4**

9. Transfers: every refusal, off and on, to oneself, to an unknown operator, sent twice.
10. A key is replaced while the operator has nodes, a validator, a membership, an office, open work and coins. The old key can do nothing afterwards.

**All steps**

11. **Balances give no power.** In every test of the suite, all operations but those that pay run with the balances out of reach. Two networks, one with all coins at one hostile owner, accept and refuse the same votes, admissions and draws.
12. A branch from a network with open work, locked coins and a treasury: everything adds up, before and after.
13. On CometBFT: a grant, a paid workflow, a transfer, state sync and a full replay.
14. Schemas, malformed and repeated copies, limits of the state, and each rule taken out alone.
15. A network without a coin has the same results as before.
16. The model of §2.3 with the build's own rules, over several periods.

## 7. What it does not settle

1. **The amounts.** What a role costs depends on models and prices, which no network has shown yet. The defaults will be placeholders, and the genesis has to name them.
2. **Different prices for different work.** Code can cost more than a short question. One price is the start.
3. **Paying gateways by the byte or by time.** A receipt proves that something was stored once, not that it still is. Until there is a better proof, grants pay for storage.
4. **Paying checkers** that attest results.
5. **Exchange with other chains or with money.** Outside this ADR.
6. **Privacy.** All balances and payments are public.
7. **What happens to coins whose owner is gone.** They stay where they are.

## 8. The owner's decisions

All seven were decided as recommended (2026-12-30).

1. **A coin at all, now?** Recommended: **build it, off by default** (§3). §2.1 item 1 shows a real gap that only a cost closes, and the spec asks for it. The alternative is step 1 only, until a network runs. This follows §14.5 most closely, and leaves Phase 6 half open.
2. **Who pays for work?** Recommended: **the requester, at one price for all** (item 11). New coins for each workflow would be the easiest start, but they pay for made-up work (§2.2). Bids find the right price better, but let a requester steer the draw.
3. **What is paid?** Recommended: **what is delivered, except an answer that failed its check, and the requester never gets that money back** (item 12). The alternative is to pay for everything delivered. This protects honest solvers from a false key, and pays for nonsense everywhere.
4. **Who has the coins at the start?** Recommended: **the treasury, all of them, and no new ones** (items 5 and 6). The alternative is a list in the genesis. It gets going faster, and those who write it are rich from the first block.
5. **Can coins be passed on?** Recommended: **build it, off by default, together with replacing a key** (§3.4). §2.3 shows that a network of askers and workers dries up without it. But it brings legal duties, so both groups should switch it on knowingly. The alternatives are never, which makes the coin a credit for those who work themselves, or on from the start.
6. **Who decides on the treasury?** Recommended: **more than half of both groups, at most a tenth per period** (items 7 to 9). More than two thirds would be safer, and with few voters nothing might ever be paid out. §2.3 shows what that does.
7. **What happens to coins in a branch?** Recommended: **all balances go along, as another coin** (§3.5). The alternative is that a branch starts at zero. Then leaving costs everything one has, and the right to leave is worth less.

**Order of the build:** the four steps as above, each with its own pull request and build record.

## 9. Considered and not chosen

- **Stake, and losing it as a penalty.** The spec wants it only if measured needs call for it (§9.9). It would give seats to those who have coins, and validators are chosen by admission. Removal is the penalty.
- **Pay by power or by the number of nodes.** That rewards splitting up and piling up. Validators get the same for each owner.
- **Paying for agreement** where there is no check (§2.2).
- **Coins that lose value when they lie idle,** so that they circulate. It takes from those who save for a large task, and those who only ask still depend on others.
- **A limit on open work for each requester instead of a price.** New requesters cost nothing to make, so it stops nobody.
- **Another chain's coin or a stablecoin.** The network would depend on it, which the spec rules out (§2.3).
- **A fee on every operation.** Then votes, answers, reports of incidents and leaving would cost money. Only asking for work does.

## 10. Build record: step 1, who contributed what

**Status: accepted (2026-12-31), by the owner.** Proposed on 2026-12-30.

### 10.1 What was built

`dgi contributions` (`src/dgi/contributions_report.py`) replays the blocks and counts, for each owner and period:

| Part | What is counted |
|---|---|
| Work, for each role | given, done, given up or taken away, by reason; then what came of what was done |
| Requests | workflows with and without a check, what their checks gave, missed reveals and syntheses, claims of agreement that were false or never proved |
| Storage | artifacts and bytes that its gateways signed for |
| Validator | blocks whose reports could have had its vote, and those that had it |
| Checkers | attestations |
| Governance | votes, approvals, reviews, challenges, statements and answers |

- **Work and storage are split** into for others, for oneself, and for requesters that no operator has registered.
- **What came of an answer** is one of: passed, passed in part, failed, withheld, no check, no result. A review is right, wrong or unclear if the check of the hypothesis settled it. A sealed answer that is revealed later is counted on top of "no check".
- **It names four things that it can't show,** in the report itself (`not_shown`). There is no total score.
- The length of a period is `--period`, in blocks. By default it is how often an office reports, by the genesis.
- No operation, rule or state was added. The command always exits with 0 if the blocks replay, since a count is no alarm.

### 10.2 What had to be decided on the way

1. **Everything counts when it happened.** An answer given in one period and judged in the next shows in both. So a period that is over doesn't change, and payments can be based on it.
2. **Who has one owner is the exception: it is as known at the last block.** If two operators turn out to be one, their work for each other becomes work for oneself, in the past too. Otherwise hiding an owner until the end of a period would pay. **Steps 2 and 3 can't work like that:** what was paid stays paid.
3. **An owner with several validators counts once in a block.** It is expected if any of them has power, and has voted if any of their votes is there.
4. **A vote that is changed later is still one.** Otherwise changing one's mind often would look like work.
5. **An answer that nobody published isn't held back if gateways had signed for it.** This is the rule of ADR 0013. It counts as no result.

### 10.3 The check of §6

| Check | Result |
|---|---|
| 1. The report equals a count by hand | one workflow in full, and each kind of contribution on its own, in `tests/test_contributions.py` |
| 1. Owners with several operators, and work for oneself apart | operators that declare one owner after the work was done, and an owner with two validators |

Beyond that check:

- **Against counts by other code.** The ledger keeps performance records for its draws. Over 12 workflows, roles given and done, answers passed and failed, and reviews right and wrong are the same in both.
- **Nothing is lost or counted twice.** Every role given is done, given up, closed or open. Every role done has one outcome or waits for it. This is checked in most tests, and the periods add up to the whole.
- **A branch** counts from its own first block.
- **On CometBFT,** with four real validators: the votes come from the engine, and two nodes' blocks give the same periods.
- **Faults:** 35, each made alone in the report. The first run missed 12, and each got a test. 34 are caught now. The last one changes nothing that can happen today: it drops a guard against scoring an answer twice, and an empty answer is never scored.

**The suite:** 2,589 passed and 1 skipped without a CometBFT binary. Of the files that need one, only `tests/test_cometbft_presidium.py` was run here, since only it uses the report. It passes, and CI runs the rest.

### 10.4 What to know before using it

- **Votes on blocks are only known where the genesis turns on vote extensions.** Without them, no block has reports, and the validators have no row.
- **The next block carries a block's votes,** so they count in the period of that next block. The last block's votes aren't there yet.
- **A proposer can leave out votes** as long as more than two thirds of the power is there. So a few missing votes say little about a validator (item 13).
- **It reads the whole chain each time,** as the other reports do. A node that started from a snapshot doesn't have the first blocks, and can't make it.
- **In a branch, what happened in the ancestor isn't in the report.** Run it on the ancestor's blocks for that.

## 11. Build record: step 2, the coin and the treasury

**Status: accepted (2026-12-31), by the owner,** with the change of one rule of the design in §11.2. Proposed on 2026-12-31.

### 11.1 What was built

| Part | What it does |
|---|---|
| `coin` | whether there is a coin. Off by default |
| `coin_supply` | how many there are at the start, in millionths. The genesis, or the vote that introduces the coin, has to name it. At most 9·10¹⁵ |
| `coin_new` | new ones for the treasury with each period, 0 by default |
| `coin_period` | the length of a period, 2,600,000 blocks by default, about 30 days. It is fixed by the genesis |
| `proposeTreasuryGrant` | names 1 to 16 operators, an amount for each, one of six purposes, and the hash of a document |
| `voteOnTreasuryGrant` | yes, no or abstain, then stop or keep during the wait |
| `dgi treasury` | shows all coins and where they are, each account with what was paid into it, and each grant with its votes. It exits with 1 while a grant waits, so that people look at it in time |

The rules are in `src/dgi/treasury.py`. There are now 64 operations.

- **A coin needs members,** since they vote on every grant. A genesis without them can't have one.
- **The coin, once there, can't be voted away.** Nor can `coin_supply` be changed again.
- **A branch says how many coins go along,** in its own `coin_supply`. Every node counts them again, and refuses the genesis if the number differs. `dgi branch` fills it in. With `coin` off, nobody's coins go along. Open grants end, and periods begin anew.

### 11.2 A change of the accepted design

Item 8 says that owners that would be paid don't vote, and aren't counted. **That could be abused.** A proposal could name its opponents and give each a millionth of a coin. They would lose their vote, and their right to stop it. With six members, two could then win the members' vote against four, by naming three of them. The same works among the validators.

The build does this instead: **such an owner can't say yes. It is counted, and can say no, abstain or stop.** So naming somebody never makes a grant easier to pass.

**What it costs:** a grant can't pay half of a group or more, since too few would be left to agree. Paying all validators for their work isn't meant to be done by a grant anyway, but by item 13.

### 11.3 What had to be decided on the way

1. **Whoever is paid has said who owns it.** Otherwise nobody could tell that a voter pays itself. One operation, `declareAffiliation`, is enough. If the validators find out during the vote that a payee and a voter have one owner, that voter's yes no longer counts.
2. **The tenth is that of what the treasury held when the period began.** It is checked when a grant is proposed, counted and paid. If two accepted grants together exceed it, the later one ends unpaid, and can be proposed again.
3. **The 2% is measured by `coin_supply`,** so by the coins at the start. This is a little stricter than item 6, needs no balance, and makes the growth even instead of compound.
4. **`coin_period` can't be changed by a vote.** Halving it would double both limits of items 6 and 9.
5. **`coin_new` may go from 0 to any allowed value, and back to 0.** The rule that one change at most doubles or halves a value can't work from 0, and the 2% limits it.
6. **A payee that leaves the network during the vote is still paid.** Otherwise one of them could end a grant for all.
7. **If the proposer leaves before the count, the grant ends.** Once accepted, it goes on, as with a change of the rules.

### 11.4 The checks of §6

| Check | Result |
|---|---|
| 2. All coins add up, none is negative | checked after every block of every test of the suite (`tests/conftest.py`) |
| 3. A grant with every refusal | exactly half in each group, an owner that would be paid, more than a tenth, 17 operators, a stop by each group, grants that together exceed the tenth, the attack of §11.2 |
| 4. Introduced by a vote while work is under way | yes; it can't be abolished; new coins over twelve periods are 1.9992% |
| 11. Balances give no power | in every test, all other operations and rules run with the coin's part of the state out of reach. Three random runs of applications, votes, renewals and rule changes, and a run with draws, give the same results when all coins belong to one member or operator |
| 12. A branch | adds up before and after; also without a coin, and with one that the ancestor didn't have. No work locks coins yet, so that part comes with step 3 |
| 13. On CometBFT | a grant is voted on while a workflow runs, a node joins by state sync during the wait, and two nodes' blocks replay to the same report |
| 14. Schemas, malformed and repeated copies, each rule taken out alone | both operations, as for all others. 71 faults, each made alone: the first run of the new tests missed five. Four got a test, and an older test catches the fifth |
| 15. A network without a coin is as before | the mock experiments give the same results as `main` |

**The suite:** 2,659 passed and 1 skipped without a CometBFT binary. The 130 tests that use one pass too, but for `tests/test_round_attack.py`, which needs a special binary and runs in CI.

### 11.5 What to know before using it

- **The coin does nothing yet.** Nobody can spend it until step 3, or pass it on until step 4.
- **Every network's state changes,** since the new rules are in it. So all nodes of a network have to run the same release, as with each step before.
- **A lost key means lost coins,** since keys of operators can't be replaced before step 4.
- **A hidden owner can still vote for its own grant.** The declarations can be false. The three days of waiting are there so that others can look.
- **Both groups together can pay themselves** a tenth of the treasury in each period. That is the limit of item 9, not a fault.

## 12. Correction: a report survives a proposal withdrawn in its own block

**Status:** built on 2026-12-31, at the owner's request. The owner found it.

**The gap.** If an operator proposed a grant and left the network in the same block, `dgi treasury` stopped with an error. It looked the proposal up in the state at the end of the block, and leaving had already ended it. The block itself was right, and so was the state.

- **`dgi governance` had the same fault,** since step 1 of ADR 0017, for a change of a setting, a rule or the version (ADR 0016).
- **`dgi presidium` had it through that report,** where an office based its own on it.
- Blocks don't change. So one such block would have broken the report on that network for good, and any member could cause it.

**What was built.** The state machine tells the reports what happened in each block (`rule_events`, `treasury_events`, which aren't state). It now also names each proposal with its times when it is made. Both reports read them there. No rule, state or app hash changes.

**Tests** (`tests/test_reports_in_one_block.py`): 14 ways to open something, each followed by leaving in the same block, and all seven reports that need only the blocks. Such a proposal is shown as withdrawn, with the times that it has if its proposer stays. A new operation that proposes something has to be added to the list, or a test fails.

With the old reports, nine of the new tests fail. With the new ones all pass, as does the suite: 2,679 tests, and one skipped, without a CometBFT binary. Of those that use one, four files that read these reports were run, and pass.

## 13. Build record: step 3, paying for work and for validators

**Status: accepted (2026-12-31), by the owner,** with the change to item 12 in §13.2. Proposed on 2026-12-31.

### 13.1 What was built

| Part | What it does |
|---|---|
| `coin_role_price` | what one role costs, in millionths. Wherever there is a coin, it has to be named |
| `coin_fee` | the usual fee for one workflow, the same way |
| `pay_at_most` in `registerWorkflow` | what the requester pays at most, for all roles and the fee. Required where there is a coin, refused where there is none |
| `dgi treasury` | also shows each workflow with what was paid for each role, the fees of each period and who shared them, what came into and went out of each account, and the fee right now |

The rules are in `src/dgi/payments.py`. No operation is new.

- **The operator that registered the requester pays.** Where there is a coin, a requester that no operator registered can't ask for work.
- **The two prices are changed by a vote,** as other rules are: at most doubled or halved at once. Work under way keeps the price at which it was registered.
- **The amount is locked.** It can't be spent twice, and goes back in a branch.

### 13.2 A change of the accepted design

Item 12 pays each role when the workflow ends. **Then a requester could hold everybody's pay back,** by never submitting its synthesis. The build pays each role as soon as nothing can change what came of it:

- a review, or an answer to a task without a check, when it is delivered;
- an answer with a check, when the results are settled;
- an answer that wasn't published in time, at that deadline, to the treasury;
- everything else when the workflow ends.

Who gets what is as in item 12.

### 13.3 What had to be decided on the way

1. **Results that need checkers to attest them may never come.** After as many blocks as a synthesis has, the roles are paid as if the check had given no result. If checkers attest later, records change as always, and the pay doesn't.
2. **Registered work counts for the rising fee before its roles are drawn,** with three roles each. Otherwise somebody could register a thousand workflows at the usual fee first, and have them drawn afterwards.
3. **An answer that gateways had stored, but nobody published, is paid.** Its author held nothing back (ADR 0013).
4. **Validators are counted by the votes that each block names for the one before it.** Item 13 speaks of the reports. These carry the same votes, but only in networks that have reports. The proposer still chooses which votes it includes, so half of the blocks stays the measure.
5. **One owner gets one share.** The blocks of its operators aren't added up. The one that signed the most gets the share, if it signed half. What can't be split evenly goes to the treasury.
6. **A validator that leaves during a period is still paid,** if it signed half of the whole period.
7. **A workflow that was never drawn** gets the price of its roles back, but not the fee.
8. **Work registered before the coin existed isn't paid,** since nobody locked anything for it.
9. **A node whose operator has left the network is still paid** for what it did before.

### 13.4 The checks of §6

| Check | Result |
|---|---|
| 5. Every row of item 12 | each has a test, also with a third solver used and unused, a replaced node, a workflow stopped at three points, a missed reveal, and attested results. For 15 workflows, pay is compared with what `dgi contributions` says, which other code counts |
| 6. Cheating | asking oneself loses the fee and what the other nodes earn. A false key costs the requester as much as a true one. Nonsense earns nothing where there is a check, and is paid where there is none (§5) |
| 7. Filling the cap | costs as much as 602 usual workflows, where a role costs as much as the fee. With a fee that stays the same it would be about 333 |
| 8. Validators | half of the blocks and one less, two of one owner, one operator with two validators, a seat that ends during the period, a rival that is left out of some blocks |
| 11. Balances give no power | in every test, all rules but those that pay run with the coin's part of the state out of reach. With all coins at one operator, the draws are the same |
| 12. A branch | locked coins go back to who paid, fees go along, and everything adds up |
| 13. On CometBFT | a grant pays a requester's operator, which pays for a workflow. A node joins by state sync while the price is locked. Four validators share the fees. Two nodes' blocks replay to the same report |
| 14. Each rule taken out alone | 77 faults, each made alone. The new tests missed four at first, and now find all |
| 15. A network without a coin is as before | the mock experiments give the same results as `main` |
| 16. The model of §2.3 | comes with step 4, since it needs transfers |

**After every block of the new tests,** each account is compared with the report's own count: what it had, plus what came in, less what went out.

**The suite:** 2,742 tests pass and one is skipped without a CometBFT binary. In the full run one test of the source hash failed, because a help text was edited meanwhile. It passes with the final code. Four small tests were added after that run, and pass. The 130 tests that use CometBFT pass too, but for `tests/test_round_attack.py`, which needs a special binary and runs in CI.

### 13.5 What to know before using it

- **The prices have no good default.** What a role costs depends on models and hardware (§7 item 1). The genesis has to name both.
- **At the start only the treasury has coins.** Nobody can ask for work until a grant is paid, which takes about eleven days with the usual times.
- **A requester pays for wrong answers too.** The money goes to the treasury, not back to it.
- **Coins can't be passed on yet.** That is step 4, with replacing an operator's key. (Since built: §15.)
- **Every network's state changes,** so all nodes of a network have to run the same release.

## 14. Correction: a workflow that starts and ends in one block has ended

**Status:** built on 2026-12-31, at the owner's request. The owner found it.

**The gap.** `dgi treasury` saw that a workflow had ended when its coins were locked after one block and no longer after the next. A workflow that was registered and stopped by the validators in the same block is locked after neither. The report showed what was paid and given back, but the workflow as still running, for good. The state, all balances and all totals were right.

**What was built.** The report notes a workflow as under way as soon as its coins are locked, not at the end of the block. No rule, state or app hash changes.

It doesn't go by the money that is given back, since a workflow whose roles were all paid ends without any.

**Tests** (`tests/test_payments.py`): a registration, a proposal to stop it and three approvals in one block. The check after every block of these tests is stricter too: a workflow has an end in the report exactly when its coins are no longer locked. The new test fails with the old report.

## 15. Build record: step 4, passing coins on and replacing a key

**Status: accepted (2026-12-31), by the owner.** Proposed on 2026-12-31.

### 15.1 What was built

| Part | What it does |
|---|---|
| `coin_transfers` | whether coins can be passed on. Off by default, changed by a vote of more than two thirds of both groups, on or off, and only where there is a coin |
| `transferCoins` | moves an amount to another operator. It is signed by the sender and numbered, so it counts once |
| `rotateOperatorKey` | replaces an operator's key, signed by the old key and the new one. It works in every network, with a coin or without |
| `dgi treasury` | also shows each transfer, what each account got from others and gave them, and when its operator replaced its key |

The rules are in `src/dgi/transfers.py` and `src/dgi/operator_keys.py`.

- **The new key signs for everything that the operator has:** nodes, validators, membership, office, gateways, coins, and what it has open.
- **The old key signs nothing any more, and nobody can use it again** for anything: no operator, node, validator, gateway or new requester. (This wasn't true for another operator that had the same key. Corrected in §16.)
- **The new key must never have been used** in the network.

### 15.2 What had to be decided on the way

1. **A transfer costs no fee.** It puts no load on others that a fee would have to limit, apart from its place in a block.
2. **Coins can't be sent to an operator that is unknown or has left.** Nobody could use them there. One that has left can't send any either, until it comes back.
3. **An operator that has left can still replace its key,** so that a key at risk is of no use on the day it comes back.
4. **A list of checker operators that names the old key still means that operator.** Otherwise an operator could stop a vote on such a list by replacing its key.
5. **An open gateway policy that names the old key is dropped,** and has to be proposed again.
6. **A notice to a gateway about a proposal that the ledger already has** may carry the signature of the old key. The ledger took it when it was valid.
7. **If two operators had one key,** each has to replace it. Once the first has, the other can't register anything with it. (Changed by §16: it can only replace it.) A requester whose own key was the operator's old one can't ask for work any more.
8. **In a branch,** old keys stay refused. A branch made from an earlier block still has the old key, and the operator has to replace it there too. The check of a branch lists this.

### 15.3 Where the coins end up, with the build's own rules

Check 16. The town of §2.3, 40 owners over 60 periods, with real grants and votes, periods, prices, fees, validators' shares and transfers. Only who asks and who is drawn is made up. The treasury has all coins at the start, and gives those that only ask as much as the rules allow.

| Way | Wanted work that is paid, first 5 periods | Last 10 of 60 | Held by the twenty that mostly work |
|---|---|---|---|
| No grants | 0% | 0% | 0% |
| Grants | 43% | 19% | 87% |
| Grants, and workers pass on half of what they have above a reserve | 48% | **82%** | 47% |

- **It agrees with §2.3:** without transfers the coins pile up with those that work.
- **The six validators gather most of them,** 76% in one run without transfers and 20% with them. Their share of the fees comes on top of their work.
- **The start is slow,** since the treasury gives out at most a tenth in a period.

These numbers are as made up as those of §2.3. `tests/test_circulation.py` prints them.

### 15.4 The checks of §6

| Check | Result |
|---|---|
| 9. Transfers | every refusal, off and on by a vote, to oneself, to an unknown operator and one that has left, sent twice, two with one number, the whole balance, and coins that are locked. Three random runs, many of them for more than there is |
| 10. A key is replaced | **in every test file, for each operation that an operator signs:** as if the operator had replaced its key just before, the operation is refused as it is, and taken when the new key signs it. That covers 48 operations. The other 18 are signed with other keys, or by nobody, but for the replacement itself, which has tests of its own. Further tests cover checkers, gateways, notices and a branch |
| 11. Balances give no power | in every test, all rules but those that pay run with the coin's part of the state out of reach |
| 12. A branch | balances go along, and a transfer signed for one network is refused in the other |
| 13. On CometBFT | after a grant, a validator's operator passes coins on, replaces its key, and passes on more with the new one. All four validators refuse the old key. A node joins by state sync, and two nodes' blocks replay to the same report |
| 14. Each rule taken out alone | 59 faults, each made alone. Six weren't found at first and have tests now |
| 15. A network without a coin is as before | the mock experiments give the same results as `main` |
| 16. The model of §2.3 | §15.3 |

**The suite:** 2,773 tests pass and one is skipped without a CometBFT binary. The 130 tests that use CometBFT pass too, but for `tests/test_round_attack.py`, which needs a special binary and runs in CI.

### 15.5 What to know before using it

- **Switching transfers on can bring legal duties** (§8 item 5). The network can't judge that.
- **A stolen key can still be used by the thief first,** also to replace it. This helps only while the owner is faster. A lost key can't be replaced at all.
- **Votes could be bought.** Somebody who is paid by a grant can't vote for it, but somebody to whom coins are sent can. The ledger shows the transfer, not what it was for.
- **A requester's own key can't be replaced.** Whoever steals it can spend its operator's coins on work, but not send them. The way out is to leave the network, or not to keep more in that account than needed.
- **Every replaced key stays in the state for good,** as a node's old key does. Nothing limits how often an operator replaces it.
- **Every network's state changes,** so all nodes of a network have to run the same release.

## 16. Correction: a key that two operators had signs nothing once one has replaced it

**Status:** built on 2026-12-31, at the owner's request. The owner found the first gap. The second was found while the first was reproduced.

**The first gap.** Two operators can have one key, since a new operator can register with the key of another. When one of them replaced it, the old key went on signing for the other: it could send that operator's coins, suspend its nodes and say who owns it. §15.1 says that a replaced key signs nothing any more. Whoever replaced a key at risk for one operator, and forgot the other, wasn't protected there.

**The second gap.** An operator that has the same key as another can't become a member, since the two have one owner (ADR 0016 §3.1 item 3). Once one of them had replaced its key, nothing showed this any more, and both could be members, if the members voted for it.

**What was built**

- **A key that was replaced signs only one thing: `rotateOperatorKey`,** for another operator that still has it. After that this operator can do everything again, from the next operation on. It works while the operator is away too.
- **All rules ask one function which key signs for an operator** (`signing_key` in `src/dgi/operator_keys.py`). Before, a dozen places read the key themselves. The registrations that bring a key along already refused a replaced one.
- **Operators that have or had a key in common have one owner,** as far as membership goes, also through a third one. (§17 makes this so for all of governance: here it was asked only of new applications.) If one is a member or has an application open, no other can apply. This is asked again when the votes are counted.
- **That another operator once had the key isn't enough to refuse an application.** Otherwise a thief could register an operator with a stolen key, and so keep the owner out for good.

Two operators can still start with one key. It shows at least that they have one owner.

**Tests.** The check that tries each operation in every test file as if the key had been replaced (§15.4) also tries it with a key that only another operator has replaced. It has to be refused for that reason. `tests/test_operator_keys.py` covers the way back, one block with both keys, an operator that is away, and the membership.

21 faults were put into the code one at a time. Two weren't found at first: another operator's signature on joining a group, and an operator's containment of its own nodes. The check now tries each way of signing an operation, and finds both. The suite passes: 2,780 tests and one skipped, and the 130 that use CometBFT, but for `tests/test_round_attack.py`, which runs in CI.

**What stays open**

- **Whoever has the old key can still replace it for the other operator first.** Both should be replaced at once.
- **A thief who becomes a member with a stolen key** keeps its owner from becoming one, until the members remove the thief.
- **If a listed checker operator that isn't registered yet has the same key,** it can't register once that is replaced. It can't replace the key either, so a vote has to change the list.
- **All nodes of a network have to run the same release,** since the rules changed.

## 17. Correction: operators that had one key are one owner in all of governance

**Status:** built on 2026-12-31, at the owner's request. The owner found the first case. The other two were found while it was reproduced.

**The gap.** §16 asks whether two operators had one key only when one of them applies to become a member. Every other rule went by the declared group alone. So:

| Case | What happened |
|---|---|
| Two operators that had one key were both let in as members by the release before §16 | both counted, for `min_members`, for thresholds, and on each other's removal |
| An operator with the same key as a member gets a validator | both counted, one in each group, though an owner with a validator has no vote as a member (ADR 0016 §3.1 item 2) |
| A grant pays an operator with the same key as a member | that member's yes was taken, though nobody says yes to a grant that pays its own owner (§11.2) |

The last two needed no upgrade.

**What was built**

- **All rules of governance ask one function who the owner is** (`group_of`, now in `src/dgi/operator_keys.py`). An owner is a declared group, or an operator that stands alone, together with all that it has or had a key in common with, and so on from there.
- **It covers** which members count and who votes on whom, applications of members and validators, the power of an owner, seats and terms, reviews and proposals of rules (not yet the validators' own proposals: §18), grants, and the Presidium's candidates, offices and statements.
- **Nothing in the ledger is rewritten.** Of two members of one owner, the one that has been a member longest counts, and the other rests until the first has left. If too few count then, the validators decide on applications, as they always do in that case.
- **Of two offices that one owner has, it keeps the one held longest.** The other becomes empty in the next block. A state in which an owner still has two is accepted, also from a snapshot. The check of a state used to refuse two offices of one owner. With the wider meaning of an owner, a node could then not have started from such a snapshot.
- **Of two seats that one owner has, it can't renew the first whose term ends.** After that it has one.

**What stays by the declared group alone: work and gateways.** Whoever has a stolen key can register an operator with it, and needs nobody's consent. If that counted there, the thief could keep the owner out of the solvers' draw, or its gateway off the list. In governance the thief's operator has no such effect until others vote it in.

Two stolen keys don't make one owner of two operators that exist already. An operator's new key must be one that nobody has, so only a new operator can start with a key of another.

**Tests.** `tests/test_one_owner.py` has the three cases and one for each rule that asks who an owner is. 30 faults were put into the code one at a time. Four weren't found at first: two in when the index of shared keys is built again, one in an owner that is linked by a group and a key, and one in a number of the report. The tests now find all. The suite passes: 2,799 tests and one skipped, and the 130 that use CometBFT, but for `tests/test_round_attack.py`, which runs in CI.

**What stays open**

- **A thief who is voted in with a stolen key,** as a member or a validator, can make the real owner's membership rest, until the thief is removed.
- **While a thief's application is open, the owner can't apply,** for a seat as well as for a membership. It ends at the latest after `application_life`, but the thief can open another.
- **What one owner was let in with before counts less from the first block of this release on.** So a network that had such members should look at `min_members` first: if too few count, no rule can change until there are enough.
- **All nodes of a network have to run the same release,** since the rules changed.

## 18. Correction: an owner has one validators' proposal open

**Status:** built on 2026-12-31, at the owner's request. The owner found it.

**The gap.** The operator of an active validator has one proposal open at a time (ADR 0007 §34, ADR 0012 §3.1 item 1). This was asked of the operator, not of its owner. An owner with two such operators could have two open, whether they shared a key or a declared group. Rule changes, grants and removals of members asked the owner already. ADR 0014 made one owner count as one and left this out, and so did §17.

It gave no votes: each proposal needs more than two thirds of the power all the same, and keeps nobody else from proposing.

**What was built.** `_one_open` in `src/dgi/validators.py` compares owners. It is asked for every kind of proposal by validators: power, removal and return of a validator, findings about operators, suspension, return, containment and release of nodes, revoking a grant, stopping a workflow, and the list of gateways. The refusal names the operator whose proposal is open.

**What to know**

- **Proposals that are open already go on** until they pass or end. Their owner can make the next one once none is left.
- **In an emergency an owner can't use its second operator** while it has a proposal open. This holds for a new notice at a gateway too, since a gateway takes only what the ledger would take. Another owner can propose instead. A notice that a gateway has taken already isn't ended by an open proposal.
- **All nodes of a network have to run the same release,** since the rules changed.

**Tests.** `tests/test_one_owner.py` tries eight kinds, with a shared key and with a group, and two proposals that were open before. The return and the release of a node use the same code as suspension and containment. Nine faults were put into the code, among them the check left out at each of its places, and all were found.

The suite found one mistake of §17: on a deep copy of a state, which has plain collections, asking for the owner raised an error. Only tests make such copies. It works now, and is tested. The suite passes: 2,803 tests and one skipped, and the 130 that use CometBFT, but for `tests/test_round_attack.py`, which runs in CI. One of the 130 failed at first, because another program had taken a port that the test meant to use, and passed when run again.

## 19. Correction: a registration with a key that isn't text stops no node

**Status:** built on 2027-01-01. It was found by a test of ADR 0020's second step.

**The gap.** Since step 4 (§15), a `registerWorkflow` is refused if its requester's key is one that an operator has replaced. The key was looked up before anything had asked whether it is text. With a list or an object in its place, the lookup raised an error that nothing expects, and a node stops on such an error (ADR 0007 §10.5). It needed a requester that the ledger doesn't know, and no valid signature.

So **one operation, which anybody could send, stopped each node that it was sent to.** In a proposed block it would have stopped every validator. No public network ran this code.

**Why no check had found it.** Every operation is tried with thousands of malformed copies (ADR 0007 §37), and each copy changes one thing. This needed two: for a requester that is known, a key that differs is refused before the lookup.

**What was built.** Where the rules ask whether a key was replaced, they first refuse one that isn't text. The malformed copies now include those that change two things: somebody the state doesn't know, with a key that isn't one. Without the correction they find `registerWorkflow`, and no other operation.

**All nodes of a network should take this release.** It refuses only what stopped a node before.

# ADR 0020: A public federation, which strangers can join without being trusted

- **Status:** **Accepted** (2027-01-01), by the owner, as a design, with the recommended answers to the seven decisions of §8. Proposed on 2027-01-01. Steps 1 to 3 are built (§10 to §12, build records that the owner accepted). Step 4 is prepared (§13, accepted too), and the trial hasn't been held. Distance, loss and cuts are tested in CI (§14, which the owner has not yet accepted). Step 5 is not built.
- **Depends on:** [ADR 0001](0001-task-scoped-role-assignment.md) (the draw), [ADR 0007](0007-consensus-boundary.md) (validators on CometBFT), [ADR 0009](0009-randomness-beacon.md) (the beacon), [ADR 0014](0014-operator-dependencies.md) (one owner counts as one), [ADR 0015](0015-validator-admission-and-terms.md) and [ADR 0016](0016-changing-the-rules.md) (validators and members), [ADR 0017](0017-leaving-and-branching.md) (a signed genesis)
- **Date:** 2027-01-01
- **Spec sections:** §9.3, §9.4, §15, §16, §18, §19 (Phase 7), §22

## 1. Context

Phase 7 is done when independent people can "operate, inspect, verify, and contribute to the federation without relying on a central organization". The spec lists node software, independent validators, open documentation, a security audit, tools, adapters to other systems, a public genesis, and monitoring.

Phases 1 to 6 built the rules. All of it has run on one machine, started by one person, with keys that one program made. This phase is about what changes when that is no longer so. Part of it isn't software: **no code can make participants independent, or audit itself.**

## 2. What was found

Everything here was tried on `main` after pull request 248, unless it says "read".

### 2.1 What an outsider can do today

1. **Installing works.** The package, built and put into an empty environment, runs, and `dgi version` gives the same source hash as the checkout.
2. **Joining doesn't.** No command makes a key, sends an operation or sets up a node. Registering an operator, applying as a validator, voting and leaving all need a program that one writes oneself. Reading is well covered, by nine reports.
3. **Keys lie in files without a password** (read, `src/dgi/keys.py`). Its own comment says that this is for development only.
4. **A node obeys two files made for the tests** (read, `src/dgi/cometbft/app.py`). `byzantine.json` makes it leave out operations or add invalid ones, and `crash.json` makes it stop. Only who can write to its directory can use them, but a release shouldn't have them.
5. **Nobody can tell which CometBFT a node runs.** The binary of v0.40.1 calls itself 0.39.0, since that text in its source wasn't changed. The ledger pins our source and libraries, not the engine.

### 2.2 What a stranger can take

**Registering and activating a node needs only one's own signatures.** Nobody agrees to it, it costs nothing, and nobody checks what it says about its model. [`spikes/public/strangers.py`](../../spikes/public/strangers.py) gives one stranger many nodes, each under an operator of its own, beside the six nodes of the mock pool. It then draws roles with the real code, 1,000 times for each row (150 for the last):

| The stranger's nodes | It says they run one model: both solvers are its | It claims a different model for each: **both solvers are its** | The same, but all strangers share one place (§3.2): both solvers | It gets some role then |
|---|---|---|---|---|
| 6 of 12 | 0% | **28%** | 0% | 51% |
| 24 of 30 | 0% | **68%** | 0% | 51% |
| 54 of 60 | 0% | **84%** | 0% | 51% |
| 300 of 306 | 0% | **97%** | 0% | 53% |

- **Who has both solvers decides what is *Agreed*.** Without an objective check, two independent solvers that agree are the evidence. With one liar behind both, a wrong answer is accepted, and a third solver is likely the liar's too. Tasks with a complete check are safe from this.
- **The rule about independent models works, but only against the honest.**
- **Giving all strangers one place together ends it,** whatever they claim and however many they are. The draw already treats a declared group that way.
- **Registrations also cost everybody else.** Each is 1.2 KB in every copy of the ledger and takes 1.1 ms. A full mempool of 5,000 is about 5 seconds of work for each node and 6 MB. With 300 such nodes, each open workflow keeps 176 KB, and a draw takes 20 ms instead of 0.1.
- **Without a coin, a stranger can also fill the cap on open roles** for nothing (ADR 0019 §2.1).

### 2.3 What distance does

[`spikes/public/distance.py`](../../spikes/public/distance.py) runs four validators, with the traffic between each pair held back. The block interval is 1,000 ms, and each row ran for 40 seconds:

| Delay, each way | Time for a block | A wait of 7 days becomes | A term of office (30,000,000 blocks) |
|---|---|---|---|
| 0 ms | 1.21 s | 8.5 days | 421 days |
| 50 ms | 1.33 s | 9.3 days | 463 days |
| 100 ms | 1.54 s | 10.8 days | 534 days |
| 200 ms | 1.82 s | 12.7 days | 631 days |

- **Consensus held.** Every block was decided in its first round, in all four runs.
- **All periods get longer,** since they are counted in blocks. The defaults assume one second. That is safe, because nobody gets less time than promised, but it isn't what people would expect.
- **Not shown:** lost packets, narrow lines, more than four validators, slow disks, and clocks that differ.

### 2.4 What a first genesis would let through

A genesis with a public-sounding name, four validators and nothing else is accepted by the checks of names and rules. (A node would still ask it to name its environment.) It then has:

- **the stand-in beacon, which anybody can compute in advance,** and so choose which workflow goes to whom;
- no members, so its rules can never be changed;
- no criteria for validators, so nobody can apply;
- checkers that anybody can register;
- **no signature of anybody it names.** Only a branch asks for those.

### 2.5 What has never been tried

- **A real beacon round.** ADR 0009 §9 item 14 said so in December, and it is still true: the place where this is built can't reach drand.
- Two machines. Two people. A day of running without a restart. A new release on a network that others run.
- **There is no text of the constitution,** nor of the criteria for members and validators. The ledger takes only their hashes.
- Nothing in the repository says how to report a security problem in private. There is no `SECURITY.md` and no `CONTRIBUTING.md`.

## 3. Decision

**Anybody can read, verify and take part, and nobody counts as independent just because they say so.** Before a network calls itself public, it has run on machines of different people and passed tests that were fixed in advance.

### 3.1 Step 1: tools and a guide for joining

1. **`dgi key`** makes a key, and protects it with a password. `dgi key show` prints the public part. Programs that run alone read the password from a file or the environment. CometBFT keeps the validator's key in its own file, and that stays so.
2. **`dgi do`** makes any operation that a person sends: register, activate, apply, vote, leave and the others. It **shows in plain words what will be signed,** asks, signs and sends it to one's own node. Signing can be done on a machine without a network: `--out` writes the signed operation, and `--in` sends it.
3. **`dgi setup`** makes the directory of a node from a genesis: CometBFT's settings, as the genesis needs them, with the query port open to this machine only. It names the hash of the CometBFT program it found.
4. **`dgi status`** says whether one's own node keeps up, whether its validator's votes arrive, when a membership or a term ends, which votes wait for one's answer, and whether disk or clock is a problem. It exits with 1 if something needs attention, so any monitoring can use it. Nothing is sent to anybody.
5. **The switches for tests leave the node.** They move to a class of its own in the tests, which starts the same application.
6. **A guide for each way to take part,** in `docs/join/`: reading along, a node, a gateway, a validator, a member. Every command in it is run by a test. `CONTRIBUTING.md` and `SECURITY.md` come with it.

### 3.2 Step 2: guests

7. **An operator is a guest until two others vouch for it.** Known from the start are the operators that the genesis names. Members and operators of validators are known as well, since a vote admitted them. The rule is a setting of the genesis, `guests`, off by default, so the networks of today stay as they are.
8. **All guests together count as one owner in the draw.** They have one place, however many they are, and at most one of them solves in a workflow. So a guest gets real work and a record, and can't confirm itself. Its answer and that of a known operator can still agree.
9. **`vouchFor`** names an operator and its key. A member or an operator of a validator with power can sign it. Two are needed, of different owners, and neither of the guest's. **Who was only vouched for can't vouch,** so strangers can't bring each other in.
10. **An owner can vouch for five others in 30 days,** and can take it back at any time. With fewer than two left, an operator is a guest again. The ledger shows who vouched for whom, so a bad judgement is visible.
11. **Guests have at most a quarter of the open roles for the work they ask for,** and so do requesters that no known operator stands behind. They can block each other, and nobody else.
12. **There are at most 200 nodes of guests at once.** A place becomes free when its operator is vouched for or leaves, or has done nothing for 30 days. Somebody who was vouched for before registering needs no such place, so a flood can't keep them out.

### 3.3 Step 3: the first genesis

13. **`dgi genesis plan`, `sign`, `collect` and `check`,** as a branch has them (ADR 0017 §3.2). Everybody it names signs it, and its name ends in its own hash, so two networks can't be mistaken for each other.
14. **A genesis says what it is for:** `public: true` or nothing. A node refuses a public one that has any gap of §2.4, or `guests` off, or fewer than `min_validator_operators` owners.
15. **`dgi genesis check` shows every period in days,** for the time per block that was measured in the trial. So the numbers are chosen knowingly. Periods stay counted in blocks.
16. **Drafts of the texts:** the constitution, and the criteria for members and validators. They say what the code does and what it can't enforce. People have to decide on them.

### 3.4 Step 4: a trial between real machines

17. **A network for the trial, with a name that says so, and a last block that is announced before it starts.** Nothing in it has value or goes along afterwards.
18. **Conditions, fixed now:** at least four validators of four people who don't work for each other, on at least three providers and in two countries; 30 days; the real beacon; real models.
19. **Each of these is done once, and has to succeed:** one validator gone for a day, and back; a provider's machines switched off; somebody new joins by the guide alone, with no help; a key replaced; a validator admitted and one removed; a rule changed; a new release taken over; an incident from report to end; a stop of all validators and the recovery.
20. **It passes if** no two nodes disagree on a block, no work is lost without a reason on the ledger, blocks come on at least 99% of the minutes apart from the planned stops, and everything in item 19 worked. What fails is fixed and done again. If it changed a rule, the 30 days start again.
21. **Meanwhile, distance goes into CI:** the proxy of §2.3, with loss and a cut between two halves.

### 3.5 Step 5: the audit, and the start

22. **A description of the protocol in one place,** good enough to write a second implementation from. An auditor needs it, and so does whoever doesn't want to trust our code.
23. **Somebody independent audits the code,** at the release that is meant to start. I can prepare it: a model of the threats, where to look first, and what each test covers. **My own review is no audit,** since I wrote most of the code.
24. **Nothing that the audit calls serious is open at the start.** Everything it found is published, with what was done about it.
25. **Then the genesis is signed by those who will run it.** The coin is off, and so are transfers. Nobody can start or stop the network alone, including the owner of this repository.

## 4. Every limit, and its way out

| Limit | Way out | Depends on |
|---|---|---|
| A guest wants to count as independent | two members or validators of different owners vouch for it | them |
| Nobody vouches | apply as a member or a validator, which is decided by a vote; or go on as a guest | the voters |
| All 200 places of guests are taken | be vouched for before registering | two others |
| Two who vouch are dishonest | both vouches are on the ledger; validators suspend the nodes, and the vouchers can be removed by a vote | the existing votes |
| The quarter for guests' work is full | ask through a known operator, or wait until roles close | time |
| A password is forgotten | the key is lost; an operator's key can be replaced only with the old one | nobody |
| Nobody can be found for the trial or the audit | the network isn't called public | people |

## 5. What it proves, and what it does not

- **Proved by the ledger:** who vouched for whom and when, that guests never confirmed each other, and who signed the genesis.
- **Not proved: that two known operators are independent.** Two who vouch can be wrong, or be paid. Vouching makes lying need accomplices with something to lose. It doesn't make it impossible.
- **Not proved: what model a node runs.** That can't be seen from outside. Its record on tasks with a check says more than its declaration.
- **The first group is chosen by people.** The spec allows this as a start, not as a permanent class (§9.3). Terms and admission by vote are the way on.
- **Passing the trial shows that it worked once,** among people who wanted it to.
- **This design gives no legal advice.** Running a public service can bring duties on personal data, on content and on liability, which differ by country.

## 6. Checks, fixed before the build

**Step 1**

1. In an empty environment, with only the guide's commands: a key, a node, a registration, a role done, a vote, leaving. On four CometBFT validators.
2. Every operation that a person sends can be made with `dgi do`, and what it shows names every field that is signed. A list in the tests makes sure that a new operation isn't forgotten.
3. A wrong password, a damaged key file, a key file that others can read: each is refused, and no message shows the key.
4. The files of §2.1 item 4 change nothing in a released node, and the tests that used them still pass.
5. `dgi status` notices each problem that it names, made on purpose.

**Step 2**

6. The table of §2.2 with the build's own rules: never both solvers, nor a solver and the third one, for any number of guests.
7. Every refusal of `vouchFor`: one's own owner, two of one owner, a sixth in 30 days, a guest, somebody only vouched for, a wrong key. Taking it back while work is under way.
8. A flood of registrations and of requests. Known operators register, ask and work as before.
9. A network without `guests` has the same results as before. A branch and state sync carry guests and vouches along. Faults put in one by one are found.

**Step 3**

10. A public genesis with each gap of §2.4 alone is refused, with the reason. So is one with a signature missing or changed.
11. The first network made that way starts on CometBFT, with the keys of each validator made apart from the others.

**Steps 4 and 5** have their conditions in items 18 to 20 and 24.

## 7. What it does not settle

1. **Adapters to other systems,** which the spec lists (§15). None is planned before the start. Each is another way in for an attacker, and no user has asked for one. All reports give JSON, which others can build on.
2. **A second implementation.** The description of item 22 makes one possible.
3. **Keys in special hardware.** Validators with power should want it. Whether the usual tools can sign our vote extensions wasn't tried.
4. **Private work.** Everything on the ledger is public. Whoever asks for work must not put personal data in it.
5. **Names.** An operator can call itself after somebody else. Vouching names the key, so those who vouch see whom they mean.
6. **The ports that the tests pick** can be taken by another program before they are used. This failed one run of this week. It gets a small fix of its own.

## 8. The owner's decisions

All seven were decided as recommended (2027-01-01).

1. **How does a stranger get to count?** Recommended: **two vouches, from members or validators of different owners** (§3.2). A vote on each operator is safer, and would soon be too much work for the voters. A deposit in coins would sell independence to whoever is rich. Leaving it as it is means that no unchecked answer can be trusted in public.
2. **What can a guest do before that?** Recommended: **work, with all guests sharing one place, so that only one of them solves in a workflow** (item 8). The alternative is no work at all. It is simpler, but then a guest has no record that anybody could judge.
3. **May periods stay counted in blocks?** Recommended: **yes, with the days shown before signing** (item 15). Counting by the clock is easier to understand, but then each rule depends on the validators' clocks.
4. **Is a trial required, with these conditions?** Recommended: **yes, 30 days and four people** (§3.4). It is the slowest part, and the only one that shows what one machine can't.
5. **Is an outside audit required before the start?** Recommended: **yes** (items 23 and 24). It costs money, or needs somebody who volunteers. Without it, the network should go on calling itself a trial.
6. **No coin at the start?** Recommended: **yes, off** (item 25). Both groups can introduce it later by a vote. A new network has enough to learn, and a coin attracts attackers and legal duties.
7. **No adapters before the start?** Recommended: **yes, none** (§7 item 1).

**Order of the build:** the steps as above, each with its own pull request and build record. Steps 1 to 3 I can build here.

**What only people can do:** find three others for the trial, decide on the constitution and the criteria, find and pay an auditor, and sign the genesis. Looking for people can start now, since it takes longest. For a first real beacon round I need access to `api.drand.sh`, or somebody runs the one command in ADR 0009 §9 item 14.

## 9. Considered and not chosen

- **Only people who were invited.** It is the safest, and it isn't a public federation.
- **Proof of who somebody is,** by documents or a service. The network would depend on that service, and hold personal data.
- **Proof of work for a registration.** It costs an attacker little and an honest newcomer something, and proves nothing about independence.
- **Checking claims about models by asking test questions.** It can show that two nodes answer alike, never that they differ. The pair records of ADR 0001 already use what it can show.
- **One program that hosts nodes for everybody.** It is the easiest way to join, and one machine whose failure or owner decides everything.
- **Starting now and calling it a beta.** The names, records and votes of the first weeks stay on the ledger for good, and §2.2 would be part of them.

## 10. Build record: step 1, tools and a guide for joining

**Status:** built on 2027-01-01. This record was accepted by the owner on 2027-01-01.

**What was built**

| Item of §3.1 | Where |
|---|---|
| 1. Keys with a password | `dgi key new`, `dgi key show`; `src/dgi/keys.py`. scrypt with 128 MiB for each guess, and ChaCha20-Poly1305. A password has at least 12 characters. Files that other users can read are refused, also those without a password and CometBFT's own |
| 2. Every operation of a person | `dgi do`; `src/dgi/do.py`. Its options are the parameters of the function that builds the operation, so none can be forgotten. The numbers and versions that an operation must name are asked of one's own node (`src/dgi/operator_view.py`), and shown with the rest before anything is signed. `--fields-out`, `--fields`, `--out` and `--in` carry an operation to a machine with the key and back |
| 3. A node's directory | `dgi setup`, and `dgi start`, which runs the application and CometBFT together; `src/dgi/cometbft/home.py`. It refuses a genesis with another hash, a directory that isn't empty, and a Python that the rules don't allow. It can start from a snapshot |
| 4. Does it need me? | `dgi status`; `src/dgi/node_status.py` |
| 5. No switches for tests | They are in `tests/faulty.py`, in a class of the tests' own |
| 6. The guide | [`docs/join`](../join/README.md), six pages; [`CONTRIBUTING.md`](../../CONTRIBUTING.md) and [`SECURITY.md`](../../SECURITY.md) |

**No rule changed.** The state machine accepts and refuses what it did before.

**What running the guide found.** The first draft of the guide was wrong in four places, and the code unhelpful in three. Reading had found none of them:

1. The example named kinds of task that don't exist.
2. A config had to describe three AI nodes, though a newcomer runs one. Now `dgi do` and `dgi node serve` take one.
3. An AI node whose model gave no usable answer said nothing. Its roles moved on, its record got worse, and its window stayed silent. Now it says why.
4. Each page made the operator's key again, which the program refuses. It is made once now, on the first page.
5. **Whoever runs a gateway can't run an AI node** (ADR 0011 §3.1 item 7). The guide didn't say so.
6. `dgi key new` asked for a password before it said that the file exists.
7. The guide said that signing twice with a validator's key can't be undone. The validator is suspended, and a vote can bring it back. This one was found by reading the code again.

**The checks of §6**

1. **The guide, word for word** (`tests/test_cometbft_guide.py`): four CometBFT validators, and two newcomers with empty directories, since one person can't have both an AI node and a gateway. Every command of the six pages is run as it stands, at a terminal where the newcomer types passwords and "yes". One gets a role and does it, becomes a member and votes, becomes a validator, signs blocks and votes, and leaves. The other becomes a gateway. The test plays everybody else. CI runs it, and a change of the guide alone now runs the tests. **The installation isn't part of it.** I ran it once by hand in a new environment, with CometBFT built from its source.
2. **Every operation of a person** is made in a test, and each signed field is looked for in what is shown. A new operation has to be put on the list of persons or of programs, or a test fails. And in the whole suite, whenever such an operation is accepted, the test compares what the node would have named beforehand.
3. **Key files:** a wrong password, damage in each field, other users' access, and that no message shows a key or a password.
4. **The old files for tests** in the home of a released node change nothing. The same two files make the tests' own application fail as before.
5. **`dgi status`:** on real nodes, one that catches up, is cut off, or is stopped, a suspended AI node, and votes that wait. The clock, the disk, missing votes and the ends of terms are tested with made-up figures only.

Twenty-seven faults were put into the code, and all are found. Four weren't at first: they were about how `dgi do` deals with a node that is behind, on another network, or refuses. Tests for that were added.

**What to know**

- **Your own node is believed.** It names the numbers that go into an operation. They are shown, but nobody knows by heart which one is right. A wrong one is refused by the ledger. What can do harm, such as an amount or a name, always comes from the person.
- **CometBFT keeps the validator's key without a password.** Whoever reads that file can sign as the validator, and can't leave, apply or move coins with it, which needs the operator's key.
- **The password for a program that starts by itself lies in a file,** beside the key. This protects a copy of the key, and not a machine that was broken into.
- **The hash of CometBFT that `dgi setup` prints depends on the machine and the version of Go.** Two people get the same only with the same tools. It shows a change on one's own machine, and not what others run.
- **Nobody but me has followed the guide.** A test doesn't get confused. The trial (§3.4) is the first real reader.
- **Reporting a security problem in private** is turned off in the repository's settings. `SECURITY.md` points to it, and only the owner can turn it on.

**Tests.** The suite passes: 2,894 tests and one skipped, and the 137 that use CometBFT, but for `tests/test_round_attack.py`, which runs in CI. Not all did at first. Two failed because the comparison of check 2 was too strict about containments signed earlier, and one because it still used the switches that were removed. These were mistakes in tests; they were put right, and the files concerned were run again. The mock runs give the same results as before.

### 10.1 Correction: whose key a validator's file holds, and which CometBFT runs

**Status:** built on 2027-01-01, at the owner's request, before step 1 was merged. The owner found both.

**The key file.** `dgi` took the validator's key from the first 32 bytes of the private key in `priv_validator_key.json`, and looked at nothing else. CometBFT v0.40.1 takes its public key from the **last** 32 bytes, and ignores `pub_key` and `address` (read in its source, and tried). With other bytes there, `dgi do applyValidator` would have registered one validator, and CometBFT voted as another. Its votes would never have counted.

Now the file is refused unless the last 32 bytes, `pub_key` and `address` all belong to the key. The last two are checked because a wrong one shows damage. The code for recovery votes read the same file in the same way, and now uses the same check.

**CometBFT.** `dgi setup` only printed which CometBFT it had found, and `dgi start` ran any: a node that was set up with v0.40.1 started with v0.38.19. Now:

1. `dgi setup` and `dgi start` refuse a CometBFT that doesn't call itself what this release is made for. The application asks the same when CometBFT connects, and stops if it is another. That covers nodes that are started by hand.
2. `dgi setup` records the program's hash in the node's directory (`engine.json`), and `dgi start` refuses another program. After building it again, `--new-cometbft` records the new one. It doesn't allow another version.

**The guide was wrong too.** It said that a validator with another release of DGI is refused. That holds only once members have voted for a new version of the software: the first version of a network names no hash. The guide now says so. Naming it in the genesis changes the rules, and belongs to step 3.

**What to know**

- **v0.40.1 calls itself 0.39.0,** so the version can't tell those two apart. The recorded hash notices a later change, and not a wrong program from the start.
- **This guards against mistakes.** A program can lie about its version, and nobody else can see what a validator runs.
- **A later version of CometBFT needs a release of DGI** that is made for it.

**Tests.** The key file is tried with ten kinds of damage, and a file that CometBFT wrote is accepted. Programs that call themselves another version, and a rebuilt one, are tried with `dgi setup`, `dgi start` and the option. I also tried the real v0.38.19 by hand, with `dgi start` and without it: both are refused. Eleven faults were put into the code, and all are found. The suite passes: 2,895 tests and one skipped, and the 139 that use CometBFT, but for `tests/test_round_attack.py`, which runs in CI.

### 10.2 Correction: a gateway that didn't stop when told to

**Status:** built on 2027-01-01. CI found it on the pull request of step 1, which hadn't touched this code.

**The gateway.** One run of CI told a gateway to stop (SIGTERM) and waited 20 seconds. The blocks of that run show that it went on recording its log on the ledger all that time. Its main thread waited without a time limit. Python runs the handler of a signal only in the main thread, and if the system gives the signal to another thread, such a wait sleeps on. Sent to another thread on purpose, the signal is lost every time. That this happened in CI is the likely cause and not a proven one: 33 ordinary stops on a busy machine here all took under 0.3 seconds. Now the main thread looks twice a second. The other programs that run on did so already.

Nothing wrong was decided or recorded. An operator who stopped a gateway could have found it still running.

**A test that was too early.** In the same run, a vote was refused because it came 0.1 seconds too soon: all nodes had stored the block after which votes count, and none had executed it yet. The ledger was right. The tests' `wait_height` now waits until the block is executed.

**Tests.** One sends the signal to another thread; it hangs without the correction. The suite passes: 2,896 tests and one skipped, and the 139 that use CometBFT, but for `tests/test_round_attack.py`, which runs in CI.

## 11. Build record: step 2, guests

**Status:** built on 2027-01-01. This record was accepted by the owner on 2027-01-01.

**What was built**

| Item of §3.2 | Where |
|---|---|
| 7. Who is a guest | `src/dgi/guests.py`. Two settings of the genesis, which a vote can change later: `guests`, off by default, and `guest_period`, 2,600,000 heights, about 30 days |
| 8. One place in the draw | All guests count as one owner: in the draw, for a replacement, for the third solver, and where a result says whether its solvers were independent |
| 9 and 10. Vouching | `vouchFor` and `withdrawVouch`. `dgi do` makes both |
| 11. A quarter of the open roles | Checked when work is registered, and when a third solver is drawn for it. Work that waits for its draw counts as three roles |
| 12. 200 places for nodes | Checked at `registerNode`. The refusal says how to get in all the same |

`dgi status --operator` says that an operator is a guest, and who vouches for it. The guide for joining explains it to newcomers and members.

**What it changes** (`spikes/public/strangers.py`, beside the six known nodes of the mock pool, a different model claimed for each):

| The stranger's nodes | Both solvers before | Both solvers with `guests` | A role with `guests` |
|---|---|---|---|
| 6 | 28% | 0% | 52% |
| 24 | 68% | 0% | 52% |
| 54 | 84% | 0% | 52% |
| 200 | – | 0% | 51% |
| 300 | 97% | the 201st is refused | |

More nodes give a stranger nothing any more.

**Where the build says more than the design, or something else**

1. **Guests count as one among those who check answers, too.** The design spoke of the draw only. In the mode where anybody can run a checker (ADR 0007 §11), two strangers could otherwise have settled what an answer is worth.
2. **A place for a node is not free at once when its operator leaves.** It is taken until `guest_period` has passed since the node was registered. Otherwise one stranger could register and leave for ever, and each time leave a record behind in every copy of the ledger. Being vouched for does free it at once.
3. **A guest's node that does nothing for a period keeps its place until somebody needs it.** Then the one that was idle longest goes. Doing something means an operation of one's own. That others report a missed deadline doesn't count.
4. **Who was a member or a validator to the end of its term stays known,** and so do those it vouched for. Who is voted out, signs twice, or leaves before the end, takes its vouches along. Otherwise every change of office would have made guests of others.
5. **A group is known if one of its operators is.** It is one owner all the same, so this gives nobody a second place.
6. **A vouch names the key as well as the operator,** and can be given before the operator has registered anything. Somebody else who takes the name gets nothing from it.
7. **Taking a vouch back doesn't make room for another** in the same 30 days. Of two members of one owner, only the one that counts can vouch.
8. **People can vouch while `guests` is still off.** So a network can first vouch for those who are there, and then vote the rule in. Work that runs then goes on by the rules under which it began.
9. **In a branch** (ADR 0017), the vouches of those who hold a place in it go on, and the others end. Who was known only from a past term is a guest there.
10. `guests` needs `g_max` of 16 or more, and a genesis that names its validators' operators. Else nobody could vouch, or no guest could ever ask for anything.

**The checks of §6** (`tests/test_guests.py`, 52 tests)

6. Draws with 200 guests, for three sets of requirements, and with the third solver. On a chain, with replacements, too. Never two guests. With the rule off, the same pool gives two of them most of the time.
7. Every refusal that the check lists, and some more: an old vouch sent again, a name with another key, an operator on trial, a second member of one owner. Vouches taken back while work is under way.
8. 200 places full, with guests that leave, are idle or away. Known operators and those vouched for register as before. Guests' requests up to the quarter, and others' requests beside them.
9. With `guests` off the state holds nothing of it, and the mock runs give the same results as before. A snapshot, a branch, and the rule voted in while work runs.

There are also four random runs of 140 blocks. They check after each block that no two guests solve together, and a second machine computes the same state from the same blocks. On four CometBFT validators the guide was followed with `guests` on: the newcomer did a role as a guest, was vouched for, became a member and vouched for somebody.

Eighty faults were put into the code. Fifteen weren't found at first. Two of these changed nothing that can happen, and the code got simpler there. For the other thirteen, tests were added. All are found now.

**What the build found in the code that was there.** An operation that anybody can send stopped every node that it reached. It is corrected in ADR 0019 §19, in a commit of its own.

**What to know**

- **Two who vouch can be wrong, or be paid.** The ledger shows who it was, and nothing more.
- **Guests can hinder each other.** One stranger can take all 200 places and the whole quarter. Then other newcomers need two who vouch, before they can do anything but read, apply as a member, or apply as a validator. This is what the design chose.
- **Guests still cost something.** Finished work stays in every node's state for the retention period. Guests can fill their quarter again and again, so the quarter bounds how fast this grows, and not that it grows. Operations that are refused cost each node a check, too. That was so before.
- **Nobody is known from a term that ended before `guests` was on,** unless it had vouched for somebody by then. Two others can vouch for it.
- **The numbers 2, 5, 200 and a quarter are fixed in the code.** Changing one needs a new release. `guest_period` can be changed by a vote.
- **All nodes of a network have to run the same release,** since the rules changed.

**Tests.** The suite passes: 2,959 tests and one skipped, and the 139 that use CometBFT, but for `tests/test_round_attack.py`, which runs in CI. The mock runs give the same results as before.

## 12. Build record: step 3, the first genesis

**Status:** built on 2027-01-01. This record was accepted by the owner on 2027-01-01.

**What was built**

| Item of §3.3 | Where |
|---|---|
| 13. A genesis that everybody it names signs | `dgi genesis plan`, `sign`, `collect` and `check`; `src/dgi/founding.py`. In the genesis, a record `founding`: the hash of a document that says who starts the network and why, when the first block may come, the release and environment it starts with, and the signatures. Its name ends in its own hash |
| 14. `public: true` | `public_gaps` in `src/dgi/consensus.py`. A node refuses such a genesis and names every gap at once |
| 15. Periods as time | `dgi genesis check --block-ms`, and the same before anybody signs |
| 16. Drafts | [`docs/texts`](../texts/README.md): a constitution, and what is asked of a member and of a validator. Each has a table of what the software checks and what it doesn't |

[Starting a network](../join/starting-a-network.md) says step by step how a group does it. `dgi key new --validator` makes a validator's key before there is a node, `dgi setup --validator-key` takes it, and `dgi start --peer` names the other nodes once their ids are known.

**An old genesis stays as it was.** Without `founding` and `public` it has the same hash and the same rules. Networks that aren't public, or that nobody signs, can still be started.

**Where the build says more than the design, or something else**

1. **Operators of checkers sign, too.** "Everybody it names" includes them. In a branch they still don't.
2. **The genesis names its release.** So a node with other software stops before the first block, and nobody can sign with a release other than the one that is named. Before this, only a branch named one.
3. **More gaps than the design lists.** A public genesis is also refused without vote extensions, with no pause between blocks, with `min_validator_operators` under 4, with one operator above the cap on power, with too few members or too short periods (§12.1), and with the two switches for old ledgers on.
4. **The beacon has to be drand's quicknet.** Any other one is refused for a public network, since this code can't tell who runs it. Another beacon needs a new release.
5. **A node compares the rest of CometBFT's file with what was signed**: the start time, the sizes and the evidence rules. Otherwise two people with the same signatures could have started different networks. After a recovery, the height and the state where it goes on may differ.
6. **No key is used twice** in such a genesis, for two operators or for an operator and a validator.
7. **A branch can call itself public as well,** under the same conditions.
8. **`dgi genesis check` names what is allowed but should be chosen knowingly:** no terms for validators, which no vote can change later; a coin from the start; one validator without which the network stops; exactly as many members as are needed.

**What the build found in the code that was there**

- **`dgi setup` didn't check signatures.** It made a node from a branch's genesis though one was missing, and only `dgi start` refused. Now both do.
- **`dgi start` asked for the genesis's Python for ever.** After a vote for a new version with another environment, it would have refused the right one. Now it asks only before the first block. Later the application decides, which knows the version in force. This has never happened on a real network.

**The checks of §6**

10. **Each gap alone is refused with its reason** (`tests/test_founding.py`). So is a signature that is missing, of another key, for another network, for another purpose, or of somebody who isn't named. One gap can't come alone: with three owners, one of them has more than the cap allows.
11. **A network made that way starts** (`tests/test_cometbft_founding.py`). Eleven people, each with a directory of its own, run every command of the page as it is written. Each makes its own keys, and gives away only public parts. The four validators agree on the first blocks, and one that stops comes back. **All of it ran on one machine.**

Ninety-six faults were put into the code. Eight weren't found at first. One of them was in a check that could never fail, and that check was removed. For the other seven, tests were added or repaired. All are found now.

**What to know**

- **No program can see that the people are independent.** Four people of one company could sign a public genesis. The signatures only show who vouched for it.
- **The texts are drafts.** Nobody has decided on them, and no lawyer has read them. Some of their places are left open on purpose, such as which tasks nobody may register, and personal data on a ledger that can't be changed.
- **The usual settings are short for a public network.** A trial of a validator takes about 20 minutes, and an application is open for a day. The example sets a day and a week. All others should be looked at with `dgi genesis check`.
- **The real beacon wasn't reached here.** The network started with quicknet named, and made blocks. Work needs a round of it before anybody is drawn. The trial (§3.4) is the first to try that.
- **The validator's key has no password,** neither in CometBFT's directory nor in the file that `dgi key new --validator` makes. The page says to delete that file after the setup.
- **All nodes of a network have to run the same release,** since a genesis can say more than before.

**Tests.** The suite passes: 3,027 tests and one skipped, and the 141 that use CometBFT, but for `tests/test_round_attack.py`, which runs in CI. The mock runs give the same results as before.

### 12.1 Correction: enough members, and enough time

**Status:** built on 2027-01-01, at the owner's request, before step 3 was merged. The owner found that a public genesis could set `min_members` to 1 and name one member. That contradicted the guide and the draft constitution, which both say five. The one person would have been the whole second group.

Trying it showed the same for time. A public genesis could let a rule change after three blocks, open an application for one block, end memberships at once, or let an owner vouch for five others every block.

**Now a public genesis is refused with any of these below its usual value:** `min_members` (5), `member_term`, `application_notice`, `guest_period`, and the six periods for changing settings and rules. Each has its reason, and all are named at once. Longer periods are allowed. Networks that don't call themselves public may still choose anything that the rules take.

- **The numbers are written down apart from the usual settings.** If those change in a later release, a genesis that was accepted stays accepted.
- **Votes can still change all of this later.** One that lowers `min_members` from 5 to 3 passes, with more than two thirds of both groups, two reviews and the full wait. That is a decision in the open, and the draft constitution says so now. So `public` says how a network starts, and not what it stays.
- **The trial (§3.4) can't call itself public.** A rule change takes 51 days at the usual periods and one second a block, and the trial lasts 30.

Each of the ten limits has a test for the value just below it, and a genesis with one member is refused whether `min_members` is 1 or 5. Thirteen faults were put into the code. Three weren't found at first, because the tests took their list of limits from the code; now they name all ten, and all faults are found.

### 12.2 The signatures are checked at every start, and now one can see it

**Status:** built on 2027-01-01, at the owner's request, before step 3 was merged. The owner asked whether somebody could change the signatures in a node's `genesis.json` after `dgi setup` had checked them.

**A node refused that before, too.** Its application checks the name and every signature when it is made, which is at every start. But this was three steps away from where the file is read, no test ran it with a changed file, and the operator got a traceback. Now the program asks right after it has read the file, before it opens or makes any other, and says why in one line.

`tests/test_cometbft_home.py` changes a node's genesis in six ways: one signature missing, all missing, somebody else's, garbage, the signed record taken out, and `public` with it. `dgi start` refuses each, for a new node and for one with a ledger.

This is against mistakes and a genesis that was swapped. Somebody who can change files on the machine can change the program as well.

## 13. Build record: step 4, the trial is prepared

**Status:** accepted by the owner on 2027-01-01, and built the same day. **The trial itself hasn't been held.** That takes people, whom only the owner can find.

**What there is now**

- **A plan** ([`docs/trial`](../trial/README.md)): who is needed, the settings, what happens on which day, how each exercise of item 19 is done, and what shows that it worked.
- **Settings for it** ([`genesis-choices.json`](../trial/genesis-choices.json)). A rule changes in 4¾ days at 1.5 seconds a block, instead of 51. The network doesn't call itself public.
- **`dgi trial report`** says from the blocks whether the trial passed, and names all that is missing. Each who ran a validator gives its word on the last block with `dgi trial witness`.
- **[All stop, and recover](../trial/recovery.md)**, as commands. Before, this was described only for somebody who knows the code.

**What was missing, and is built**

1. **No released program could ask a network for work.** Only tests did. `dgi ask` is one, for a registered requester. It can be stopped or killed at any point, and then goes on with the same workflow. Nothing is done twice. If it is killed in the moment between a result and writing it down, that task is asked again.
2. **No released program could run a checker.** So every task with a check that the ledger can't do would have waited for ever. `dgi checker serve` does it.
3. **Everything that follows a network kept the whole chain in memory, and read it again at each start.** That is about 4 KB and 1.25 ms a block, as measured on a real node. After 30 days it would be 7 GB and 35 minutes, for each AI node, gateway, checker and requester. Now they can keep the blocks in a file (`--ledger`), and a gateway always does. Reading them again from there takes about five minutes after 30 days. Two programs can't use one file.

**What the build found in the code that was there**

- **A stranger's task could write a file anywhere that the checker could.** The name of the module in a task with tests became a path, unchecked. Now it has to be a name.
- **A stranger's formula could stop a checker.** `9**9**9` never ends. Each check of a formula now has a process of its own, with 60 seconds and 2 GB, and without what the checker was started with.
- **A program with only a full node's address couldn't wait for blocks.** That part existed only for networks that tests start.

Until now no network had tasks or checkers of strangers, so nothing was harmed.

**Where the build says more than the design, or something else**

1. **Four people aren't enough. It takes at least eight** who don't work for each other. Members can't have a validator, at least three are needed for a change of a rule, and the newcomer must be somebody who wasn't there. The four of item 18 are those with the validators.
2. **Providers and countries are what the validators say of themselves** on the ledger. Nothing checks that.
3. **The last block is only announced.** Nothing stops the network there. Everybody does.
4. **An exercise counts if the ledger shows it and somebody says that it was done.** Neither is enough alone.
5. **A new release has to be made for the trial.** This one knows a single version of the rules, so there is nothing to take over yet.

**What is open, and not decided here**

- **Nothing on the ledger says why work waits for checkers.** The rules give them no deadline (ADR 0007 §7.4). `dgi ask` gives up waiting and says so, the report counts such work as lost, and it ends once two checkers are back. A deadline would be a change of the rules. I recommend to see in the trial whether it is needed.
- **After a recovery nobody can join from the first block.** A newcomer needs a snapshot made later. So the plan does the recovery last.
- **Two checkers can disagree about a formula that is almost too slow.** One reaches the limit and the other doesn't.
- **Distance in CI (item 21) isn't built.** It is since then: §14.

**Checks**

- **All ten exercises on one ledger** (`tests/test_trial_report.py`), in miniature and without CometBFT: the report finds each, and nothing is missing. Without any one of them, only that one is missing. What was before the first block that counts doesn't count.
- **Asking, killed after each of its steps in turn** (`tests/test_asking.py`): one workflow, no step twice, and the same result.
- **On CometBFT with real programs** (`tests/test_cometbft_asking.py`): the requester is killed halfway, a checker is away and comes back.
- **The pages, word for word** (`tests/test_cometbft_guide.py`, `tests/test_cometbft_founding.py`): a newcomer asks for work, a checker starts, and then four validators and a reader stop and recover.

**All of it ran on one machine, with models that always say the same, and without the real beacon.**

Sixty-two faults were put into the code. Ten weren't found at first, and for those tests were added or repaired. One of these tests had never reached the third solver that it was meant for. One more fault changed nothing, because the check that it took out was not needed, and that check was removed. All the others are found now.

**Tests.** The suite passes: 3,110 tests and one skipped, and 263 in the two parts that run with CometBFT, but for `tests/test_round_attack.py`, which runs in CI. The mock runs give the same results as before.

## 14. Build record: distance, loss and cuts in CI

**Status:** built on 2027-01-02, for item 21. Not yet accepted by the owner.

**What runs in CI now.** `tests/test_cometbft_far.py` starts four validators whose every pair is joined by a line of its own (`tests/far.py`). Each line takes 80 to 120 ms each way and loses one packet in a hundred. A federation registers, draws its roles and does its work over them, and meanwhile the lines are cut:

| Cut | What has to hold, and does |
|---|---|
| **Two and two**, for 18 seconds | Neither half makes a block. Each half is given another result for the same role. After the cut one of them counts, and it is the same one on all four. Nobody loses a role, because deadlines are counted in blocks |
| **One alone**, its connections ended | The other three go on. The one alone makes no block, then catches up. A result that only it was given still gets onto the ledger |
| **Six short cuts**, each along other lines, once with all four apart | The chain goes on after them |

At the end all four have the same blocks with the same results, from the first to the last, and no validator was accused or suspended. In one run, 7 of 46 blocks took more than one round, and blocks were back about 10 seconds after the long cut.

**What it found: after a long cut, nodes could stay apart for about as long again.** CometBFT doubles or triples the pause between two tries to reach a peer, and its usual settings put no limit on that. [`spikes/public/reconnect.py`](../../spikes/public/reconnect.py) cuts four validators in half for 20 minutes and lists every try:

| Longest pause | Longest time without a try | So a line that is back 12 minutes after the cut is used |
|---|---|---|
| no limit, as CometBFT has it | more than 495 s: none after 705 s, until the cut ended at 1,200 s | after more than 8 minutes |
| 10 s, as `dgi setup` sets it now | 28 s | within half a minute |

With two halves of a network, no block is made in all that time. **`dgi setup` now sets `persistent_peers_max_dial_period` to 10 seconds.** CometBFT looks every 30 seconds, so that is the real limit. It is a setting of each node, and no rule changed. It only works while `pex` is on, as it is by default. A node that was set up before needs the line in its `config.toml` by hand, or a restart after a cut, which tries at once.

**What the lines are, and are not**

- **They are made by a program, not by a network.** A lost packet isn't lost to CometBFT, since TCP sends it again. So the line delays it, and all that comes after it, by the pause that TCP would make. Against real loss, made with the system's packet filter, the line is clearly worse: at 1% loss, 6.5% of messages were more than 50 ms late, and none with the real one. That was measured without a delay, where real TCP notices a loss soonest.
- **The cut that lasts is short in CI,** and the long one was measured once, by hand. CI checks that `dgi setup` writes the setting, not what it does.
- **Still not shown:** narrow lines, more than four validators, slow disks, clocks that differ, and lines that work in one direction only. The trial is for what nobody thought of.

**Checks.** The lines have eight tests of their own (`tests/test_far.py`). Three faults were put in: a cut that cuts nothing, a half that has enough votes to go on, and a line that doesn't come back. The test found all three.

**Tests.** The suite passes: 3,118 tests and one skipped, and 264 in the two parts that run with CometBFT, but for `tests/test_round_attack.py`, which runs in CI. The new test takes two and a half minutes. Three copies of it at once, on four cores, passed too.
